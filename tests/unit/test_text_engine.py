import pymupdf
import pytest

from pdf_core import content as C
from pdf_core.fonts import FontFace, base_family_key, get_library
from pdf_core.objects import Box, TextStyle, add_image, add_text, list_objects, update_object, delete_object
from pdf_core.shaping import FontEmbedder, normalize_thai, wrap
from pdf_core.text import StylePatch, native_spans, replace_spans, search

THAI = "ที่นี่มีน้ำใจ กตัญญู ปี่ ฟ้า ผู้ใหญ่ ทั้งนั้น"
SAR = TextStyle(family="Sarabun", size=16)


def reopen(doc):
    return pymupdf.open("pdf", doc.tobytes(garbage=3, deflate=True))


def make(rotation=0, crop=None, lines=(THAI, "Hello World 123")):
    d = pymupdf.open()
    p = d.new_page()
    p.insert_font("F0", fontfile="assets/fonts/Sarabun-Regular.ttf")
    for i, t in enumerate(lines):
        p.insert_text((72, 100 + i * 20), t, fontname="F0", fontsize=14)
    if crop:
        p.set_cropbox(pymupdf.Rect(*crop))
    p.set_rotation(rotation)
    return reopen(d)


@pytest.mark.parametrize("family", ["Sarabun", "TH Sarabun New", "Tahoma", "Arial"])
@pytest.mark.parametrize("bold,italic", [(False, False), (True, True)])
def test_thai_round_trip(family, bold, italic):
    d = pymupdf.open(); p = d.new_page(); e = FontEmbedder(d); w = set()
    add_text(p, THAI, Box(x=50, y=50, w=450, h=30), TextStyle(family=family, bold=bold, italic=italic), e, w)
    e.finish()
    t = reopen(d)[0].get_text().strip()
    assert normalize_thai(t) == THAI
    assert "\u0e19\u0e49\u0e33" in t


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
@pytest.mark.parametrize("crop", [None, (30, 40, 500, 700)])
def test_text_position_all_page_geometries(rotation, crop):
    d = make(rotation, crop); p = d[0]; e = FontEmbedder(d)
    add_text(p, "MARK", Box(x=100, y=200, w=200, h=40), SAR, e, set()); e.finish()
    d = reopen(d); p = d[0]
    h = search(d, "MARK")[0]["bbox"]
    assert abs(h[0] - 102) < 1 and 195 < h[1] < 215 and h[2] - h[0] > h[3] - h[1]  # upright as viewed
    import numpy as np
    pm = p.get_pixmap(); a = np.frombuffer(pm.samples, np.uint8).reshape(pm.height, pm.width, -1)[..., 0]
    assert a[200:230, 100:160].min() < 100  # ink really is where the user asked
    b = list_objects(p)[0]["box"]
    assert (b["x"], b["y"]) == pytest.approx((100, 200), abs=0.01)


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_restyle_only_selected_and_keep_position(rotation):
    d = make(rotation); p = d[0]
    spans = native_spans(p); target = [s for s in spans if "Hello" in s.text][0]
    e = FontEmbedder(d)
    assert replace_spans(p, [target.id], StylePatch(family="Arial", size=12, color="#ff0000"), e, set()) == 1
    e.finish(); d = reopen(d)
    after = native_spans(d[0])
    assert "".join(s.text for s in after).count("Hello World 123") == 1
    n = [s for s in after if "Hello" in s.text][0]
    assert "Arial" in n.font and n.size == 12 and n.color == "#ff0000"
    assert n.origin == pytest.approx(target.origin, abs=0.1)
    assert normalize_thai([s for s in after if "กต" in s.text][0].text) == THAI


def test_edit_text_repeatedly_and_keep_graphics():
    d = make(); d[0].draw_rect((60, 80, 400, 130), color=(1, 0, 0)); d = reopen(d)
    for i in range(4):
        p = d[0]; t = [s for s in native_spans(p) if s.origin[1] > 110][0]
        e = FontEmbedder(d); replace_spans(p, [t.id], StylePatch(), e, set(), {t.id: f"แก้ครั้งที่ {i} น้ำ"}); e.finish(); d = reopen(d)
    txt = d[0].get_text()
    assert "แก้ครั้งที่ 3 น้ำ" in txt and "Hello" not in txt and "ครั้งที่ 2" not in txt
    assert len(d[0].get_drawings()) == 1


