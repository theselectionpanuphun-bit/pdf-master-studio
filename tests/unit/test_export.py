import zipfile

import cv2
import docx
import numpy as np
import pikepdf
import pymupdf
import pytest
from PIL import Image

from pdf_core.export import ExportParams, export
from pdf_core.metadata import page_info, properties
from pdf_core.operations import Context, run
from pdf_core.shaping import normalize_thai
from pdf_core.document import open_pdf
from shared.exceptions import InvalidPDFError, LimitExceeded, OperationError, PasswordRequiredError
from tests.fixtures.make import LINES, scan_doc, scan_image, text_doc


def ex(doc, tmp, **p):
    ocr = p.pop("ocr", None)
    return export(doc, ExportParams(**p), tmp, "out", ocr=ocr)


def test_password_round_trip(tmp_path):
    f = ex(text_doc(), tmp_path, password="ลับ123")
    for pw in (None, "wrong"):
        with pytest.raises(PasswordRequiredError):
            open_pdf(f, pw)
    assert "บันทึกข้อความ" in open_pdf(f, "ลับ123")[0].get_text()


@pytest.mark.parametrize("dpi", [150, 300, 600])
def test_image_dpi(tmp_path, dpi):
    im = Image.open(ex(text_doc(), tmp_path, format="png", dpi=dpi))
    assert im.width == pytest.approx(595 / 72 * dpi, abs=2) and im.info["dpi"][0] == pytest.approx(dpi, abs=1)


def test_multi_page_images_zip(tmp_path):
    d = text_doc(); d.insert_pdf(text_doc())
    assert zipfile.ZipFile(ex(d, tmp_path, format="jpg", dpi=72)).namelist() == ["out_0001.jpg", "out_0002.jpg"]


def test_txt_and_docx_thai(tmp_path):
    t = ex(text_doc(), tmp_path, format="txt").read_text("utf-8-sig")
    assert all(l in t for l in LINES)
    d = docx.Document(ex(text_doc(), tmp_path, format="docx")); txt = "\n".join(p.text for p in d.paragraphs)
    assert all(l in txt for l in LINES)
    assert '<w:szCs w:val="32"/>' in d.paragraphs[0]._p.xml


def test_docx_table_native(tmp_path):
    d = text_doc(); p = d[0]
    q = d.new_page()
    for r in range(3):
        for c in range(2):
            q.draw_rect((60 + c * 100, 60 + r * 30, 160 + c * 100, 90 + r * 30)); q.insert_text((65 + c * 100, 80 + r * 30), f"R{r}C{c}")
    t = docx.Document(ex(pymupdf.open("pdf", d.tobytes()), tmp_path, format="docx")).tables
    assert len(t) == 1 and t[0].cell(2, 1).text == "R2C1"


def test_scan_without_ocr_is_an_error_not_empty_file(tmp_path):
    for f in ("txt", "docx"):
        with pytest.raises(OperationError):
            ex(scan_doc(scan_image(dpi=72), 72), tmp_path, format=f)


def test_flatten_makes_objects_permanent(tmp_path):
    from pdf_core.objects import list_objects
    d = text_doc(); run(d, "add_text", dict(page=1, text="หมายเหตุ", box=dict(x=50, y=600, w=100, h=30)), Context())
    o = pymupdf.open(ex(d, tmp_path, format="flattened")); assert not list_objects(o[0]) and "หมายเหตุ" in normalize_thai(o[0].get_text())


def test_compression_reduces_scan(tmp_path):
    img = np.random.default_rng(0).normal(128, 30, (2338, 1654, 3)).clip(0, 255).astype(np.uint8); img = cv2.GaussianBlur(img, (5, 5), 0)
    a = ex(scan_doc(img), tmp_path).stat().st_size; b = ex(scan_doc(img), tmp_path, compress="strong").stat().st_size
    assert b < a / 5


def test_pdfa_structure(tmp_path):
    f = ex(text_doc(), tmp_path, format="pdfa"); import io; p = pikepdf.open(io.BytesIO(f.read_bytes()))
    with p.open_metadata() as m: assert m["pdfaid:part"] == "2" and m["pdfaid:conformance"] == "B"
    assert p.Root.OutputIntents[0].DestOutputProfile.N == 3 and not p.is_encrypted
    d = pymupdf.open(); d.new_page().insert_text((72, 72), "not embedded")
    with pytest.raises(OperationError): ex(d, tmp_path, format="pdfa")


def test_properties():
    d = text_doc(); p = properties(d, 1); assert p["fonts"][0]["embedded"] and "Sarabun" in p["fonts"][0]["name"] and p["fonts"][0]["has_unicode"]
    i = page_info(d[0]); assert i["has_text"] and not i["is_scanned"] and i["size_name"] == "A4"
    s = scan_doc(scan_image(dpi=100), 100); assert page_info(s[0])["is_scanned"] and properties(s, 1)["images"][0]["dpi"] == 100


def test_invalid_files(tmp_path):
    f = tmp_path / "x.pdf"; f.write_bytes(b"MZ not a pdf")
    with pytest.raises(InvalidPDFError): open_pdf(f)
    f.write_bytes(b"%PDF-1.7\ngarbage")
    with pytest.raises(InvalidPDFError): open_pdf(f)
    d = text_doc(); d.new_page(); d.save(f)
    with pytest.raises(LimitExceeded): open_pdf(f, max_pages=1)
