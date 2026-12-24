"""True redaction: what lies under a box is destroyed, not covered."""
from __future__ import annotations

import re
import unicodedata

import pymupdf
from pydantic import BaseModel, Field

from shared.exceptions import OperationError

from . import content as C
from .document import page_indices
from .objects import HEX, flatten_objects, list_objects
from .operations import operation
from .shaping import normalize_thai
from .text import _FLAGS, search

R = pymupdf


class Area(BaseModel):
    """View-space rectangle on a 1-based page."""
    page: int
    x: float
    y: float
    w: float = Field(gt=0)
    h: float = Field(gt=0)


class Redact(BaseModel):
    areas: list[Area] = Field(min_length=1, max_length=5000)
    color: str = Field("#000000", pattern=HEX)


@operation("redact", "ปิดทับข้อมูลถาวร", Redact)
def _redact(doc, p: Redact, ctx):
    by_page: dict[int, list[pymupdf.Rect]] = {}
    for a in p.areas:
        i = page_indices(doc, [a.page])[0]
        r = R.Rect(a.x, a.y, a.x + a.w, a.y + a.h) & R.Rect(0, 0, doc[i].rect.width, doc[i].rect.height)
        if r.is_empty or r.width < 1 or r.height < 1:
            raise OperationError(f"กรอบปิดทับในหน้า {a.page} เล็กเกินไปหรืออยู่นอกหน้า")
        by_page.setdefault(i, []).append(r)
    gone: set[str] = set()
    for n, (i, rects) in enumerate(sorted(by_page.items())):
        ctx.progress(n, len(by_page))
        _page(doc, i, rects, p.color, gone, ctx)
    ctx.progress(len(by_page), len(by_page))
    _scrub(doc, {i + 1 for i in by_page})
    _report_leftovers(doc, gone, ctx)
    if ctx.ocr_lines:  # page geometry is unchanged, so what was read outside the boxes stays usable
        kept = {}
        for i in range(doc.page_count):
            if d := ctx.ocr_lines(i + 1):
                kept[i + 1] = _mask_ocr(d, by_page.get(i, []))
        if kept:
            ctx.result["ocr_pages"] = kept
    ctx.result["areas"] = len(p.areas)


def _page(doc, i: int, rects, color: str, gone: set[str], ctx) -> None:
    page = doc[i]
    if any(_hit(o["box"], r) for o in list_objects(page) for r in rects):
        flatten_objects(page)
        ctx.warnings.add(f"หน้า {i + 1}: ข้อความหรือรูปที่เพิ่มไว้ถูกรวมเข้ากับหน้า จึงแก้แยกชิ้นไม่ได้อีก")
        page = doc[i]
    derot = page.derotation_matrix
    raw = [r * derot for r in rects]
    for r in raw:
        gone |= _words(page, r)
    _drop_annots(doc, page, raw)
    page = doc[i]
    for a in list(page.annots(types=[R.PDF_ANNOT_REDACT]) or ()):  # marks left by another program must not run too
        page.delete_annot(a)
    with C.objects_detached(page):
        # Glyphs first, by thin strips: Thai line boxes overlap, and a neighbouring line must not lose letters.
        for _ in range(3):
            strips = _strips(page, raw)
            if not strips:
                break
            for s in strips:
                page.add_redact_annot(s, fill=False, cross_out=False)
            page.apply_redactions(images=R.PDF_REDACT_IMAGE_NONE, graphics=R.PDF_REDACT_LINE_ART_NONE,
                                  text=R.PDF_REDACT_TEXT_REMOVE)
        left = bool(_strips(page, raw))
        art = R.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED
        if any(_drawing_inside(page, r) for r in raw):
            art = R.PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED
            ctx.warnings.add(f"หน้า {i + 1}: ลบลายเส้นหรือกราฟิกทั้งชิ้นที่แตะกรอบปิดทับด้วย")
        for r in raw:
            page.add_redact_annot(r, fill=False, cross_out=False)
        page.apply_redactions(images=R.PDF_REDACT_IMAGE_PIXELS, graphics=art,
                              text=R.PDF_REDACT_TEXT_REMOVE if left else R.PDF_REDACT_TEXT_NONE)
        if any(_strips(page, [r]) for r in raw):
            raise OperationError(f"หน้า {i + 1}: ลบข้อความใต้กรอบได้ไม่หมด จึงไม่ได้ปิดทับ ลองส่งออกเป็น PDF แบบภาพก่อนแล้วปิดทับใหม่")
    m = C.view_to_pdf(page)
    ops = "".join(f"{v.x0:.3f} {v.y0:.3f} {v.width:.3f} {v.height:.3f} re\n" for v in (r * m for r in rects))
    C.append_base(page, f"q {C.rgb(color)} rg\n{ops}f Q\n".encode())


