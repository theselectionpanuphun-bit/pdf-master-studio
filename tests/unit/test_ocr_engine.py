import difflib
import re

import cv2
import numpy as np
import pymupdf
import pytest

import ocr_engine.operations  # noqa: F401
from ocr_engine.layout import join_words, plain_text
from ocr_engine.recognition import recognize
from pdf_core.operations import Context, run
from pdf_core.rendering import page_array
from pdf_core.text import native_spans, search
from tests.fixtures.make import LINES, scan_doc, scan_image


def acc(a, b):
    f = lambda s: re.sub(r"\s+", "", s)
    return difflib.SequenceMatcher(None, f(a), f(b), autojunk=False).ratio()


@pytest.mark.parametrize("family,size", [("Sarabun", 16), ("TH Sarabun New", 18), ("Tahoma", 13)])
def test_mixed_thai_english_accuracy(family, size):
    r = recognize(scan_image(dpi=300, family=family, size=size, repeat=1), 300)
    a = acc(plain_text(r), "".join(LINES)); print(family, a, r["confidence"])
    assert a > 0.98 and r["confidence"] > 75 and len(r["lines"]) == len(LINES)


def test_thai_spacing_preserved():
    r = recognize(scan_image(dpi=300, size=16, repeat=1), 300)
    assert difflib.SequenceMatcher(None, "\n".join(l["text"] for l in r["lines"]), "\n".join(LINES), autojunk=False).ratio() > 0.98


def scan_with_results(dpi=300):
    img = scan_image(dpi=dpi, repeat=1); d = scan_doc(img, dpi); c = Context(); run(d, "ocr", {}, c)
    return d, c.result["ocr_pages"], img


def test_searchable_layer_positions_and_rerun():
    d, res, _ = scan_with_results()
    before = page_array(d[0], 100)
    for _ in range(2):
        run(d, "make_searchable", {}, Context(ocr_lines=res.get)); d = pymupdf.open("pdf", d.tobytes(garbage=3))
    hits = search(d, "Purchase"); assert len(hits) == 1
    l = [l for l in res[1]["lines"] if "Purchase" in l["text"]][0]
    assert hits[0]["bbox"][0] == pytest.approx(l["bbox"][0], abs=2) and abs(hits[0]["bbox"][3] - l["bbox"][3]) < 8
    assert np.array_equal(before, page_array(d[0], 100))


