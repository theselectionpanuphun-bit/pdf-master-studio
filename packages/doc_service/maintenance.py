"""What this program keeps on disk, and deleting it on request. Files the user saved elsewhere are never touched."""
from __future__ import annotations

import logging
import shutil
import time
from pathlib import Path

from sqlalchemy import delete, func, select

from batch_engine.queue import DONE
from database.models import Document, ExportHistory, Job, OCRResult, Project, Revision, StoredFile
from database.session import get_engine
from shared.config import get_settings
from shared.exceptions import OperationError

from . import documents as D
from . import storage

log = logging.getLogger("pms.maintenance")
TARGETS = ("history", "exports", "documents", "backups", "logs")


def _folder(name: str) -> list[Path]:
    d = get_settings().storage_dir / name
    return [p for p in d.iterdir() if p.is_file()] if d.is_dir() else []


def _size(paths) -> dict:
    n = b = 0
    for p in paths:
        try:
            b += p.stat().st_size
            n += 1
        except OSError:
            continue
    return {"count": n, "bytes": b}


def _old_revisions(user_id: str):
    return (select(Revision).join(Document, Document.id == Revision.document_id)
            .where(Document.user_id == user_id, Revision.id != Document.current_revision_id))


def usage(db, user_id: str) -> dict:
    def files(*where):
        n, b = db.execute(select(func.count(), func.coalesce(func.sum(StoredFile.size), 0))
                          .where(StoredFile.user_id == user_id, *where)).one()
        return {"count": n, "bytes": int(b)}

    old = _old_revisions(user_id).with_only_columns(Revision.file_id).where(Revision.file_id.is_not(None))
    cur = select(Revision.file_id).join(Document, Document.current_revision_id == Revision.id).where(Document.user_id == user_id)
    out = {"documents": files(StoredFile.id.in_(cur)), "history": files(StoredFile.id.in_(old)),
           "exports": files(StoredFile.kind.in_(("export", "asset")))}
    if get_settings().mode == "desktop":
        out |= {"backups": _size(_folder("backups")), "logs": _size(_folder("logs")), }
        out["folder"] = str(get_settings().storage_dir.resolve())
    return out


def _drop_file(db, fid: str | None) -> int:
    f = db.get(StoredFile, fid) if fid else None
    if not f:
        return 0
    D.evict(get_settings().storage_dir.resolve() / f.key)
    n = f.size
    storage.remove(db, f)
    return n


def purge_history(db, doc: Document, backups: bool = False) -> dict:
    """Keep only the current state of a document: older versions, their texts and OCR results are deleted."""
    D._idle(db, doc)
    cur = D.current(db, doc)
    old = list(db.scalars(select(Revision).where(Revision.document_id == doc.id, Revision.id != cur.id)))
    freed, files = 0, [r.file_id for r in old]
    exports = list(db.scalars(select(ExportHistory).where(ExportHistory.document_id == doc.id)))
    files += [e.file_id for e in exports]
    for x in (*old, *exports):
        db.delete(x)
    cur.parent_id = None
    db.execute(delete(OCRResult).where(OCRResult.document_id == doc.id, OCRResult.ocr_base_id != cur.ocr_base_id))
    db.execute(delete(Job).where(Job.document_id == doc.id, Job.status.in_(DONE)))
    db.flush()
    for fid in files:
        freed += _drop_file(db, fid)
    db.commit()
    gone = 0
    if backups and get_settings().mode == "desktop":
        # the file may have been saved over under its first name and later under another one
        tails = {"_" + storage.safe_name(Path(n).name) for n in (doc.save_path, doc.name) if n}
        for p in _folder("backups"):
            if p.name[15:] in tails:  # 20260131-235959_name.pdf
                freed += p.stat().st_size
                p.unlink()
                gone += 1
    return {"versions": len(old), "backups": gone, "bytes": freed, "compacted": compact()}


def clear(db, user_id: str, targets: list[str]) -> dict:
    if db.scalar(select(Job.id).where(Job.user_id == user_id, Job.status.in_(("queued", "running"))).limit(1)):
        raise OperationError("มีงานกำลังประมวลผลอยู่ กรุณารอให้เสร็จหรือยกเลิกงานก่อน")
    before = {k: v["bytes"] for k, v in usage(db, user_id).items() if k in TARGETS}
    desktop, problems = get_settings().mode == "desktop", 0
    if "documents" in targets:
        for d in list(db.scalars(select(Document).where(Document.user_id == user_id))):
            D.delete_document(db, d)
        db.execute(delete(Project).where(Project.user_id == user_id))
        db.commit()
    elif "history" in targets:
        for d in list(db.scalars(select(Document).where(Document.user_id == user_id))):
            cur = D.current(db, d)
            old = list(db.scalars(select(Revision).where(Revision.document_id == d.id, Revision.id != cur.id)))
            ids = [r.file_id for r in old]
            for r in old:
                db.delete(r)
            cur.parent_id = None
            db.execute(delete(OCRResult).where(OCRResult.document_id == d.id, OCRResult.ocr_base_id != cur.ocr_base_id))
            db.flush()
            for fid in ids:
                _drop_file(db, fid)
            db.commit()
    if "exports" in targets or "documents" in targets:
        db.execute(delete(ExportHistory).where(ExportHistory.user_id == user_id))
        for f in list(db.scalars(select(StoredFile).where(StoredFile.user_id == user_id,
                                                          StoredFile.kind.in_(("export", "asset"))))):
            storage.remove(db, f)
        db.execute(delete(Job).where(Job.user_id == user_id, Job.status.in_(DONE)))
        db.commit()
        if desktop:
            for p in (get_settings().storage_dir / "temporary").glob("w-*"):
                if p.stat().st_mtime < time.time() - 60:  # not one in use at this moment
                    shutil.rmtree(p, ignore_errors=True)
    if desktop and "backups" in targets:
        for p in _folder("backups"):
            try:
                p.unlink()
            except OSError:
                problems += 1
    if desktop and "logs" in targets:
        for p in _folder("logs"):
            try:
                if p.suffix == ".log":  # still open for writing: empty it instead
                    with open(p, "r+b") as f:
                        f.truncate(0)
                else:
                    p.unlink()
            except OSError:
                problems += 1
    compacted = compact()
    after = usage(db, user_id)
    freed = sum(max(0, before[k] - after[k]["bytes"]) for k in before)
    return {"freed": freed, "problems": problems, "compacted": compacted, "usage": after}


def compact() -> bool:
    """Rewrite the local database so that deleted text does not remain inside its file."""
    e = get_engine()
    if e.dialect.name != "sqlite":
        return True
    try:
        with e.connect().execution_options(isolation_level="AUTOCOMMIT") as c:
            c.exec_driver_sql("VACUUM")
            c.exec_driver_sql("PRAGMA wal_checkpoint(TRUNCATE)")
        return True
    except Exception:
        log.warning("compact", exc_info=True)
        return False