def _hit(box: dict, r) -> bool:
    c = R.Point(box["x"] + box["w"] / 2, box["y"] + box["h"] / 2)
    m = R.Matrix(1, 0, 0, 1, -c.x, -c.y) * R.Matrix(-box.get("rotation", 0)) * R.Matrix(1, 0, 0, 1, c.x, c.y)
    b = R.Rect(box["x"], box["y"], box["x"] + box["w"], box["y"] + box["h"]).quad.transform(m).rect
    return b.intersects(r)


def _chars(page):
    for b in page.get_text("rawdict", flags=_FLAGS)["blocks"]:
        for l in b.get("lines", ()):
            for s in l["spans"]:
                yield l["dir"], s


def _covered(dir_, size: float, c, r) -> tuple | None:
    """The strip that removes glyph `c` when its ink reaches into `r` (unrotated page space)."""
    ox, oy = c["origin"]
    q = R.Rect(c["bbox"])
    dx, dy = dir_
    up = (dy, -dx)
    if abs(dx) > 0.999 or abs(dy) > 0.999:
        along = (q.x0, q.x1) if abs(dx) > 0.999 else (q.y0, q.y1)
        lo, hi = -0.22 * size, 0.78 * size  # ink band around the baseline; Thai marks may reach higher
        if abs(dx) > 0.999:
            band = R.Rect(along[0], min(oy + up[1] * lo, oy + up[1] * hi), along[1], max(oy + up[1] * lo, oy + up[1] * hi))
        else:
            band = R.Rect(min(ox + up[0] * lo, ox + up[0] * hi), along[0], max(ox + up[0] * lo, ox + up[0] * hi), along[1])
        x = band & r
        deep = x.height if abs(dx) > 0.999 else x.width
        if x.is_empty or deep < 0.12 * size or (x.width if abs(dx) > 0.999 else x.height) < min(0.6, 0.1 * size):
            return None
        e = min(0.25, (along[1] - along[0]) * 0.2)
        a, b = 0.12 * size, 0.3 * size
        if abs(dx) > 0.999:
            ys = sorted((oy + up[1] * a, oy + up[1] * b))
            return (along[0] + e, ys[0], max(along[1] - e, along[0] + e + 0.05), ys[1])
        xs = sorted((ox + up[0] * a, ox + up[0] * b))
        return (xs[0], along[0] + e, xs[1], max(along[1] - e, along[0] + e + 0.05))
    x = q & r
    return tuple(q) if not x.is_empty and abs(x) > 0.05 * max(abs(q), 0.01) else None


