"""Endpoints that touch the local disk. Mounted only in desktop mode (loopback, single user)."""
from __future__ import annotations

import hashlib
import secrets
import shutil
from datetime import datetime
from pathlib import Path
from typing import Callable, Literal

from fastapi import APIRouter, Depends
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy import select

from database.models import User, utcnow
from doc_service import documents as D
from doc_service import storage
from apps.desktop.scanner import ScanParams
from image_engine.from_images import SUFFIXES, natural
from pdf_core import PDF_LOCK
from pdf_core.document import open_pdf, page_indices
from shared.config import get_settings
from shared.exceptions import OperationError

from . import about, auth
from .auth import current_user, get_db

router = APIRouter(tags=["desktop"])
launch_tokens: set[str] = set()  # one-time tokens minted by the desktop shell
dialogs: dict[str, Callable] = {}  # open(kind) -> [paths], save(default, filter) -> path, folder() -> path, print(title) -> function


def new_launch_token() -> str:
    t = secrets.token_urlsafe(32)
    launch_tokens.add(t)
    return t


@router.get("/launch")
def launch(token: str, open: str = "", db=Depends(get_db)):
    if token not in launch_tokens:
        raise auth.AuthError("Launch token ไม่ถูกต้อง")
    launch_tokens.discard(token)
    r = RedirectResponse(f"/?doc={open}" if open.isalnum() else "/", 303)
    auth.start_session(db, r, db.scalar(select(User).order_by(User.created_at).limit(1)))
    return r


def _dialog(name: str, *a):
    if name not in dialogs:
        raise OperationError("ใช้ได้เฉพาะในโปรแกรม Desktop")
    return dialogs[name](*a)


class ScanBody(BaseModel):
    scan: ScanParams
    document_id: str | None = None
    before: int | None = None


class PathBody(BaseModel):
    path: str
    password: str | None = None


class OpenDialog(BaseModel):
    kind: Literal["any", "pdf", "image"] = "any"


@router.post("/source")
def source(u: User = Depends(current_user)):
    return {"ok": about.open_source_page()}


@router.post("/open-dialog")
def open_dialog(b: OpenDialog = OpenDialog(), _: User = Depends(current_user)):
    paths = _dialog("open", b.kind)
    pictures = [p for p in paths if Path(p).suffix.lower() in SUFFIXES + (".heic", ".heif")]
    return {"paths": [p for p in paths if p not in pictures], "images": sorted(pictures, key=lambda p: natural(Path(p).name))}


@router.post("/image")
def open_image(b: PathBody, db=Depends(get_db), u: User = Depends(current_user)):
    """Copy a picture into the program; the file itself is only read."""
    from .routes import keep_picture

    p = Path(b.path)
    if not p.is_file():
        raise OperationError("ไม่พบไฟล์")
    with storage.temp_dir() as tmp:
        return keep_picture(db, u, Path(shutil.copyfile(p, tmp / "image.bin")), storage.safe_name(p.name))


@router.post("/folder-dialog")
def folder_dialog(_: User = Depends(current_user)):
    return {"path": _dialog("folder")}


@router.post("/open")
def open_path(b: PathBody, db=Depends(get_db), u: User = Depends(current_user)):
    p = Path(b.path)
    if not p.is_file():
        raise OperationError("ไม่พบไฟล์")
    return D.state(db, D.create(db, u.id, p, p.name, b.password))


class PrintBody(BaseModel):
    pages: list[int] | None = None
    fit: bool = True
    annots: bool = True


@router.post("/documents/{did}/print")
def print_document(did: str, b: PrintBody, db=Depends(get_db), u: User = Depends(current_user)):
    """Shows the Windows print dialog, then sends the pages to the chosen printer."""
    d = D.get_document(db, u.id, did)
    path = D.revision_path(db, D.current(db, d))
    with PDF_LOCK, open_pdf(path) as pdf:
        pages = [i + 1 for i in page_indices(pdf, b.pages)]
    job = _dialog("print", Path(d.name).stem)
    if not job:
        return {"cancelled": True}
    return {"sheets": job(path, pages, b.fit, b.annots)}


