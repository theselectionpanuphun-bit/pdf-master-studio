"""Every operation against every kind of page: it must work or refuse politely, and leave a valid PDF."""
import io
from pathlib import Path

import pikepdf
import pymupdf
import pytest

import image_engine.operations  # noqa: F401
import ocr_engine.operations  # noqa: F401
import pdf_core.annotations  # noqa: F401
import pdf_core.forms  # noqa: F401
import pdf_core.redact  # noqa: F401
from pdf_core.export import ExportParams, export
from pdf_core.objects import list_objects
from pdf_core.operations import REGISTRY, Context, run
from pdf_core.text import native_spans, search
from shared.exceptions import PMSError
from tests.fixtures.make import scan_doc, scan_image, text_doc

WORD = Path(__file__).resolve().parents[1] / "fixtures" / "real" / "word_th_sarabun.pdf"


def _multi(d):
    for _ in range(2): d.insert_pdf(text_doc(repeat=1))
    return d


def _rotated(a):
    d = _multi(text_doc())
    for p in d: p.set_cropbox(pymupdf.Rect(30, 40, 500, 700)); p.set_rotation(a)
    return d


def _odd_box():
    d = _multi(text_doc())
    for p in d: d.xref_set_key(p.xref, "MediaBox", "[-50 -30 545 812]"); d.xref_set_key(p.xref, "CropBox", "null")
    return pymupdf.open("pdf", d.tobytes())


def _rich():
    d = _multi(text_doc()); p = d[0]
    p.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(50, 50, 200, 80), "uri": "https://example.com"})
    p.insert_link({"kind": pymupdf.LINK_GOTO, "from": pymupdf.Rect(50, 90, 200, 120), "page": 2}); p.add_highlight_annot(pymupdf.Rect(80, 100, 300, 130))
    w = pymupdf.Widget(); w.field_name, w.field_type, w.field_value, w.rect = "n", pymupdf.PDF_WIDGET_TYPE_TEXT, "abc", pymupdf.Rect(100, 700, 300, 720); p.add_widget(w)
    d.set_toc([[1, "บทที่ 1", 1], [2, "ย่อย", 2], [1, "บทที่ 2", 3]]); return d


def _blank():
    d = pymupdf.open(); [d.new_page() for _ in range(3)]; return d


def _tiny():
    d = pymupdf.open(); [d.new_page(width=20, height=15) for _ in range(3)]; return d


DOCS = {"plain": lambda: _multi(text_doc()), "rot90": lambda: _rotated(90), "rot180": lambda: _rotated(180), "rot270": lambda: _rotated(270),
        "oddbox": _odd_box, "rich": _rich, "blank": _blank, "tiny": _tiny, "word": lambda: _multi(pymupdf.open(WORD)),
        "scan": lambda: _multi(scan_doc(scan_image(1.5, dpi=150, repeat=1), 150))}
