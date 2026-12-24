from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from typing import Literal

from pydantic import BaseModel, Field

from image_engine.page_images import scan_image
from pdf_core.document import page_indices
from pdf_core.objects import TextStyle
from pdf_core.operations import Pages, each, operation
from pdf_core.rendering import page_array
from pdf_core.text import native_spans
from shared.exceptions import OperationError

from .recognition import recognize
from .text_layer import replace_lines, write_layer

LOW_CONFIDENCE = 70.0


class OCRParams(Pages):
    langs: Literal["tha+eng", "eng+tha", "tha", "eng"] = "tha+eng"
    dpi: int = Field(300, ge=100, le=600)
    psm: Literal[3, 4, 6, 11] = 4  # 4 one column, 3 automatic/multi-column, 6 one block, 11 scattered
    clean: bool = True
    detect_tables: bool = True
    force: bool = False  # also OCR pages that already contain real text


def workers() -> int:
    return max(1, min(6, (os.cpu_count() or 2) // 2))


def ocr_pages(doc, idx: list[int], p: OCRParams, ctx) -> dict[int, dict]:
    """Render serially (MuPDF), recognise in parallel (external processes)."""
    out: dict[int, dict] = {}
    n = workers()
    ctx.progress(0, len(idx))
    with ThreadPoolExecutor(n) as pool:
        for i in range(0, len(idx), n):
            batch = idx[i:i + n]
            futs = {k: pool.submit(recognize, page_array(doc[k], p.dpi, gray=True), p.dpi, p.langs, p.psm,
                                   p.clean, p.detect_tables) for k in batch}
            for k, f in futs.items():
                r = out[k + 1] = f.result()
                if not r["lines"]:
                    ctx.warnings.add(f"หน้า {k + 1}: OCR ไม่พบข้อความ")
                elif weak := sum(l["conf"] < LOW_CONFIDENCE for l in r["lines"]):
                    ctx.warnings.add(f"หน้า {k + 1}: มี {weak} บรรทัดที่ OCR ไม่มั่นใจ ควรตรวจทาน")
            ctx.progress(min(i + n, len(idx)), len(idx))
    ctx.result.setdefault("ocr_pages", {}).update(out)
    return out


def _wanted(doc, p: OCRParams, ctx) -> list[int]:
    idx = page_indices(doc, p.pages)
    if p.force:
        return idx
    keep = [i for i in idx if not any(not s.hidden for s in native_spans(doc[i]))]
    if skipped := [i + 1 for i in idx if i not in keep]:
        ctx.warnings.add(f"ข้าม {len(skipped)} หน้าที่มีข้อความจริงอยู่แล้ว (เปิด 'บังคับ OCR' หากต้องการทำซ้ำ)")
    return keep


@operation("ocr", "OCR", OCRParams, heavy=True, mutates=False)
def _ocr(doc, p: OCRParams, ctx):
    idx = _wanted(doc, p, ctx)
    if not idx:
        raise OperationError("ทุกหน้าที่เลือกมีข้อความจริงอยู่แล้ว ไม่จำเป็นต้อง OCR")
    ocr_pages(doc, idx, p, ctx)


class Searchable(OCRParams):
    reuse: bool = True  # use stored (possibly corrected) results where available


@operation("make_searchable", "สร้าง Searchable PDF", Searchable, heavy=True, keeps_ocr=True)
def _searchable(doc, p: Searchable, ctx):
    idx = _wanted(doc, p, ctx)
    have = {i + 1: r for i in idx if p.reuse and ctx.ocr_lines and (r := ctx.ocr_lines(i + 1))}
    todo = [i for i in idx if i + 1 not in have]
    if todo:
        have.update(ocr_pages(doc, todo, p, ctx))
    ctx.result["lines"] = sum(write_layer(doc[n - 1], r, ctx.emb, ctx.warnings) for n, r in sorted(have.items()))


class OCRReplace(BaseModel):
    pages: list[int] | None = None
    line_ids: list[int] | None = None  # only meaningful with a single page
    style: TextStyle = TextStyle()
    auto_size: bool = False
    min_confidence: float = Field(60, ge=0, le=100)


@operation("ocr_replace", "แทนที่ข้อความในภาพสแกน", OCRReplace, heavy=True, keeps_ocr=True)
def _ocr_replace(doc, p: OCRReplace, ctx):
    if p.line_ids is not None and (not p.pages or len(p.pages) != 1):
        raise OperationError("การเลือกเฉพาะบรรทัดใช้ได้ทีละหน้า")
    n = 0
    for page in each(doc, p.pages, ctx):
        r = ctx.ocr_lines(page.number + 1) if ctx.ocr_lines else None
        if not r:
            ctx.warnings.add(f"หน้า {page.number + 1}: ยังไม่มีผล OCR")
        elif not scan_image(page):
            ctx.warnings.add(f"หน้า {page.number + 1}: ไม่ใช่หน้าสแกนแบบภาพเดียว")
        else:
            n += replace_lines(page, r, p.line_ids, p.style, p.auto_size, ctx.emb, ctx.warnings, p.min_confidence)
    if not n:
        raise OperationError("ไม่มีข้อความที่แทนที่ได้ " + "; ".join(sorted(ctx.warnings)))
    ctx.result["changed"] = n