@router.get("/scanners")
def scanners(_: User = Depends(current_user)):
    from apps.desktop import scanner

    return scanner.devices()


@router.post("/scan")
def scan(b: ScanBody, db=Depends(get_db), u: User = Depends(current_user)):
    """Scan into a new document, or into an existing one before page `before`."""
    from apps.desktop import scanner

    doc = D.get_document(db, u.id, b.document_id) if b.document_id else None
    if doc:
        D._idle(db, doc)
    with storage.temp_dir() as tmp:
        n, problem = scanner.scan(b.scan, tmp / "scan.pdf")
        if doc:
            f = storage.adopt(db, u.id, tmp / "scan.pdf", "asset", "scan.pdf", 1)
            db.commit()
            try:
                D.apply(db, doc, "insert_document", {"asset_id": f.id, "before": b.before or 100_000})
            finally:
                storage.remove(db, f)
                db.commit()
        else:
            doc = D.create(db, u.id, tmp / "scan.pdf", f"สแกน {datetime.now():%Y-%m-%d %H.%M.%S}.pdf")
    return {"document": D.state(db, doc), "pages": n, "problem": problem}


@router.post("/scan/cancel")
def cancel_scan(_: User = Depends(current_user)):
    """Stops after the sheet that is being scanned."""
    from apps.desktop import scanner

    scanner.cancel.set()
    return {"ok": True}


class SaveBody(BaseModel):
    save_as: bool = False
    path: str | None = None


def _digest(p: Path) -> str:
    with open(p, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


@router.post("/documents/{did}/save")
def save(did: str, b: SaveBody, db=Depends(get_db), u: User = Depends(current_user)):
    """Write the current revision to disk. Any file being replaced is backed up first."""
    d = D.get_document(db, u.id, did)
    target = b.path or (None if b.save_as else d.save_path)
    if not target:
        target = _dialog("save", f"{Path(d.name).stem}_edited.pdf", "PDF (*.pdf)")
        if not target:
            return {"cancelled": True}
    dst = Path(target)
    if dst.suffix.lower() != ".pdf":
        dst = dst.with_name(dst.name + ".pdf")
    src = D.revision_path(db, D.current(db, d))
    tmp = dst.with_name(dst.name + ".pmstmp")
    backup = None
    try:
        shutil.copyfile(src, tmp)
        with PDF_LOCK:
            open_pdf(tmp).close()  # never replace a user's file with something unreadable
        if dst.exists() and _digest(dst) != _digest(tmp):
            backup = get_settings().storage_dir / "backups" / f"{utcnow():%Y%m%d-%H%M%S}_{storage.safe_name(dst.name)}"
            shutil.copy2(dst, backup)
        tmp.replace(dst)
    except OSError as e:
        raise OperationError(f"บันทึกไม่ได้ ไฟล์อาจถูกเปิดอยู่ในโปรแกรมอื่นหรือไม่มีสิทธิ์เขียน: {dst.name}") from e
    finally:
        tmp.unlink(missing_ok=True)
    d.save_path = str(dst)
    rev = D.current(db, d)
    rev.label = rev.label or "บันทึก"  # a name the user gave stays
    db.commit()
    return {"path": str(dst), "backup": str(backup) if backup else None, "document": D.state(db, d)}


@router.post("/files/{fid}/save")
def save_export(fid: str, db=Depends(get_db), u: User = Depends(current_user)):
    from database.models import StoredFile

    f = db.scalar(select(StoredFile).where(StoredFile.id == fid, StoredFile.user_id == u.id, StoredFile.kind == "export"))
    if not f:
        raise OperationError("ไม่พบไฟล์")
    ext = Path(f.name).suffix
    target = _dialog("save", f.name, f"{ext[1:].upper()} (*{ext})")
    if not target:
        return {"cancelled": True}
    shutil.copyfile(storage.path_of(f), target)
    return {"path": target}