BOX = {"x": 5, "y": 5, "w": 200, "h": 60}
STYLE = {"family": "Sarabun", "size": 14}
CASES = [
    ("edit_text", None), ("restyle_text", {"style": STYLE}), ("restyle_text", {"pages": [1], "style": {"color": "#ff0000", "bold": True}}),
    ("add_text", {"page": 1, "text": "ทดสอบ น้ำใจ\nLine 2", "box": BOX, "style": {**STYLE, "underline": True}}),
    ("add_image", {"pages": [1], "asset_id": "img", "box": BOX}), ("insert_blank", {"before": 1}), ("delete_pages", {"pages": [2]}), ("delete_pages", {"pages": [1, 2, 3]}),
    ("duplicate_pages", {"pages": [1, 3]}), ("extract_pages", {"pages": [2]}), ("rotate_pages", {"angle": 90}), ("rotate_pages", {"angle": 270, "pages": [1]}),
    ("move_pages", {"pages": [3], "before": 1}), ("insert_document", {"asset_id": "pdf", "before": 2}), ("replace_page", {"page": 1, "asset_id": "pdf", "source_page": 1}),
    ("resize_pages", {"size": "A5"}), ("rotate_fine", {"angle": 3.5}), ("crop", {"left": 5, "right": 4, "top": 3, "bottom": 2}),
    ("crop", {"left": 5, "right": 4, "top": 3, "bottom": 2, "permanent": True}), ("crop", {"left": 9999}), ("reset_crop", {}), ("page_numbers", {}),
    ("header_footer", {"header_center": "หัวกระดาษ", "footer_right": "{n}/{total}"}), ("watermark", {"text": "ร่าง ผู้ใหญ่"}), ("remove_group", {"group": "watermark"}),
    ("set_metadata", {"title": "ชื่อเรื่อง", "author": "x"}), ("deskew", {}), ("enhance", {"whiten": 60, "contrast": 20}), ("auto_crop", {"padding": 5}),
    ("perspective", {"page": 1, "corners": [[2, 2], [18, 3], [17, 13], [3, 12]]}), ("ocr_replace", {}), ("paste_object", {"page": 1, "to_page": 1, "id": "nope"}),
    ("delete_object", {"page": 1, "id": "nope"}), ("update_object", {"page": 1, "id": "nope"}), ("reorder_object", {"page": 1, "id": "nope", "to": "front"}),
    ("redact", {"areas": [{"page": 1, "x": 5, "y": 5, "w": 300, "h": 160}, {"page": 3, "x": 2, "y": 2, "w": 12, "h": 10}]}), ("redact", {"areas": [{"page": 1, "x": 0, "y": 0, "w": 5000, "h": 5000}], "color": "#ffffff"}),
    *(("annotate", {"page": 1, "kind": k, "rects": [[2, 2, 200, 12]]}) for k in ("highlight", "underline", "strikeout", "squiggly")),
    ("annotate", {"page": 1, "kind": "ink", "strokes": [[[2, 2], [9, 9], [15, 4]], [[5, 5]]]}), ("annotate", {"page": 1, "kind": "note", "start": [5, 5], "text": "น้ำใจ"}),
    *(("annotate", {"page": 1, "kind": k, "start": [3, 3], "end": [14, 11], "fill": "#00ff00", "opacity": .5}) for k in ("rect", "ellipse", "line", "arrow")),
    ("update_annotation", {"page": 1, "id": 0, "text": "แก้", "color": "#ff0000"}), ("delete_annotation", {"page": 1, "id": 0}), ("clear_annotations", {}),
    ("fill_form", {"values": {"n": "น้ำใจผู้ใหญ่"}}), ("flatten_form", {}),
]


@pytest.fixture(scope="module")
def assets(tmp_path_factory):
    t = tmp_path_factory.mktemp("a"); text_doc(repeat=1).save(t / "pdf")
    pm = pymupdf.Pixmap(pymupdf.csRGB, (0, 0, 60, 40), True); pm.clear_with(90); (t / "img").write_bytes(pm.tobytes("png"))
    return lambda i: str(t / i)


def test_every_operation_is_covered():
    assert {c[0] for c in CASES} <= set(REGISTRY)  # an unknown name would only be "refused"
    assert set(REGISTRY) - {c[0] for c in CASES} <= {"ocr", "make_searchable"}


def valid(data: bytes):
    with pikepdf.open(io.BytesIO(data)) as p: problems = p.check_pdf_syntax()
    d = pymupdf.open("pdf", data); pymupdf.TOOLS.reset_mupdf_warnings()
    for p in d: p.get_pixmap(dpi=20); native_spans(p); list_objects(p)
    w = pymupdf.TOOLS.mupdf_warnings()
    assert not problems and "error" not in w.lower(), (problems, w)
    return d


