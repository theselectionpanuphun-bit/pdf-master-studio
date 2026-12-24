"""Document and page inspection."""
from __future__ import annotations

import re

import pymupdf

from .pages import SIZES

META_KEYS = ("title", "author", "subject", "keywords", "creator", "producer", "creationDate", "modDate")


def size_name(w: float, h: float) -> str:
    for n, (a, b) in SIZES.items():
        if abs(min(w, h) - a) < 4 and abs(max(w, h) - b) < 4:
            return n + (" แนวนอน" if w > h else "")
    return "Custom"


def image_coverage(page) -> float:
    area = abs(page.rect)
    best = 0.0
    for i in page.get_image_info():
        best = max(best, abs(pymupdf.Rect(i["bbox"]) * page.rotation_matrix & page.rect) / area if area else 0)
    return best


def page_info(page) -> dict:
    text = page.get_text("text").strip()
    scanned = image_coverage(page) > 0.6
    return {"number": page.number + 1, "width": round(page.rect.width, 2), "height": round(page.rect.height, 2),
            "rotation": page.rotation, "size_name": size_name(page.rect.width, page.rect.height),
            "has_text": bool(text), "is_scanned": scanned}


def fonts(doc) -> list[dict]:
    seen: dict[int, dict] = {}
    for n in range(doc.page_count):
        for xref, ext, kind, base, _, enc, *_ in doc.get_page_fonts(n):
            f = seen.setdefault(xref, {
                "name": re.sub(r"^[A-Z]{6}\+", "", base), "type": kind, "encoding": enc or "Built-in",
                "embedded": ext not in ("n/a", ""), "subset": bool(re.match(r"^[A-Z]{6}\+", base)),
                "has_unicode": xref > 0 and doc.xref_get_key(xref, "ToUnicode")[0] != "null", "pages": []})
            f["pages"].append(n + 1)
    return sorted(seen.values(), key=lambda f: f["name"].lower())


def images(doc, limit: int = 2000) -> list[dict]:
    out, seen = [], set()
    for page in doc:
        for x, _, w, h, bpc, cs, _, _, flt, _ in page.get_images(full=True):
            if x in seen:
                continue
            seen.add(x)
            rects = page.get_image_rects(x)
            dpi = round(w / (max(rects[0].width, rects[0].height if page.rotation % 180 else 0) / 72)) \
                if rects and rects[0].width > 0 else None
            out.append({"page": page.number + 1, "width": w, "height": h, "bpc": bpc,
                        "colorspace": cs, "filter": flt, "dpi": dpi})
            if len(out) >= limit:
                return out
    return out


def properties(doc, file_size: int) -> dict:
    v = doc.metadata.get("format", "")
    return {"metadata": {k: doc.metadata.get(k) or "" for k in META_KEYS}, "version": v,
            "page_count": doc.page_count, "file_size": file_size, "fonts": fonts(doc), "images": images(doc),
            "outline": [{"level": a, "title": b, "page": c} for a, b, c, *_ in doc.get_toc()],
            "is_form": bool(doc.is_form_pdf), "is_signed": doc.get_sigflags() > 0}
