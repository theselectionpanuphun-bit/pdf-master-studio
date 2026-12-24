"""Redaction must destroy: nothing may be recoverable from the saved bytes."""
import io
import zlib

import numpy as np
import pikepdf
import pymupdf
import pytest

import pdf_core.annotations  # noqa: F401
import pdf_core.forms  # noqa: F401
from pdf_core import redact as X
from pdf_core.content import view_to_pdf
from pdf_core.objects import Box, TextStyle, add_text, flatten_objects
from pdf_core.operations import Context, run
from pdf_core.rendering import page_array
from pdf_core.shaping import FontEmbedder
from pdf_core.text import search
from shared.exceptions import OperationError
from tests.fixtures.make import scan_doc, scan_image, text_doc

ID = "1-2345-67890-12-1"
LINES = ["เรียน ผู้จัดการฝ่ายบุคคล", f"เลขบัตรประชาชน {ID} ของผู้สมัคร", "น้ำใจผู้ใหญ่ที่นี่ปฏิบัติหน้าที่",
         "โทร 081-234-5678 อีเมล somchai@example.co.th", "หมายเลขอ้างอิง 5555"]


def everything(data: bytes) -> bytes:
    """All bytes of a PDF with every stream unpacked."""
    out = [data]
    with pikepdf.open(io.BytesIO(data)) as p:
        for o in p.objects:
            if isinstance(o, pikepdf.Stream):
                try: out.append(o.read_bytes())
                except Exception: out.append(o.read_raw_bytes())
            out.append(repr(o).encode("utf-8", "replace") if isinstance(o, pikepdf.Dictionary) else b"")
    return b"\n".join(out)


def redact(d, hits, **kw):
    ctx = Context(ocr_lines=kw.pop("ocr", None))
    run(d, "redact", {"areas": [{k: h[k] for k in ("page", "x", "y", "w", "h")} for h in hits], **kw}, ctx)
    return pymupdf.open("pdf", d.tobytes(garbage=1)), ctx


def test_checksum():
    assert X.valid_thai_id("1-2345-67890-12-1") and not X.valid_thai_id("1-2345-67890-12-3") and not X.valid_thai_id("123")


def test_find_kinds():
    d = text_doc(LINES, repeat=1)
    r = X.find(d, ["thai_id", "phone", "email"], "5555")
    assert sorted((h["kind"], h["text"]) for h in r["hits"]) == [("email", "somchai@example.co.th"), ("phone", "081-234-5678"), ("text", "5555"), ("thai_id", ID)]
    assert all(h["sure"] for h in r["hits"]) and r["unread_pages"] == []


@pytest.mark.parametrize("angle", [0, 90, 180, 270])
@pytest.mark.parametrize("crop", [False, True])
def test_text_is_gone_and_neighbours_stay(angle, crop):
    d = text_doc(LINES, repeat=1); p = d[0]
    if crop: p.set_cropbox(pymupdf.Rect(20, 30, 560, 700))
    p.set_rotation(angle)
    d = pymupdf.open("pdf", d.tobytes())
    hits = X.find(d, ["thai_id"], "")["hits"]; assert len(hits) == 1
    h = hits[0]
    ink = page_array(d[0], 72, gray=True)[int(h["y"]):int(h["y"] + h["h"]), int(h["x"]):int(h["x"] + h["w"])]; assert ink.min() < 120
    n, _ = redact(d, hits)
    t = n[0].get_text()
    assert "2345" not in t and "67890" not in t
    for w in ("เลขบัตรประชาชน", "ของผู้สมัคร", "น้ำใจผู้ใหญ่ที่นี่ปฏิบัติหน้าที่", "เรียน ผู้จัดการฝ่ายบุคคล"): assert search(n, w), w
    a = page_array(n[0], 72, gray=True)
    assert a[int(h["y"]) + 2:int(h["y"] + h["h"]) - 2, int(h["x"]) + 2:int(h["x"] + h["w"]) - 2].max() < 10


def test_small_area_of_a_scan():
    d = scan_doc(scan_image(0, dpi=200, lines=LINES, repeat=1), 200)
    before = np.frombuffer(d.extract_image(d[0].get_images()[0][0])["image"][:8], np.uint8); assert len(before)
    a = {"page": 1, "x": 170, "y": 103, "w": 120, "h": 22}
    src = page_array(d[0], 200, gray=True); y, x = slice(int(105 * 200 / 72), int(123 * 200 / 72)), slice(int(172 * 200 / 72), int(288 * 200 / 72))
    assert src[y, x].min() < 100
    n, _ = redact(d, [a], color="#ffffff")
    ims = [im for x_ in range(1, n.xref_length()) if n.xref_is_stream(x_) and n.xref_get_key(x_, "Subtype")[1] == "/Image" for im in [pymupdf.Pixmap(n, x_)]]
    assert len(ims) == 1  # the untouched original image is not left behind in the file
    px = np.frombuffer(ims[0].samples, np.uint8).reshape(ims[0].height, ims[0].width, -1)
    assert px[y, x].std() == 0  # pixels themselves are blank, not only covered
    out = page_array(n[0], 200, gray=True); far = slice(int(170 * 200 / 72), int(230 * 200 / 72))
    assert np.array_equal(out[far], src[far])


