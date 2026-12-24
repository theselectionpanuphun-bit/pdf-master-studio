"""Editable text boxes and images that live inside the PDF page itself."""
from __future__ import annotations

import io
import math
import re
import uuid
from typing import Literal

import pymupdf
from PIL import Image, ImageOps
from pydantic import BaseModel, Field

from shared.exceptions import NotFound, OperationError

from . import content as C
from .fonts import get_library
from .shaping import FontEmbedder, metrics, run_operators, wrap

HEX = r"^#[0-9a-fA-F]{6}$"


class TextStyle(BaseModel):
    family: str = "TH Sarabun New"
    size: float = Field(16, gt=0, le=1000)
    color: str = Field("#000000", pattern=HEX)
    bold: bool = False
    italic: bool = False
    underline: bool = False
    align: Literal["left", "center", "right"] = "left"
    line_spacing: float = Field(1.0, ge=0.5, le=5)
    letter_spacing: float = Field(0, ge=-5, le=50)
    background: str | None = Field(None, pattern=HEX)
    border_color: str | None = Field(None, pattern=HEX)
    border_width: float = Field(1, ge=0, le=20)
    padding: float = Field(2, ge=0, le=100)
    opacity: float = Field(1, ge=0, le=1)


class Box(BaseModel):
    """View-space rectangle rotated clockwise by `rotation` degrees about its centre."""
    x: float
    y: float
    w: float = Field(gt=0)
    h: float = Field(gt=0)
    rotation: float = 0


def _box_matrix(b: Box) -> pymupdf.Matrix:
    """Local (0,0)-(w,h) y-down coordinates -> view space."""
    a = math.radians(b.rotation)
    c, s = math.cos(a), math.sin(a)
    m = pymupdf.Matrix(1, 0, 0, 1, -b.w / 2, -b.h / 2) * pymupdf.Matrix(c, s, -s, c, 0, 0)
    return m * pymupdf.Matrix(1, 0, 0, 1, b.x + b.w / 2, b.y + b.h / 2)


def _opacity(page, value: float) -> str:
    if value >= 1:
        return ""
    doc, x = page.parent, page.parent.get_new_xref()
    doc.update_object(x, f"<</Type/ExtGState/ca {value:g}/CA {value:g}>>")
    C.add_resource(page, "ExtGState", f"PMSG{x}", x)
    return f"/PMSG{x} gs\n"


def text_ops(page, emb: FontEmbedder, text: str, st: TextStyle, width: float | None,
             warnings: set[str]) -> tuple[bytes, float, float]:
    """Operators for wrapped text in local coordinates; returns (ops, width, height)."""
    font = get_library().resolve(st.family, st.bold, st.italic)
    warnings.update(font.warnings)
    asc, desc = metrics(font.face)
    inner = width - 2 * st.padding if width else None
    lines = wrap(text, font, st.size, st.letter_spacing, max(inner, 1) if inner is not None else None, warnings)
    lh = (asc + desc) * st.size * st.line_spacing
    widths = [sum(r.width for r in ln) for ln in lines]
    inner = inner if inner is not None else max(widths, default=0)
    out = [f"{C.rgb(st.color)} rg {C.rgb(st.color)} RG\n".encode()]
    for i, (ln, w) in enumerate(zip(lines, widths)):
        x = st.padding + {"left": 0, "center": (inner - w) / 2, "right": inner - w}[st.align]
        y = st.padding + i * lh + asc * st.size
        if st.underline and w:
            t = max(st.size * 0.05, 0.4)
            out.append(f"{x:.3f} {y + st.size * 0.1:.3f} {w:.3f} {t:.3f} re f\n".encode())
        for r in ln:
            out.append(run_operators(r, emb, st.size, x, y))
            x += r.width
    for r in {r.font.face for ln in lines for r in ln}:
        e = emb.get(r)
        C.add_resource(page, "Font", e.name, e.xref)
    height = 2 * st.padding + ((len(lines) - 1) * lh + (asc + desc) * st.size if lines else 0)
    return b"".join(out), inner + 2 * st.padding, height


def _text_body(page, emb, meta, warnings) -> bytes:
    st, b = TextStyle(**meta["style"]), Box(**meta["box"])
    ops, _, h = text_ops(page, emb, meta["text"], st, b.w, warnings)
    if h > b.h:  # grow downward, keeping the top-left corner fixed under rotation
        grown = b.model_copy(update={"h": h})
        p0, p1 = pymupdf.Point(0, 0) * _box_matrix(b), pymupdf.Point(0, 0) * _box_matrix(grown)
        b = grown.model_copy(update={"x": b.x + p0.x - p1.x, "y": b.y + p0.y - p1.y})
        meta["box"] = b.model_dump()
    pre = _opacity(page, st.opacity)
    if st.background:
        pre += f"{C.rgb(st.background)} rg 0 0 {b.w:.3f} {b.h:.3f} re f\n"
    if st.border_color and st.border_width:
        i = st.border_width / 2
        pre += (f"{C.rgb(st.border_color)} RG {st.border_width:g} w "
                f"{i:g} {i:g} {b.w - 2 * i:.3f} {b.h - 2 * i:.3f} re S\n")
    return f"q {C.mat_str(_box_matrix(b))} cm\n".encode() + pre.encode() + ops + b"Q\n"


