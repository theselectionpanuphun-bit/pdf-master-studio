"""Database-backed job queue; works the same on SQLite and PostgreSQL."""
from __future__ import annotations

import datetime as dt

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from database.models import Job, new_id, utcnow
from shared.exceptions import NotFound, OperationError

STALE = dt.timedelta(seconds=90)
MAX_ATTEMPTS = 3
DONE = ("succeeded", "failed", "cancelled")


def enqueue(db: Session, user_id: str, kind: str, title: str, payload: dict, document_id: str | None = None,
            batch_id: str | None = None) -> Job:
    j = Job(id=new_id(), user_id=user_id, kind=kind, title=title[:300], payload=payload, document_id=document_id,
            batch_id=batch_id)
    db.add(j)
    db.commit()
    return j


def claim(db: Session) -> Job | None:
    """Atomically take the oldest queued job."""
    for jid in db.scalars(select(Job.id).where(Job.status == "queued").order_by(Job.created_at).limit(5)).all():
        r = db.execute(update(Job).where(Job.id == jid, Job.status == "queued").values(
            status="running", progress=0, heartbeat=utcnow(), attempts=Job.attempts + 1))
        db.commit()
        if r.rowcount == 1:
            return db.get(Job, jid, populate_existing=True)
    return None


def recover_stale(db: Session) -> int:
    """Jobs whose worker died are retried, then failed after MAX_ATTEMPTS."""
    old = utcnow() - STALE
    dead = (Job.status == "running", Job.heartbeat < old)
    a = db.execute(update(Job).where(*dead, Job.attempts >= MAX_ATTEMPTS).values(
        status="failed", error="โปรแกรมประมวลผลหยุดทำงานซ้ำหลายครั้ง", finished_at=utcnow()))
    b = db.execute(update(Job).where(*dead).values(status="queued"))
    db.commit()
    return a.rowcount + b.rowcount


def get_job(db: Session, user_id: str, job_id: str) -> Job:
    j = db.scalar(select(Job).where(Job.id == job_id, Job.user_id == user_id))
    if not j:
        raise NotFound("ไม่พบงาน")
    return j


def cancel(db: Session, job: Job) -> None:
    r = db.execute(update(Job).where(Job.id == job.id, Job.status == "queued").values(
        status="cancelled", finished_at=utcnow()))
    if not r.rowcount:
        db.execute(update(Job).where(Job.id == job.id, Job.status == "running").values(cancel_requested=True))
    db.commit()
    db.refresh(job)


def retry(db: Session, job: Job) -> None:
    if job.status not in ("failed", "cancelled"):
        raise OperationError("ลองใหม่ได้เฉพาะงานที่ล้มเหลวหรือถูกยกเลิก")
    job.status, job.error, job.progress, job.attempts = "queued", "", 0, 0
    job.cancel_requested, job.finished_at, job.warnings, job.result = False, None, [], {}
    db.commit()


def public(j: Job) -> dict:
    return {"id": j.id, "kind": j.kind, "title": j.title, "status": j.status, "progress": j.progress,
            "error": j.error, "warnings": j.warnings or [], "result": j.result or {}, "document_id": j.document_id,
            "batch_id": j.batch_id, "attempts": j.attempts, "cancel_requested": j.cancel_requested,
            "created_at": j.created_at.isoformat() + "Z",
            "finished_at": j.finished_at.isoformat() + "Z" if j.finished_at else None}
