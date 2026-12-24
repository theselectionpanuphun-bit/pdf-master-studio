"""Native text inspection and in-place text/font replacement."""
from __future__ import annotations

import unicodedata
from dataclasses import dataclass

import pymupdf
from pydantic import BaseModel, Field

from shared.exceptions import OperationError

from . import content as C
from .fonts import get_library, style_from_name
from .objects import HEX
from .shaping import FontEmbedder, normalize_thai, run_operators, shape

_FLAGS = pymupdf.TEXT_PRESERVE_WHITESPACE | pymupdf.TEXT_MEDIABOX_CLIP


@dataclass
class Span:
    id: str
    text: str
    bbox: tuple[float, float, float, float]
    origin: tuple[float, float]
    dir: tuple[float, float]
    font: str
    size: float
    color: str
    bold: bool
    italic: bool
    hidden: bool
    line: str
    advance: float  # length along the baseline

    def public(self) -> dict:
        return {k: getattr(self, k) for k in (
            "id", "text", "bbox", "origin", "dir", "font", "size", "color", "bold", "italic", "hidden", "line")}


def _spans(page) -> list[Span]:
    out, rot = [], page.rotation_matrix  # MuPDF reports text in unrotated coordinates
    turn = pymupdf.Matrix(rot.a, rot.b, rot.c, rot.d, 0, 0)
    for b in page.get_text("dict", flags=_FLAGS)["blocks"]:
        for li, l in enumerate(b.get("lines", ())):
            for si, s in enumerate(l["spans"]):
                if not s["text"].strip():
                    continue
                nb, ni = style_from_name(s["font"])
                d = tuple(pymupdf.Point(l["dir"]) * turn)
                x0, y0, x1, y1 = box = tuple(pymupdf.Rect(s["bbox"]) * rot)
                o = pymupdf.Point(s["origin"]) * rot
                adv = max((x - o[0]) * d[0] + (y - o[1]) * d[1] for x in (x0, x1) for y in (y0, y1))
                out.append(Span(
                    f"{b['number']}-{li}-{si}", normalize_thai(s["text"]), box, tuple(o),
                    d, s["font"], round(s["size"], 2), f"#{s['color'] & 0xFFFFFF:06x}",
                    nb or bool(s["flags"] & 16), ni or bool(s["flags"] & 2), s.get("alpha", 255) == 0,
                    f"{b['number']}-{li}", adv))
    return out


def native_spans(page) -> list[Span]:
    """Text belonging to the document itself, excluding editable PMS objects."""
    with C.objects_detached(page):
        return _spans(page)


class StylePatch(BaseModel):
    """Only the fields that are set are changed."""
    family: str | None = None
    size: float | None = Field(None, gt=0, le=1000)
    color: str | None = Field(None, pattern=HEX)
    bold: bool | None = None
    italic: bool | None = None
    underline: bool | None = None
    letter_spacing: float = Field(0, ge=-5, le=50)
    dx: float = 0
    dy: float = 0
    fit: bool = True  # condense horizontally when the new text would collide


def _remove(page, spans: list[Span]) -> None:
    """Delete exactly these spans' glyphs; images and line art are untouched.

    A thin strip through the x-height is used so neighbouring lines whose boxes
    overlap (normal in Thai text) are never hit.
    """
    derot = page.derotation_matrix
    for s in spans:
        dx, dy = s.dir
        eps = min(0.3, s.advance * 0.05)
        up = (dy, -dx)  # towards the ascender
        pts = [pymupdf.Point(s.origin[0] + dx * a + up[0] * h, s.origin[1] + dy * a + up[1] * h)
               for a in (eps, max(s.advance - eps, eps * 2)) for h in (0.12 * s.size, 0.3 * s.size)]
        r = pymupdf.Rect(min(p.x for p in pts), min(p.y for p in pts),
                         max(p.x for p in pts), max(p.y for p in pts))
        page.add_redact_annot(r * derot, fill=False, cross_out=False)
        if unicodedata.category((s.text.rstrip() or " ")[-1]) == "Mn":  # a final mark has no width: it sits on the very end
            m = pymupdf.Point(s.origin) + pymupdf.Point(s.dir) * (s.advance - 0.15) + pymupdf.Point(up) * 0.2 * s.size
            page.add_redact_annot(pymupdf.Rect(m.x - 0.25, m.y - 0.25, m.x + 0.25, m.y + 0.25) * derot, fill=False, cross_out=False)
    page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
                          text=pymupdf.PDF_REDACT_TEXT_REMOVE)