@pytest.mark.parametrize("mode", ["1", "jpeg", "rgba"])
def test_image_kinds(mode):
    from PIL import Image
    im = Image.fromarray(scan_image(0, dpi=150, lines=LINES, repeat=1)); b = io.BytesIO()
    if mode == "1": im.convert("1").save(b, "PNG")
    elif mode == "jpeg": im.convert("RGB").save(b, "JPEG", quality=90)
    else: im = im.convert("RGBA"); im.putalpha(200); im.save(b, "PNG")
    d = pymupdf.open(); p = d.new_page(); r = p.rect; p.insert_image(r, stream=b.getvalue()); q = d.new_page(); q.insert_image(r, stream=b.getvalue())
    d = pymupdf.open("pdf", d.tobytes(garbage=3))
    a = {"page": 1, "x": 170, "y": 103, "w": 120, "h": 22}
    n, _ = redact(d, [a, {**a, "page": 2}], color="#ffffff")
    k = 150 / 72
    for x in range(1, n.xref_length()):
        if n.xref_is_stream(x) and n.xref_get_key(x, "Subtype")[1] == "/Image":
            pm = pymupdf.Pixmap(n, x); px = np.frombuffer(pm.samples, np.uint8).reshape(pm.height, pm.stride)[:, :pm.width * pm.n].reshape(pm.height, pm.width, pm.n)
            assert px[int(105 * k):int(123 * k), int(172 * k):int(288 * k)].std() == 0, x


def test_no_copy_anywhere_in_file():
    d = text_doc(LINES, repeat=1); e = FontEmbedder(d)
    add_text(d[0], "SECRET-OBJECT-77", Box(x=60, y=400, w=300, h=30), TextStyle(family="Sarabun"), e, set()); e.finish()
    w = pymupdf.Widget(); w.field_name, w.field_type, w.field_value, w.rect = "idno", pymupdf.PDF_WIDGET_TYPE_TEXT, "SECRETFIELD", pymupdf.Rect(60, 500, 260, 520); d[0].add_widget(w)
    pg = d[0]; a = pg.add_highlight_annot(pymupdf.Rect(60, 540, 200, 560)); a.set_info(content="SECRETNOTE"); a.update()
    d[0].insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(60, 580, 200, 600), "uri": "https://SECRETLINK.example"})
    d.set_toc([[1, "SECRET-OBJECT-77 หัวข้อ", 1]]); d.set_metadata({"title": "x SECRET-OBJECT-77"})
    d = pymupdf.open("pdf", d.tobytes())
    raw = everything(d.tobytes()); assert b"SECRETFIELD" in raw and b"SECRETNOTE" in raw
    n, ctx = redact(d, [{"page": 1, "x": 50, "y": y, "w": 400, "h": 28} for y in (398, 495, 536, 576)])
    out = everything(n.tobytes(garbage=1))
    for s in (b"SECRETFIELD", b"SECRETNOTE", b"SECRETLINK", "SECRET-OBJECT-77 ".encode("utf-16-be"), "SECRETFIELD".encode("utf-16-be"), "SECRET-OBJECT".encode().hex().encode()): assert s not in out, s
    assert "SECRET" not in n[0].get_text() and any("Metadata" in w for w in ctx.warnings) and any("สารบัญ" in w for w in ctx.warnings)
    assert not list(n[0].widgets()) and not list(n[0].annots()) and not n[0].get_links()
    with pikepdf.open(io.BytesIO(n.tobytes())) as p: assert not p.check_pdf_syntax()


def test_tagged_pdf_alternative_text():
    d = text_doc(LINES, repeat=1); cat = d.pdf_catalog(); e, r = d.get_new_xref(), d.get_new_xref()
    d.update_object(r, f"<</Type/StructTreeRoot/K {e} 0 R>>"); d.update_object(e, f"<</Type/StructElem/S/P/P {r} 0 R/ActualText({ID})/Alt({ID})>>"); d.xref_set_key(cat, "StructTreeRoot", f"{r} 0 R")
    assert ID.encode() in everything(d.tobytes())
    n, _ = redact(d, X.find(d, ["thai_id"], "")["hits"]); assert ID.encode() not in everything(n.tobytes())


