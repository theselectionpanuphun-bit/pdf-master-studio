import cv2
import numpy as np
import pymupdf
import pytest

import image_engine.operations  # noqa: F401
from image_engine import detection as D
from image_engine.enhancement import PRESETS, EnhanceParams, enhance
from image_engine.page_images import read_image, scan_image as find_scan
from pdf_core.operations import Context, run
from pdf_core.rendering import page_array
from shared.exceptions import OperationError
from tests.fixtures.make import rotate, scan_doc, scan_image, text_doc


@pytest.mark.parametrize("deg", [-14.3, -5.5, -0.7, 0, 0.4, 2.3, 9.1, 15])
def test_deskew_accuracy(deg):
    s = D.detect_skew(scan_image(deg))
    assert s["method"] == "text" and s["angle"] == pytest.approx(deg, abs=0.15)


def test_deskew_blank_page_reports_no_confidence():
    assert D.detect_skew(np.full((1000, 700), 255, np.uint8))["confidence"] == 0


def test_deskew_op_keeps_original_pixels():
    img = scan_image(4.2); d = scan_doc(img); c = Context()
    run(d, "deskew", {}, c); d = pymupdf.open("pdf", d.tobytes())
    assert abs(D.detect_skew(page_array(d[0], 110, gray=True))["angle"]) < 0.15
    assert np.array_equal(read_image(d, find_scan(d[0], 0.3).xref), img)


def test_auto_crop_black_border_and_margins():
    img = scan_image(); h, w = img.shape
    b = img.copy(); b[:60] = 10; b[:, -45:] = 15
    assert D.border_box(b) == (0, 60, w - 45, h)
    box = D.content_box(b); ys, xs = np.nonzero(img < 128)
    assert box == pytest.approx((xs.min(), ys.min(), xs.max(), ys.max()), abs=5)
    d = scan_doc(b); run(d, "auto_crop", {"padding": 10}, Context())
    a = page_array(d[0], 100, gray=True)
    assert a[:4].min() > 200 and a[:, -4:].min() > 200 and d[0].rect.width < w * 72 / 200


def test_shadow_removed_and_text_kept():
    img = scan_image(); grad = np.linspace(0.45, 1, img.shape[1])
    dark = (img * grad).astype(np.uint8)
    out = enhance(dark, EnhanceParams(remove_shadow=100, whiten=60))
    bg = cv2.dilate((img < 200).astype(np.uint8), np.ones((9, 9))) == 0
    assert out[bg].min() > 215 and out[img < 40].mean() < 90


def test_specks_removed_thai_marks_kept():
    img = scan_image(); noisy = img.copy(); r = np.random.default_rng(1)
    for y, x in zip(r.integers(0, img.shape[0] - 2, 300), r.integers(0, img.shape[1] - 2, 300)):
        noisy[y:y + 2, x:x + 2] = 0
    out = enhance(noisy, EnhanceParams(remove_noise=50))
    far = cv2.dilate((img < 200).astype(np.uint8), np.ones((25, 25))) == 0
    assert (noisy[far] < 100).sum() > 300 and (out[far] < 100).sum() == 0
    assert (out[img < 60] > 150).mean() < 0.002


@pytest.mark.parametrize("name", PRESETS)
@pytest.mark.parametrize("color", [True, False])
def test_presets_run(name, color):
    img = scan_image(dpi=80); img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR) if color else img
    o = enhance(img, EnhanceParams(**PRESETS[name])); assert o.shape[:2] == img.shape[:2] and o.std() > 10


@pytest.mark.parametrize("field,value", [("brightness", 40), ("brightness", -40), ("contrast", 40), ("contrast", -40), ("sharpness", 60),
    ("denoise", 40), ("auto_contrast", 80), ("remove_background", 90), ("restore", 60), ("text_sharpen", 80), ("whiten", 80)])
def test_every_filter_changes_pixels(field, value):
    base = scan_image(dpi=80); img = cv2.GaussianBlur((base * 0.6 + 60 + np.random.default_rng(0).normal(0, 4, base.shape)).clip(0, 255).astype(np.uint8), (3, 3), 0)
    o = enhance(img, EnhanceParams(**{field: value})); assert not np.array_equal(o, img)
    if field == "brightness": assert (o.mean() > img.mean()) == (value > 0)
    if field == "contrast": assert (o.std() > img.std()) == (value > 0)


def test_enhance_keeps_resolution_and_shared_images_isolated():
    img = scan_image(dpi=100); d = scan_doc(img, 100)
    src = pymupdf.open("pdf", d.tobytes()); d.insert_pdf(src)
    run(d, "enhance", {"pages": [1], "color_mode": "bw"}, Context()); d = pymupdf.open("pdf", d.tobytes(garbage=3))
    a, b = (read_image(d, find_scan(p).xref) for p in d)
    assert a.shape == b.shape == img.shape and set(np.unique(a)) == {0, 255} and np.array_equal(b, img)


def test_enhance_refuses_to_rasterize_text_silently():
    with pytest.raises(OperationError):
        run(text_doc(), "enhance", {"brightness": 10}, Context())
    d = text_doc(); c = Context(); run(d, "enhance", {"brightness": 10, "rasterize": True, "dpi": 100}, c)
    assert c.warnings and not d[0].get_text().strip()


def test_perspective_auto():
    page = cv2.cvtColor(scan_image(dpi=100), cv2.COLOR_GRAY2BGR); h, w = page.shape[:2]
    quad = np.array([[130, 90], [760, 140], [800, 1040], [80, 980]], np.float32)
    m = cv2.getPerspectiveTransform(np.array([[0, 0], [w, 0], [w, h], [0, h]], np.float32), quad)
    photo = cv2.warpPerspective(page, m, (900, 1150), borderValue=(60, 70, 50))
    assert np.abs(D.page_boundary(photo) - quad).max() < 6
    d = scan_doc(photo, 100); run(d, "perspective", {"page": 1}, Context())
    a = page_array(d[0], 100, gray=True); assert a[5:-5, 5:-5].mean() > 225 and abs(D.detect_skew(a)["angle"]) < 0.5
