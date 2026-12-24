"""Export to PDF variants, images, text and DOCX."""
from __future__ import annotations

import datetime as dt
import io
import re
import zipfile
from pathlib import Path
from typing import Callable, Literal

import pikepdf
import pymupdf
from PIL import Image, ImageCms
from pydantic import BaseModel, Field

from shared.exceptions import OperationError

from . import content as C
from .document import page_indices, save_pdf
from .fonts import base_family_key, get_library
from .objects import flatten_objects
from .rendering import pixmap
from .shaping import normalize_thai
from .text import native_spans, page_text

Progress = Callable[[int, int], None]
OcrLookup = Callable[[int], dict | None]


class ExportParams(BaseModel):
    format: Literal["pdf", "flattened", "raster_pdf", "pdfa", "png", "jpg", "txt", "docx", "xlsx"] = "pdf"
    pages: list[int] | None = None
    dpi: Literal[72, 96, 150, 300, 600] = 300
    quality: int = Field(85, ge=10, le=100)
    compress: Literal["none", "light", "medium", "strong"] = "none"
    borderless: bool = True  # xlsx: also tables recognised only by aligned text
    password: str | None = Field(None, min_length=1, max_length=120)


COMPRESS = {"light": (300, 85), "medium": (150, 75), "strong": (110, 55)}
EXT = {"png": "png", "jpg": "jpg", "txt": "txt", "docx": "docx", "xlsx": "xlsx"}


def export(doc: pymupdf.Document, p: ExportParams, out_dir: Path, stem: str, *, ocr: OcrLookup | None = None,
           progress: Progress = lambda a, b: None, warnings: set[str] | None = None) -> Path:
    """Write one file (a zip for several images) and return its path. `doc` may be modified."""
    warnings = warnings if warnings is not None else set()
    if p.password and p.format in ("pdfa", *EXT):
        raise OperationError("รูปแบบนี้ไม่รองรับการตั้งรหัสผ่าน")
    idx = page_indices(doc, p.pages)
    if p.format in ("png", "jpg"):
        return _images(doc, idx, p, out_dir, stem, progress)
    if p.format == "txt":
        out = out_dir / f"{stem}.txt"
        parts = []
        for n, i in enumerate(idx):
            progress(n, len(idx))
            parts.append(text_of(doc[i], ocr))
        if not any(t.strip() for t in parts):
            raise OperationError("ไม่พบข้อความในเอกสาร หากเป็นเอกสารสแกนต้องทำ OCR ก่อน")
        out.write_text("\n\f\n".join(parts), "utf-8-sig")
        return out
    if p.format == "docx":
        return _docx(doc, idx, out_dir / f"{stem}.docx", ocr, progress, warnings)

    if p.format == "xlsx":
        from .tables import write_xlsx

        return write_xlsx(doc, idx, out_dir / f"{stem}.xlsx", ocr, p.borderless, progress, warnings)

    if len(idx) != doc.page_count:
        doc.select(idx)
    if p.format == "raster_pdf":
        doc = _rasterize(doc, p.dpi, p.quality, progress)
    elif p.format in ("flattened", "pdfa"):
        for page in doc:
            flatten_objects(page)
        doc.bake()
    if p.compress != "none" and p.format != "raster_pdf":
        dpi, q = COMPRESS[p.compress]
        doc.rewrite_images(dpi_threshold=dpi + 10, dpi_target=dpi, quality=q)
    out = out_dir / f"{stem}.pdf"
    enc = {}
    if p.password:
        enc = dict(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw=p.password, owner_pw=p.password,
                   permissions=-1)
    save_pdf(doc, out, compact=True, **enc)
    if p.format == "pdfa":
        _pdfa(out)
        warnings.add("สร้างตามข้อกำหนด PDF/A-2b แล้ว แต่ยังไม่ได้ตรวจรับรองด้วยเครื่องมืออิสระ (veraPDF)")
    return out