def _image_body(page, meta) -> bytes:
    b, x = Box(**meta["box"]), meta["image_xref"]
    l, t, r, bt = meta.get("crop") or (0, 0, 0, 0)  # fractions trimmed from each side
    vw, vh = max(1 - l - r, 0.01), max(1 - t - bt, 0.01)
    iw, ih = b.w / vw, b.h / vh
    C.add_resource(page, "XObject", f"PMSI{x}", x)
    return (f"q {C.mat_str(_box_matrix(b))} cm\n{_opacity(page, meta.get('opacity', 1))}"
            f"0 0 {b.w:.3f} {b.h:.3f} re W n\n"
            f"{iw:.4f} 0 0 {-ih:.4f} {-l * iw:.4f} {ih - t * ih:.4f} cm /PMSI{x} Do\nQ\n").encode()


def _embed_image(doc, data: bytes) -> tuple[int, int, int]:
    try:
        im = Image.open(io.BytesIO(data))
        if im.format not in ("JPEG", "PNG", "BMP", "WEBP"):
            raise OperationError("รองรับเฉพาะ JPG, PNG, BMP และ WEBP")
        im.load()
    except OperationError:
        raise
    except Exception as e:
        raise OperationError("ไฟล์รูปภาพไม่ถูกต้องหรือเสียหาย") from e
    fmt, upright = im.format, ImageOps.exif_transpose(im)
    keep_jpeg = fmt == "JPEG" and im.mode in ("RGB", "L") and not im.getexif().get(0x0112, 1) > 1
    im, smask = upright, ""
    if im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info:
        im = im.convert("RGBA")
        alpha = im.getchannel("A")
        if alpha.getextrema()[0] < 255:
            sx = C.new_stream(doc, alpha.tobytes(), (
                f"/Type/XObject/Subtype/Image/Width {im.width}/Height {im.height}"
                "/ColorSpace/DeviceGray/BitsPerComponent 8"))
            smask = f"/SMask {sx} 0 R"
    if im.mode != "L":
        im = im.convert("RGB")
    cs = "DeviceGray" if im.mode == "L" else "DeviceRGB"
    head = (f"/Type/XObject/Subtype/Image/Width {im.width}/Height {im.height}"
            f"/ColorSpace/{cs}/BitsPerComponent 8{smask}")
    x = doc.get_new_xref()
    if keep_jpeg:  # keep the original compressed bytes: no quality loss
        doc.update_object(x, f"<<{head}/Filter/DCTDecode>>")
        doc.update_stream(x, data, compress=False)
        doc.xref_set_key(x, "Filter", "/DCTDecode")
    else:
        doc.update_object(x, f"<<{head}>>")
        doc.update_stream(x, im.tobytes())
    return x, im.width, im.height


def _add(page, meta: dict, body: bytes) -> str:
    base, objs = C.split_contents(page)
    x = C.new_stream(page.parent, b"")
    C.write_object_stream(page.parent, x, meta, body)
    C.set_contents(page, base, [*objs, x])
    return meta["id"]


def add_text(page, text: str, box: Box | None, style: TextStyle, emb: FontEmbedder,
             warnings: set[str], group: str = "", at: tuple[float, float] | None = None) -> str:
    if box is None:
        _, w, h = text_ops(page, emb, text, style, None, warnings)
        box = Box(x=at[0], y=at[1], w=w + 0.5, h=h)
    meta = {"id": uuid.uuid4().hex, "type": "text", "group": group, "text": text,
            "style": style.model_dump(), "box": box.model_dump(), "m": list(C.view_to_pdf(page))}
    return _add(page, meta, _text_body(page, emb, meta, warnings))


def add_image(page, data: bytes, box: Box | None, opacity: float = 1, group: str = "",
              at: tuple[float, float] | None = None, image_xref: int | None = None) -> str:
    doc = page.parent
    if image_xref is None:
        image_xref, iw, ih = _embed_image(doc, data)
    else:
        iw, ih = (int(doc.xref_get_key(image_xref, k)[1]) for k in ("Width", "Height"))
    if box is None:
        k = min(page.rect.width * 0.4 / iw, page.rect.height * 0.4 / ih, 0.75)
        w, h = iw * k, ih * k
        cx, cy = at or (page.rect.width / 2, page.rect.height / 2)
        box = Box(x=cx - w / 2, y=cy - h / 2, w=w, h=h)
    meta = {"id": uuid.uuid4().hex, "type": "image", "group": group, "image_xref": image_xref,
            "box": box.model_dump(), "opacity": opacity, "crop": [0, 0, 0, 0],
            "m": list(C.view_to_pdf(page))}
    return _add(page, meta, _image_body(page, meta))


