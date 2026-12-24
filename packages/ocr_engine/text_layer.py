"""Writing OCR text back into the PDF: invisible search layer, or visible replacement text."""
from __future__ import annotations

import cv2
import numpy as np
import pymupdf

from image_engine.enhancement import _background, _per_channel
from image_engine.page_images import read_image, scan_image, swap_image
from pdf_core import content as C
from pdf_core.fonts import get_library
from pdf_core.objects import TextStyle
from pdf_core.shaping import plain_width, run_operators, shape
from pdf_core.text import _remove, native_spans

from .layout import baseline


def clear_layer(page) -> None:
    """Remove a previous OCR layer, ours or any other tool's invisible text."""
    doc = page.parent
    base, objs = C.split_contents(page)
    keep = [x for x in base if not C._has(doc, x, C.OCR_KEY)]
    if len(keep) != len(base):
        C.set_contents(page, keep, objs)
    hidden = [s for s in native_spans(page) if s.hidden]
    if hidden:
        with C.objects_detached(page):
            _remove(page, hidden)


def _emit(page, emb, jobs, warnings, key: str = "") -> None:
    """jobs: (text, font, size, colour, x, baseline_y, hscale, hidden, spacing, underline)"""
    m, faces, out = C.view_to_pdf(page), set(), []
    for text, font, size, color, x, y, hs, hidden, spacing, underline in jobs:
        out.append(f"q {C.mat_str(m)} cm {C.rgb(color)} rg {C.rgb(color)} RG\n".encode())
        x0 = x
        for r in shape(text, font, size, spacing, warnings):
            out.append(run_operators(r, emb, size, x, y, hs, invisible=hidden))
            x += (plain_width(r, size) if hidden else r.width) * hs
            faces.add(r.font.face)
        if underline:
            out.append(f"{x0:.3f} {y + size * .1:.3f} {x - x0:.3f} {max(size * .05, .4):.3f} re f\n".encode())
        out.append(b"Q\n")
    for f in faces:
        e = emb.get(f)
        C.add_resource(page, "Font", e.name, e.xref)
    if out:
        C.append_base(page, b"".join(out), f"/{key} true" if key else "")


def _hidden_job(line, font):
    x0, y0, x1, y1 = line["bbox"]
    size = max(2.0, (y1 - y0) / 1.15)
    width = sum(plain_width(r, size) for r in shape(line["text"], font, size))
    return (line["text"], font, size, "#000000", x0, baseline(line), (x1 - x0) / width if width else 1, True, 0, False)


def write_layer(page, result: dict, emb, warnings: set[str], skip: set[int] = frozenset()) -> int:
    clear_layer(page)
    font = get_library().resolve("Sarabun")
    jobs = [_hidden_job(l, font) for l in result["lines"] if l["text"].strip() and l["id"] not in skip]
    _emit(page, emb, jobs, set(), C.OCR_KEY)
    return len(jobs)


def erase_ink(page, boxes: list[list[float]]) -> bool:
    """Paint local paper colour over ink inside the boxes, in the scan's own pixels.

    Long rules (table borders, underscores of forms) crossing a box are preserved.
    """
    scan = scan_image(page)
    if not scan:
        return False
    img = read_image(page.parent, scan.xref)
    h, w = img.shape[:2]
    with C.objects_detached(page):
        info = next(i for i in page.get_image_info(xrefs=True) if i["xref"] == scan.xref)
    to_px = page.derotation_matrix * ~pymupdf.Matrix(info["transform"]) * pymupdf.Matrix(w, h)
    mask = np.zeros((h, w), np.uint8)
    for b in boxes:
        pad = max(1.0, (b[3] - b[1]) * 0.12)
        r = pymupdf.Rect(b) + (-pad, -pad, pad, pad)
        poly = np.array([tuple(pymupdf.Point(p) * to_px) for p in (r.tl, r.tr, r.br, r.bl)])
        cv2.fillPoly(mask, [np.round(poly).astype(np.int32)], 255)
    gray = img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    bg = _per_channel(img, _background)
    bg_gray = bg if bg.ndim == 2 else cv2.cvtColor(bg, cv2.COLOR_BGR2GRAY)
    ink = (cv2.subtract(bg_gray, gray) > 18).astype(np.uint8) * 255
    line_h = np.median([b[3] - b[1] for b in boxes]) * scan.dpi / 72
    n = max(25, int(line_h * 3))
    rules = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((1, n), np.uint8)) | \
        cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((n, 1), np.uint8))
    k = max(3, round(scan.dpi / 60)) | 1
    kill = cv2.dilate(ink & ~rules, np.ones((k, k), np.uint8)) & mask & ~cv2.dilate(rules, np.ones((3, 3), np.uint8))
    out = img.copy()
    out[kill > 0] = bg[kill > 0]
    if img.ndim == 2 and not np.any((img != 0) & (img != 255)):  # stay 1-bit
        out = np.where(out > 127, 255, 0).astype(np.uint8)
    swap_image(page, scan, out)
    return True


def replace_lines(page, result: dict, ids: list[int] | None, style: TextStyle, auto_size: bool, emb,
                  warnings: set[str], min_conf: float) -> int:
    font = get_library().resolve(style.family, style.bold, style.italic)
    warnings.update(font.warnings)
    chosen = [l for l in result["lines"] if l["text"].strip() and (ids is None or l["id"] in ids)]
    weak = [l for l in chosen if l["conf"] < min_conf and not l["corrected"]]
    if weak:
        warnings.add(f"หน้า {page.number + 1}: ข้าม {len(weak)} บรรทัดที่ OCR ไม่มั่นใจ (< {min_conf:g}%) — "
                     "ตรวจแก้ข้อความก่อนแล้วลองใหม่")
        chosen = [l for l in chosen if l not in weak]
    if not chosen or not erase_ink(page, [l["bbox"] for l in chosen]):
        return 0
    write_layer(page, result, emb, warnings, skip={l["id"] for l in chosen})
    jobs = []
    for l in chosen:
        x0, _, x1, _ = l["bbox"]
        size = style.size
        width = sum(r.width for r in shape(l["text"], font, size, style.letter_spacing))
        if auto_size and width:
            size = round(size * (x1 - x0) / width * 2) / 2 or size
            width = sum(r.width for r in shape(l["text"], font, size, style.letter_spacing))
        room = max(x1 - x0, page.rect.width - x0 - 18)
        right = [o["bbox"][0] for o in result["lines"] if o is not l and o["bbox"][0] >= x1
                 and o["bbox"][1] < l["bbox"][3] and o["bbox"][3] > l["bbox"][1]]
        if right:
            room = min(room, min(right) - x0 - 2)
        hs = max(0.5, min(1.0, room / width)) if width else 1.0
        jobs.append((l["text"], font, size, style.color, x0, baseline(l), hs, False, style.letter_spacing,
                     style.underline))
    _emit(page, emb, jobs, warnings)
    return len(jobs)