def _images(doc, idx, p, out_dir, stem, progress) -> Path:
    def data(i) -> bytes:
        pm = pixmap(doc[i], p.dpi)
        im = Image.frombytes("RGB", (pm.width, pm.height), pm.samples)
        b = io.BytesIO()
        if p.format == "png":
            im.save(b, "PNG", dpi=(p.dpi, p.dpi))
        else:
            im.save(b, "JPEG", quality=p.quality, dpi=(p.dpi, p.dpi), subsampling=0 if p.quality >= 90 else 2)
        return b.getvalue()

    if len(idx) == 1:
        out = out_dir / f"{stem}.{p.format}"
        out.write_bytes(data(idx[0]))
        return out
    out = out_dir / f"{stem}.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:
        for n, i in enumerate(idx):
            progress(n, len(idx))
            z.writestr(f"{stem}_{i + 1:04d}.{p.format}", data(i))
    return out


def _rasterize(doc, dpi, quality, progress) -> pymupdf.Document:
    new = pymupdf.open()
    for n, page in enumerate(doc):
        progress(n, doc.page_count)
        pm = pixmap(page, dpi)
        q = new.new_page(width=page.rect.width, height=page.rect.height)
        q.insert_image(q.rect, stream=pm.tobytes("jpeg", jpg_quality=quality))
    new.set_metadata({k: v for k, v in doc.metadata.items() if k not in ("format", "encryption")})
    return new


def text_of(page, ocr: OcrLookup | None) -> str:
    """Real text if there is any, otherwise the stored OCR result."""
    t = page_text(page)
    if not any(not s.hidden for s in native_spans(page)) and ocr and (r := ocr(page.number + 1)):
        out, prev = [], None
        for l in r["lines"]:
            if prev not in (None, l["block"]):
                out.append("")
            out.append(l["text"])
            prev = l["block"]
        return "\n".join(out)
    return t


# --- PDF/A-2b ----------------------------------------------------------------------

def _pdfa(path: Path) -> None:
    pdf = pikepdf.open(path, allow_overwriting_input=True)
    N, problems = pikepdf.Name, set()
    root = pdf.Root
    for k in ("/OpenAction", "/AA", "/AcroForm"):
        if k in root:
            del root[k]
    if "/Names" in root:
        for k in ("/JavaScript", "/EmbeddedFiles"):
            if k in root.Names:
                del root.Names[k]
    for obj in pdf.objects:
        if not isinstance(obj, (pikepdf.Dictionary, pikepdf.Stream)):
            continue
        t = obj.get("/Type")
        if t == N.Font and obj.get("/Subtype") not in (N.Type0, N.Type3):
            fd = obj.get("/FontDescriptor")
            if fd is None or not any(k in fd for k in ("/FontFile", "/FontFile2", "/FontFile3")):
                problems.add(f"ฟอนต์ไม่ได้ฝัง: {str(obj.get('/BaseFont', '?')).lstrip('/')}")
        if obj.get("/Subtype") == N.Image:
            if "/Interpolate" in obj:
                obj.Interpolate = False
            if obj.get("/ColorSpace") == N.DeviceCMYK:
                problems.add("มีภาพระบบสี CMYK")
        for k in ("/AA", "/TR", "/JS"):
            if k in obj:
                del obj[k]
        if obj.get("/S") in (N.JavaScript, N.Launch, N.Sound, N.Movie):
            obj.S = N("/URI")
            obj.URI = pikepdf.String("")
        if t == N.Annot:
            obj.F = (int(obj.get("/F", 0)) | 4) & ~(1 | 2 | 32 | 256)
    for page in pdf.pages:
        for op in pikepdf.parse_content_stream(page, "k K"):
            if str(op.operator) in ("k", "K"):
                problems.add("มีสีระบบ CMYK")
                break
    if problems:
        pdf.close()
        path.unlink(missing_ok=True)
        raise OperationError("แปลงเป็น PDF/A ไม่ได้: " + ", ".join(sorted(problems))
                             + " — ใช้คำสั่งปรับฟอนต์ทั้งเอกสารก่อน หรือส่งออกเป็น PDF แบบภาพ")
    icc = pdf.make_stream(ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes())
    icc.N = 3
    root.OutputIntents = pikepdf.Array([pdf.make_indirect(pikepdf.Dictionary(
        Type=N.OutputIntent, S=N.GTS_PDFA1, OutputConditionIdentifier="sRGB", Info="sRGB IEC61966-2.1",
        DestOutputProfile=icc))])
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    info = {k: str(pdf.docinfo[k]) for k in ("/Title", "/Author", "/Subject", "/Keywords") if k in pdf.docinfo}
    for k in list(pdf.docinfo.keys()):
        del pdf.docinfo[k]
    with pdf.open_metadata(set_pikepdf_as_editor=False, update_docinfo=True) as m:
        for k in list(m.keys()):
            del m[k]
        m["pdfaid:part"], m["pdfaid:conformance"] = "2", "B"
        m["xmp:CreateDate"] = m["xmp:ModifyDate"] = now.isoformat()
        m["xmp:CreatorTool"] = m["pdf:Producer"] = "PDF MASTER STUDIO"
        if info.get("/Title"):
            m["dc:title"] = info["/Title"]
        if info.get("/Author"):
            m["dc:creator"] = [info["/Author"]]
        if info.get("/Subject"):
            m["dc:description"] = info["/Subject"]
        if info.get("/Keywords"):
            m["pdf:Keywords"] = info["/Keywords"]
    pdf.save(path, min_version="1.7", object_stream_mode=pikepdf.ObjectStreamMode.generate)
    pdf.close()