def _targets(page, raw):
    """(character, strip that removes it or None) in reading order, spans separated by ("", None).

    Thai vowel and tone marks take no width of their own, so they go together with the letter they sit on."""
    base = None  # (strip, where the letter ends)
    for d, s in _chars(page):
        size, up = s["size"], (d[1], -d[0])
        for k, c in enumerate(s["chars"]):
            if not c["c"].strip():
                base = None
                yield c["c"], None
                continue
            q, o = R.Rect(c["bbox"]), R.Point(c["origin"])
            mark = unicodedata.category(c["c"][0]) == "Mn"
            if abs(d[0]) > 0.999 or abs(d[1]) > 0.999:
                wide = q.width if abs(d[0]) > 0.999 else q.height
                mark = wide < (0.1 if mark else 0.01) * size
            elif not mark and k + 1 < len(s["chars"]):  # half of a split sara am, for one, on slanted text
                mark = abs(R.Point(s["chars"][k + 1]["origin"]) - o) < 0.01 * size
            if mark:
                if base and abs(o - base[1]) < 0.1 * size:
                    hit = base[0]
                else:  # its letter is missing: judge by where the mark is drawn
                    m = o - R.Point(d) * 0.25 * size + R.Point(up) * 0.35 * size
                    hit = any(r.x0 <= m.x <= r.x1 and r.y0 <= m.y <= r.y1 for r in raw)
                m = o + R.Point(up) * 0.2 * size - R.Point(d) * 0.15  # towards its own letter, not the next one
                yield c["c"], R.Rect(m.x - 0.25, m.y - 0.25, m.x + 0.25, m.y + 0.25) if hit else None
                continue
            t = next((R.Rect(t) for r in raw if (t := _covered(d, size, c, r))), None)
            ends = [R.Point(v) for v in (q.tl, q.tr, q.bl, q.br)]
            far = max((p.x - o.x) * d[0] + (p.y - o.y) * d[1] for p in ends)  # advance along the writing direction
            base = t, o + R.Point(d) * far
            yield c["c"], t
        yield "", None


def _strips(page, raw) -> list[pymupdf.Rect]:
    return [t for _, t in _targets(page, raw) if t is not None]


def _words(page, r) -> set[str]:
    """Text about to be removed, to look for copies of it elsewhere in the file."""
    out = set()
    line = "".join(c if t is not None or c and not c.strip() else "\0" for c, t in _targets(page, [r]))
    for part in re.split(r"\0+", line):
        part = " ".join(normalize_thai(part).split())
        if len(part) >= 4:
            out.add(part)
    return out


def _drawing_inside(page, r) -> bool:
    """Curved or many-stroked line art (a signature, outlined letters) that only partly lies in the box."""
    for d in page.get_drawings():
        b = R.Rect(d["rect"])
        if b in r or not (b + (-0.1, -0.1, 0.1, 0.1)).intersects(r):
            continue
        if any(i[0] == "c" for i in d["items"]) or len(d["items"]) > 8:
            return True
    return False


# --- annotations, links and form fields --------------------------------------------------------

def _drop_annots(doc, page, raw) -> None:
    for l in page.get_links():
        if any(R.Rect(l["from"]).intersects(r) for r in raw):
            page.delete_link(l)
    drop = [w.xref for w in page.widgets() or () if any(w.rect.intersects(r) for r in raw)]
    for a in list(page.annots() or ()):
        if a.type[0] not in (R.PDF_ANNOT_REDACT, R.PDF_ANNOT_POPUP) and any(a.rect.intersects(r) for r in raw):
            page.delete_annot(a)
    if drop:
        from .forms import remove_widgets

        remove_widgets(doc, page, drop)


# --- copies of the text elsewhere ----------------------------------------------------------------

def _scrub(doc, pages: set[int]) -> None:
    """Remove side copies of page content that viewers do not show."""
    for n in pages:
        for k in ("Thumb", "PieceInfo", "Metadata"):
            if doc.xref_get_key(doc.page_xref(n - 1), k)[0] != "null":
                doc.xref_set_key(doc.page_xref(n - 1), k, "null")
    cat = doc.pdf_catalog()
    if doc.xref_get_key(cat, "StructTreeRoot")[0] != "null":
        # Tagged PDFs repeat the text as alternative descriptions for screen readers.
        for x in range(1, doc.xref_length()):
            try:
                if doc.xref_get_key(x, "S")[0] != "name" or doc.xref_get_key(x, "P")[0] != "xref":
                    continue
                for k in ("ActualText", "Alt", "E", "T"):
                    if doc.xref_get_key(x, k)[0] != "null":
                        doc.xref_set_key(x, k, "null")
            except Exception:  # a free or broken entry cannot hold text
                continue
    if doc.xref_get_key(cat, "PieceInfo")[0] != "null":
        doc.xref_set_key(cat, "PieceInfo", "null")


