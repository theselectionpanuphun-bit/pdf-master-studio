"""Standard PDF annotations: highlights, pen strokes, shapes and comments, readable by any PDF program."""
from __future__ import annotations

import re
from typing import Literal

import pymupdf
from pydantic import BaseModel, Field, model_validator

from shared.exceptions import NotFound, OperationError

from . import content as C
from .document import page_indices
from .objects import HEX
from .operations import Pages, each, operation

A = pymupdf
KINDS = {A.PDF_ANNOT_HIGHLIGHT: "highlight", A.PDF_ANNOT_UNDERLINE: "underline", A.PDF_ANNOT_STRIKE_OUT: "strikeout",
         A.PDF_ANNOT_SQUIGGLY: "squiggly", A.PDF_ANNOT_INK: "ink", A.PDF_ANNOT_SQUARE: "rect", A.PDF_ANNOT_CIRCLE: "ellipse",
         A.PDF_ANNOT_LINE: "line", A.PDF_ANNOT_TEXT: "note", A.PDF_ANNOT_FREE_TEXT: "text", A.PDF_ANNOT_POLYGON: "polygon",
         A.PDF_ANNOT_POLY_LINE: "polyline", A.PDF_ANNOT_STAMP: "stamp", A.PDF_ANNOT_CARET: "caret",
         A.PDF_ANNOT_FILE_ATTACHMENT: "file", A.PDF_ANNOT_REDACT: "redact"}
MARKUP = ("highlight", "underline", "strikeout", "squiggly")


def _listed(page) -> list:
    return [a for a in page.annots() or () if a.type[0] in KINDS]


def _hex(c) -> str | None:
    if not c:
        return None
    c = tuple(c) * 3 if len(c) == 1 else tuple(c)
    if len(c) == 4:
        c = tuple((1 - v) * (1 - c[3]) for v in c[:3])
    return "#" + "".join(f"{round(max(0, min(v, 1)) * 255):02x}" for v in c)


def _rgb(h: str) -> tuple:
    return tuple(int(h[i:i + 2], 16) / 255 for i in (1, 3, 5))


def _view_rect(page, a):
    r = a.rect
    if a.type[0] == A.PDF_ANNOT_TEXT:  # comment icons stay upright, hanging from their upper left corner
        p = r.tl * page.rotation_matrix
        return A.Rect(p.x, p.y, p.x + r.width, p.y + r.height)
    return r * page.rotation_matrix


def annotations(page) -> list[dict]:
    """`id` is the position on the page and is valid for this revision only."""
    out = []
    for i, a in enumerate(_listed(page)):
        r, c = _view_rect(page, a), a.colors or {}
        out.append({"id": i, "type": KINDS[a.type[0]], "bbox": [round(v, 2) for v in r], "text": a.info.get("content") or "",
                    "author": a.info.get("title") or "", "color": _hex(c.get("stroke")) or _hex(c.get("fill")) or "#000000"})
    return out


Pt = tuple[float, float]


class Annotate(BaseModel):
    page: int
    kind: Literal["highlight", "underline", "strikeout", "squiggly", "ink", "rect", "ellipse", "line", "arrow", "note"]
    rects: list[tuple[float, float, float, float]] = Field([], max_length=2000)  # text marks: one per line of text
    strokes: list[list[Pt]] = Field([], max_length=500)  # ink
    start: Pt | None = None  # shapes: opposite corners, or the two ends of a line; note: its place
    end: Pt | None = None
    color: str = Field("#ffd400", pattern=HEX)
    fill: str | None = Field(None, pattern=HEX)
    width: float = Field(2, gt=0, le=60)
    opacity: float = Field(1, ge=0.05, le=1)
    text: str = Field("", max_length=20_000)

    @model_validator(mode="after")
    def _shape(self):
        if self.kind in MARKUP and not self.rects:
            raise ValueError("ยังไม่ได้เลือกข้อความ")
        if self.kind == "ink" and (not self.strokes or any(not s for s in self.strokes) or sum(map(len, self.strokes)) > 100_000):
            raise ValueError("ไม่มีเส้นให้บันทึก")
        if self.kind in ("rect", "ellipse", "line", "arrow") and not (self.start and self.end):
            raise ValueError("ต้องระบุจุดเริ่มและจุดจบ")
        if self.kind == "note" and not self.start:
            raise ValueError("ต้องระบุตำแหน่ง")
        return self


