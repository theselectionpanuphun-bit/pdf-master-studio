"""Scan operations registered with the shared operation registry."""
from __future__ import annotations

from typing import Literal

import numpy as np
import pymupdf
from pydantic import BaseModel, Field

from pdf_core import pages as P
from pdf_core.document import page_indices
from pdf_core.objects import flatten_objects
from pdf_core.operations import Pages, each, operation
from pdf_core.rendering import page_array
from shared.exceptions import OperationError

from . import detection as D
from .enhancement import EnhanceParams, enhance, warp_perspective
from .page_images import rasterize_page, scan_image, set_page_image, swap_image, read_image


class Deskew(Pages):
    max_angle: float = Field(15, ge=1, le=15)
    min_confidence: float = Field(0.15, ge=0, le=1)


@operation("deskew", "Auto Deskew", Deskew, heavy=True)
def _deskew(doc, p: Deskew, ctx):
    found = {}
    for page in each(doc, p.pages, ctx):
        s = D.detect_skew(page_array(page, 110, gray=True), p.max_angle)
        found[page.number + 1] = s
        if s["confidence"] < p.min_confidence:
            ctx.warnings.add(f"หน้า {page.number + 1}: ตรวจแนวข้อความไม่ได้ จึงไม่ได้หมุน")
        elif abs(s["angle"]) >= 0.05:
            P.rotate_fine(page, -s["angle"])
    ctx.result["angles"] = found


class Enhance(Pages, EnhanceParams):
    rasterize: bool = False  # allow converting non-scan pages to an image
    dpi: int = Field(300, ge=72, le=600)
    quality: int = Field(92, ge=40, le=100)


@operation("enhance", "ปรับปรุงภาพสแกน", Enhance, heavy=True, keeps_ocr=True)
def _enhance(doc, p: Enhance, ctx):
    params = EnhanceParams(**p.model_dump(include=set(EnhanceParams.model_fields)))
    if params.is_noop():
        raise OperationError("ยังไม่ได้ปรับค่าใด ๆ")
    done = 0
    for page in each(doc, p.pages, ctx):
        scan = scan_image(page)
        if scan:
            swap_image(page, scan, enhance(read_image(doc, scan.xref), params), p.quality)
        elif p.rasterize:
            set_page_image(page, enhance(rasterize_page(page, p.dpi), params), quality=p.quality)
            ctx.warnings.add("บางหน้าถูกแปลงเป็นภาพ ข้อความในหน้านั้นจะแก้ไขไม่ได้จนกว่าจะทำ OCR")
        else:
            ctx.warnings.add(f"หน้า {page.number + 1}: ไม่ใช่หน้าสแกน จึงข้าม (เปิด 'แปลงเป็นภาพ' หากต้องการปรับ)")
            continue
        done += 1
    if not done:
        raise OperationError("ไม่มีหน้าสแกนในช่วงที่เลือก หากต้องการปรับหน้าข้อความ ให้เปิด 'แปลงเป็นภาพ'")


class AutoCrop(Pages):
    mode: Literal["both", "white", "black"] = "both"
    padding: float = Field(12, ge=0, le=200)
    uniform: bool = False  # one common crop so every page ends up the same size
    permanent: bool = False


@operation("auto_crop", "Auto Crop", AutoCrop, heavy=True)
def _auto_crop(doc, p: AutoCrop, ctx):
    k, rects = 72 / 110, {}
    for page in each(doc, p.pages, ctx):
        g = page_array(page, 110, gray=True)
        box = D.border_box(g) if p.mode == "black" else D.content_box(g, borders=p.mode == "both")
        if box is None:
            ctx.warnings.add(f"หน้า {page.number + 1}: เป็นหน้าว่าง จึงไม่ได้ Crop")
            continue
        r = pymupdf.Rect(box) * k
        if p.mode != "black":
            r = pymupdf.Rect(r.x0 - p.padding, r.y0 - p.padding, r.x1 + p.padding, r.y1 + p.padding)
            if p.mode == "both":  # padding must not bring the black border back
                r &= pymupdf.Rect(D.border_box(g)) * k
        rects[page.number] = r & page.rect
    if p.uniform and rects:
        u = pymupdf.Rect(min(r.x0 for r in rects.values()), min(r.y0 for r in rects.values()),
                         max(r.x1 for r in rects.values()), max(r.y1 for r in rects.values()))
        rects = dict.fromkeys(rects, u)
    for n, r in rects.items():
        P.crop(doc[n], r, p.permanent)


class Perspective(BaseModel):
    page: int
    corners: list[tuple[float, float]] | None = Field(None, min_length=4, max_length=4)  # view space; None = auto
    size: Literal["auto", "A4", "Letter"] = "auto"


@operation("perspective", "แก้ภาพเอียงเชิงมุมมอง", Perspective)
def _perspective(doc, p: Perspective, ctx):
    page = doc[page_indices(doc, [p.page])[0]]
    scan = scan_image(page, 0.3)
    dpi = float(np.clip(scan.dpi if scan else 300, 100, 600))
    flatten_objects(page)
    img = rasterize_page(page, dpi)
    if p.corners:
        c = D.order_corners(np.array(p.corners) * dpi / 72)
    else:
        c = D.page_boundary(img)
        if c is None:
            raise OperationError("หาขอบเอกสารอัตโนมัติไม่พบ กรุณาลากมุมทั้ง 4 เอง")
    out = warp_perspective(img, c)
    h, w = out.shape[:2]
    if p.size == "auto":
        size = (w * 72 / dpi, h * 72 / dpi)
    else:
        size = P.size_for(p.size, None, None, w > h)
    set_page_image(page, out, size)


def suggest_corners(page) -> list[list[float]] | None:
    c = D.page_boundary(rasterize_page(page, 110))
    return None if c is None else [[round(float(v) * 72 / 110, 2) for v in pt] for pt in c]