def _report_leftovers(doc, gone: set[str], ctx) -> None:
    def has(t: str) -> bool:
        t = " ".join(normalize_thai(t or "").split()).casefold()
        return any(g.casefold() in t for g in gone)

    if any(has(str(v)) for k, v in doc.metadata.items() if k not in ("format", "encryption")):
        ctx.warnings.add("ข้อความที่ปิดทับยังมีอยู่ในคุณสมบัติเอกสาร (Metadata) ควรแก้ที่ปุ่มคุณสมบัติเอกสารด้วย")
    toc = doc.get_toc(simple=False)
    if any(has(t[1]) for t in toc):
        for t in toc:
            if has(t[1]):
                t[1] = "—"
        doc.set_toc(toc)
        ctx.warnings.add("ลบข้อความที่ปิดทับออกจากสารบัญของเอกสารด้วยแล้ว")
    if doc.embfile_count():
        ctx.warnings.add("เอกสารนี้มีไฟล์แนบซ่อนอยู่ข้างใน ซึ่งการปิดทับไม่ได้ลบให้")
    found = {t for t in sorted(gone, key=len, reverse=True)[:40] if len(t) >= 6 and search(doc, t, 1)}
    if found:
        ctx.warnings.add("ข้อความเดียวกันยังปรากฏที่อื่นในเอกสารนี้ ใช้ 'ค้นหาข้อมูลลับ' เพื่อหาให้ครบ")


def _mask_ocr(d: dict, rects) -> dict:
    if not rects:
        return d

    def out(b) -> bool:
        x = R.Rect(b)
        return not any(abs(x & r) > 0.05 * max(abs(x), 0.01) and not (x & r).is_empty for r in rects)

    lines = []
    for l in d["lines"]:
        if out(l["bbox"]):
            lines.append(l)
            continue
        words = [w for w in l.get("words", ()) if out(w["bbox"])]
        if words:
            lines.append({**l, "words": words, "text": " ".join(w["text"] for w in words)})
    return {**d, "lines": lines, "tables": [t for t in d.get("tables", ()) if out(t["bbox"])]}


# --- finding what to hide ----------------------------------------------------------------------------

_D = r"[0-9๐-๙]"
_SEP = r"[\s\-–.]{0,2}"
PATTERNS = {
    "thai_id": re.compile(rf"(?<!{_D}){_D}(?:{_SEP}{_D}){{12}}(?!{_D})"),
    "phone": re.compile(rf"(?<!{_D})(?:\+?66{_SEP}|[0๐]){_D}(?:{_SEP}{_D}){{7,8}}(?!{_D})"),
    "email": re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", re.ASCII),
    "card": re.compile(rf"(?<!{_D}){_D}{{4}}(?:{_SEP}{_D}{{4}}){{3}}(?!{_D})"),
}


def digits(s: str) -> str:
    return "".join(str(int(c)) for c in s if c.isdigit())


def valid_thai_id(s: str) -> bool:
    d = digits(s)
    return len(d) == 13 and (11 - sum(int(c) * (13 - i) for i, c in enumerate(d[:12])) % 11) % 10 == int(d[12])


