"""AcroForm fields: listing, filling (with correct Thai) and removal."""
from __future__ import annotations

import re

import pymupdf
from pydantic import BaseModel, Field

from shared.exceptions import NotFound, OperationError

from . import content as C
from .fonts import get_library
from .objects import TextStyle
from .operations import operation
from .shaping import metrics, run_operators, wrap

W = pymupdf
KINDS = {W.PDF_WIDGET_TYPE_TEXT: "text", W.PDF_WIDGET_TYPE_CHECKBOX: "check", W.PDF_WIDGET_TYPE_RADIOBUTTON: "radio",
         W.PDF_WIDGET_TYPE_COMBOBOX: "combo", W.PDF_WIDGET_TYPE_LISTBOX: "list", W.PDF_WIDGET_TYPE_SIGNATURE: "signature",
         W.PDF_WIDGET_TYPE_BUTTON: "button"}
READONLY, REQUIRED, MULTILINE, PASSWORD, COMB, EDIT = 1, 2, 1 << 12, 1 << 13, 1 << 24, 1 << 18


def _get(doc, xref: int, key: str):
    """Field attributes may be inherited from the parent field."""
    for _ in range(32):
        t, v = doc.xref_get_key(xref, key)
        if t != "null":
            return t, v, xref
        t, v = doc.xref_get_key(xref, "Parent")
        if t != "xref":
            return "null", "null", 0
        xref = int(v.split()[0])
    return "null", "null", 0


def _states(doc, xref: int) -> list[str]:
    """Names of the "on" appearances of a check box or radio button."""
    t, v = doc.xref_get_key(xref, "AP/N")
    if t == "xref":
        x = int(v.split()[0])
        keys = doc.xref_get_keys(x) if not doc.xref_is_stream(x) else ()
    else:
        keys = re.findall(r"/((?:[^\s/<>\[\]()])+)\s*(?=\d+\s+\d+\s+R)", v) if t == "dict" else ()
    return [_unname(k) for k in keys if k != "Off"]


def _unname(s: str) -> str:
    return re.sub(r"#([0-9A-Fa-f]{2})", lambda m: chr(int(m.group(1), 16)), s.lstrip("/"))


def _name(s: str) -> str:
    return "/" + "".join(c if c.isalnum() and c.isascii() or c in "_-.+" else "".join(f"#{b:02X}" for b in c.encode("latin-1", "replace"))
                         for c in s)


def _text(s: str) -> str:
    return "<FEFF" + s.encode("utf-16-be").hex().upper() + ">"


def _owner(doc, xref: int) -> int:
    """The field object that carries the value (a widget may be just one of its appearances)."""
    while doc.xref_get_key(xref, "T")[0] == "null":
        t, v = doc.xref_get_key(xref, "Parent")
        if t != "xref":
            break
        xref = int(v.split()[0])
    return xref


def _options(doc, xref: int) -> list[tuple[str, str]]:
    """(export value, label) pairs of a choice field."""
    x = _get(doc, xref, "Opt")[2]
    if not x:
        return []
    import pikepdf

    t, v = doc.xref_get_key(x, "Opt")
    raw = doc.xref_object(int(v.split()[0])) if t == "xref" else v
    try:
        items = pikepdf.Object.parse(raw.encode("latin-1", "replace"))
    except Exception:
        return []
    out = []
    for o in items:
        if isinstance(o, pikepdf.Array) and len(o) > 1:
            out.append((str(o[0]), str(o[1])))
        elif not isinstance(o, pikepdf.Array):
            out.append((str(o), str(o)))
    return out


def fields(page) -> list[dict]:
    """Form fields of a page in view space. `name` identifies a field; several boxes can share one."""
    doc, out = page.parent, []
    for w in page.widgets() or ():
        kind = KINDS.get(w.field_type)
        if not kind or kind == "button":
            continue
        fl, r = int(w.field_flags or 0), w.rect * page.rotation_matrix
        f = {"name": w.field_name or "", "label": w.field_label or "", "type": kind, "bbox": [round(v, 2) for v in r],
             "readonly": bool(fl & READONLY), "required": bool(fl & REQUIRED)}
        if kind == "text":
            f |= {"value": w.field_value or "", "multiline": bool(fl & MULTILINE), "max_len": w.text_maxlen or 0,
                  "secret": bool(fl & PASSWORD)}
        elif kind in ("combo", "list"):
            v = w.field_value
            f |= {"value": (v[0] if v else "") if isinstance(v, (list, tuple)) else v or "",
                  "options": [{"value": a, "label": b} for a, b in _options(doc, w.xref)],
                  "editable": bool(fl & EDIT)}
        elif kind in ("check", "radio"):
            on = (_states(doc, w.xref) or ["Yes"])[0]
            now = doc.xref_get_key(w.xref, "AS")
            f |= {"on": on, "checked": now[0] == "name" and _unname(now[1]) == on}
        out.append(f)
    return out


