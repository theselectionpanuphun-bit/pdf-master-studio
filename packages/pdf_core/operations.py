"""Operation registry: the single definition of every edit, used by API, preview, jobs and batch."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Literal

import pymupdf
from pydantic import BaseModel, Field, ValidationError

from shared.exceptions import OperationError

from . import objects as O
from . import pages as P
from .document import open_pdf, page_indices
from .objects import Box, TextStyle
from .shaping import FontEmbedder
from .text import StylePatch, replace_spans


@dataclass
class Context:
    """What an operation may use besides the document."""
    load_asset: Callable[[str], str] | None = None  # asset id -> local file path
    on_progress: Callable[[int, int], None] | None = None
    ocr_lines: Callable[[int], dict | None] | None = None  # 1-based page -> stored OCR result
    title: str = ""
    warnings: set[str] = field(default_factory=set)
    result: dict[str, Any] = field(default_factory=dict)
    emb: FontEmbedder | None = None

    def progress(self, done: int, total: int) -> None:
        if self.on_progress:
            self.on_progress(done, total)

    def asset(self, asset_id: str) -> str:
        if not self.load_asset:
            raise OperationError("การทำงานนี้ต้องใช้ไฟล์แนบ")
        return self.load_asset(asset_id)


@dataclass(frozen=True)
class Operation:
    name: str
    title: str
    params: type[BaseModel]
    func: Callable[[pymupdf.Document, Any, Context], None]
    heavy: bool = False  # always runs as a background job when not a preview
    keeps_ocr: bool = False  # page geometry unchanged: stored OCR results stay valid
    mutates: bool = True  # False: analysis only, produces no new revision


REGISTRY: dict[str, Operation] = {}


def operation(name: str, title: str, params: type[BaseModel], **kw):
    def deco(fn):
        REGISTRY[name] = Operation(name, title, params, fn, **kw)
        return fn
    return deco


def parse(op: str, params: dict) -> tuple[Operation, BaseModel]:
    if op not in REGISTRY:
        raise OperationError(f"ไม่รู้จักคำสั่ง '{op}'")
    try:
        return REGISTRY[op], REGISTRY[op].params(**params)
    except ValidationError as e:
        msg = "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()[:5])
        raise OperationError(f"พารามิเตอร์ไม่ถูกต้อง — {msg}") from e


def run(doc: pymupdf.Document, op: str, params: dict, ctx: Context) -> None:
    o, p = parse(op, params)
    ctx.emb = FontEmbedder(doc)
    o.func(doc, p, ctx)
    ctx.emb.finish()


def each(doc, pages, ctx: Context):
    idx = page_indices(doc, pages)
    for n, i in enumerate(idx):
        ctx.progress(n, len(idx))
        yield doc[i]
    ctx.progress(len(idx), len(idx))


class Pages(BaseModel):
    pages: list[int] | None = None  # None = every page


# --- native text ----------------------------------------------------------------

class EditText(BaseModel):
    page: int
    edits: dict[str, str]  # span id -> new text ("" deletes)
    style: StylePatch = StylePatch()


@operation("edit_text", "แก้ไขข้อความ", EditText)
def _edit_text(doc, p: EditText, ctx):
    page = doc[page_indices(doc, [p.page])[0]]
    replace_spans(page, list(p.edits), p.style, ctx.emb, ctx.warnings, p.edits)


class RestyleText(Pages):
    page: int | None = None
    span_ids: list[str] | None = None  # with `page`: only these spans
    style: StylePatch


@operation("restyle_text", "เปลี่ยนรูปแบบข้อความ", RestyleText)
def _restyle(doc, p: RestyleText, ctx):
    n = 0
    if p.span_ids is not None:
        if p.page is None:
            raise OperationError("ต้องระบุหน้าของข้อความที่เลือก")
        n = replace_spans(doc[page_indices(doc, [p.page])[0]], p.span_ids, p.style, ctx.emb, ctx.warnings)
    else:
        for page in each(doc, p.pages, ctx):
            n += replace_spans(page, None, p.style, ctx.emb, ctx.warnings)
            for o in O.list_objects(page):
                if o["type"] == "text":
                    patch = p.style.model_dump(include={"family", "size", "color", "bold", "italic", "underline"},
                                               exclude_none=True)
                    O.update_object(page, o["id"], ctx.emb, ctx.warnings, style=patch)
                    n += 1
    if not n:
        raise OperationError("ไม่พบข้อความที่แก้ไขได้ หากเป็นเอกสารสแกนต้องทำ OCR ก่อน")
    ctx.result["changed"] = n


# --- objects ----------------------------------------------------------------------

class AddText(BaseModel):
    page: int
    text: str = Field(min_length=1, max_length=100_000)
    box: Box
    style: TextStyle = TextStyle()


@operation("add_text", "เพิ่มข้อความ", AddText, keeps_ocr=True)
def _add_text(doc, p: AddText, ctx):
    page = doc[page_indices(doc, [p.page])[0]]
    ctx.result["object_id"] = O.add_text(page, p.text, p.box, p.style, ctx.emb, ctx.warnings)


class AddImage(Pages):
    asset_id: str
    box: Box | None = None
    opacity: float = Field(1, ge=0, le=1)


@operation("add_image", "เพิ่มรูปภาพ", AddImage, keeps_ocr=True)
def _add_image(doc, p: AddImage, ctx):
    with open(ctx.asset(p.asset_id), "rb") as f:
        data = f.read()
    xref = None
    for page in each(doc, p.pages, ctx):
        ctx.result["object_id"] = O.add_image(page, data, p.box, p.opacity, image_xref=xref)
        if xref is None:
            xref = O._image_ref(page, O._find(page, ctx.result["object_id"]))


class UpdateObject(BaseModel):
    page: int
    id: str
    box: Box | None = None
    text: str | None = None
    style: dict | None = None
    opacity: float | None = Field(None, ge=0, le=1)
    crop: list[float] | None = Field(None, min_length=4, max_length=4)


@operation("update_object", "แก้ไขวัตถุ", UpdateObject, keeps_ocr=True)
def _update_object(doc, p: UpdateObject, ctx):
    if p.crop and (min(p.crop) < 0 or p.crop[0] + p.crop[2] > 0.95 or p.crop[1] + p.crop[3] > 0.95):
        raise OperationError("ค่าการ Crop ภาพไม่ถูกต้อง")
    O.update_object(doc[page_indices(doc, [p.page])[0]], p.id, ctx.emb, ctx.warnings, box=p.box,
                    text=p.text, style=p.style, opacity=p.opacity, crop=p.crop)


class ObjectRef(BaseModel):
    page: int
    id: str


@operation("delete_object", "ลบวัตถุ", ObjectRef, keeps_ocr=True)
def _delete_object(doc, p: ObjectRef, ctx):
    O.delete_object(doc[page_indices(doc, [p.page])[0]], p.id)


class ReorderObject(ObjectRef):
    to: Literal["front", "back", "forward", "backward"]


@operation("reorder_object", "จัดลำดับชั้น", ReorderObject, keeps_ocr=True)
def _reorder(doc, p: ReorderObject, ctx):
    O.reorder_object(doc[page_indices(doc, [p.page])[0]], p.id, p.to)


class PasteObject(ObjectRef):
    to_page: int
    dx: float = 12
    dy: float = 12


@operation("paste_object", "วางวัตถุ", PasteObject, keeps_ocr=True)
def _paste(doc, p: PasteObject, ctx):
    a, b = page_indices(doc, [p.page])[0], page_indices(doc, [p.to_page])[0]
    ctx.result["object_id"] = O.copy_object(doc[a], p.id, doc[b], p.dx, p.dy, ctx.emb, ctx.warnings)


# --- pages --------------------------------------------------------------------------

class InsertBlank(BaseModel):
    before: int = Field(ge=1)
    count: int = Field(1, ge=1, le=500)
    size: Literal["same", "A3", "A4", "A5", "Letter", "Legal", "Custom"] = "same"
    width: float | None = Field(None, gt=10, le=14400)
    height: float | None = Field(None, gt=10, le=14400)
    landscape: bool = False


@operation("insert_blank", "แทรกหน้าว่าง", InsertBlank)
def _insert_blank(doc, p: InsertBlank, ctx):
    at = min(p.before - 1, doc.page_count)
    if p.size == "same":
        r = doc[min(at, doc.page_count - 1)].rect
        w, h = r.width, r.height
    else:
        w, h = P.size_for(p.size, p.width, p.height, p.landscape)
    for _ in range(p.count):
        doc.new_page(at, width=w, height=h)


@operation("delete_pages", "ลบหน้า", Pages)
def _delete_pages(doc, p: Pages, ctx):
    P.delete(doc, p.pages)


@operation("duplicate_pages", "ทำสำเนาหน้า", Pages)
def _duplicate(doc, p: Pages, ctx):
    P.duplicate(doc, p.pages)


@operation("extract_pages", "แยกหน้า", Pages)
def _extract(doc, p: Pages, ctx):
    doc.select(page_indices(doc, p.pages))


class RotatePages(Pages):
    angle: Literal[90, 180, 270, -90]


@operation("rotate_pages", "หมุนหน้า", RotatePages)
def _rotate(doc, p: RotatePages, ctx):
    for page in each(doc, p.pages, ctx):
        page.set_rotation((page.rotation + p.angle) % 360)


class MovePages(BaseModel):
    pages: list[int]
    before: int = Field(ge=1)


@operation("move_pages", "ย้ายหน้า", MovePages)
def _move(doc, p: MovePages, ctx):
    P.move(doc, p.pages, p.before)


class InsertDocument(BaseModel):
    asset_id: str
    before: int = Field(ge=1)
    source_pages: list[int] | None = None
    password: str | None = None


@operation("insert_document", "รวม/แทรก PDF", InsertDocument)
def _insert_document(doc, p: InsertDocument, ctx):
    src = open_pdf(ctx.asset(p.asset_id), p.password)
    at = min(p.before - 1, doc.page_count)
    if p.source_pages:
        src.select(page_indices(src, p.source_pages))
    doc.insert_pdf(src, start_at=at)


class ReplacePage(BaseModel):
    page: int
    asset_id: str
    source_page: int = 1
    password: str | None = None


@operation("replace_page", "แทนที่หน้า", ReplacePage)
def _replace_page(doc, p: ReplacePage, ctx):
    i = page_indices(doc, [p.page])[0]
    src = open_pdf(ctx.asset(p.asset_id), p.password)
    s = page_indices(src, [p.source_page])[0]
    doc.insert_pdf(src, from_page=s, to_page=s, start_at=i + 1)
    doc.delete_page(i)


class ResizePages(Pages):
    size: Literal["A3", "A4", "A5", "Letter", "Legal", "Custom"] = "A4"
    width: float | None = Field(None, gt=10, le=14400)
    height: float | None = Field(None, gt=10, le=14400)
    orientation: Literal["auto", "portrait", "landscape"] = "auto"
    scale_content: bool = True


@operation("resize_pages", "ปรับขนาดหน้า", ResizePages)
def _resize(doc, p: ResizePages, ctx):
    for page in each(doc, p.pages, ctx):
        land = p.orientation == "landscape" or (p.orientation == "auto" and page.rect.width > page.rect.height)
        P.resize(page, *P.size_for(p.size, p.width, p.height, land), p.scale_content)


class RotateFine(Pages):
    angle: float = Field(ge=-45, le=45)


@operation("rotate_fine", "หมุนละเอียด", RotateFine)
def _rotate_fine(doc, p: RotateFine, ctx):
    for page in each(doc, p.pages, ctx):
        P.rotate_fine(page, p.angle)


class Crop(Pages):
    top: float = 0
    right: float = 0
    bottom: float = 0
    left: float = 0
    permanent: bool = False


@operation("crop", "Crop หน้า", Crop)
def _crop(doc, p: Crop, ctx):
    for page in each(doc, p.pages, ctx):
        w, h = page.rect.width, page.rect.height
        P.crop(page, pymupdf.Rect(p.left, p.top, w - p.right, h - p.bottom), p.permanent)


@operation("reset_crop", "คืนค่า Crop", Pages)
def _reset_crop(doc, p: Pages, ctx):
    for page in each(doc, p.pages, ctx):
        P.reset_crop(page)


SMALL = TextStyle(size=12, padding=0)


class PageNumbers(Pages):
    format: str = Field("{n}", max_length=200)
    position: P.POSITIONS = "bottom-center"
    start: int = 1
    margin: float = Field(24, ge=0, le=300)
    style: TextStyle = SMALL
    replace: bool = True


@operation("page_numbers", "ใส่เลขหน้า", PageNumbers, keeps_ocr=True)
def _page_numbers(doc, p: PageNumbers, ctx):
    total = len(page_indices(doc, p.pages)) + p.start - 1
    for k, page in enumerate(each(doc, p.pages, ctx)):
        if p.replace:
            O.remove_group(page, "page-number")
        P.stamp_text(page, P.fill_template(p.format, p.start + k, total, ctx.title), p.position, p.style,
                     p.margin, ctx.emb, ctx.warnings, "page-number")


class HeaderFooter(Pages):
    header_left: str = ""
    header_center: str = ""
    header_right: str = ""
    footer_left: str = ""
    footer_center: str = ""
    footer_right: str = ""
    margin: float = Field(24, ge=0, le=300)
    style: TextStyle = SMALL


@operation("header_footer", "Header / Footer", HeaderFooter, keeps_ocr=True)
def _header_footer(doc, p: HeaderFooter, ctx):
    for page in each(doc, p.pages, ctx):
        O.remove_group(page, "header-footer")
        for v, name in (("top", "header"), ("bottom", "footer")):
            for h in ("left", "center", "right"):
                t = P.fill_template(getattr(p, f"{name}_{h}"), page.number + 1, doc.page_count, ctx.title)
                P.stamp_text(page, t, f"{v}-{h}", p.style, p.margin, ctx.emb, ctx.warnings, "header-footer")


class RemoveGroup(Pages):
    group: Literal["page-number", "header-footer", "watermark"]


@operation("remove_group", "ลบ Header/Footer/เลขหน้า/ลายน้ำ", RemoveGroup, keeps_ocr=True)
def _remove_group(doc, p: RemoveGroup, ctx):
    if not sum(O.remove_group(page, p.group) for page in each(doc, p.pages, ctx)):
        raise OperationError("ไม่พบรายการที่จะลบ")


class Watermark(Pages):
    text: str = Field(min_length=1, max_length=300)
    angle: float = -45
    style: TextStyle = TextStyle(size=60, color="#888888", opacity=0.3, bold=True)


@operation("watermark", "ลายน้ำข้อความ", Watermark, keeps_ocr=True)
def _watermark(doc, p: Watermark, ctx):
    for page in each(doc, p.pages, ctx):
        O.remove_group(page, "watermark")
        _, w, h = O.text_ops(page, ctx.emb, p.text, p.style, None, ctx.warnings)
        k = min(1.0, 0.95 * (page.rect.width ** 2 + page.rect.height ** 2) ** 0.5 / w)
        st = p.style.model_copy(update={"size": p.style.size * k})
        w, h = w * k + 1, h * k
        O.add_text(page, p.text, Box(x=(page.rect.width - w) / 2, y=(page.rect.height - h) / 2, w=w, h=h,
                                     rotation=p.angle), st, ctx.emb, ctx.warnings, group="watermark")


class Metadata(BaseModel):
    title: str | None = None
    author: str | None = None
    subject: str | None = None
    keywords: str | None = None


@operation("set_metadata", "แก้ไข Metadata", Metadata, keeps_ocr=True)
def _set_metadata(doc, p: Metadata, ctx):
    doc.set_metadata({**{k: v for k, v in doc.metadata.items() if k not in ("format", "encryption")},
                      **p.model_dump(exclude_none=True)})
