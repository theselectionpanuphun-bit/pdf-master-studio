from __future__ import annotations

import base64
import zipfile
from pathlib import Path
from typing import Literal

import pymupdf
from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from starlette.background import BackgroundTask

from batch_engine import queue
from database.models import (Document, DocumentPage, ExportHistory, FontPreset, Job, OCRResult, Project, Revision,
                             StoredFile, User, new_id)
from doc_service import documents as D
from doc_service import maintenance, storage
from image_engine import from_images
from image_engine.detection import detect_skew
from image_engine.enhancement import PRESETS
from image_engine.operations import suggest_corners
from ocr_engine.tables import correct as correct_tables
from pdf_core import PDF_LOCK
from pdf_core import metadata as M
from pdf_core.annotations import annotations
from pdf_core.document import open_pdf
from pdf_core.export import ExportParams
from pdf_core.fonts import get_library
from pdf_core.forms import fields
from pdf_core.objects import TextStyle, list_objects
from pdf_core.operations import REGISTRY, parse
from pdf_core.redact import find as find_sensitive
from pdf_core.rendering import page_array, render_png
from pdf_core.text import native_spans, search
from shared.config import get_settings
from shared.exceptions import LimitExceeded, NotFound, OperationError, PMSError

from .auth import admin_user, current_user, get_db

router = APIRouter(tags=["documents"])
ASYNC_PAGES = 25  # edits touching more pages than this run as background jobs


def _receive(up: UploadFile, dst: Path) -> Path:
    limit, n = get_settings().max_upload_mb * 1024 * 1024, 0
    with open(dst, "wb") as f:
        while chunk := up.file.read(1 << 20):
            n += len(chunk)
            if n > limit:
                raise LimitExceeded(f"ไฟล์ใหญ่เกินกำหนด ({get_settings().max_upload_mb} MB)")
            f.write(chunk)
    if not n:
        raise PMSError("ไฟล์ว่างเปล่า")
    return dst


# --- projects & documents ----------------------------------------------------------------

class Name(BaseModel):
    name: str = Field(min_length=1, max_length=200)


@router.get("/projects")
def projects(db=Depends(get_db), u: User = Depends(current_user)):
    return [{"id": p.id, "name": p.name} for p in
            db.scalars(select(Project).where(Project.user_id == u.id).order_by(Project.name))]


@router.post("/projects")
def add_project(b: Name, db=Depends(get_db), u: User = Depends(current_user)):
    p = Project(id=new_id(), user_id=u.id, name=b.name)
    db.add(p)
    db.commit()
    return {"id": p.id, "name": p.name}


@router.delete("/projects/{pid}")
def del_project(pid: str, db=Depends(get_db), u: User = Depends(current_user)):
    """Documents in the project are kept, just ungrouped."""
    if not db.execute(delete(Project).where(Project.id == pid, Project.user_id == u.id)).rowcount:
        raise NotFound("ไม่พบโปรเจกต์")
    db.commit()
    return {"ok": True}


@router.get("/documents")
def documents(q: str = Query("", max_length=200), project_id: str | None = None, db=Depends(get_db),
              u: User = Depends(current_user)):
    st = select(Document, StoredFile.size).join(Revision, Revision.id == Document.current_revision_id).outerjoin(
        StoredFile, StoredFile.id == Revision.file_id).where(Document.user_id == u.id)
    if q:
        st = st.where(func.lower(Document.name).contains(q.lower(), autoescape=True))
    if project_id:
        st = st.where(Document.project_id == project_id)
    rows = db.execute(st.order_by(Document.updated_at.desc()).limit(500)).all()
    counts = dict(db.execute(select(DocumentPage.document_id, func.count()).where(
        DocumentPage.document_id.in_([d.id for d, _ in rows])).group_by(DocumentPage.document_id)).all())
    return [{"id": d.id, "name": d.name, "size": size or 0, "pages": counts.get(d.id, 0),
             "project_id": d.project_id, "revision_id": d.current_revision_id,
             "updated_at": d.updated_at.isoformat() + "Z"} for d, size in rows]


@router.post("/documents")
def upload(file: UploadFile = File(), password: str | None = Form(None), project_id: str | None = Form(None),
           db=Depends(get_db), u: User = Depends(current_user)):
    storage.check_quota(db, u.id)
    with storage.temp_dir() as tmp:
        d = D.create(db, u.id, _receive(file, tmp / "upload.bin"), file.filename or "document.pdf", password, project_id)
    return D.state(db, d)


