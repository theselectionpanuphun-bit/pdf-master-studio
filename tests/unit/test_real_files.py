"""Files not produced by our own code (Microsoft Word), and large documents."""
import time
from pathlib import Path

import numpy as np
import psutil
import pymupdf
import pytest

import image_engine.operations  # noqa: F401
import ocr_engine.operations  # noqa: F401
from pdf_core.document import open_pdf, save_pdf
from pdf_core.export import ExportParams, export
from pdf_core.operations import Context, run
from pdf_core.rendering import page_array
from pdf_core.text import native_spans, page_text, search
from tests.fixtures.make import text_doc

WORD = Path(__file__).resolve().parents[1] / "fixtures" / "real" / "word_th_sarabun.pdf"


def reopen(d): return pymupdf.open("pdf", d.tobytes(garbage=3))


def test_word_text_is_read_and_searchable():
    d = open_pdf(WORD); t = page_text(d[0])
    assert "บันทึกข้อความ เรื่อง ขออนุมัติจัดซื้ออุปกรณ์คอมพิวเตอร์" in t and len(search(d, "น้ำใจผู้ใหญ่ที่นี่")) == 1


def test_word_edit_one_line_leaves_the_rest_identical():
    d = open_pdf(WORD); before = page_array(d[0], 100, gray=True); s = native_spans(d[0])
    ctx = Context(); run(d, "edit_text", {"page": 1, "edits": {s[2].id: "ใบสั่งซื้อเลขที่ ๑๒๓ น้ำใจ"}}, ctx); d = reopen(d)
    t = page_text(d[0]); assert "ใบสั่งซื้อเลขที่ ๑๒๓ น้ำใจ" in t and "Purchase Order" not in t and "ตามที่ฝ่ายเทคโนโลยีสารสนเทศ" in t
    after = page_array(d[0], 100, gray=True); k = 100 / 72; y0, y1 = int((s[2].bbox[1] - 4) * k), int((s[2].bbox[3] + 4) * k)
    diff = np.abs(before.astype(int) - after); assert diff[y0:y1].max() > 100 and diff[:y0].max() < 40 and diff[y1:].max() < 40


def test_word_restyle_every_font():
    d = open_pdf(WORD); n = len(native_spans(d[0])); want = page_text(d[0]).split()
    run(d, "restyle_text", {"style": {"family": "Sarabun", "size": 12}}, Context()); d = reopen(d)
    s = native_spans(d[0]); assert len(s) >= n - 1 and all("Sarabun" in x.font and abs(x.size - 12) < .1 for x in s if x.text.strip())
    assert "".join(page_text(d[0]).split()) == "".join(want)


@pytest.mark.parametrize("fmt", ["pdfa", "docx", "txt"])
def test_word_export(tmp_path, fmt):
    d = open_pdf(WORD); r = export(d, ExportParams(format=fmt), tmp_path, "w"); print(r)
    f = next(p for p in tmp_path.iterdir()); assert f.stat().st_size > 100
    if fmt == "txt": assert "คอมพิวเตอร์" in f.read_text("utf-8")
    if fmt == "docx":
        import docx
        x = docx.Document(f); body = "".join(p.text for p in x.paragraphs) + "".join(c.text for t in x.tables for r in t.rows for c in r.cells)
        assert "คอมพิวเตอร์" in body and "2024-0158" in body


def test_five_hundred_pages(tmp_path):
    src = text_doc(); one = text_doc(repeat=1)
    for _ in range(499): src.insert_pdf(one)
    f = tmp_path / "big.pdf"; src.save(f, garbage=3, deflate=True); src.close()
    proc = psutil.Process(); rss, t0 = proc.memory_info().rss, time.perf_counter(); times = {}
    def lap(name):
        nonlocal t0; t = time.perf_counter(); times[name] = round(t - t0, 2); t0 = t
    d = open_pdf(f); lap("open"); assert d.page_count == 500
    assert len(search(d, "2024-0158", 5000)) >= 500; lap("search")
    run(d, "add_text", {"page": 250, "text": "แก้หน้า 250", "box": {"x": 50, "y": 400, "w": 300, "h": 40}}, Context()); lap("add_text")
    run(d, "page_numbers", {}, Context()); lap("page_numbers")
    run(d, "move_pages", {"pages": [500], "before": 1}, Context()); lap("move")
    save_pdf(d, tmp_path / "o.pdf"); lap("save")
    mb = (proc.memory_info().rss - rss) / 1e6; print(times, f"{mb:.0f} MB")
    assert open_pdf(tmp_path / "o.pdf").page_count == 500 and mb < 800 and sum(times.values()) < 60


def test_password_and_damaged_files(tmp_path):
    from shared.exceptions import InvalidPDFError, PasswordRequiredError
    d = text_doc(); f = tmp_path / "p.pdf"; d.save(f, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="ก1", owner_pw="x")
    with pytest.raises(PasswordRequiredError): open_pdf(f)
    with pytest.raises(PasswordRequiredError): open_pdf(f, "ผิด")
    assert open_pdf(f, "ก1").page_count == d.page_count
    for name, data in (("empty", b""), ("text", b"hello world"), ("html", b"<html></html>")):
        p = tmp_path / f"{name}.pdf"; p.write_bytes(data)
        with pytest.raises(InvalidPDFError): open_pdf(p)
