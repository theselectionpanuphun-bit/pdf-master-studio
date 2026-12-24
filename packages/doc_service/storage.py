"""File storage. Paths come only from server-generated keys, never from user input."""
from __future__ import annotations

import datetime as dt
import hashlib
import os
import re
import shutil
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import event, func, select
from sqlalchemy.orm import Session

from database.models import StoredFile, new_id, utcnow
from shared.config import get_settings
from shared.exceptions import LimitExceeded, NotFound

ROOTS = {"original": "uploads", "asset": "uploads", "revision": "processed", "export": "processed"}


def ensure_dirs() -> None:
    for d in ("uploads", "processed", "temporary", "backups", "fonts"):
        (get_settings().storage_dir / d).mkdir(parents=True, exist_ok=True)


def safe_name(name: str, fallback: str = "document") -> str:
    """A display/file name with no path parts, control characters or reserved names."""
    n = re.split(r"[\\/]", name)[-1]
    n = re.sub(r'[\x00-\x1f\x7f<>:"|?*\u202a-\u202e]', "_", n).strip(" .")[:180]
    if re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?", n):
        n = "_" + n
    return n or fallback


def path_of(f: StoredFile) -> Path:
    root = get_settings().storage_dir.resolve()
    p = (root / f.key).resolve()
    if not p.is_relative_to(root):
        raise NotFound("ไม่พบไฟล์")
    if not p.is_file():
        raise NotFound("ไฟล์ถูกลบหรือหมดอายุแล้ว")
    return p


@contextmanager
def temp_dir():
    base = get_settings().storage_dir / "temporary"
    base.mkdir(parents=True, exist_ok=True)
    d = Path(tempfile.mkdtemp(prefix="w-", dir=base))
    try:
        yield d
    finally:
        shutil.rmtree(d, ignore_errors=True)


def used_bytes(db: Session, user_id: str) -> int:
    return db.scalar(select(func.coalesce(func.sum(StoredFile.size), 0)).where(StoredFile.user_id == user_id)) or 0


def check_quota(db: Session, user_id: str, extra: int = 0) -> None:
    s = get_settings()
    if s.mode == "web" and used_bytes(db, user_id) + extra > s.user_quota_mb * 1024 * 1024:
        raise LimitExceeded("พื้นที่จัดเก็บของคุณเต็ม กรุณาลบเอกสารเก่าก่อน")


def adopt(db: Session, user_id: str, src: Path, kind: str, name: str, ttl_hours: int | None = None) -> StoredFile:
    """Move a finished temporary file into storage and record it."""
    size = src.stat().st_size
    check_quota(db, user_id, size)
    h = hashlib.sha256()
    with open(src, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    fid = new_id()
    key = f"{ROOTS[kind]}/{user_id}/{fid}{src.suffix.lower()}"
    dst = get_settings().storage_dir / key
    dst.parent.mkdir(parents=True, exist_ok=True)
    os.replace(src, dst)
    db.info.setdefault("new_files", []).append(dst)  # deleted again if the transaction fails
    f = StoredFile(id=fid, user_id=user_id, key=key, name=safe_name(name), kind=kind, size=size,
                   sha256=h.hexdigest(),
                   expires_at=utcnow() + dt.timedelta(hours=ttl_hours) if ttl_hours else None)
    db.add(f)
    db.flush()
    return f


@event.listens_for(Session, "after_rollback")
def _drop_uncommitted(db: Session) -> None:
    for p in db.info.pop("new_files", ()):
        p.unlink(missing_ok=True)


@event.listens_for(Session, "after_commit")
def _keep_committed(db: Session) -> None:
    db.info.pop("new_files", None)


def remove(db: Session, f: StoredFile) -> None:
    try:
        (get_settings().storage_dir / f.key).unlink(missing_ok=True)
    except OSError:  # still open on Windows: expire it so the cleaner retries
        f.expires_at = utcnow()
        return
    db.delete(f)


def cleanup(db: Session) -> int:
    """Delete expired files and abandoned temporary folders."""
    n = 0
    for f in db.scalars(select(StoredFile).where(StoredFile.expires_at < utcnow()).limit(500)):
        remove(db, f)
        n += 1
    db.commit()
    limit = time.time() - get_settings().temp_ttl_hours * 3600
    for p in (get_settings().storage_dir / "temporary").glob("w-*"):
        if p.stat().st_mtime < limit:
            shutil.rmtree(p, ignore_errors=True)
            n += 1
    return n
