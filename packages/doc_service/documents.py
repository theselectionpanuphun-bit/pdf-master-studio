"""Documents, revisions, undo/redo, previews and exports. Shared by the API and the job worker."""
from __future__ import annotations

from collections import OrderedDict
from datetime import datetime
from pathlib import Path
from typing import Callable

import pymupdf
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

import image_engine.operations  # noqa: F401  (registers operations)
import ocr_engine.operations  # noqa: F401
import pdf_core.annotations  # noqa: F401
import pdf_core.forms  # noqa: F401
import pdf_core.redact  # noqa: F401
from database.models import (Document, DocumentPage, ExportHistory, Job, OCRResult, Project, Revision, StoredFile,
                             new_id)
from image_engine.from_images import ImagePages, build
from pdf_core import PDF_LOCK
from pdf_core.document import open_pdf, save_pdf
from pdf_core.export import ExportParams, export
from pdf_core.operations import Context, parse, run
from pdf_core.rendering import render_png
from shared.config import get_settings
from shared.exceptions import NotFound, OperationError, PMSError

from . import storage


class Conflict(PMSError):
    code = "conflict"
    status = 409


# --- read-only document cache: revision files are immutable --------------------------------

_cache: OrderedDict[str, pymupdf.Document] = OrderedDict()


def cached_doc(path: Path) -> pymupdf.Document:
    """Caller must hold PDF_LOCK and must not modify the document."""
    k = str(path)
    if k in _cache:
        _cache.move_to_end(k)
    else:
        # From memory, so Windows can delete the file while it is cached. Large files stay on disk.
        _cache[k] = pymupdf.open("pdf", path.read_bytes()) if path.stat().st_size < 64 << 20 else open_pdf(path)
        while len(_cache) > 6:
            _cache.popitem(last=False)[1].close()
    return _cache[k]


def evict(path: Path) -> None:
    with PDF_LOCK:
        if d := _cache.pop(str(path), None):
            d.close()


# --- lookup --------------------------------------------------------------------------------

def get_document(db: Session, user_id: str, doc_id: str) -> Document:
    d = db.scalar(select(Document).where(Document.id == doc_id, Document.user_id == user_id))
    if not d:
        raise NotFound("ไม่พบเอกสาร")
    return d


def get_revision(db: Session, user_id: str, rev_id: str) -> Revision:
    r = db.scalar(select(Revision).join(Document, Document.id == Revision.document_id)
                  .where(Revision.id == rev_id, Document.user_id == user_id))
    if not r:
        raise NotFound("ไม่พบ Revision")
    return r


def revision_path(db: Session, rev: Revision) -> Path:
    f = db.get(StoredFile, rev.file_id) if rev.file_id else None
    if not f:
        raise NotFound("ไฟล์ของ Revision นี้ถูกลบตามนโยบายพื้นที่จัดเก็บแล้ว")
    return storage.path_of(f)


def current(db: Session, doc: Document) -> Revision:
    return db.get(Revision, doc.current_revision_id)


def active_job(db: Session, doc_id: str) -> Job | None:
    return db.scalar(select(Job).where(Job.document_id == doc_id, Job.kind == "operation",
                                       Job.status.in_(("queued", "running"))).limit(1))


def _redo_target(db: Session, rev: Revision) -> Revision | None:
    return db.scalar(select(Revision).where(Revision.parent_id == rev.id, Revision.discarded.is_(False),
                                            Revision.file_id.is_not(None))
                     .order_by(Revision.number.desc()).limit(1))


def state(db: Session, doc: Document) -> dict:
    rev = current(db, doc)
    parent = db.get(Revision, rev.parent_id) if rev.parent_id else None
    f = db.get(StoredFile, rev.file_id)
    job = active_job(db, doc.id)
    pages = db.scalars(select(DocumentPage).where(DocumentPage.document_id == doc.id).order_by(DocumentPage.number))
    return {"id": doc.id, "name": doc.name, "project_id": doc.project_id, "was_encrypted": doc.was_encrypted,
            "revision": {"id": rev.id, "number": rev.number, "title": rev.title},
            "can_undo": bool(parent and parent.file_id), "can_redo": _redo_target(db, rev) is not None,
            "file_size": f.size if f else 0, "job_id": job.id if job else None, "save_path": doc.save_path,
            "updated_at": doc.updated_at.isoformat() + "Z",
            "pages": [{"n": p.number, "w": p.width, "h": p.height, "rotation": p.rotation} for p in pages]}