@pytest.mark.parametrize("kind", DOCS)
def test_all_operations(kind, assets):
    base = DOCS[kind]().tobytes(); refused, bad = [], []
    for op, params in CASES:
        d = pymupdf.open("pdf", base); ctx = Context(load_asset=assets, title="x")
        if op == "edit_text":
            s = native_spans(d[0])
            if not s: continue
            params = {"page": 1, "edits": {s[0].id: "ใหม่ น้ำใจ", **({s[1].id: ""} if len(s) > 1 else {})}}
        try:
            run(d, op, params, ctx)
        except PMSError as e:
            refused.append(f"{op}: {e.message[:90]}"); continue
        except Exception as e:
            bad.append(f"{op} {params}: {e!r}"[:300]); continue
        try:
            d = valid(d.tobytes(garbage=1))
            if op == "add_text" and kind not in ("tiny",):
                h = search(d, "น้ำใจ"); assert any(abs(x["bbox"][1] - 5) < 25 and x["page"] == 1 for x in h), h
                o = list_objects(d[0]); assert abs(o[0]["box"]["x"] - 5) < 1 and abs(o[0]["box"]["y"] - 5) < 1, o
            if op == "redact" and params.get("color"):  # the whole page was covered: nothing may be left on it
                g = d[0]; assert not g.get_text().strip() and not list(g.widgets()) and not g.get_links(), g.get_text()
        except Exception as e:
            bad.append(f"{op} {params} invalid: {e!r}"[:400])
    print(kind, "refused:", *refused, sep="\n  "); assert not bad, "\n" + "\n".join(bad)


@pytest.mark.parametrize("kind", DOCS)
def test_all_exports(kind, tmp_path):
    base = DOCS[kind]().tobytes(); bad = []
    for fmt in ("pdf", "flattened", "raster_pdf", "pdfa", "png", "jpg", "txt", "docx"):
        for c in (("none", "strong") if fmt in ("pdf", "flattened") else ("none",)):
            t = tmp_path / f"{fmt}-{c}"; t.mkdir()
            try:
                f = export(pymupdf.open("pdf", base), ExportParams(format=fmt, dpi=72, compress=c), t, "o"); assert f.is_file()
                if f.suffix == ".pdf": assert valid(f.read_bytes()).page_count == 3
            except PMSError as e:
                if not (kind in ("blank", "tiny") and fmt in ("txt", "docx") or kind == "rich" and fmt == "pdfa"): bad.append(f"{fmt}: {e.message}")
            except Exception as e: bad.append(f"{fmt}/{c}: {e!r}"[:300])
    assert not bad, "\n".join(bad)


@pytest.mark.parametrize("kind", [k for k in DOCS if k != "tiny"])
def test_object_lifecycle(kind, assets):
    d = pymupdf.open("pdf", DOCS[kind]().tobytes()); before = "".join(d[0].get_text().split()); ctx = Context(load_asset=assets)
    def go(op, **p):
        nonlocal d
        c = Context(load_asset=assets); run(d, op, p, c); d = valid(d.tobytes(garbage=1)); return c.result.get("object_id")
    go("add_text", page=1, text="กล่องหนึ่ง", box=BOX, style=STYLE); a = list_objects(d[0])[0]["id"]
    go("add_image", pages=[1], asset_id="img", box={"x": 50, "y": 80, "w": 60, "h": 40}); ids = [o["id"] for o in list_objects(d[0])]; assert len(ids) == 2
    im = next(i for i in ids if i != a)
    go("update_object", page=1, id=a, box={"x": 40, "y": 150, "w": 180, "h": 50, "rotation": 30}, text="แก้แล้ว น้ำใจ", style={"color": "#0000ff", "size": 18})
    o = next(x for x in list_objects(d[0]) if x["id"] == a); assert abs(o["box"]["x"] - 40) < .1 and abs(o["box"]["rotation"] - 30) < .1 and o["text"] == "แก้แล้ว น้ำใจ"
    go("reorder_object", page=1, id=a, to="front"); assert list_objects(d[0])[-1]["id"] == a
    go("reorder_object", page=1, id=a, to="back"); assert list_objects(d[0])[0]["id"] == a
    go("paste_object", page=1, id=im, to_page=2); assert len(list_objects(d[1])) == 1
    go("rotate_pages", pages=[1], angle=90); assert len(list_objects(d[0])) == 2
    go("rotate_pages", pages=[1], angle=270)
    for i in (a, im): go("delete_object", page=1, id=i)
    assert list_objects(d[0]) == [] and "".join(d[0].get_text().split()) == before