def test_objects_survive_text_edit_page_rotation_and_transform():
    d = make(); p = d[0]; e = FontEmbedder(d); w = set()
    oid = add_text(p, "กล่อง", Box(x=100, y=300, w=100, h=30), SAR, e, w)
    pix = pymupdf.Pixmap(pymupdf.csRGB, (0, 0, 20, 10), False); pix.clear_with(80)
    iid = add_image(p, pix.tobytes("png"), Box(x=300, y=300, w=100, h=50), 0.5)
    e.finish(); d = reopen(d); p = d[0]; e = FontEmbedder(d)
    replace_spans(p, None, StylePatch(family="Arial"), e, w); e.finish()
    p.set_rotation(90); d = reopen(d); p = d[0]
    objs = {o["id"]: o for o in list_objects(p)}
    assert set(objs) == {oid, iid} and objs[oid]["box"]["rotation"] == pytest.approx(90)
    e = FontEmbedder(d)
    update_object(p, oid, e, w, text="ใหม่", box=Box(x=10, y=10, w=100, h=30))
    update_object(p, iid, e, w, box=Box(x=200, y=100, w=80, h=40), crop=[.1, .1, .1, .1]); e.finish()
    d = reopen(d); p = d[0]
    assert "ใหม่" in p.get_text() and "กล่อง" not in p.get_text()
    r = p.get_image_rects([i for i in p.get_images(full=True)][0][0])[0]
    delete_object(p, iid)
    assert len(list_objects(p)) == 1 and len(r) == 4


def test_wrap_thai_between_words():
    f = get_library().resolve("Sarabun"); text = "การประมวลผลเอกสารภาษาไทยต้องตัดคำให้ถูกต้อง" * 3
    lines = wrap(text, f, 16, 0, 200)
    assert len(lines) > 3 and all(sum(r.width for r in l) <= 200 for l in lines)
    assert "".join(r.text for l in lines for r in l) == text
    assert all(l[0].text[0] not in "ะาำิีึืุู่้๊๋็์" for l in lines)


def test_otf_font_embeds(tmp_path):
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.t2CharStringPen import T2CharStringPen
    fb = FontBuilder(1000, isTTF=False); fb.setupGlyphOrder([".notdef", "A"]); fb.setupCharacterMap({65: "A"})
    pen = T2CharStringPen(600, None); pen.moveTo((0, 0)); pen.lineTo((500, 0)); pen.lineTo((250, 700)); pen.closePath()
    cs = pen.getCharString(); fb.setupCFF("T", {}, {".notdef": cs, "A": cs}, {})
    fb.setupHorizontalMetrics({".notdef": (600, 0), "A": (600, 0)}); fb.setupHorizontalHeader(ascent=800, descent=-200)
    fb.setupNameTable({"familyName": "TestCFF", "styleName": "Regular"}); fb.setupOS2(fsType=0); fb.setupPost()
    path = tmp_path / "t.otf"; fb.save(path)
    from pdf_core.fonts import FontLibrary
    from pdf_core.shaping import run_operators, shape
    r = FontLibrary([tmp_path]).resolve("TestCFF"); assert not r.substituted
    d = pymupdf.open(); p = d.new_page(); e = FontEmbedder(d); run = shape("AA", r, 50)[0]
    ops = run_operators(run, e, 50, 100, 100); C.add_resource(p, "Font", e.get(r.face).name, e.get(r.face).xref)
    C.append_base(p, f"q {C.mat_str(C.view_to_pdf(p))} cm\n".encode() + ops + b"Q"); e.finish()
    p = reopen(d)[0]; assert p.get_text().strip() == "AA"
    assert min(p.get_pixmap(clip=(100, 60, 160, 100)).samples) < 50


def test_restricted_font_flag():
    assert not FontFace("X", False, False, "", 0, 0x0002, True).embeddable
    assert FontFace("X", False, False, "", 0, 0x0008, True).embeddable
    assert base_family_key("ABCDEF+THSarabunNew-BoldItalic") == "thsarabunnew"


def test_missing_font_is_reported():
    r = get_library().resolve("No Such Font"); assert r.substituted and r.warnings


def test_search_finds_sara_am():
    d = pymupdf.open(); p = d.new_page(); e = FontEmbedder(d)
    add_text(p, THAI, Box(x=50, y=50, w=450, h=30), SAR, e, set()); e.finish()
    h = search(reopen(d), "น้ำใจ"); assert len(h) == 1 and h[0]["page"] == 1


def test_final_thai_mark_goes_with_its_word():
    """A line ending in a tone mark or karan must not leave it on the page."""
    import collections
    from pdf_core.operations import Context, run
    from tests.fixtures.make import text_doc
    count = lambda x: collections.Counter(c for c in x if c.strip())  # noqa: E731
    for angle in (0, 90):
        d = text_doc(["จัดซื้ออุปกรณ์คอมพิวเตอร์", "น้ำใจผู้ใหญ่ที่นี่", "บรรทัดสุดท้าย"], repeat=1); d[0].set_rotation(angle)
        for s in native_spans(d[0])[:2]:
            e = pymupdf.open("pdf", d.tobytes()); before = count(e[0].get_text()); run(e, "edit_text", {"page": 1, "edits": {s.id: ""}}, Context())
            assert before - count(e[0].get_text()) == count(s.text), e[0].get_text()
