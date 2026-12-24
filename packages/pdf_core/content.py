"""Low-level page content access: coordinate systems, resources, and PMS object streams.

*View space* = points, y down, origin at the top-left of the page as displayed (after
/Rotate and CropBox). All public APIs use view space.
"""
from __future__ import annotations

import json
import re
from contextlib import contextmanager

import pymupdf

OBJ_KEY, WRAP_KEY, OCR_KEY = "PMSObject", "PMSWrap", "PMSOcr"


def _box(page, key: str) -> list[float] | None:
    doc, node = page.parent, page.xref
    for _ in range(50):
        t, v = doc.xref_get_key(node, key)
        if t == "xref":
            v, t = doc.xref_object(int(v.split()[0])), "array"
        if t == "array":
            n = [float(x) for x in re.findall(r"[-+]?\d*\.?\d+", v)][:4]
            return [min(n[0], n[2]), min(n[1], n[3]), max(n[0], n[2]), max(n[1], n[3])]
        t, v = doc.xref_get_key(node, "Parent")
        if t != "xref":
            return None
        node = int(v.split()[0])
    return None


def visible_box(page) -> list[float]:
    """CropBox clipped to MediaBox, in raw PDF user space [x0, y0, x1, y1]."""
    m = _box(page, "MediaBox") or [0, 0, 612, 792]
    c = _box(page, "CropBox") or m
    r = [max(m[0], c[0]), max(m[1], c[1]), min(m[2], c[2]), min(m[3], c[3])]
    return r if r[2] > r[0] and r[3] > r[1] else m


def view_to_pdf(page: pymupdf.Page) -> pymupdf.Matrix:
    # page.transformation_matrix loses the CropBox offset on rotated pages, so build it here
    x0, _, _, y1 = visible_box(page)
    return page.derotation_matrix * pymupdf.Matrix(1, 0, 0, -1, x0, y1)


def mat_str(m) -> str:
    return " ".join(f"{v:.6f}".rstrip("0").rstrip(".") or "0" for v in m)


def rgb(color: str) -> str:
    c = color.lstrip("#")
    return " ".join(f"{int(c[i:i + 2], 16) / 255:.4g}" for i in (0, 2, 4))


# --- resources -------------------------------------------------------------

def _descend(doc, owner: int, path: str, key: str) -> tuple[int, str] | None:
    t, v = doc.xref_get_key(owner, f"{path}/{key}" if path else key)
    if t == "xref":
        return int(v.split()[0]), ""
    if t == "dict":
        return owner, f"{path}/{key}" if path else key
    return None


def add_resource(page: pymupdf.Page, category: str, name: str, xref: int) -> None:
    doc = page.parent
    loc = _descend(doc, page.xref, "", "Resources")
    if not loc:  # inherited from the page tree, or absent
        node, value = page.xref, "<<>>"
        for _ in range(50):
            t, v = doc.xref_get_key(node, "Parent")
            if t != "xref":
                break
            node = int(v.split()[0])
            t, v = doc.xref_get_key(node, "Resources")
            if t != "null":
                value = v
                break
        doc.xref_set_key(page.xref, "Resources", value)
        loc = _descend(doc, page.xref, "", "Resources")
    owner, path = loc
    cat = _descend(doc, owner, path, category)
    if not cat:
        doc.xref_set_key(owner, f"{path}/{category}" if path else category, "<<>>")
        cat = _descend(doc, owner, path, category)
    owner, path = cat
    doc.xref_set_key(owner, f"{path}/{name}" if path else name, f"{xref} 0 R")


def get_resource(page, category: str, name: str) -> int | None:
    doc = page.parent
    loc = _descend(doc, page.xref, "", "Resources")
    cat = loc and _descend(doc, *loc, category)
    if not cat:
        return None
    t, v = doc.xref_get_key(cat[0], f"{cat[1]}/{name}" if cat[1] else name)
    return int(v.split()[0]) if t == "xref" else None


def new_stream(doc, data: bytes, extra: str = "") -> int:
    x = doc.get_new_xref()
    doc.update_object(x, f"<<{extra}>>")
    doc.update_stream(x, data)
    return x


# --- content stream lists ----------------------------------------------------

def _raw_contents(page) -> list[int]:
    t, v = page.parent.xref_get_key(page.xref, "Contents")
    if t == "xref":
        x = int(v.split()[0])
        if page.parent.xref_is_stream(x):
            return [x]
        v = page.parent.xref_object(x)  # indirect array
    return [int(n) for n in re.findall(r"(\d+)\s+0\s+R", v)] if t != "null" else []


