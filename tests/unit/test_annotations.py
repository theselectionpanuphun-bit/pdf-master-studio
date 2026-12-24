import io

import pikepdf
import pymupdf
import pytest

from pdf_core import annotations as N
from pdf_core.content import view_to_pdf
from pdf_core.export import ExportParams, export
from pdf_core.operations import Context, run
from pdf_core.rendering import page_array
from shared.exceptions import NotFound, OperationError
from tests.fixtures.make import text_doc


def go(d, op, **p):
    ctx = Context(); run(d, op, p, ctx); n = pymupdf.open("pdf", d.tobytes(garbage=1))
    with pikepdf.open(io.BytesIO(n.tobytes())) as x: assert not x.check_pdf_syntax()
    return n


def coloured(page, box, k=2):
    a = page_array(page, 72 * k).astype(int); x0, y0, x1, y1 = (int(v * k) for v in box); a = a[y0:y1, x0:x1]
    return (abs(a.max(2) - a.min(2)) > 60).mean()


CASES = [("highlight", {"rects": [(60, 100, 260, 125), (60, 132, 200, 155)]}), ("underline", {"rects": [(60, 100, 260, 125)]}), ("strikeout", {"rects": [(60, 100, 260, 125)]}),
         ("squiggly", {"rects": [(60, 100, 260, 125)]}), ("ink", {"strokes": [[(60, 100), (150, 125), (260, 105)], [(100, 120)]]}), ("rect", {"start": (260, 125), "end": (60, 100)}),
         ("ellipse", {"start": (60, 100), "end": (260, 125), "fill": "#00ff00"}), ("line", {"start": (60, 100), "end": (260, 125)}), ("arrow", {"start": (60, 100), "end": (260, 125)}), ("note", {"start": (60, 100)})]


@pytest.mark.parametrize("angle", [0, 90, 180, 270])
@pytest.mark.parametrize("kind,args", CASES)
def test_every_kind_lands_where_drawn(kind, args, angle):
    d = text_doc(repeat=1); d[0].set_cropbox(pymupdf.Rect(10, 15, 580, 800)); d[0].set_rotation(angle); d = pymupdf.open("pdf", d.tobytes())
    n = go(d, "annotate", page=1, kind=kind, color="#ff0000", text="ความเห็น น้ำใจ", **args)
    a = N.annotations(n[0]); assert len(a) == 1 and a[0]["type"] == ("line" if kind == "arrow" else kind) and a[0]["text"] == "ความเห็น น้ำใจ" and a[0]["color"] == "#ff0000" and a[0]["author"] == ""
    b = a[0]["bbox"]; lim = (50, 88, 275, 160) if kind != "note" else (35, 75, 95, 135)
    assert lim[0] <= b[0] and lim[1] <= b[1] and b[2] <= lim[2] and b[3] <= lim[3], b
    assert coloured(n[0], [max(v, 0) for v in b]) > 0.002
    whole = page_array(n[0], 72).astype(int); mask = abs(whole.max(2) - whole.min(2)) > 60; mask[int(b[1]) - 3:int(b[3]) + 4, int(b[0]) - 3:int(b[2]) + 4] = False
    assert not mask.any()


def test_edit_delete_clear():
    d = text_doc(repeat=1)
    for k in ("note", "rect"): d = go(d, "annotate", page=1, kind=k, start=(100, 100), end=(200, 200), text=k)
    d = go(d, "update_annotation", page=1, id=0, text="แก้แล้ว", color="#0000ff"); a = N.annotations(d[0]); assert a[0]["text"] == "แก้แล้ว" and a[0]["color"] == "#0000ff" and a[1]["text"] == "rect"
    d = go(d, "delete_annotation", page=1, id=0); assert [x["text"] for x in N.annotations(d[0])] == ["rect"]
    with pytest.raises(NotFound): go(d, "delete_annotation", page=1, id=5)
    d = go(d, "clear_annotations"); assert not N.annotations(d[0])
    with pytest.raises(OperationError): go(d, "clear_annotations")


@pytest.mark.parametrize("bad", [{"kind": "ink"}, {"kind": "highlight"}, {"kind": "rect", "start": (1, 1)}, {"kind": "rect", "start": (1, 1), "end": (2, 2)}, {"kind": "note"}, {"kind": "highlight", "rects": [(9000, 0, 9100, 10)]}])
def test_refusals(bad):
    with pytest.raises(OperationError): go(text_doc(repeat=1), "annotate", page=1, **bad)


@pytest.mark.parametrize("angle", [0, 90])
def test_marks_follow_the_page(angle):
    d = text_doc(repeat=1); d[0].set_rotation(angle); d = pymupdf.open("pdf", d.tobytes())
    h = (60, 100, 260, 125); d = go(d, "annotate", page=1, kind="highlight", rects=[h]); d = go(d, "annotate", page=1, kind="ink", color="#ff0000", strokes=[[(60, 300), (260, 330)]])
    before, w0 = page_array(d[0], 144).astype(int), d[0].rect.width; r = go(pymupdf.open("pdf", d.tobytes()), "resize_pages", size="A5")
    after = page_array(r[0], 72 * 2 * w0 / r[0].rect.width).astype(int); hh, ww = min(before.shape[0], after.shape[0]), min(before.shape[1], after.shape[1])
    assert abs(before[:hh, :ww] - after[:hh, :ww]).mean() < 6
    s = go(d, "rotate_fine", angle=10); pg = s[0]; q = [a for a in pg.annots()]; import math
    v = q[0].vertices; m = view_to_pdf(s[0]); assert m
    p = [pymupdf.Point(x) * s[0].rotation_matrix for x in v]; assert abs(abs(math.degrees(math.atan2(p[1].y - p[0].y, p[1].x - p[0].x))) - 10) < .5
    assert coloured(s[0], (0, 0, *s[0].rect.br)) > .005


def test_export_keeps_or_burns_in(tmp_path):
    d = go(text_doc(repeat=1), "annotate", page=1, kind="highlight", rects=[(60, 100, 260, 125)])
    for f, n in (("pdf", 1), ("flattened", 0), ("pdfa", 0)):
        o = pymupdf.open(export(pymupdf.open("pdf", d.tobytes()), ExportParams(format=f), tmp_path, f)); assert len(N.annotations(o[0])) == n and coloured(o[0], (60, 100, 260, 125)) > .2