def _to_current(page, meta: dict) -> dict:
    """Re-express an object's box in the page's present view space."""
    m = pymupdf.Matrix(*meta["m"]) * ~C.view_to_pdf(page)
    b = Box(**meta["box"])
    scale = math.hypot(m.a, m.b)
    if abs(scale - 1) < 1e-4 and abs(m.b) < 1e-5 and abs(m.e) < 1e-3 and abs(m.f) < 1e-3:
        return meta
    c = pymupdf.Point(b.x + b.w / 2, b.y + b.h / 2) * m
    out = {**meta, "box": Box(x=c.x - b.w * scale / 2, y=c.y - b.h * scale / 2, w=b.w * scale,
                              h=b.h * scale,
                              rotation=(b.rotation + math.degrees(math.atan2(m.b, m.a))) % 360).model_dump(),
           "m": list(C.view_to_pdf(page))}
    if meta["type"] == "text" and abs(scale - 1) > 1e-4:
        st = dict(meta["style"])
        for k in ("size", "letter_spacing", "padding", "border_width"):
            st[k] *= scale
        out["style"] = st
    return out


def _image_ref(page, stream_xref: int) -> int:
    """Image xref by resource name: xrefs are renumbered on save, resource names are not."""
    name = re.search(rb"/(PMSI\d+) Do", C.object_body(page.parent, stream_xref)).group(1).decode()
    if x := C.get_resource(page, "XObject", name):
        return x
    raise OperationError("ไม่พบข้อมูลภาพของวัตถุนี้")


def list_objects(page) -> list[dict]:
    out = []
    for z, x in enumerate(C.split_contents(page)[1]):
        meta = _to_current(page, C.read_meta(page.parent, x))
        out.append({k: v for k, v in meta.items() if k not in ("m", "image_xref")} | {"z": z})
    return out


def _find(page, oid: str) -> int:
    for x in C.split_contents(page)[1]:
        if C.read_meta(page.parent, x)["id"] == oid:
            return x
    raise NotFound("ไม่พบวัตถุบนหน้านี้ (อาจถูกลบหรือย้ายแล้ว)")


def update_object(page, oid: str, emb: FontEmbedder, warnings: set[str], *, box: Box | None = None,
                  text: str | None = None, style: dict | None = None, opacity: float | None = None,
                  crop: list[float] | None = None) -> None:
    x = _find(page, oid)
    meta = _to_current(page, C.read_meta(page.parent, x))
    if box:
        meta["box"] = box.model_dump()
    if meta["type"] == "text":
        if text is not None:
            meta["text"] = text
        if style:
            meta["style"] = TextStyle(**{**meta["style"], **style}).model_dump()
        body = _text_body(page, emb, meta, warnings)
    else:
        if opacity is not None:
            meta["opacity"] = opacity
        if crop is not None:
            meta["crop"] = crop
        meta["image_xref"] = _image_ref(page, x)
        body = _image_body(page, meta)
    C.write_object_stream(page.parent, x, meta, body)


def delete_object(page, oid: str) -> None:
    x = _find(page, oid)
    base, objs = C.split_contents(page)
    C.set_contents(page, base, [o for o in objs if o != x])


def reorder_object(page, oid: str, to: Literal["front", "back", "forward", "backward"]) -> None:
    x = _find(page, oid)
    base, objs = C.split_contents(page)
    i = objs.index(x)
    objs.pop(i)
    j = {"front": len(objs), "back": 0, "forward": min(i + 1, len(objs)), "backward": max(i - 1, 0)}[to]
    objs.insert(j, x)
    C.set_contents(page, base, objs)


def copy_object(src_page, oid: str, dst_page, dx: float, dy: float, emb, warnings) -> str:
    x = _find(src_page, oid)
    meta = _to_current(src_page, C.read_meta(src_page.parent, x))
    b = Box(**meta["box"])
    b = b.model_copy(update={"x": b.x + dx, "y": b.y + dy})
    if meta["type"] == "text":
        return add_text(dst_page, meta["text"], b, TextStyle(**meta["style"]), emb, warnings)
    nid = add_image(dst_page, b"", b, meta["opacity"], image_xref=_image_ref(src_page, x))
    if any(meta["crop"]):
        update_object(dst_page, nid, emb, warnings, crop=meta["crop"])
    return nid


def remove_group(page, group: str) -> int:
    base, objs = C.split_contents(page)
    keep = [x for x in objs if C.read_meta(page.parent, x).get("group") != group]
    if len(keep) != len(objs):
        C.set_contents(page, base, keep)
    return len(objs) - len(keep)


def flatten_objects(page) -> None:
    """Make objects ordinary page content (no longer individually editable)."""
    doc = page.parent
    base, objs = C.split_contents(page)
    if not objs:
        return
    C.set_contents(page, base, objs)
    for x in C._raw_contents(page):
        for k in (C.OBJ_KEY, C.WRAP_KEY):
            if C._has(doc, x, k):
                doc.xref_set_key(x, k, "null")