@operation("annotate", "เพิ่มไฮไลต์/ขีดเขียน/ความเห็น", Annotate, keeps_ocr=True)
def _annotate(doc, p: Annotate, ctx):
    page = doc[page_indices(doc, [p.page])[0]]
    d = page.derotation_matrix
    pt = lambda v: A.Point(v) * d  # noqa: E731
    if p.kind in MARKUP:
        add = {"highlight": page.add_highlight_annot, "underline": page.add_underline_annot,
               "strikeout": page.add_strikeout_annot, "squiggly": page.add_squiggly_annot}[p.kind]
        quads = []
        for x0, y0, x1, y1 in p.rects:
            r = A.Rect(min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)) & A.Rect(0, 0, page.rect.width, page.rect.height)
            if not r.is_empty:  # corners keep their meaning (upper left ...) on a rotated page
                quads.append(A.Quad(r.tl * d, r.tr * d, r.bl * d, r.br * d))
        if not quads:
            raise OperationError("ตำแหน่งที่เลือกอยู่นอกหน้า")
        a = add(quads=quads)
    elif p.kind == "ink":
        strokes = [[tuple(pt(q)) for q in (s if len(s) > 1 else [s[0], (s[0][0] + 0.1, s[0][1])])] for s in p.strokes]
        a = page.add_ink_annot(strokes)
        a.set_border(width=p.width)
    elif p.kind == "note":
        a = page.add_text_annot(pt(p.start), p.text, icon="Comment")
    elif p.kind in ("line", "arrow"):
        if abs(A.Point(p.start) - A.Point(p.end)) < 2:
            raise OperationError("เส้นสั้นเกินไป")
        a = page.add_line_annot(pt(p.start), pt(p.end))
        a.set_border(width=p.width)
        if p.kind == "arrow":
            a.set_line_ends(A.PDF_ANNOT_LE_NONE, A.PDF_ANNOT_LE_CLOSED_ARROW)
    else:
        r = A.Rect(pt(p.start), pt(p.start)).include_point(pt(p.end))
        if r.width < 3 or r.height < 3:
            raise OperationError("รูปทรงเล็กเกินไป")
        a = (page.add_rect_annot if p.kind == "rect" else page.add_circle_annot)(r)
        a.set_border(width=p.width)
    fill = p.fill or (p.color if p.kind == "arrow" else None)
    a.set_colors(stroke=_rgb(p.color), **({"fill": _rgb(fill)} if fill and p.kind in ("rect", "ellipse", "line", "arrow") else {}))
    a.set_info(content=p.text, title="")  # no author name is written unless the user types one
    if p.opacity < 1:
        a.set_opacity(p.opacity)
    a.update()
    if p.kind == "note":
        _drop_popup(doc, a)
    ctx.result["annotation"] = len(_listed(page)) - 1


def _drop_popup(doc, a) -> None:
    if a.has_popup:  # MuPDF opens an empty yellow window in some viewers
        a.set_open(False)


class AnnotRef(BaseModel):
    page: int
    id: int = Field(ge=0)


def _find(doc, page: int, n: int):
    p = doc[page_indices(doc, [page])[0]]
    items = _listed(p)
    if n >= len(items):
        raise NotFound("ไม่พบความเห็นหรือไฮไลต์นี้ (อาจถูกลบแล้ว)")
    return p, items[n]


class UpdateAnnot(AnnotRef):
    text: str | None = Field(None, max_length=20_000)
    color: str | None = Field(None, pattern=HEX)


