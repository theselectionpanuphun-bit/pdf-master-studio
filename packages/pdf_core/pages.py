"""Page-level operations."""
from __future__ import annotations

import datetime as dt
from typing import Literal

import pymupdf

from shared.exceptions import OperationError

from . import content as C
from .document import page_indices, reload
from .objects import Box, TextStyle, add_text, flatten_objects, remove_group, text_ops

SIZES = {"A3": (841.89, 1190.55), "A4": (595.28, 841.89), "A5": (419.53, 595.28),
         "Letter": (612, 792), "Legal": (612, 1008)}


def size_for(name: str, width: float | None, height: float | None, landscape: bool) -> tuple[float, float]:
    if name == "Custom":
        if not width or not height:
            raise OperationError("ต้องระบุความกว้างและความสูง")
        return width, height
    w, h = SIZES[name]
    return (h, w) if landscape else (w, h)


def duplicate(doc, pages) -> None:
    src = reload(doc)
    for i in reversed(page_indices(doc, pages)):
        doc.insert_pdf(src, from_page=i, to_page=i, start_at=i + 1)


def delete(doc, pages) -> None:
    drop = set(page_indices(doc, pages))
    if len(drop) == doc.page_count:
        raise OperationError("ลบทุกหน้าไม่ได้ เอกสารต้องมีอย่างน้อย 1 หน้า")
    doc.delete_pages(sorted(drop))


def move(doc, pages, before: int) -> None:
    """Move pages so they sit before page `before` (page_count+1 = end)."""
    sel = page_indices(doc, pages)
    rest = [i for i in range(doc.page_count) if i not in set(sel)]
    at = sum(1 for i in rest if i < before - 1)
    doc.select(rest[:at] + sel + rest[at:])


def resize(page, w: float, h: float, scale_content: bool) -> None:
    if page.rotation in (90, 270):
        w, h = h, w
    x0, y0, x1, y1 = box = C.visible_box(page)
    k = min(w / (x1 - x0), h / (y1 - y0)) if scale_content else 1.0
    m = pymupdf.Matrix(k, 0, 0, k, (w - k * (x1 - x0)) / 2 - k * x0, (h - k * (y1 - y0)) / 2 - k * y0)
    C.transform_content(page, m, clip=box)
    C.transform_annots(page, m)
    C.set_box(page, "MediaBox", [0, 0, w, h])
    for key in ("CropBox", "TrimBox", "BleedBox", "ArtBox"):
        if page.parent.xref_get_key(page.xref, key)[0] != "null":
            page.parent.xref_set_key(page.xref, key, "null")
    if C._box(page, "CropBox"):  # inherited from the page tree
        C.set_box(page, "CropBox", [0, 0, w, h])


def rotate_fine(page, degrees: float) -> None:
    """Rotate content clockwise about the page centre. Vector transform: no resampling."""
    v = C.view_to_pdf(page)
    cx, cy = page.rect.width / 2, page.rect.height / 2
    r = pymupdf.Matrix(1, 0, 0, 1, -cx, -cy) * pymupdf.Matrix(1, 1).prerotate(degrees) * pymupdf.Matrix(1, 0, 0, 1, cx, cy)
    m = ~v * r * v
    C.transform_content(page, m)
    C.transform_annots(page, m)


def crop(page, rect: pymupdf.Rect, permanent: bool) -> None:
    """`rect` in view space. Box mode only hides; permanent mode destroys what is outside."""
    full = pymupdf.Rect(0, 0, page.rect.width, page.rect.height)
    r = rect & full
    if r.is_empty or r.width < 5 or r.height < 5:
        raise OperationError("พื้นที่ Crop เล็กเกินไปหรืออยู่นอกหน้า")
    pdf = r * C.view_to_pdf(page)
    if permanent:
        flatten_objects(page)
        derot = page.derotation_matrix
        for x in (pymupdf.Rect(0, 0, full.x1, r.y0), pymupdf.Rect(0, r.y1, full.x1, full.y1),
                  pymupdf.Rect(0, r.y0, r.x0, r.y1), pymupdf.Rect(r.x1, r.y0, full.x1, r.y1)):
            if x.width > 0.5 and x.height > 0.5:
                page.add_redact_annot(x * derot, fill=False, cross_out=False)
        page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_PIXELS,
                              graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED,
                              text=pymupdf.PDF_REDACT_TEXT_REMOVE)
        C.set_box(page, "MediaBox", list(pdf))
    C.set_box(page, "CropBox", list(pdf))


def reset_crop(page) -> None:
    C.set_box(page, "CropBox", C._box(page, "MediaBox") or [0, 0, 612, 792])


POSITIONS = Literal["top-left", "top-center", "top-right", "bottom-left", "bottom-center", "bottom-right"]


def stamp_text(page, text: str, pos: str, style: TextStyle, margin: float, emb, warnings, group: str) -> None:
    if not text:
        return
    v, h = pos.split("-")
    width = page.rect.width - 2 * margin
    st = style.model_copy(update={"align": h})
    _, _, hh = text_ops(page, emb, text, st, width, warnings)
    y = margin if v == "top" else page.rect.height - margin - hh
    add_text(page, text, Box(x=margin, y=y, w=max(width, 10), h=hh), st, emb, warnings, group=group)


def fill_template(t: str, n: int, total: int, title: str) -> str:
    today = dt.date.today()
    return (t.replace("{n}", str(n)).replace("{total}", str(total)).replace("{title}", title)
            .replace("{date}", today.strftime("%d/%m/%Y"))
            .replace("{date_th}", f"{today.day:02d}/{today.month:02d}/{today.year + 543}"))


__all__ = ["remove_group"]
