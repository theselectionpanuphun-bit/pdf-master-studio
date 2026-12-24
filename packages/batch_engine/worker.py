"""Job worker. Runs in its own process: `python -m batch_engine.worker`."""
from __future__ import annotations

import logging
import os
import shutil
import threading
import time
from pathlib import Path

from sqlalchemy import update

from database.models import Document, Job, utcnow
from database.session import new_session
from doc_service import documents as D
from doc_service import storage
from pdf_core import PDF_LOCK
from pdf_core.document import open_pdf
from pdf_core.export import ExportParams
from pdf_core.operations import run
from shared.config import get_settings
from shared.exceptions import JobCancelled, OperationError, PMSError

from . import queue

log = logging.getLogger("pms.worker")


class Progress:
    """Throttled progress writer that also notices cancellation. Uses its own DB session."""

    def __init__(self, job_id: str):
        self.id, self.last, self.stop = job_id, 0.0, threading.Event()
        self.lo, self.hi = 0.0, 1.0
        self.thread = threading.Thread(target=self._beat, daemon=True)
        self.thread.start()

    def _beat(self):  # keeps the job alive while one page takes long
        while not self.stop.wait(15):
            with new_session() as db:
                db.execute(update(Job).where(Job.id == self.id).values(heartbeat=utcnow()))
                db.commit()

    def __call__(self, done: int, total: int):
        now = time.monotonic()
        if now - self.last < 0.3 and done < total:
            return
        self.last = now
        pct = int(100 * (self.lo + (self.hi - self.lo) * done / max(total, 1)))
        with new_session() as db:
            db.execute(update(Job).where(Job.id == self.id).values(progress=min(pct, 99), heartbeat=utcnow()))
            db.commit()
            if db.get(Job, self.id).cancel_requested:
                raise JobCancelled

    def close(self):
        self.stop.set()


def _batch(db, job: Job, doc: Document, progress: Progress) -> tuple[dict, list[str]]:
    """Run a chain of operations on a copy of the document and export the result."""
    p, warnings, extra = job.payload, set(), {}
    rev = D.current(db, doc)
    ctx = D.make_context(db, doc, rev, progress)
    stored, fresh = ctx.ocr_lines, {}
    ctx.ocr_lines = lambda n: fresh.get(n) or (stored(n) if stored else None)
    parts = len(p["steps"]) + 1
    with PDF_LOCK:
        pdf = open_pdf(D.revision_path(db, rev))
        for i, s in enumerate(p["steps"]):
            progress.lo, progress.hi = i / parts, (i + 1) / parts
            progress(0, 1)
            ctx.result = {}
            run(pdf, s["op"], s["params"], ctx)
            fresh.update(ctx.result.pop("ocr_pages", {}))
            extra.update({k: v for k, v in ctx.result.items() if k != "object_id"})
            pdf = _reload(pdf)
        progress.lo, progress.hi = (parts - 1) / parts, 1
        f, w = D.export_document(db, doc, ExportParams(**p["export"]), progress, pdf=pdf, ocr=ctx.ocr_lines,
                                 stem=Path(doc.name).stem + p.get("suffix", ""))
    warnings |= ctx.warnings | set(w)
    if folder := p.get("output_dir"):
        if get_settings().mode != "desktop":
            raise OperationError("กำหนดโฟลเดอร์ปลายทางได้เฉพาะ Desktop")
        extra["output_path"] = str(copy_unique(storage.path_of(f), Path(folder), f.name))
    return {"file_id": f.id, "file_name": f.name, "size": f.size, **extra}, sorted(warnings)


def _reload(pdf):
    from pdf_core.document import reload

    new = reload(pdf)
    pdf.close()
    return new


def copy_unique(src: Path, folder: Path, name: str) -> Path:
    """Never overwrites: adds (2), (3)... when the name is taken."""
    folder.mkdir(parents=True, exist_ok=True)
    stem, ext = os.path.splitext(name)
    dst, n = folder / name, 2
    while dst.exists():
        dst, n = folder / f"{stem} ({n}){ext}", n + 1
    shutil.copyfile(src, dst)
    return dst


def execute(job_id: str) -> None:
    progress = Progress(job_id)
    status, error, result, warnings = "succeeded", "", {}, []
    with new_session() as db:
        job = db.get(Job, job_id)
        try:
            doc, p = db.get(Document, job.document_id), job.payload
            if not doc:
                raise OperationError("เอกสารถูกลบไปแล้ว")
            if job.kind == "operation":
                r = D.apply(db, doc, p["op"], p["params"], p.get("base_revision"), progress)
                result, warnings = r["result"], r["warnings"]
            elif job.kind == "export":
                f, warnings = D.export_document(db, doc, ExportParams(**p), progress)
                result = {"file_id": f.id, "file_name": f.name, "size": f.size}
            else:
                result, warnings = _batch(db, job, doc, progress)
        except JobCancelled:
            db.rollback()
            status = "cancelled"
        except PMSError as e:
            db.rollback()
            status, error = "failed", e.message
        except MemoryError:
            db.rollback()
            status, error = "failed", "หน่วยความจำไม่พอ ลองลด DPI หรือแบ่งเอกสาร"
        except Exception:
            db.rollback()
            log.exception("job %s failed", job_id)
            status, error = "failed", "เกิดข้อผิดพลาดภายในระหว่างประมวลผล (ดูรายละเอียดใน log)"
        finally:
            progress.close()
    with new_session() as db:
        values = dict(status=status, error=error, result=result, warnings=warnings, finished_at=utcnow())
        if status == "succeeded":
            values["progress"] = 100
        db.execute(update(Job).where(Job.id == job_id).values(**values))
        db.commit()


def loop(stop: threading.Event | None = None, parent_pid: int | None = None) -> None:
    stop = stop or threading.Event()
    last = 0.0
    while not stop.is_set():
        if parent_pid and not _alive(parent_pid):
            return
        try:
            with new_session() as db:
                if time.monotonic() - last > 60 or not last:
                    last = time.monotonic()
                    queue.recover_stale(db)
                    storage.cleanup(db)
                job = queue.claim(db)
            if job:
                execute(job.id)
            else:
                stop.wait(0.4)
        except Exception:
            log.exception("worker loop")
            stop.wait(3)


def _alive(pid: int) -> bool:
    if os.name != "nt":
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    import ctypes

    k = ctypes.windll.kernel32
    h = k.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
    if not h:
        return False
    alive = k.WaitForSingleObject(h, 0) == 0x102  # WAIT_TIMEOUT
    k.CloseHandle(h)
    return alive


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    storage.ensure_dirs()
    pid = os.environ.get("PMS_PARENT_PID")
    log.info("worker ready")
    loop(parent_pid=int(pid) if pid else None)


if __name__ == "__main__":
    main()