@operation("update_annotation", "แก้ความเห็น", UpdateAnnot, keeps_ocr=True)
def _update(doc, p: UpdateAnnot, ctx):
    _page, a = _find(doc, p.page, p.id)
    if p.text is not None:
        a.set_info(content=p.text)
        if doc.xref_get_key(a.xref, "RC")[0] != "null":
            doc.xref_set_key(a.xref, "RC", "null")
    if p.color and a.type[0] != A.PDF_ANNOT_FREE_TEXT:
        fill = (a.colors or {}).get("fill")
        a.set_colors(stroke=_rgb(p.color), **({"fill": _rgb(p.color)} if fill and a.type[0] == A.PDF_ANNOT_LINE else {}))
    if p.color or a.type[0] == A.PDF_ANNOT_FREE_TEXT:
        a.update()


@operation("delete_annotation", "ลบความเห็น", AnnotRef, keeps_ocr=True)
def _delete(doc, p: AnnotRef, ctx):
    page, a = _find(doc, p.page, p.id)
    page.delete_annot(a)


@operation("clear_annotations", "ลบความเห็นทั้งหมด", Pages, keeps_ocr=True)
def _clear(doc, p: Pages, ctx):
    n = 0
    for page in each(doc, p.pages, ctx):
        while items := _listed(page):
            page.delete_annot(items[0])
            n += 1
    if not n:
        raise OperationError("ไม่มีไฮไลต์หรือความเห็นในหน้าที่เลือก")
    ctx.result["deleted"] = n


# --- following the page content when it moves -----------------------------------------------------

_NUM = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)")


def transform(page, m: pymupdf.Matrix) -> None:
    """Apply a PDF-space matrix to annotations, links and fields, including the points inside them."""
    doc = page.parent
    t, v = doc.xref_get_key(page.xref, "Annots")
    if t == "xref":
        v = doc.xref_object(int(v.split()[0]))
    turned = abs(m.b) > 1e-6 or abs(m.c) > 1e-6
    redraw = []
    for x in (int(n) for n in re.findall(r"(\d+)\s+0\s+R", v)) if t != "null" else ():
        sub = doc.xref_get_key(x, "Subtype")[1]
        if turned and sub in ("/Widget", "/Text", "/FileAttachment", "/Popup", "/Stamp", "/FreeText"):
            r = _nums(doc.xref_get_key(x, "Rect")[1])[:4]  # upright boxes: move the centre, keep the size
            if len(r) == 4:
                c = A.Point((r[0] + r[2]) / 2, (r[1] + r[3]) / 2)
                dx, dy = tuple(c * m - c)
                C.set_annot_rect(doc, x, [r[0] + dx, r[1] + dy, r[2] + dx, r[3] + dy])
            continue
        r = _nums(doc.xref_get_key(x, "Rect")[1])[:4]
        if len(r) == 4:
            C.set_annot_rect(doc, x, list(A.Rect(r).normalize() * m))
        for key in ("QuadPoints", "InkList", "L", "Vertices", "CL"):
            t2, pts = doc.xref_get_key(x, key)
            if t2 == "xref":
                pts, t2 = doc.xref_object(int(pts.split()[0])), "array"
            if t2 == "array":
                doc.xref_set_key(x, key, _move(pts, m))
                redraw.append(x)
    if turned and redraw:
        for a in page.annots() or ():
            if a.xref in redraw:
                a.update()


def _nums(s: str) -> list[float]:
    return [float(n) for n in _NUM.findall(s)]


def _move(arr: str, m) -> str:
    """Transform x y pairs, keeping the nesting of the array."""
    vals = iter(_nums(arr))
    moved = []
    for x in vals:
        y = next(vals, None)
        if y is None:
            break
        moved += list(A.Point(x, y) * m)
    it = iter(moved)
    return _NUM.sub(lambda k: f"{next(it, 0):.3f}", arr)