def test_vector_signature_partly_covered():
    d = text_doc(LINES, repeat=1); s = d[0].new_shape()
    s.draw_bezier((100, 600), (150, 550), (200, 650), (250, 600)); s.finish(color=(0, 0, 1), width=2)
    s.draw_line((50, 700), (500, 700)); s.finish(); s.commit()
    n, ctx = redact(d, [{"page": 1, "x": 90, "y": 570, "w": 60, "h": 60}])
    assert not any(i[0] == "c" for g in n[0].get_drawings() for i in g["items"]) and any("ลายเส้น" in w for w in ctx.warnings)
    assert any(abs(g["rect"].y0 - 700) < 1 for g in n[0].get_drawings())  # a line elsewhere is untouched


def test_table_border_survives():
    d = text_doc(LINES, repeat=1); d[0].draw_rect(pymupdf.Rect(50, 90, 540, 140), width=1); n0 = len(d[0].get_drawings())
    n, ctx = redact(d, X.find(d, ["thai_id"], "")["hits"]); assert len(n[0].get_drawings()) == n0 + 1 and not ctx.warnings


def test_ocr_pages_are_searched_and_masked():
    d = scan_doc(scan_image(0, lines=LINES, repeat=1))
    ln = lambda i, y, *ws: {"id": i, "block": 1, "par": 1, "conf": 90, "text": " ".join(w for w, *_ in ws), "corrected": False,  # noqa: E731
                            "bbox": [ws[0][1], y, ws[-1][2], y + 20], "words": [{"text": w, "bbox": [a, y, b, y + 20]} for w, a, b in ws]}
    data = {"confidence": 90, "langs": "tha", "tables": [], "lines": [ln(0, 105, ("เลขบัตรประชาชน", 60, 160), ("1 2345 67890 12 1", 165, 290)), ln(1, 140, ("น้ำใจ", 60, 100))]}
    ocr = lambda n: data if n == 1 else None  # noqa: E731
    r = X.find(d, ["thai_id"], "", ocr); assert len(r["hits"]) == 1 and r["hits"][0]["x"] > 160
    _, ctx = redact(d, r["hits"], ocr=ocr); got = ctx.result["ocr_pages"][1]
    assert "2345" not in str(got) and [l["text"] for l in got["lines"]] == ["เลขบัตรประชาชน", "น้ำใจ"]
    assert X.find(d, ["thai_id"], "")["unread_pages"] == [1]


def test_invisible_text_layer_is_removed():
    d = scan_doc(scan_image(0, lines=LINES, repeat=1)); e = FontEmbedder(d); from pdf_core import content as C
    from pdf_core.fonts import get_library
    from pdf_core.shaping import run_operators, shape
    r = shape(ID, get_library().resolve("Sarabun"), 16)[0]; m = view_to_pdf(d[0])
    C.append_base(d[0], f"q {C.mat_str(m)} cm\n".encode() + run_operators(r, e, 16, 170, 118, invisible=True) + b"Q\n"); C.add_resource(d[0], "Font", e.get(r.font.face).name, e.get(r.font.face).xref); e.finish()
    d = pymupdf.open("pdf", d.tobytes()); assert ID in d[0].get_text()
    n, _ = redact(d, X.find(d, ["thai_id"], "")["hits"]); assert "2345" not in n[0].get_text()


def test_refusals():
    d = text_doc(repeat=1)
    for bad in ([{"page": 9, "x": 1, "y": 1, "w": 9, "h": 9}], [{"page": 1, "x": 5000, "y": 1, "w": 9, "h": 9}], []):
        with pytest.raises(OperationError): redact(d, bad)


assert zlib and flatten_objects


@pytest.mark.parametrize("angle", [0, 90, 7])
def test_thai_marks_go_with_their_letters(angle):
    """Vowel and tone marks have no width; they must neither stay behind nor be lost next to the box."""
    d = text_doc(["เรียน ผู้จัดการ น้ำใจที่นี่ ผู้ใหญ่"], repeat=1)
    if angle == 90: d[0].set_rotation(90)
    if angle == 7: run(d, "rotate_fine", {"angle": 7}, Context()); d = pymupdf.open("pdf", d.tobytes())
    h = X.find(d, [], "น้ำใจที่นี่")["hits"] if angle != 7 else None
    if h is None:
        q = next(w for w in d[0].get_text("words") if "ใจ" in w[4]); h = [{"page": 1, "x": q[0], "y": q[1], "w": q[2] - q[0], "h": q[3] - q[1]}]
    n, _ = redact(d, h); t = "".join(n[0].get_text().split())
    if angle != 7: assert t == "เรียนผู้จัดการผู้ใหญ่", t
    else: assert "ใจ" not in t and t.startswith("เรียน") and not any(a in t for a in ("\u0e35\u0e48", "ำ")), t