def _has(doc, xref: int, key: str) -> bool:
    return doc.xref_get_key(xref, key)[0] != "null"


def split_contents(page) -> tuple[list[int], list[int]]:
    """(base content streams without our q/Q wrappers, PMS object streams in z-order)."""
    doc, base, objs = page.parent, [], []
    for x in _raw_contents(page):
        if _has(doc, x, OBJ_KEY):
            objs.append(x)
        elif not _has(doc, x, WRAP_KEY):
            base.append(x)
    return base, objs


def set_contents(page, base: list[int], objs: list[int]) -> None:
    """Base content is isolated with q/Q so its graphics state cannot leak into objects."""
    doc = page.parent
    ids = list(base)
    if base and objs:
        ids = [new_stream(doc, b"q\n", f"/{WRAP_KEY} true"), *base,
               new_stream(doc, b"\nQ\n", f"/{WRAP_KEY} true")]
    ids += objs
    doc.xref_set_key(page.xref, "Contents", "[" + " ".join(f"{i} 0 R" for i in ids) + "]")


@contextmanager
def objects_detached(page):
    """Expose only the original page content (needed before MuPDF rewrites the stream)."""
    _, objs = split_contents(page)
    used = {}
    if objs:
        kinds = {b"F": "Font", b"I": "XObject", b"G": "ExtGState"}
        for x in objs:
            for name, k in re.findall(rb"/(PMS([FIG])\d+)\b", page.parent.xref_stream(x)):
                key = (kinds[k], name.decode())
                used[key] = get_resource(page, *key)
        set_contents(page, split_contents(page)[0], [])
    try:
        yield
    finally:
        if objs:
            set_contents(page, split_contents(page)[0], objs)
            for (cat, name), x in used.items():  # MuPDF prunes resources it saw as unused
                if x and get_resource(page, cat, name) is None:
                    add_resource(page, cat, name, x)


def append_base(page, data: bytes, extra: str = "") -> None:
    """Append drawing (already in PDF user space) to the page's own content."""
    doc = page.parent
    base, objs = split_contents(page)
    if base:
        base = [new_stream(doc, b"q\n"), *base, new_stream(doc, b"\nQ\n")]
    set_contents(page, [*base, new_stream(doc, data, extra)], objs)


def transform_content(page, m: pymupdf.Matrix, clip: list[float] | None = None) -> None:
    """Apply a PDF-space matrix to everything on the page, losslessly."""
    doc = page.parent
    base, objs = split_contents(page)
    if base:
        cl = f"{clip[0]:g} {clip[1]:g} {clip[2] - clip[0]:g} {clip[3] - clip[1]:g} re W n\n" if clip else ""
        base = [new_stream(doc, f"q {mat_str(m)} cm\n{cl}".encode()), *base, new_stream(doc, b"\nQ\n")]
    set_contents(page, base, objs)
    for x in objs:
        meta = read_meta(doc, x)
        meta["m"] = list(pymupdf.Matrix(*meta["m"]) * m)
        write_object_stream(doc, x, meta, object_body(doc, x))


def transform_annots(page, m: pymupdf.Matrix) -> None:
    """Move annotations, links and form fields along with the content."""
    from .annotations import transform

    transform(page, m)


def set_annot_rect(doc, xref: int, r) -> None:
    doc.xref_set_key(xref, "Rect", "[" + " ".join(f"{v:.3f}" for v in r) + "]")


def set_box(page, key: str, box: list[float]) -> None:
    page.parent.xref_set_key(page.xref, key, "[" + " ".join(f"{v:.3f}" for v in box) + "]")


# --- PMS objects ---------------------------------------------------------------

def read_meta(doc, xref: int) -> dict:
    t, v = doc.xref_get_key(xref, OBJ_KEY)
    raw = v if t == "string" else ""
    return json.loads(bytes.fromhex(raw).decode("utf-8"))


def object_body(doc, xref: int) -> bytes:
    data = doc.xref_stream(xref)
    return data[data.index(b"%B\n") + 3:data.rindex(b"%E\n")]


def write_object_stream(doc, xref: int, meta: dict, body: bytes) -> None:
    """`meta['m']` maps the object's own view space to PDF space."""
    doc.update_stream(xref, f"q {mat_str(meta['m'])} cm\n%B\n".encode() + body + b"%E\nQ\n")
    # hex text inside a literal string: safe in any PDF writer, no escaping needed
    raw = json.dumps(meta, ensure_ascii=False).encode("utf-8").hex()
    doc.xref_set_key(xref, OBJ_KEY, f"({raw})")