# --- DOCX ---------------------------------------------------------------------------

def _docx(doc, idx, out: Path, ocr, progress, warnings) -> Path:
    from docx import Document
    from docx.enum.text import WD_BREAK
    from docx.shared import Pt, RGBColor

    d = Document()
    sec, first = d.sections[0], doc[idx[0]].rect
    sec.page_width, sec.page_height = Pt(first.width), Pt(first.height)
    sec.left_margin = sec.right_margin = Pt(56)
    sec.top_margin = sec.bottom_margin = Pt(50)
    body = first.width - 112

    def run(par, text, family=None, size=None, color=None, bold=False, italic=False):
        r = par.add_run("".join(c for c in text if c >= " " or c in "\n\t"))
        fam = family or "TH Sarabun New"
        rpr = r._r.get_or_add_rPr()
        r.font.name = fam
        for a in ("w:cs", "w:eastAsia", "w:hAnsi"):
            rpr.rFonts.set(_qn(a), fam)
        for tag, on in (("w:b", bold), ("w:bCs", bold), ("w:i", italic), ("w:iCs", italic)):
            if on:
                rpr.append(_el(tag))
        if size:
            r.font.size = Pt(round(size * 2) / 2)
            rpr.append(_el("w:szCs", str(round(size * 2))))  # Thai uses the complex-script size
        if color and color != "#000000":
            r.font.color.rgb = RGBColor.from_string(color[1:].upper())
        if re.search(r"[\u0e00-\u0e7f]", text):
            rpr.append(_el("w:cs"))

    def table(rows):
        rows = [r for r in rows if r]
        if not rows:
            return
        t = d.add_table(len(rows), max(map(len, rows)))
        t.style = "Table Grid"
        for i, r in enumerate(rows):
            for j, c in enumerate(r):
                par = t.cell(i, j).paragraphs[0]
                run(par, normalize_thai(c or "").strip(), size=14)
        d.add_paragraph()

    any_text = False
    for n, i in enumerate(idx):
        progress(n, len(idx))
        page = doc[i]
        visible = [s for s in native_spans(page) if not s.hidden]
        r = ocr(i + 1) if ocr and not visible else None
        items: list[tuple[float, Callable[[], None]]] = []
        if r:
            boxes = [t["bbox"] for t in r["tables"]]
            for t in r["tables"]:
                items.append((t["bbox"][1], lambda t=t: table(t["rows"])))
            groups: dict = {}
            for l in r["lines"]:
                if not _inside(l["bbox"], boxes):
                    groups.setdefault((l["block"], l["par"]), []).append(l)
            for g in groups.values():
                items.append((g[0]["bbox"][1], lambda g=g: [run(d.add_paragraph(), l["text"], size=16) for l in g]))
        else:
            C.split_contents(page)
            boxes = []
            if page.rotation == 0:
                for t in page.find_tables(use_layout=False).tables:
                    if t.row_count > 1 and t.col_count > 1:
                        boxes.append(t.bbox)
                        items.append((t.bbox[1], lambda rows=t.extract(): table(rows)))
            spans = [s for s in _all_visible(page) if not _inside(s.bbox, boxes)]
            for line in _merge_lines(spans):
                items.append((line[0].bbox[1], lambda ln=line: _para(d, ln, run, first.width)))
            for im in page.get_image_info(xrefs=True):
                box = pymupdf.Rect(im["bbox"]) * page.rotation_matrix
                if im["xref"] and abs(box) < 0.9 * abs(page.rect) and box.width > 8 and box.height > 8:
                    png = page.get_pixmap(clip=box, dpi=200).tobytes("png")
                    items.append((box.y0, lambda png=png, w=min(box.width, body): d.add_picture(
                        io.BytesIO(png), width=Pt(w))))
        if items:
            any_text = True
        else:
            warnings.add(f"หน้า {i + 1}: ไม่มีข้อความ (ถ้าเป็นหน้าสแกนให้ทำ OCR ก่อน)")
        for _, fn in sorted(items, key=lambda x: x[0]):
            fn()
        if n < len(idx) - 1:
            d.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
    if not any_text:
        raise OperationError("ไม่พบข้อความในเอกสาร หากเป็นเอกสารสแกนต้องทำ OCR ก่อน")
    d.save(str(out))
    return out