def find(doc, kinds: list[str], text: str, ocr=None, pages: list[int] | None = None, limit: int = 3000) -> dict:
    """Boxes around sensitive text, for the user to review before redacting. Uses OCR results on scans."""
    hits, unread = [], []
    rules = [(k, PATTERNS[k]) for k in kinds]
    needle = " ".join(normalize_thai(text).split())
    if needle:
        rules.append(("text", re.compile(r"\s*".join(re.escape(w) for w in needle.split(" ")), re.I)))
    for i in page_indices(doc, pages):
        page = doc[i]
        lines = list(_native_lines(page))
        seen_ocr = ocr(i + 1) if ocr else None
        if not lines:
            if seen_ocr:
                lines = [_ocr_line(l) for l in seen_ocr["lines"]]
            elif page.get_images() or page.get_drawings():
                unread.append(i + 1)
        for chars, boxes in lines:
            taken: list[tuple[int, int]] = []
            for kind, rx in rules:
                for m in rx.finditer(chars):
                    if any(a < m.end() and m.start() < b for a, b in taken):
                        continue
                    taken.append(m.span())
                    b = R.Rect()
                    for k in range(*m.span()):
                        if boxes[k] is not None:
                            b |= boxes[k]
                    if b.is_empty:
                        continue
                    b = b + (-0.8, -0.8, 0.8, 0.8) & R.Rect(0, 0, page.rect.width, page.rect.height)
                    sure = kind != "thai_id" or valid_thai_id(m.group())
                    hits.append({"page": i + 1, "x": round(b.x0, 2), "y": round(b.y0, 2), "w": round(b.width, 2),
                                 "h": round(b.height, 2), "kind": kind, "text": m.group(), "sure": sure})
                    if len(hits) >= limit:
                        return {"hits": hits, "unread_pages": unread, "truncated": True}
    return {"hits": hits, "unread_pages": unread, "truncated": False}


def _native_lines(page):
    """(text, box per character) of each visual line, in view space."""
    rot = page.rotation_matrix
    rows: list[list] = []
    for b in page.get_text("rawdict", flags=_FLAGS)["blocks"]:
        for l in b.get("lines", ()):
            cs = []
            for s in l["spans"]:
                size = s["size"]
                for c in s["chars"]:
                    q = R.Rect(c["bbox"])
                    if abs(l["dir"][0]) > 0.999:  # the ink, not the tall line box
                        up = -l["dir"][0]
                        ys = sorted((c["origin"][1] - 0.28 * size * up, c["origin"][1] + 1.0 * size * up))
                        q = R.Rect(q.x0, max(ys[0], q.y0), q.x1, min(ys[1], q.y1))
                    cs.append((c["c"], q))
            if cs:
                rows.append([l["dir"], cs])
    # A number is often split into several "lines" when its groups are spaced apart: join neighbours on a baseline.
    joined: list[list] = []
    for d, cs in rows:
        if joined and d == joined[-1][0] and abs(d[0]) > 0.999:
            a, b = joined[-1][1][-1][1], cs[0][1]
            if abs(a.y1 - b.y1) < 0.3 * max(a.height, 1) and 0 <= b.x0 - a.x1 < 1.5 * max(a.height, 1):
                joined[-1][1] += [(" ", None), *cs]
                continue
        joined.append([d, list(cs)])
    for _, cs in joined:
        yield _normal(cs, rot)


def _normal(cs, rot):
    raw = "".join(c for c, _ in cs)
    boxes = [q * rot if q is not None else None for _, q in cs]
    norm = normalize_thai(raw)
    if len(norm) == len(raw):
        return norm, boxes
    return norm, [boxes[min(round(k * len(raw) / len(norm)), len(raw) - 1)] for k in range(len(norm))]


def _ocr_line(l: dict):
    """OCR gives word boxes; characters are placed evenly inside their word."""
    text, boxes = "", []
    for w in l.get("words") or [{"text": l["text"], "bbox": l["bbox"]}]:
        if text:
            text, boxes = text + " ", [*boxes, None]
        x0, y0, x1, y1 = w["bbox"]
        n = max(len(w["text"]), 1)
        text += w["text"]
        boxes += [R.Rect(x0 + (x1 - x0) * k / n, y0, x0 + (x1 - x0) * (k + 1) / n, y1) for k in range(n)]
    return text, boxes