def replace_spans(page, ids: list[str] | None, patch: StylePatch, emb: FontEmbedder,
                  warnings: set[str], new_text: dict[str, str] | None = None) -> int:
    """Restyle and/or rewrite text. `ids=None` means every visible span on the page."""
    new_text = new_text or {}
    if any(a.type[0] == pymupdf.PDF_ANNOT_REDACT for a in page.annots() or ()):
        raise OperationError("หน้านี้มี Redaction ที่ยังไม่ apply อยู่ กรุณาจัดการก่อนแก้ไขข้อความ")
    with C.objects_detached(page):
        every = _spans(page)
        by_id = {s.id: s for s in every}
        if ids is None:
            targets = [s for s in every if not s.hidden]
        else:
            if missing := [i for i in ids if i not in by_id]:
                raise OperationError("ข้อความที่เลือกเปลี่ยนไปแล้ว กรุณาเลือกใหม่", missing=missing)
            targets = [by_id[i] for i in ids]
        if not targets:
            return 0
        _remove(page, targets)

    lib, m, body = get_library(), C.view_to_pdf(page), []
    chosen = {s.id for s in targets}
    lines: dict[str, list[Span]] = {}
    for s in every:
        lines.setdefault(s.line, []).append(s)
    faces = set()
    for group in lines.values():
        push = 0.0  # how far earlier growth on this line has shifted later spans
        for i, s in enumerate(group):
            if s.id not in chosen:
                push = 0.0
                continue
            text = new_text.get(s.id, s.text)
            if not text:
                continue
            size = patch.size or s.size
            bold = s.bold if patch.bold is None else patch.bold
            italic = s.italic if patch.italic is None else patch.italic
            font = lib.resolve(patch.family or s.font, bold, italic)
            warnings.update(font.warnings)
            runs = shape(text, font, size, patch.letter_spacing, warnings)
            width = sum(r.width for r in runs)
            dx, dy = s.dir
            nxt = group[i + 1] if i + 1 < len(group) else None
            if nxt:
                room = (nxt.origin[0] - s.origin[0]) * dx + (nxt.origin[1] - s.origin[1]) * dy
                fixed = nxt.id not in chosen or room - s.advance > 1.2 * s.size  # table cell / column
            else:
                edge = page.rect.width if dx > 0.9 else page.rect.height
                pos = s.origin[0] if dx > 0.9 else s.origin[1] if dy > 0.9 else edge - s.origin[1]
                room, fixed = max(s.advance, edge - pos - 18), True
            room -= push
            scale = 1.0
            if fixed and width > room > 0 and patch.fit:
                scale = room / width
                if scale < 0.5:
                    scale = 0.5
                    warnings.add("บางข้อความยาวเกินพื้นที่เดิมมาก อาจซ้อนกับข้อความข้างเคียง")
            ox = s.origin[0] + patch.dx + dx * push
            oy = s.origin[1] + patch.dy + dy * push
            color = patch.color or s.color
            ops = [f"q {C.mat_str(pymupdf.Matrix(dx, dy, -dy, dx, ox, oy) * m)} cm "
                   f"{C.rgb(color)} rg {C.rgb(color)} RG\n".encode()]
            x = 0.0
            for r in runs:
                ops.append(run_operators(r, emb, size, x, 0, scale, invisible=s.hidden))
                x += r.width * scale
                faces.add(r.font.face)
            if patch.underline:
                ops.append(f"0 {size * 0.1:.3f} {x:.3f} {max(size * 0.05, 0.4):.3f} re f\n".encode())
            body.append(b"".join(ops) + b"Q\n")
            if nxt and not fixed:
                push = max(0.0, push + width - ((nxt.origin[0] - s.origin[0]) * dx
                                                + (nxt.origin[1] - s.origin[1]) * dy))
            else:
                push = 0.0
    for f in faces:
        e = emb.get(f)
        C.add_resource(page, "Font", e.name, e.xref)
    if body:
        C.append_base(page, b"".join(body))
    return len(targets)


def search(doc, query: str, limit: int = 500) -> list[dict]:
    """Case-insensitive search that is tolerant of Thai encoding variants."""
    needle, hits = normalize_thai(query).casefold(), []
    if not needle.strip():
        return hits
    for page in doc:
        for b in page.get_text("rawdict", flags=_FLAGS)["blocks"]:
            for l in b.get("lines", ()):
                chars = [c for s in l["spans"] for c in s["chars"]]
                text, owner = "", []
                raw = "".join(c["c"] for c in chars)
                norm = normalize_thai(raw)
                if len(norm) == len(raw):
                    text, owner = norm.casefold(), list(range(len(raw)))
                else:  # map by position; exact enough to highlight
                    text = norm.casefold()
                    owner = [min(round(i * len(raw) / len(norm)), len(raw) - 1) for i in range(len(norm))]
                i = text.find(needle)
                while i >= 0 and len(owner) >= i + len(needle):
                    r = pymupdf.Rect()
                    for k in range(owner[i], owner[i + len(needle) - 1] + 1):
                        r |= pymupdf.Rect(chars[k]["bbox"])
                    hits.append({"page": page.number + 1, "bbox": tuple(r * page.rotation_matrix),
                                 "context": norm[max(0, i - 25):i + len(needle) + 35]})
                    if len(hits) >= limit:
                        return hits
                    i = text.find(needle, i + len(needle))
    return hits


def is_picture(page, share: float = 0.6) -> bool:
    """One image covers most of the page, as in a scan: there may be words in it that are not text."""
    return any(abs(pymupdf.Rect(i["bbox"]) * page.rotation_matrix & page.rect) > share * abs(page.rect)
               for i in page.get_image_info())


def page_text(page) -> str:
    return normalize_thai(page.get_text("text", sort=False))