# --- pictures to PDF -------------------------------------------------------------------------

def _picture(db, u, aid: str) -> StoredFile:
    f = db.scalar(select(StoredFile).where(StoredFile.id == aid, StoredFile.user_id == u.id, StoredFile.kind == "asset"))
    if not f:
        raise NotFound("ไม่พบรูป หรือรูปหมดอายุแล้ว กรุณาเลือกไฟล์ใหม่")
    return f


def keep_picture(db, u: User, p: Path, name: str) -> dict:
    """Store a checked picture until it becomes part of a document."""
    i = from_images.info(p, name)
    f = storage.adopt(db, u.id, p, "asset", name, get_settings().temp_ttl_hours)
    db.commit()
    return {"id": f.id, "name": f.name, "size": f.size, **i}


@router.post("/images")
def add_picture(file: UploadFile = File(), db=Depends(get_db), u: User = Depends(current_user)):
    storage.check_quota(db, u.id)
    name = storage.safe_name(file.filename or "image")
    with storage.temp_dir() as tmp:
        return keep_picture(db, u, _receive(file, tmp / "image.bin"), name)


@router.get("/images/{aid}/thumbnail")
def picture_thumbnail(aid: str, db=Depends(get_db), u: User = Depends(current_user)):
    return Response(from_images.thumbnail(storage.path_of(_picture(db, u, aid))), media_type="image/jpeg",
                    headers=IMMUTABLE)


@router.delete("/images/{aid}")
def drop_picture(aid: str, db=Depends(get_db), u: User = Depends(current_user)):
    storage.remove(db, _picture(db, u, aid))
    db.commit()
    return {"ok": True}


class FromImages(BaseModel):
    image_ids: list[str] = Field(min_length=1, max_length=1000)
    name: str = Field("", max_length=200)
    pages: from_images.ImagePages = from_images.ImagePages()
    project_id: str | None = None
    document_id: str | None = None  # put the pages into this document instead, before page `before`
    before: int = Field(100_000, ge=1)


@router.post("/documents/from-images")
def document_from_images(b: FromImages, db=Depends(get_db), u: User = Depends(current_user)):
    pics = [_picture(db, u, i) for i in b.image_ids]
    files = [(storage.path_of(f), f.name) for f in pics]
    if b.document_id:
        d = D.get_document(db, u.id, b.document_id)
        D._idle(db, d)
        with storage.temp_dir() as tmp:
            from_images.build(files, b.pages, tmp / "images.pdf", get_settings().max_pages)
            f = storage.adopt(db, u.id, tmp / "images.pdf", "asset", "images.pdf", 1)
            db.commit()
        try:
            D.apply(db, d, "insert_document", {"asset_id": f.id, "before": b.before})
        finally:
            storage.remove(db, f)
            db.commit()
    else:
        d = D.create_from_images(db, u.id, files, b.name, b.pages, b.project_id)
    for f in {p.id: p for p in pics}.values():  # nothing of the pictures stays outside the document
        storage.remove(db, f)
    db.commit()
    return D.state(db, d)


# --- comparing two versions or documents ----------------------------------------------------------

class Compare(BaseModel):
    a: str  # revision ids: a is the older text, b the newer
    b: str
    ignore_case: bool = False


@router.post("/compare")
def compare_documents(b: Compare, db=Depends(get_db), u: User = Depends(current_user)):
    from pdf_core.compare import compare

    ra, rb = D.get_revision(db, u.id, b.a), D.get_revision(db, u.id, b.b)
    pa, pb = D.revision_path(db, ra), D.revision_path(db, rb)
    with PDF_LOCK:
        da, dbb = open_pdf(pa), open_pdf(pb)
    try:
        r = compare(da, dbb, D.ocr_lookup(db, ra.ocr_base_id), D.ocr_lookup(db, rb.ocr_base_id), b.ignore_case)
    finally:
        with PDF_LOCK:
            da.close()
            dbb.close()

    def side(rev):
        d = db.get(Document, rev.document_id)
        return {"document_id": d.id, "revision_id": rev.id, "name": d.name, "number": rev.number, "title": rev.title,
                "current": d.current_revision_id == rev.id}
    return {**r, "a": side(ra), "b": side(rb)}


@router.get("/documents/{did}")
def document(did: str, db=Depends(get_db), u: User = Depends(current_user)):
    return D.state(db, D.get_document(db, u.id, did))