class FillForm(BaseModel):
    values: dict[str, str | bool] = Field(min_length=1, max_length=5000)  # field name -> text, choice, or on-state


@operation("fill_form", "กรอกแบบฟอร์ม", FillForm, keeps_ocr=True)
def _fill(doc, p: FillForm, ctx):
    todo, found = dict(p.values), set()
    if doc.xref_get_key(doc.pdf_catalog(), "AcroForm")[0] == "null":
        raise OperationError("เอกสารนี้ไม่มีช่องแบบฟอร์ม")
    for i in range(doc.page_count):
        page = doc[i]
        for w in list(page.widgets() or ()):
            if w.field_name not in todo:
                continue
            found.add(w.field_name)
            _set(doc, page, w, todo[w.field_name], ctx)
    if missing := set(todo) - found:
        raise NotFound("ไม่พบช่องแบบฟอร์ม: " + ", ".join(sorted(missing)[:5]))
    _form_key(doc, "XFA", "null", ctx)
    _form_key(doc, "NeedAppearances", "false", None)
    ctx.result["filled"] = len(found)


def _form_key(doc, key: str, value: str, ctx) -> None:
    t, v = doc.xref_get_key(doc.pdf_catalog(), "AcroForm")
    owner, path = (int(v.split()[0]), key) if t == "xref" else (doc.pdf_catalog(), f"AcroForm/{key}")
    if doc.xref_get_key(owner, path)[0] != "null":
        doc.xref_set_key(owner, path, value)
        if ctx:
            ctx.warnings.add("แบบฟอร์มนี้มีข้อมูลแบบ XFA ด้วย ระบบใช้ช่องแบบฟอร์มมาตรฐานแทน ควรตรวจผลก่อนส่งต่อ")


def _set(doc, page, w, value, ctx) -> None:
    kind, fl = KINDS.get(w.field_type), int(w.field_flags or 0)
    if kind not in ("text", "check", "radio", "combo", "list"):
        raise OperationError(f"ช่อง '{w.field_name}' กรอกด้วยวิธีนี้ไม่ได้")
    if fl & READONLY:
        raise OperationError(f"ช่อง '{w.field_name}' ถูกตั้งให้อ่านอย่างเดียว")
    owner = _owner(doc, w.xref)
    if kind in ("check", "radio"):
        states = _states(doc, w.xref)
        if not states:  # the form never drew its tick: let MuPDF make one
            w.field_value = True
            w.update()
            states = _states(doc, w.xref) or ["Yes"]
        on = states[0]
        is_on = value is True or (isinstance(value, str) and value == on)
        doc.xref_set_key(w.xref, "AS", _name(on) if is_on else "/Off")
        if is_on or value in (False, "", "Off"):
            doc.xref_set_key(owner, "V", _name(on) if is_on else "/Off")
        return
    text = str(value) if value is not False else ""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if kind == "text":
        if not fl & MULTILINE:
            text = text.replace("\n", " ")
        if w.text_maxlen and len(text) > w.text_maxlen:
            raise OperationError(f"ช่อง '{w.field_name}' ใส่ได้ไม่เกิน {w.text_maxlen} ตัวอักษร")
        shown = "*" * len(text) if fl & PASSWORD else text
    else:
        opts = _options(doc, w.xref)
        label = dict(opts).get(text)
        if label is None and text and not (kind == "combo" and fl & EDIT):
            raise OperationError(f"ช่อง '{w.field_name}' ไม่มีตัวเลือก '{text}'")
        shown = label if label is not None else text
        doc.xref_set_key(owner, "I", "null")
    doc.xref_set_key(owner, "V", _text(text))
    if owner != w.xref and doc.xref_get_key(w.xref, "V")[0] != "null":
        doc.xref_set_key(w.xref, "V", "null")
    if owner != w.xref or doc.xref_get_key(owner, "RV")[0] != "null":
        doc.xref_set_key(owner, "RV", "null")
    _appearance(doc, w, shown, kind, fl, ctx)