def _store_pages(db: Session, doc_id: str, pdf: pymupdf.Document) -> None:
    db.execute(delete(DocumentPage).where(DocumentPage.document_id == doc_id))
    db.add_all([DocumentPage(document_id=doc_id, number=p.number + 1, width=round(p.rect.width, 3),
                             height=round(p.rect.height, 3), rotation=p.rotation) for p in pdf])


# --- create --------------------------------------------------------------------------------

def create(db: Session, user_id: str, src: Path, name: str, password: str | None = None,
           project_id: str | None = None) -> Document:
    if project_id and not db.scalar(select(Project.id).where(Project.id == project_id, Project.user_id == user_id)):
        raise NotFound("ไม่พบโปรเจกต์")
    name = storage.safe_name(name)
    with storage.temp_dir() as tmp, PDF_LOCK:
        pdf = open_pdf(src, password, get_settings().max_pages)
        encrypted, repaired = bool(pdf.metadata.get("encryption")) or pdf.needs_pass, pdf.is_repaired
        out = tmp / "in.pdf"
        if encrypted or repaired:
            save_pdf(pdf, out)
            pdf.close()
            pdf = open_pdf(out)
        else:
            out.write_bytes(Path(src).read_bytes())  # bit-for-bit original
        doc = Document(id=new_id(), user_id=user_id, name=name, project_id=project_id, was_encrypted=encrypted)
        db.add(doc)
        db.flush()
        _store_pages(db, doc.id, pdf)
        pdf.close()
        f = storage.adopt(db, user_id, out, "original", name)
        rid = new_id()
        db.add(Revision(id=rid, document_id=doc.id, file_id=f.id, number=0, op="open", ocr_base_id=rid,
                        title="ต้นฉบับ (ไฟล์เสียหาย ซ่อมแล้ว ควรตรวจทุกหน้า)" if repaired else "ต้นฉบับ"))
        doc.current_revision_id = rid
        db.commit()
    return doc


def create_from_images(db: Session, user_id: str, files: list[tuple[Path, str]], name: str = "",
                       pages: ImagePages | None = None, project_id: str | None = None) -> Document:
    """A new document with one page per picture."""
    name = name.strip() or (Path(files[0][1]).stem if len(files) == 1 else f"รูปภาพ {datetime.now():%Y-%m-%d %H.%M.%S}")
    with storage.temp_dir() as tmp:
        build(files, pages or ImagePages(), tmp / "images.pdf", get_settings().max_pages)
        return create(db, user_id, tmp / "images.pdf", name if name.lower().endswith(".pdf") else name + ".pdf",
                      project_id=project_id)


def delete_document(db: Session, doc: Document) -> None:
    if active_job(db, doc.id):
        raise Conflict("เอกสารกำลังถูกประมวลผล ยกเลิกงานก่อนลบ")
    ids = [r for r in db.scalars(select(Revision.file_id).where(Revision.document_id == doc.id)) if r]
    ids += [r for r in db.scalars(select(ExportHistory.file_id).where(ExportHistory.document_id == doc.id)) if r]
    db.delete(doc)
    db.flush()
    for fid in ids:
        if f := db.get(StoredFile, fid):
            evict(get_settings().storage_dir.resolve() / f.key)
            storage.remove(db, f)
    db.commit()


# --- editing -------------------------------------------------------------------------------

def ocr_lookup(db: Session, base_id: str) -> Callable[[int], dict | None]:
    def get(page: int) -> dict | None:
        return db.scalar(select(OCRResult.data).where(OCRResult.ocr_base_id == base_id, OCRResult.page == page))
    return get


def _asset_loader(db: Session, user_id: str):
    def load(asset_id: str) -> str:
        f = db.scalar(select(StoredFile).where(StoredFile.id == asset_id, StoredFile.user_id == user_id,
                                               StoredFile.kind == "asset"))
        if not f:
            raise NotFound("ไม่พบไฟล์แนบ หรือไฟล์หมดอายุแล้ว")
        return str(storage.path_of(f))
    return load


def make_context(db: Session, doc: Document, rev: Revision, on_progress=None) -> Context:
    return Context(load_asset=_asset_loader(db, doc.user_id), on_progress=on_progress,
                   ocr_lines=ocr_lookup(db, rev.ocr_base_id), title=Path(doc.name).stem)


