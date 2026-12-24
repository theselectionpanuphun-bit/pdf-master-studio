"""Opening, validating and saving PDF files."""
from __future__ import annotations

from pathlib import Path

import pymupdf

from shared.exceptions import InvalidPDFError, LimitExceeded, PasswordRequiredError

pymupdf.TOOLS.mupdf_display_errors(False)
pymupdf.TOOLS.mupdf_display_warnings(False)


def open_pdf(path: str | Path, password: str | None = None, max_pages: int | None = None) -> pymupdf.Document:
    with open(path, "rb") as f:
        if b"%PDF-" not in f.read(1024):
            raise InvalidPDFError("ไฟล์นี้ไม่ใช่ PDF")
    try:
        doc = pymupdf.open(str(path), filetype="pdf")
    except Exception as e:
        raise InvalidPDFError("ไฟล์ PDF เสียหายหรือเปิดไม่ได้") from e
    if doc.needs_pass and not (password and doc.authenticate(password)):
        doc.close()
        raise PasswordRequiredError("รหัสผ่านไม่ถูกต้อง" if password else "ไฟล์นี้ต้องใช้รหัสผ่าน")
    if doc.page_count == 0:
        doc.close()
        raise InvalidPDFError("ไฟล์ PDF ไม่มีหน้าเอกสาร")
    if max_pages and doc.page_count > max_pages:
        n = doc.page_count
        doc.close()
        raise LimitExceeded(f"เอกสารมี {n} หน้า เกินขีดจำกัด {max_pages} หน้า")
    return doc


def save_pdf(doc: pymupdf.Document, path: str | Path, *, compact: bool = False, **kw) -> None:
    """Atomic save. Working copies are stored decrypted; `kw` may set export encryption."""
    path = Path(path)
    tmp = path.with_name(path.name + ".part")
    kw.setdefault("encryption", pymupdf.PDF_ENCRYPT_NONE)
    doc.save(str(tmp), garbage=4 if compact else 1, deflate=True, use_objstms=1 if compact else 0, **kw)
    tmp.replace(path)


def reload(doc: pymupdf.Document) -> pymupdf.Document:
    return pymupdf.open("pdf", doc.tobytes(garbage=1))


def page_indices(doc, pages: list[int] | None) -> list[int]:
    """1-based page numbers from clients -> validated, sorted 0-based indices."""
    if pages is None:
        return list(range(doc.page_count))
    bad = [p for p in pages if not 1 <= p <= doc.page_count]
    if bad or not pages:
        from shared.exceptions import OperationError

        raise OperationError(f"หมายเลขหน้าไม่ถูกต้อง: {bad}" if bad else "ไม่ได้เลือกหน้า")
    return sorted({p - 1 for p in pages})