def _da(doc, xref: int) -> tuple[str, float, str]:
    """(font, size or 0 for automatic, colour) from the default appearance string."""
    da = _get(doc, xref, "DA")[1]
    if da == "null":
        t, v = doc.xref_get_key(doc.pdf_catalog(), "AcroForm")
        da = doc.xref_get_key(int(v.split()[0]), "DA")[1] if t == "xref" else doc.xref_get_key(doc.pdf_catalog(), "AcroForm/DA")[1]
    m = re.search(r"/(\S+)\s+([\d.]+)\s+Tf", da)
    font, size = (_unname(m.group(1)), float(m.group(2))) if m else ("Helv", 0.0)
    color = "#000000"
    if c := re.search(r"([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+rg", da):
        color = "#" + "".join(f"{round(min(float(v), 1) * 255):02x}" for v in c.groups())
    elif c := re.search(r"([\d.]+)\s+g\b", da):
        color = "#" + f"{round(min(float(c.group(1)), 1) * 255):02x}" * 3
    return font, size, color


def _appearance(doc, w, text: str, kind: str, fl: int, ctx) -> None:
    """Draw the value ourselves: viewers' built-in form fonts have no Thai."""
    rect = [float(v) for v in re.findall(r"[-+]?\d*\.?\d+", doc.xref_get_key(w.xref, "Rect")[1])[:4]]
    width, height = abs(rect[2] - rect[0]), abs(rect[3] - rect[1])
    t, v = doc.xref_get_key(w.xref, "MK/R")
    turn = int(float(v)) % 360 if t in ("int", "real") else 0
    if turn in (90, 270):
        width, height = height, width
    font, size, color = _da(doc, w.xref)
    thai = bool(re.search(r"[\u0e00-\u0e7f]", text))
    fam = "Times New Roman" if re.match(r"(?i)ti|times", font) else "Courier New" if re.match(r"(?i)co", font) else "Arial"
    face = get_library().resolve("TH Sarabun New" if thai else fam, "bold" in font.lower() or font.endswith("Bo"), False)
    ctx.warnings.update(face.warnings)
    asc, desc = metrics(face.face)
    multi = kind == "text" and bool(fl & MULTILINE)
    bw = w.border_width if w.border_color and w.border_width and w.border_width > 0 else 0
    pad = max(2.0, 2 * bw)
    inner = max(width - 2 * pad, 1)
    scale = 1.3 if thai else 1.0  # Sarabun is drawn small for its point size
    lines = wrap(text, face, 1, 0, None, set()) if text else []
    if size:
        size *= scale
    elif multi:
        size = 12.0 * scale
        while size > 5 and text:
            if len(wrap(text, face, size, 0, inner, set())) * (asc + desc) * size <= height - 2 * bw:
                break
            size -= 0.5
    else:
        natural = max((sum(r.width for r in ln) for ln in lines), default=0) or 1
        size = max(4.0, min((height - 2 * bw) / (asc + desc), inner / natural, 14 * scale if height < 40 else 40))
    lh = (asc + desc) * size
    if not multi and lh > height:  # a fixed size too tall for its box would be cut off
        size, lh = size * height / lh, height
    cells = w.text_maxlen if kind == "text" and fl & COMB and w.text_maxlen else 0
    body = [f"{C.rgb(color)} rg {C.rgb(color)} RG\n".encode()]
    align = {"1": "center", "2": "right"}.get(_get(doc, w.xref, "Q")[1], "left")
    if cells:
        cw, y = width / cells, (height - lh) / 2 + asc * size
        for k, ch in enumerate(text):
            for r in (r for ln in wrap(ch, face, size, 0, None, ctx.warnings) for r in ln):
                body.append(run_operators(r, ctx.emb, size, k * cw + (cw - r.width) / 2, y))
    else:
        rows = wrap(text, face, size, 0, inner if multi else None, ctx.warnings) if text else []
        top = pad if multi or kind == "list" else (height - lh) / 2
        for k, ln in enumerate(rows):
            wd = sum(r.width for r in ln)
            x = pad + {"left": 0, "center": (inner - wd) / 2, "right": inner - wd}[align]
            for r in ln:
                body.append(run_operators(r, ctx.emb, size, x, top + k * lh + asc * size))
                x += r.width
    fonts = {e.name: e.xref for e in ctx.emb.fonts.values()}
    used = b"".join(body)
    res = "".join(f"/{n} {x} 0 R" for n, x in fonts.items() if f"/{n} ".encode() in used)
    deco = ""
    if w.fill_color:
        deco += f"{' '.join(f'{c:.4g}' for c in _rgb(w.fill_color))} rg 0 0 {width:.3f} {height:.3f} re f\n"
    if bw:
        deco += (f"{' '.join(f'{c:.4g}' for c in _rgb(w.border_color))} RG {bw:g} w {bw / 2:g} {bw / 2:g} "
                 f"{width - bw:.3f} {height - bw:.3f} re S\n")
    m = {0: (1, 0, 0, 1, 0, 0), 90: (0, 1, -1, 0, height, 0), 180: (-1, 0, 0, -1, width, height),
         270: (0, -1, 1, 0, 0, width)}[turn]
    data = (f"q {deco}Q /Tx BMC q {bw:g} {bw:g} {width - 2 * bw:.3f} {height - 2 * bw:.3f} re W n 1 0 0 -1 0 {height:.3f} cm\n"
            .encode() + used + b"Q EMC\n")
    x = C.new_stream(doc, data, (f"/Type/XObject/Subtype/Form/BBox[0 0 {width:.3f} {height:.3f}]"
                                 f"/Matrix[{C.mat_str(m)}]/Resources<</Font<<{res}>>>>"))
    doc.xref_set_key(w.xref, "AP", f"<</N {x} 0 R>>")