def store_ocr(db: Session, doc_id: str, base_id: str, pages: dict[int, dict]) -> None:
    db.execute(delete(OCRResult).where(OCRResult.ocr_base_id == base_id, OCRResult.page.in_(list(pages))))
    db.add_all([OCRResult(document_id=doc_id, ocr_base_id=base_id, page=int(n), confidence=r["confidence"], data=r)
                for n, r in pages.items()])


def _log_params(params: dict) -> dict:
    return {k: ("***" if k == "password" else v) for k, v in params.items()}


def apply(db: Session, doc: Document, op: str, params: dict, base_revision: str | None = None,
          on_progress: Callable[[int, int], None] | None = None) -> dict:
    """Run one operation and make its output the current revision. Returns warnings and results."""
    o, _ = parse(op, params)
    rev = current(db, doc)
    if base_revision and base_revision != rev.id:
        raise Conflict("เอกสารถูกแก้ไขจากที่อื่นแล้ว กรุณาโหลดใหม่")
    src = revision_path(db, rev)
    ctx = make_context(db, doc, rev, on_progress)
    with storage.temp_dir() as tmp:
        with PDF_LOCK:
            pdf = open_pdf(src)
            if o.mutates and rev.op == "open" and pdf.get_sigflags() > 0:
                ctx.warnings.add("เอกสารนี้มีลายเซ็นดิจิทัล เมื่อแก้ไขแล้วลายเซ็นเดิมจะใช้ไม่ได้ (ย้อนกลับเพื่อเก็บลายเซ็นไว้)")
            try:
                run(pdf, op, params, ctx)
                if o.mutates:
                    out = tmp / "out.pdf"
                    save_pdf(pdf, out)
                    pdf.close()
                    pdf = open_pdf(out)  # proves the result reopens, and gives final page sizes
                    pages = [(p.number + 1, p.rect.width, p.rect.height, p.rotation) for p in pdf]
            finally:
                pdf.close()
        ocr = ctx.result.pop("ocr_pages", None)
        if not o.mutates:
            if ocr:
                store_ocr(db, doc.id, rev.ocr_base_id, ocr)
            db.commit()
            return {"warnings": sorted(ctx.warnings), "result": ctx.result}
        number = db.scalar(select(func.max(Revision.number)).where(Revision.document_id == doc.id)) + 1
        f = storage.adopt(db, doc.user_id, out, "revision", doc.name)
    nid = new_id()
    base = rev.ocr_base_id if o.keeps_ocr else nid
    title = o.title
    db.execute(update(Revision).where(Revision.parent_id == rev.id).values(discarded=True))
    db.add(Revision(id=nid, document_id=doc.id, parent_id=rev.id, file_id=f.id, number=number, op=op, title=title,
                    params=_log_params(params), ocr_base_id=base))
    db.flush()
    _move_pointer(db, doc, rev.id, nid)
    db.execute(delete(DocumentPage).where(DocumentPage.document_id == doc.id))
    db.add_all([DocumentPage(document_id=doc.id, number=n, width=round(w, 3), height=round(h, 3), rotation=r)
                for n, w, h, r in pages])
    if ocr:
        store_ocr(db, doc.id, base, ocr)
    _prune(db, doc)
    db.commit()
    return {"warnings": sorted(ctx.warnings), "result": ctx.result}


def _move_pointer(db: Session, doc: Document, old: str, new: str) -> None:
    """Compare-and-set, so two simultaneous edits can never both win."""
    r = db.execute(update(Document).where(Document.id == doc.id, Document.current_revision_id == old)
                   .values(current_revision_id=new).execution_options(synchronize_session=False))
    if r.rowcount != 1:
        db.rollback()
        raise Conflict("เอกสารถูกแก้ไขพร้อมกันจากที่อื่น กรุณาลองใหม่")
    db.refresh(doc)


def _prune(db: Session, doc: Document) -> None:
    """Drop files of the oldest edits beyond the limit; original, current and labelled ones are kept."""
    q = select(Revision).where(Revision.document_id == doc.id, Revision.file_id.is_not(None), Revision.number > 0,
                               Revision.label == "", Revision.id != doc.current_revision_id)
    revs = list(db.scalars(q.order_by(Revision.discarded.desc(), Revision.number)))
    for r in revs[:max(0, len(revs) + 2 - get_settings().max_revisions)]:
        f = db.get(StoredFile, r.file_id)
        r.file_id = None
        db.flush()
        if f:
            evict(get_settings().storage_dir.resolve() / f.key)
            storage.remove(db, f)


