"""Pictures to PDF: size, orientation, colour, privacy, broken files."""
import io

import numpy as np
import pymupdf
import pytest
from PIL import Image, ImageCms, PngImagePlugin

from image_engine.from_images import ImagePages, build, info, natural, thumbnail
from image_engine.page_images import read_image, scan_image
from pdf_core.operations import Context, run
from pdf_core.rendering import page_array
from shared.exceptions import LimitExceeded, PMSError
from tests.fixtures.make import scan_image as picture


def corner(w=600, h=400):
    a = np.full((h, w, 3), 255, np.uint8); a[:h // 4, :w // 4] = (220, 20, 20); a[-h // 4:, -w // 4:] = (20, 20, 220); return Image.fromarray(a)


def make(tmp, *files, **p):
    o = tmp / f"{len(list(tmp.glob('o*.pdf')))}.pdf"; o = o.with_name("o" + o.name); n = build([(f, f.name) for f in files], ImagePages(**p), o); d = pymupdf.open(o); assert d.page_count == n; return d


def at(page, x, y):
    a = page_array(page, 60); return tuple(int(v) for v in a[min(int(y * a.shape[0]), a.shape[0] - 1), min(int(x * a.shape[1]), a.shape[1] - 1)])


def near(c, want): return all(abs(a - b) < 30 for a, b in zip(c, want))


@pytest.mark.parametrize("ext", ["jpg", "png", "bmp", "webp", "tif", "gif"])
def test_formats_look_right(tmp_path, ext):
    f = tmp_path / f"a.{ext}"; corner().save(f, **({"quality": 95} if ext in ("jpg", "webp") else {})); p = make(tmp_path, f)[0]
    assert p.rect.width == pytest.approx(841.89, abs=.5) and p.rect.height == pytest.approx(841.89 * 2 / 3, abs=.5)
    assert near(at(p, .1, .1), (220, 20, 20)) and near(at(p, .9, .9), (20, 20, 220)) and near(at(p, .5, .5), (255, 255, 255))
    assert scan_image(p) is not None  # deskew, enhance and OCR treat it as a scan


@pytest.mark.parametrize("o", range(1, 9))
def test_exif_orientation(tmp_path, o):
    back = {2: 0, 3: 3, 4: 1, 5: 5, 6: 2, 7: 6, 8: 4}; im = corner()
    if o > 1: im = im.transpose({2: Image.Transpose.FLIP_LEFT_RIGHT, 3: Image.Transpose.ROTATE_180, 4: Image.Transpose.FLIP_TOP_BOTTOM, 5: Image.Transpose.TRANSPOSE, 6: Image.Transpose.ROTATE_90, 7: Image.Transpose.TRANSVERSE, 8: Image.Transpose.ROTATE_270}[o])
    e = Image.Exif(); e[274] = o; f = tmp_path / "p.jpg"; im.save(f, exif=e, quality=95)
    p = make(tmp_path, f)[0]; assert p.rect.width > p.rect.height and near(at(p, .1, .1), (220, 20, 20)) and near(at(p, .9, .9), (20, 20, 220)), back.get(o)
    i = info(f, "p"); assert (i["width"], i["height"]) == (600, 400); t = Image.open(io.BytesIO(thumbnail(f))); assert t.width > t.height


def test_jpeg_kept_exactly_without_place_or_camera(tmp_path):
    f = tmp_path / "gps.jpg"; e = Image.Exif(); e[271] = "SECRETCAMERA"; e.get_ifd(0x8825)[1] = "N"; e.get_ifd(0x8825)[2] = (13.0, 45.0, 12.0); im = corner(); im.save(f, exif=e, quality=90, comment=b"SECRETCOMMENT")
    d = make(tmp_path, f); raw = (tmp_path / "o0.pdf").read_bytes(); x = d[0].get_images()[0][0]; data = d.extract_image(x)
    assert data["ext"] == "jpeg" and np.array_equal(np.asarray(Image.open(io.BytesIO(data["image"]))), np.asarray(Image.open(f)))
    assert b"SECRET" not in data["image"] and b"SECRET" not in raw and b"Exif" not in data["image"]


def test_png_text_dropped_and_lossless(tmp_path):
    f = tmp_path / "a.png"; m = PngImagePlugin.PngInfo(); m.add_text("Author", "SECRETNAME"); im = corner(); im.save(f, pnginfo=m); d = make(tmp_path, f)
    assert np.array_equal(read_image(d, d[0].get_images()[0][0])[:, :, ::-1], np.asarray(im)) and b"SECRET" not in d.tobytes(expand=255)


def test_transparency_is_white(tmp_path):
    f = tmp_path / "t.png"; Image.new("RGBA", (300, 300), (0, 0, 0, 0)).save(f); assert at(make(tmp_path, f)[0], .5, .5) == (255, 255, 255)
    im = Image.new("P", (50, 50), 0); im.putpalette([0, 0, 0, 255, 0, 0]); im.save(tmp_path / "p.png", transparency=0); assert at(make(tmp_path, tmp_path / "p.png")[0], .5, .5) == (255, 255, 255)


@pytest.mark.parametrize("mode,fill,want", [("1", 1, 255), ("L", 128, 128), ("I;16", 32768, 128), ("CMYK", (0, 0, 0, 127), 128), ("LA", (100, 255), 100)])
def test_modes(tmp_path, mode, fill, want):
    f = tmp_path / ("m.tif" if mode in ("CMYK", "I;16") else "m.png"); Image.new(mode, (200, 200), fill).save(f); assert abs(at(make(tmp_path, f)[0], .5, .5)[0] - want) < 6


def test_other_colour_space_is_converted(tmp_path):
    f = tmp_path / "lab.jpg"; prof = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")); corner().save(f, icc_profile=prof.tobytes(), quality=95); assert near(at(make(tmp_path, f)[0], .1, .1), (220, 20, 20))


def test_multipage_tiff_order_and_natural_names(tmp_path):
    f = tmp_path / "m.tif"; ims = [Image.new("RGB", (100, 140), c) for c in ("red", "lime", "blue")]; ims[0].save(f, save_all=True, append_images=ims[1:]); g = tmp_path / "z.png"; Image.new("RGB", (100, 140), "black").save(g)
    d = make(tmp_path, g, f); assert [at(p, .5, .5) for p in d] == [(0, 0, 0), (255, 0, 0), (0, 255, 0), (0, 0, 255)] and info(f, "m")["frames"] == 3
    assert sorted(["p10.jpg", "P2.jpg", "p1.jpg", "10.jpg", "ก2", "ก10"], key=natural) == ["10.jpg", "p1.jpg", "P2.jpg", "p10.jpg", "ก2", "ก10"]


def test_page_sizes(tmp_path):
    f = tmp_path / "a.jpg"; corner().save(f, dpi=(72, 72)); s = tmp_path / "s.png"; Image.new("L", (1654, 2339), 255).save(s, dpi=(200, 200)); x = tmp_path / "x.png"; Image.new("L", (3000, 2), 0).save(x)
    r = make(tmp_path, s)[0].rect; assert r.width == pytest.approx(595.4, abs=.5) and r.height == pytest.approx(842, abs=.5)
    p = make(tmp_path, f, size="A4", margin=28)[0]; b = pymupdf.Rect(p.get_image_info()[0]["bbox"]); assert p.rect.width == pytest.approx(841.89, abs=.1) and b.x0 == pytest.approx(28, abs=.1) and b.width / b.height == pytest.approx(1.5, abs=.01) and b in p.rect
    assert make(tmp_path, s, size="A5")[0].rect.width == pytest.approx(419.53, abs=.1); assert make(tmp_path, x)[0].rect.height == 36


def test_bad_files(tmp_path):
    f = tmp_path / "a.jpg"; corner().save(f); b = f.read_bytes(); (tmp_path / "cut.jpg").write_bytes(b[:len(b) // 2]); (tmp_path / "no.png").write_text("hello"); (tmp_path / "i.heic").write_bytes(b"\0\0\0\x18ftypheic" + bytes(40)); (tmp_path / "e.png").write_bytes(b"")
    corner().save(tmp_path / "c.png"); q = (tmp_path / "c.png").read_bytes(); (tmp_path / "c.png").write_bytes(q[:-60])
    for n in ("cut.jpg", "no.png", "e.png", "c.png"):
        with pytest.raises(PMSError, match=n): make(tmp_path, tmp_path / n)
    with pytest.raises(PMSError, match="HEIC"): make(tmp_path, tmp_path / "i.heic")
    with pytest.raises(LimitExceeded): build([(f, "a")] * 3, ImagePages(), tmp_path / "x.pdf", max_pages=2)
    Image.new("1", (14000, 13000)).save(tmp_path / "big.png")
    with pytest.raises(LimitExceeded): info(tmp_path / "big.png", "big")


def test_photo_can_be_straightened(tmp_path):
    from image_engine.detection import detect_skew
    import image_engine.operations  # noqa: F401
    f = tmp_path / "s.jpg"; Image.fromarray(picture(3.0, 200)).save(f, quality=92); d = make(tmp_path, f); run(d, "deskew", {}, Context())
    a = detect_skew(page_array(d[0], 110, gray=True)); assert abs(a["angle"] if isinstance(a, dict) else a) < .4