def _qn(tag):
    from docx.oxml.ns import qn
    return qn(tag)


def _el(tag, val: str | None = None):
    from docx.oxml import OxmlElement
    e = OxmlElement(tag)
    if val is not None:
        e.set(_qn("w:val"), val)
    return e


def _inside(b, boxes) -> bool:
    cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
    return any(x[0] <= cx <= x[2] and x[1] <= cy <= x[3] for x in boxes)


def _all_visible(page):
    from .text import _spans
    return [s for s in _spans(page) if not s.hidden]


def _merge_lines(spans) -> list[list]:
    lines: list[list] = []
    for s in sorted(spans, key=lambda s: (round(s.origin[1], 1), s.origin[0])):
        if lines and abs(lines[-1][0].origin[1] - s.origin[1]) < 0.35 * s.size:
            lines[-1].append(s)
        else:
            lines.append([s])
    return [sorted(l, key=lambda s: s.origin[0]) for l in lines]


def _para(d, line, run, page_w) -> None:
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt

    par = d.add_paragraph()
    par.paragraph_format.space_after = Pt(0)
    x0, x1 = line[0].bbox[0], line[-1].bbox[2]
    if abs((x0 + x1) / 2 - page_w / 2) < 8 and x0 > 90:
        par.alignment = WD_ALIGN_PARAGRAPH.CENTER
    elif x0 > 64:
        par.paragraph_format.left_indent = Pt(min(x0 - 56, page_w / 2))
    lib, prev = get_library(), None
    for s in line:
        gap = s.bbox[0] - prev.bbox[2] if prev else 0
        text = ("\t" if gap > 2 * s.size else " " if gap > 0.2 * s.size and not prev.text.endswith(" ") else "") + s.text
        res = lib.resolve(s.font)
        fam = res.face.family if not res.substituted else s.font.split("+")[-1].split("-")[0]
        run(par, text, fam or base_family_key(s.font), s.size, s.color, s.bold, s.italic)
        prev = s