def test_replace_scanned_text():
    d, res, img = scan_with_results(); t = res[1]["lines"][0]; assert t["bbox"][2] - t["bbox"][0] > 300; t["text"], t["corrected"] = "ข้อความใหม่ น้ำ", True
    run(d, "ocr_replace", {"pages": [1], "line_ids": [t["id"]], "style": {"family": "Sarabun", "size": 16, "color": "#0000ff"}}, Context(ocr_lines=res.get))
    d = pymupdf.open("pdf", d.tobytes(garbage=3))
    vis = [s for s in native_spans(d[0]) if not s.hidden]
    assert [s.text for s in vis] == ["ข้อความใหม่ น้ำ"] and vis[0].font.startswith("Sarabun")
    a = page_array(d[0], 300, gray=False); x0, y0, x1, y1 = (int(v * 300 / 72) for v in t["bbox"])
    tail = a[y0:y1, x0 + (x1 - x0) * 2 // 3:x1]; assert tail.min() > 200  # old ink is gone
    other = [l for l in res[1]["lines"] if "equipment" in l["text"]][0]
    assert len(search(d, "equipment")) == 1
    y = slice(*(int(v * 300 / 72) for v in other["bbox"][1::2])); assert np.abs(a[y][..., 0].astype(int) - img[y]).mean() < 3


def test_table_structure():
    img = scan_image(dpi=300, lines=[""]); from tests.fixtures.make import text_doc
    from pdf_core.objects import Box, TextStyle, add_text; from pdf_core.shaping import FontEmbedder
    d = pymupdf.open(); p = d.new_page(); e = FontEmbedder(d)
    data = [["ลำดับ", "รายการ", "Price"], ["1", "คอมพิวเตอร์", "25,000"], ["2", "เครื่องพิมพ์", "8,500"]]
    for r, row in enumerate(data):
        for c, t in enumerate(row):
            b = (60 + c * 150, 100 + r * 40, 210 + c * 150, 140 + r * 40); p.draw_rect(b, width=1)
            add_text(p, t, Box(x=b[0] + 8, y=b[1] + 6, w=130, h=25), TextStyle(family="Sarabun", size=16), e, set())
    e.finish(); r = recognize(page_array(pymupdf.open("pdf", d.tobytes())[0], 300, gray=True), 300)
    assert len(r["tables"]) == 1; rows = r["tables"][0]["rows"]; print(rows)
    assert len(rows) == 3 and len(rows[0]) == 3 and acc("".join(sum(rows, [])), "".join(sum(data, []))) > 0.9
    assert rows[1][2] == "25,000"


def test_join_rules():
    w = lambda t, a, b: {"text": t, "bbox": [a, 0, b, 10]}
    assert join_words([w("ภาษา", 0, 20), w("ไทย", 21, 30), w("ดี", 36, 40), w("very", 43, 50), w("good", 51, 60)]) == "ภาษาไทย ดี very good"


def test_hidden_layer_stays_one_line_when_stretched():
    """A short correction over a long ink line must still be found as one word."""
    from ocr_engine.text_layer import write_layer
    from pdf_core.shaping import FontEmbedder
    from pdf_core.text import search
    for text in ("คำที่แก้แล้ว", "น้ำใจผู้ใหญ่ที่นี่", "Total 125,000 บาท"):
        for w in (520, 40):
            d = pymupdf.open(); p = d.new_page(); e = FontEmbedder(d); b = [40, 100, 40 + w, 130]
            write_layer(p, {"lines": [{"id": 0, "text": text, "bbox": b, "conf": 90, "corrected": True,
                                       "words": [{"text": text, "bbox": b}]}]}, e, set())
            e.finish(); d = pymupdf.open("pdf", d.tobytes()); hits = search(d, text)
            assert d[0].get_text().strip() == text and len(hits) == 1
            assert abs(hits[0]["bbox"][0] - b[0]) < 1 and abs(hits[0]["bbox"][2] - b[2]) < 1


@pytest.mark.parametrize("family,size,text", [
    ("Sarabun", 16, "น้ำใจผู้ใหญ่ที่นี่ ตั้งใจเรียนรู้สิ่งใหม่"), ("TH SarabunPSK", 16, "ทดสอบน้ำใจผู้ใหญ่ที่นี่ Invoice 2024"),
    ("TH SarabunPSK", 20, "ติดต่อฝ่าย Marketing ภายในวันที่ 30 ตุลาคม"), ("Tahoma", 14, "ชั้น 5 อาคาร Central Tower ถนนสุขุมวิท")])
def test_single_line_page_keeps_tone_marks(family, size, text):
    from pdf_core.objects import Box, TextStyle, add_text; from pdf_core.shaping import FontEmbedder
    d = pymupdf.open(); p = d.new_page(); e = FontEmbedder(d)
    add_text(p, text, Box(x=50, y=60, w=520, h=40), TextStyle(family=family, size=size), e, set()); e.finish()
    r = recognize(page_array(pymupdf.open("pdf", d.tobytes())[0], 300, gray=True), 300); got = plain_text(r); print(got)
    assert got.replace(" ", "") == text.replace(" ", "")


def test_sara_am_restored_only_when_dictionary_agrees():
    from ocr_engine.layout import fix_sara_am
    for a, b in (("น้าใจ", "น้ำใจ"), ("ค่าน้าค่าไฟ", "ค่าน้ำค่าไฟ"), ("ซ้าซ้อน", "ซ้ำซ้อน")): assert fix_sara_am(a) == b
    for t in ("น้าสาวของฉัน", "ค่าจ้างแรงงาน", "หน้าที่ของข้าราชการ", "ป้าแดงซื้อผ้าขาว", "ก้าวหน้า"): assert fix_sara_am(t) == t