def _rgb(c) -> tuple:
    c = tuple(c)
    if len(c) == 1:
        return c * 3
    if len(c) == 4:
        return tuple((1 - v) * (1 - c[3]) for v in c[:3])
    return c


@operation("flatten_form", "รวมแบบฟอร์มเข้ากับหน้า", type("NoParams", (BaseModel,), {}), keeps_ocr=True)
def _flatten(doc, p, ctx):
    if not doc.is_form_pdf:
        raise OperationError("เอกสารนี้ไม่มีช่องแบบฟอร์ม")
    doc.bake(annots=False, widgets=True)


def remove_widgets(doc, page, xrefs: list[int]) -> None:
    """Delete widgets together with their stored values, also from the form's field tree."""
    gone = set(xrefs)
    for x in xrefs:
        owner = _owner(doc, x)
        for o in {x, owner}:  # the value may be shown by boxes on other pages too; it is secret everywhere
            for k in ("V", "DV", "RV", "AP", "TU", "I"):
                if doc.xref_get_key(o, k)[0] != "null":
                    doc.xref_set_key(o, k, "null")
    for i in range(doc.page_count):  # sibling boxes of the same field would still draw the old value
        for w in list(doc[i].widgets() or ()):
            if w.xref not in gone and any(_owner(doc, w.xref) == _owner(doc, x) for x in xrefs):
                if doc.xref_get_key(w.xref, "AP")[0] != "null":
                    doc.xref_set_key(w.xref, "AP", "null")
    _drop_refs(doc, page.xref, "Annots", gone)
    cat = doc.pdf_catalog()
    t, v = doc.xref_get_key(cat, "AcroForm")
    if t == "xref":
        _drop_refs(doc, int(v.split()[0]), "Fields", gone)
    elif t == "dict":
        _drop_refs(doc, cat, "AcroForm/Fields", gone)
    for x in gone:
        t, v = doc.xref_get_key(x, "Parent")
        if t == "xref":
            _drop_refs(doc, int(v.split()[0]), "Kids", gone)
    for x in gone:
        doc.update_object(x, "<<>>")


def _drop_refs(doc, owner: int, key: str, gone: set[int]) -> None:
    t, v = doc.xref_get_key(owner, key)
    if t == "null":
        return
    if t == "xref":
        x = int(v.split()[0])
        doc.update_object(x, _without(doc.xref_object(x), gone))
    else:
        doc.xref_set_key(owner, key, _without(v, gone))


def _without(arr: str, gone: set[int]) -> str:
    refs = [int(n) for n in re.findall(r"(\d+)\s+\d+\s+R", arr)]
    return "[" + " ".join(f"{n} 0 R" for n in refs if n not in gone) + "]"


__all__ = ["fields", "remove_widgets", "TextStyle"]