class PatchDoc(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    project_id: str | None = None  # "" removes it from its project


@router.patch("/documents/{did}")
def patch_document(did: str, b: PatchDoc, db=Depends(get_db), u: User = Depends(current_user)):
    d = D.get_document(db, u.id, did)
    if b.name:
        d.name = storage.safe_name(b.name)
    if b.project_id is not None:
        if b.project_id and not db.scalar(select(Project.id).where(Project.id == b.project_id, Project.user_id == u.id)):
            raise NotFound("ไม่พบโปรเจกต์")
        d.project_id = b.project_id or None
    db.commit()
    return D.state(db, d)


@router.delete("/documents/{did}")
def delete_document(did: str, db=Depends(get_db), u: User = Depends(current_user)):
    D.delete_document(db, D.get_document(db, u.id, did))
    return {"ok": True}


# --- viewing (addressed by immutable revision, so responses can be cached) -------------------

IMMUTABLE = {"Cache-Control": "private, max-age=86400, immutable"}


def _page(pdf: pymupdf.Document, n: int) -> pymupdf.Page:
    if not 1 <= n <= pdf.page_count:
        raise NotFound("ไม่พบหน้านี้")
    return pdf[n - 1]


def _rev_doc(db, u, rid) -> pymupdf.Document:
    return D.cached_doc(D.revision_path(db, D.get_revision(db, u.id, rid)))


@router.get("/revisions/{rid}/file")
def revision_file(rid: str, db=Depends(get_db), u: User = Depends(current_user)):
    return FileResponse(D.revision_path(db, D.get_revision(db, u.id, rid)), media_type="application/pdf",
                        headers=IMMUTABLE)


@router.get("/revisions/{rid}/pages/{n}/render")
def render(rid: str, n: int, dpi: float = Query(96, ge=10, le=300), annots: bool = True, db=Depends(get_db),
           u: User = Depends(current_user)):
    with PDF_LOCK:
        png = render_png(_page(_rev_doc(db, u, rid), n), dpi, annots)
    return Response(png, media_type="image/png", headers=IMMUTABLE)


@router.get("/revisions/{rid}/pages/{n}")
def page_detail(rid: str, n: int, db=Depends(get_db), u: User = Depends(current_user)):
    """Everything the editor overlays need for one page."""
    rev = D.get_revision(db, u.id, rid)
    path = D.revision_path(db, rev)
    with PDF_LOCK:
        pdf = open_pdf(path)  # a private copy: listing text detaches objects temporarily
        try:
            p = _page(pdf, n)
            out = {**M.page_info(p), "spans": [s.public() for s in native_spans(p)], "objects": list_objects(p),
                   "annots": annotations(p), "fields": fields(p)}
        finally:
            pdf.close()
    out["ocr"] = D.ocr_lookup(db, rev.ocr_base_id)(n)
    return out


@router.get("/revisions/{rid}/search")
def search_text(rid: str, q: str = Query(min_length=1, max_length=200), db=Depends(get_db),
                u: User = Depends(current_user)):
    with PDF_LOCK:
        return search(_rev_doc(db, u, rid), q)


@router.get("/revisions/{rid}/properties")
def properties(rid: str, db=Depends(get_db), u: User = Depends(current_user)):
    path = D.revision_path(db, D.get_revision(db, u.id, rid))
    with PDF_LOCK:
        return M.properties(D.cached_doc(path), path.stat().st_size)


@router.get("/revisions/{rid}/pages/{n}/skew")
def skew(rid: str, n: int, db=Depends(get_db), u: User = Depends(current_user)):
    with PDF_LOCK:
        a = page_array(_page(_rev_doc(db, u, rid), n), 110, gray=True)
    return detect_skew(a)


@router.get("/revisions/{rid}/pages/{n}/corners")
def corners(rid: str, n: int, db=Depends(get_db), u: User = Depends(current_user)):
    path = D.revision_path(db, D.get_revision(db, u.id, rid))
    with PDF_LOCK:
        pdf = open_pdf(path)
        try:
            return {"corners": suggest_corners(_page(pdf, n))}
        finally:
            pdf.close()


class Sensitive(BaseModel):
    kinds: list[Literal["thai_id", "phone", "email", "card"]] = []
    text: str = Field("", max_length=200)
    pages: list[int] | None = None


@router.post("/revisions/{rid}/sensitive")
def sensitive(rid: str, b: Sensitive, db=Depends(get_db), u: User = Depends(current_user)):
    """Where ID numbers, phone numbers, e-mail addresses or a given text appear. Nothing is changed or stored."""
    if not b.kinds and not b.text.strip():
        raise OperationError("เลือกชนิดข้อมูลหรือพิมพ์คำที่ต้องการค้นหา")
    rev = D.get_revision(db, u.id, rid)
    with PDF_LOCK:
        return find_sensitive(D.cached_doc(D.revision_path(db, rev)), b.kinds, b.text, D.ocr_lookup(db, rev.ocr_base_id),
                              b.pages)


@router.get("/revisions/{rid}/annotations")
def list_annotations(rid: str, db=Depends(get_db), u: User = Depends(current_user)):
    with PDF_LOCK:
        return [{"page": p.number + 1, **a} for p in _rev_doc(db, u, rid) for a in annotations(p)]


@router.get("/revisions/{rid}/fields")
def list_fields(rid: str, db=Depends(get_db), u: User = Depends(current_user)):
    with PDF_LOCK:
        return [{"page": p.number + 1, **f} for p in _rev_doc(db, u, rid) for f in fields(p)]


# --- digital signatures ------------------------------------------------------------------------

@router.get("/revisions/{rid}/signatures")
def list_signatures(rid: str, db=Depends(get_db), u: User = Depends(current_user)):
    from pdf_core.signing import signatures

    return signatures(D.revision_path(db, D.get_revision(db, u.id, rid)))


def _small(up: UploadFile, what: str, limit: int) -> bytes:
    """Read into memory only: a private key must never be written to our storage."""
    data = up.file.read(limit + 1)
    if len(data) > limit:
        raise LimitExceeded(f"{what}ใหญ่เกินไป")
    return data


@router.post("/certificates/inspect")
def inspect_certificate(file: UploadFile = File(), password: str = Form(""), _: User = Depends(current_user)):
    from pdf_core.signing import certificate

    return certificate(_small(file, "ไฟล์ใบรับรอง", 200_000), password)


class NewCertificate(BaseModel):
    name: str = Field(min_length=2, max_length=64)
    organization: str = Field("", max_length=64)
    password: str = Field(min_length=8, max_length=120)
    years: int = Field(3, ge=1, le=10)


@router.post("/certificates/self-signed")
def new_certificate(b: NewCertificate, _: User = Depends(current_user)):
    """The file goes straight to the user; no copy is kept."""
    from pdf_core.signing import self_signed

    return Response(self_signed(b.name.strip(), b.organization.strip(), b.password, b.years),
                    media_type="application/x-pkcs12", headers={"Cache-Control": "no-store"})


@router.post("/documents/{did}/sign")
def sign_document(did: str, file: UploadFile = File(), password: str = Form(""), params: str = Form("{}", max_length=4000),
                  image: UploadFile | None = File(None), db=Depends(get_db), u: User = Depends(current_user)):
    """Produce a signed copy of the current version. The certificate and its password are used once and forgotten."""
    from pydantic import ValidationError

    from pdf_core.signing import SignParams, sign

    d = D.get_document(db, u.id, did)
    D._idle(db, d)
    try:
        p = SignParams.model_validate_json(params)
    except ValidationError as e:
        raise OperationError("ค่าการลงลายเซ็นไม่ถูกต้อง") from e
    pfx = _small(file, "ไฟล์ใบรับรอง", 200_000)
    pic = None
    if image:
        from io import BytesIO

        from PIL import Image

        try:
            with Image.open(BytesIO(_small(image, "รูปลายเซ็น", 10_000_000))) as im:
                im.thumbnail((1600, 1600))
                buf = BytesIO()
                im.convert("RGBA").save(buf, "PNG")
                pic = buf.getvalue()
        except LimitExceeded:
            raise
        except Exception as e:
            raise OperationError("ไฟล์รูปลายเซ็นไม่ถูกต้อง") from e
    src, stem = D.revision_path(db, D.current(db, d)), Path(d.name).stem
    with storage.temp_dir() as tmp:
        out = tmp / "signed.pdf"
        with PDF_LOCK:
            r = sign(src, out, pfx, password, p, pic)
        f = storage.adopt(db, u.id, out, "export", f"{stem}_signed.pdf", get_settings().temp_ttl_hours)
        db.add(ExportHistory(user_id=u.id, document_id=d.id, file_id=f.id, format="signed", name=f.name, size=f.size))
        db.commit()
    return {"file": _file(f), **r}


# --- data kept by the program --------------------------------------------------------------------

@router.get("/storage")
def storage_usage(db=Depends(get_db), u: User = Depends(current_user)):
    return maintenance.usage(db, u.id)


class Clear(BaseModel):
    targets: list[Literal["history", "exports", "documents", "backups", "logs"]] = Field(min_length=1)


@router.post("/storage/clear")
def clear_storage(b: Clear, db=Depends(get_db), u: User = Depends(current_user)):
    return maintenance.clear(db, u.id, b.targets)


class Purge(BaseModel):
    backups: bool = False


@router.post("/documents/{did}/purge-history")
def purge_history(did: str, b: Purge, db=Depends(get_db), u: User = Depends(current_user)):
    d = D.get_document(db, u.id, did)
    r = maintenance.purge_history(db, d, b.backups)
    return {**r, "document": D.state(db, d)}


# --- editing ---------------------------------------------------------------------------------

class OpBody(BaseModel):
    op: str = Field(max_length=40)
    params: dict = {}
    base_revision: str | None = None


@router.get("/operations")
def operations(_: User = Depends(current_user)):
    return [{"name": o.name, "title": o.title, "heavy": o.heavy, "schema": o.params.model_json_schema()}
            for o in REGISTRY.values()]


@router.post("/documents/{did}/operations")
def apply(did: str, b: OpBody, db=Depends(get_db), u: User = Depends(current_user)):
    """Small edits return the new state; heavy or many-page ones return a job."""
    d = D.get_document(db, u.id, did)
    o, p = parse(b.op, b.params)
    D._idle(db, d)
    if b.base_revision and b.base_revision != d.current_revision_id:
        raise D.Conflict("เอกสารถูกแก้ไขจากที่อื่นแล้ว กรุณาโหลดใหม่")
    n = 0
    if "pages" in o.params.model_fields:
        n = len(p.pages) if p.pages is not None else db.scalar(
            select(func.count()).select_from(DocumentPage).where(DocumentPage.document_id == d.id))
    elif b.op == "redact":
        n = len({a.page for a in p.areas})
    if (o.heavy or n > ASYNC_PAGES) and not b.params.get("password"):  # passwords never enter the queue
        j = queue.enqueue(db, u.id, "operation", f"{o.title} — {d.name}",
                          {"op": b.op, "params": b.params, "base_revision": d.current_revision_id}, d.id)
        return {"job": queue.public(j)}
    r = D.apply(db, d, b.op, b.params, b.base_revision)
    return {"document": D.state(db, d), **r}


class PreviewBody(OpBody):
    page: int = Field(ge=1)
    dpi: float = Field(110, ge=36, le=200)


@router.post("/documents/{did}/preview")
def preview(did: str, b: PreviewBody, db=Depends(get_db), u: User = Depends(current_user)):
    png, warnings, result = D.preview(db, D.get_document(db, u.id, did), b.op, b.params, b.page, b.dpi)
    return {"image": "data:image/png;base64," + base64.b64encode(png).decode(), "warnings": warnings, "result": result}


@router.post("/documents/{did}/undo")
def undo(did: str, db=Depends(get_db), u: User = Depends(current_user)):
    d = D.get_document(db, u.id, did)
    D.undo(db, d)
    return D.state(db, d)


@router.post("/documents/{did}/redo")
def redo(did: str, db=Depends(get_db), u: User = Depends(current_user)):
    d = D.get_document(db, u.id, did)
    D.redo(db, d)
    return D.state(db, d)


@router.get("/documents/{did}/revisions")
def revisions(did: str, db=Depends(get_db), u: User = Depends(current_user)):
    d = D.get_document(db, u.id, did)
    rows = db.execute(select(Revision, StoredFile.size).outerjoin(StoredFile, StoredFile.id == Revision.file_id)
                      .where(Revision.document_id == d.id).order_by(Revision.number.desc())).all()
    return [{"id": r.id, "number": r.number, "op": r.op, "title": r.title, "label": r.label, "size": s,
             "available": r.file_id is not None, "discarded": r.discarded, "current": r.id == d.current_revision_id,
             "created_at": r.created_at.isoformat() + "Z"} for r, s in rows]


@router.post("/documents/{did}/revisions/{rid}/restore")
def restore(did: str, rid: str, db=Depends(get_db), u: User = Depends(current_user)):
    d = D.get_document(db, u.id, did)
    D.restore(db, d, rid)
    return D.state(db, d)


class Label(BaseModel):
    label: str = Field(max_length=200)


@router.post("/documents/{did}/save")
def save_version(did: str, b: Label, db=Depends(get_db), u: User = Depends(current_user)):
    """Name the current revision so it is never pruned. Edits themselves are always stored at once."""
    d = D.get_document(db, u.id, did)
    D.current(db, d).label = b.label
    db.commit()
    return D.state(db, d)


# --- OCR results ---------------------------------------------------------------------------------

class LineEdit(BaseModel):
    text: str = Field(max_length=2000)


@router.put("/revisions/{rid}/pages/{n}/ocr/{line_id}")
def correct_line(rid: str, n: int, line_id: int, b: LineEdit, db=Depends(get_db), u: User = Depends(current_user)):
    rev = D.get_revision(db, u.id, rid)
    r = db.scalar(select(OCRResult).where(OCRResult.ocr_base_id == rev.ocr_base_id, OCRResult.page == n))
    line = next((l for l in r.data["lines"] if l["id"] == line_id), None) if r else None
    if not line:
        raise NotFound("ไม่พบบรรทัด OCR นี้")
    new = {**line, "text": b.text, "corrected": True}
    r.data = {**r.data, "lines": [new if l["id"] == line_id else l for l in r.data["lines"]],
              "tables": correct_tables(r.data["tables"], line, b.text)}
    db.commit()
    return new


# --- export & files ------------------------------------------------------------------------------

@router.post("/documents/{did}/export")
def export_doc(did: str, b: ExportParams, db=Depends(get_db), u: User = Depends(current_user)):
    d = D.get_document(db, u.id, did)
    if b.password:  # done here and now, so the password is never written to the database
        f, w = D.export_document(db, d, b)
        return {"file": _file(f), "warnings": w}
    return {"job": queue.public(queue.enqueue(db, u.id, "export", f"ส่งออก {b.format.upper()} — {d.name}",
                                              b.model_dump(), d.id))}


def _file(f: StoredFile) -> dict:
    return {"id": f.id, "name": f.name, "size": f.size}


@router.get("/files/{fid}")
def download(fid: str, db=Depends(get_db), u: User = Depends(current_user)):
    f = db.scalar(select(StoredFile).where(StoredFile.id == fid, StoredFile.user_id == u.id, StoredFile.kind == "export"))
    if not f:
        raise NotFound("ไม่พบไฟล์ หรือไฟล์หมดอายุแล้ว")
    return FileResponse(storage.path_of(f), filename=f.name, media_type="application/octet-stream")


@router.get("/exports")
def exports(db=Depends(get_db), u: User = Depends(current_user)):
    return [{"id": e.id, "name": e.name, "format": e.format, "size": e.size, "file_id": e.file_id,
             "document_id": e.document_id, "created_at": e.created_at.isoformat() + "Z"} for e in
            db.scalars(select(ExportHistory).where(ExportHistory.user_id == u.id)
                       .order_by(ExportHistory.created_at.desc()).limit(200))]


@router.post("/assets")
def add_asset(file: UploadFile = File(), db=Depends(get_db), u: User = Depends(current_user)):
    """Temporary attachment for an operation: an image to place or a PDF to merge."""
    from PIL import Image

    with storage.temp_dir() as tmp:
        p = _receive(file, tmp / "asset.bin")
        info: dict = {}
        if p.read_bytes()[:1024].find(b"%PDF-") >= 0:
            with PDF_LOCK:
                try:
                    with open_pdf(p, max_pages=get_settings().max_pages) as pdf:
                        info = {"type": "pdf", "pages": pdf.page_count}
                except PMSError as e:
                    if e.code != "password_required":
                        raise
                    info = {"type": "pdf", "pages": None, "encrypted": True}
        else:
            try:
                with Image.open(p) as im:
                    if im.format not in ("JPEG", "PNG", "BMP", "WEBP"):
                        raise ValueError
                    info = {"type": "image", "width": im.width, "height": im.height}
                    im.verify()
            except Exception as e:
                raise PMSError("รองรับเฉพาะ PDF, JPG, PNG, BMP และ WEBP") from e
        f = storage.adopt(db, u.id, p, "asset", file.filename or "asset", get_settings().temp_ttl_hours)
        db.commit()
    return {"id": f.id, "name": f.name, **info}


# --- jobs & batch ------------------------------------------------------------------------------------

@router.get("/jobs")
def jobs(batch_id: str | None = None, active: bool = False, db=Depends(get_db), u: User = Depends(current_user)):
    st = select(Job).where(Job.user_id == u.id)
    if batch_id:
        st = st.where(Job.batch_id == batch_id)
    if active:
        st = st.where(Job.status.in_(("queued", "running")))
    return [queue.public(j) for j in db.scalars(st.order_by(Job.created_at.desc()).limit(300))]


@router.get("/jobs/{jid}")
def job(jid: str, db=Depends(get_db), u: User = Depends(current_user)):
    return queue.public(queue.get_job(db, u.id, jid))


@router.post("/jobs/{jid}/cancel")
def cancel_job(jid: str, db=Depends(get_db), u: User = Depends(current_user)):
    j = queue.get_job(db, u.id, jid)
    queue.cancel(db, j)
    return queue.public(j)


@router.post("/jobs/{jid}/retry")
def retry_job(jid: str, db=Depends(get_db), u: User = Depends(current_user)):
    j = queue.get_job(db, u.id, jid)
    if j.kind == "operation":
        d = D.get_document(db, u.id, j.document_id)
        D._idle(db, d)
        j.payload = {**j.payload, "base_revision": d.current_revision_id}
    queue.retry(db, j)
    return queue.public(j)


@router.delete("/jobs")
def clear_jobs(db=Depends(get_db), u: User = Depends(current_user)):
    n = db.execute(delete(Job).where(Job.user_id == u.id, Job.status.in_(queue.DONE))).rowcount
    db.commit()
    return {"deleted": n}


class Step(BaseModel):
    op: Literal["deskew", "auto_crop", "crop", "enhance", "make_searchable", "restyle_text", "resize_pages",
                "rotate_pages", "page_numbers", "header_footer", "watermark", "set_metadata"]
    params: dict = {}


class Batch(BaseModel):
    document_ids: list[str] = Field(min_length=1, max_length=500)
    steps: list[Step] = Field([], max_length=12)
    export: ExportParams = ExportParams()
    suffix: str = Field("_processed", max_length=40, pattern=r'^[^\\/:*?"<>|]*$')
    output_dir: str | None = Field(None, max_length=1000)


@router.post("/batches")
def start_batch(b: Batch, db=Depends(get_db), u: User = Depends(current_user)):
    if b.export.password:
        raise OperationError("งาน Batch ไม่รองรับการตั้งรหัสผ่าน เพราะระบบไม่บันทึกรหัสผ่านลงคิวงาน")
    if b.output_dir and get_settings().mode != "desktop":
        raise OperationError("กำหนดโฟลเดอร์ปลายทางได้เฉพาะ Desktop")
    if b.output_dir and not Path(b.output_dir).is_dir():
        raise OperationError("ไม่พบโฟลเดอร์ปลายทาง")
    for s in b.steps:
        parse(s.op, s.params)
    docs, bid = [D.get_document(db, u.id, i) for i in dict.fromkeys(b.document_ids)], new_id()
    payload = b.model_dump(exclude={"document_ids"})
    for d in docs:
        queue.enqueue(db, u.id, "batch", d.name, payload, d.id, bid)
    return {"batch_id": bid, "count": len(docs)}


@router.post("/batches/{bid}/cancel")
def cancel_batch(bid: str, db=Depends(get_db), u: User = Depends(current_user)):
    for j in db.scalars(select(Job).where(Job.user_id == u.id, Job.batch_id == bid,
                                          Job.status.in_(("queued", "running")))).all():
        queue.cancel(db, j)
    return {"ok": True}


@router.get("/batches/{bid}/download")
def download_batch(bid: str, db=Depends(get_db), u: User = Depends(current_user)):
    ids = [j.result["file_id"] for j in db.scalars(select(Job).where(
        Job.user_id == u.id, Job.batch_id == bid, Job.status == "succeeded").order_by(Job.created_at))]
    files = [f for i in ids if (f := db.get(StoredFile, i))]
    if not files:
        raise NotFound("ยังไม่มีไฟล์ผลลัพธ์")
    cm = storage.temp_dir()
    out, used = cm.__enter__() / "batch.zip", set()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:
        for f in files:
            name, n = f.name, 2
            while name.lower() in used:
                name, n = f"{Path(f.name).stem} ({n}){Path(f.name).suffix}", n + 1
            used.add(name.lower())
            z.write(storage.path_of(f), name)
    return FileResponse(out, filename=f"batch_{bid[:8]}.zip", media_type="application/zip",
                        background=BackgroundTask(cm.__exit__, None, None, None))


class Split(BaseModel):
    mode: Literal["every", "ranges"] = "every"
    every: int = Field(1, ge=1)
    ranges: list[list[int]] = Field([], max_length=500)  # explicit page lists


@router.post("/documents/{did}/split")
def split(did: str, b: Split, db=Depends(get_db), u: User = Depends(current_user)):
    """Split into several PDFs; each becomes a document of its own."""
    d = D.get_document(db, u.id, did)
    path, total = D.revision_path(db, D.current(db, d)), None
    out = []
    with storage.temp_dir() as tmp:
        with PDF_LOCK:
            with open_pdf(path) as pdf:
                total = pdf.page_count
            parts = b.ranges if b.mode == "ranges" else [
                list(range(i, min(i + b.every, total + 1))) for i in range(1, total + 1, b.every)]
            if not parts or len(parts) > 500:
                raise OperationError("จำนวนไฟล์ที่แยกต้องอยู่ระหว่าง 1–500")
            for k, pages in enumerate(parts):
                if not pages or any(not 1 <= p <= total for p in pages):
                    raise OperationError("ช่วงหน้าไม่ถูกต้อง")
                with open_pdf(path) as pdf:
                    pdf.select([p - 1 for p in pages])
                    pdf.save(tmp / f"{k}.pdf", garbage=3, deflate=True)
        for k in range(len(parts)):
            out.append(D.create(db, u.id, tmp / f"{k}.pdf", f"{Path(d.name).stem}_{k + 1:03d}.pdf", None, d.project_id))
    return [{"id": x.id, "name": x.name} for x in out]


# --- fonts & presets -------------------------------------------------------------------------------------

@router.get("/fonts")
def fonts(_: User = Depends(current_user)):
    return get_library().families()


@router.post("/fonts")
def add_font(file: UploadFile = File(), u: User = Depends(admin_user)):
    """Install a TTF/OTF for this server (web: administrators only)."""
    from pdf_core.fonts import _read_faces

    ext = Path(file.filename or "").suffix.lower()
    if ext not in (".ttf", ".otf"):
        raise PMSError("รองรับเฉพาะ TTF และ OTF")
    with storage.temp_dir() as tmp:
        p = _receive(file, tmp / f"font{ext}")
        try:
            faces = _read_faces(p)
        except Exception:
            faces = []
        if not faces:
            raise PMSError("ไฟล์ฟอนต์ไม่ถูกต้อง")
        if not faces[0].embeddable:
            raise PMSError(f"ฟอนต์ '{faces[0].family}' ไม่อนุญาตให้ฝังในเอกสาร")
        p.replace(get_settings().storage_dir / "fonts" / f"{new_id()}{ext}")
    return {"family": faces[0].family}


BUILTIN_PRESETS = [{"id": f"builtin-{i}", "name": f"{f} {s} pt", "builtin": True,
                    "style": TextStyle(family=f, size=s).model_dump()}
                   for i, (f, s) in enumerate((("TH Sarabun New", 16), ("Arial", 12), ("Times New Roman", 12)))]


class Preset(Name):
    style: TextStyle


@router.get("/presets")
def presets(db=Depends(get_db), u: User = Depends(current_user)):
    return BUILTIN_PRESETS + [{"id": p.id, "name": p.name, "builtin": False, "style": p.style} for p in db.scalars(
        select(FontPreset).where(FontPreset.user_id == u.id).order_by(FontPreset.name))]


@router.post("/presets")
def save_preset(b: Preset, db=Depends(get_db), u: User = Depends(current_user)):
    p = db.scalar(select(FontPreset).where(FontPreset.user_id == u.id, FontPreset.name == b.name)) \
        or FontPreset(id=new_id(), user_id=u.id, name=b.name)
    p.style = b.style.model_dump()
    db.add(p)
    db.commit()
    return {"id": p.id}


@router.delete("/presets/{pid}")
def delete_preset(pid: str, db=Depends(get_db), u: User = Depends(current_user)):
    if not db.execute(delete(FontPreset).where(FontPreset.id == pid, FontPreset.user_id == u.id)).rowcount:
        raise NotFound("ไม่พบ Preset")
    db.commit()
    return {"ok": True}


@router.get("/enhance-presets")
def enhance_presets(_: User = Depends(current_user)):
    return PRESETS