def _switch(db: Session, doc: Document, target: Revision) -> None:
    path = revision_path(db, target)
    _move_pointer(db, doc, doc.current_revision_id, target.id)
    with PDF_LOCK:
        _store_pages(db, doc.id, cached_doc(path))
    db.commit()


def _idle(db: Session, doc: Document) -> None:
    if active_job(db, doc.id):
        raise Conflict("เอกสารกำลังถูกประมวลผลอยู่ กรุณารอหรือยกเลิกงานก่อน")


def undo(db: Session, doc: Document) -> None:
    _idle(db, doc)
    rev = current(db, doc)
    parent = db.get(Revision, rev.parent_id) if rev.parent_id else None
    if not parent:
        raise OperationError("ไม่มีรายการให้ย้อนกลับ")
    _switch(db, doc, parent)


def redo(db: Session, doc: Document) -> None:
    _idle(db, doc)
    nxt = _redo_target(db, current(db, doc))
    if not nxt:
        raise OperationError("ไม่มีรายการให้ทำซ้ำ")
    _switch(db, doc, nxt)


def restore(db: Session, doc: Document, rev_id: str) -> None:
    """Bring back any version from history as a new revision; nothing is lost."""
    _idle(db, doc)
    old = db.scalar(select(Revision).where(Revision.id == rev_id, Revision.document_id == doc.id))
    if not old:
        raise NotFound("ไม่พบ Revision")
    src, cur = revision_path(db, old), current(db, doc)
    with storage.temp_dir() as tmp:
        (tmp / "r.pdf").write_bytes(src.read_bytes())
        f = storage.adopt(db, doc.user_id, tmp / "r.pdf", "revision", doc.name)
    number = db.scalar(select(func.max(Revision.number)).where(Revision.document_id == doc.id)) + 1
    r = Revision(id=new_id(), document_id=doc.id, parent_id=cur.id, file_id=f.id, number=number, op="restore",
                 title=f"กู้คืนเวอร์ชัน #{old.number}", ocr_base_id=old.ocr_base_id)
    db.execute(update(Revision).where(Revision.parent_id == cur.id).values(discarded=True))
    db.add(r)
    db.flush()
    _switch(db, doc, r)


def preview(db: Session, doc: Document, op: str, params: dict, page: int, dpi: float) -> tuple[bytes, list[str], dict]:
    """Render what `page` would look like. Works on a throw-away copy; nothing is stored."""
    o, _ = parse(op, params)
    if "pages" in o.params.model_fields and op not in ("page_numbers", "delete_pages", "move_pages", "extract_pages",
                                                       "duplicate_pages"):
        params = {**params, "pages": [page]}
    rev = current(db, doc)
    ctx = make_context(db, doc, rev)
    with PDF_LOCK:
        pdf = open_pdf(revision_path(db, rev))
        try:
            run(pdf, op, params, ctx)
            pdf2 = pymupdf.open("pdf", pdf.tobytes())
            png = render_png(pdf2[min(page, pdf2.page_count) - 1], dpi)
            pdf2.close()
        finally:
            pdf.close()
    ctx.result.pop("ocr_pages", None)
    return png, sorted(ctx.warnings), ctx.result


def export_document(db: Session, doc: Document, p: ExportParams, on_progress=None,
                    pdf: pymupdf.Document | None = None, ocr=None, stem: str | None = None) -> tuple[StoredFile, list[str]]:
    rev, warnings = current(db, doc), set()
    stem = storage.safe_name(stem or Path(doc.name).stem)
    with storage.temp_dir() as tmp:
        with PDF_LOCK:
            work = pdf or open_pdf(revision_path(db, rev))
            if p.format in ("pdf", "flattened", "pdfa") and work.get_sigflags() > 0:
                warnings.add("ลายเซ็นดิจิทัลเดิมจะใช้ไม่ได้ในไฟล์ที่ส่งออกใหม่ หากต้องการเก็บลายเซ็น ให้ใช้ไฟล์ต้นฉบับ")
            try:
                out = export(work, p, tmp, stem, ocr=ocr or ocr_lookup(db, rev.ocr_base_id),
                             progress=on_progress or (lambda a, b: None), warnings=warnings)
            finally:
                if not work.is_closed:
                    work.close()
        f = storage.adopt(db, doc.user_id, out, "export", stem + out.suffix, get_settings().temp_ttl_hours)
    db.add(ExportHistory(user_id=doc.user_id, document_id=doc.id, file_id=f.id, format=p.format, name=f.name, size=f.size))
    db.commit()
    return f, sorted(warnings)
