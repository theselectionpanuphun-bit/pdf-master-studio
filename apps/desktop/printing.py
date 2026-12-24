"""Printing: the system print dialog on the GUI thread, page drawing on the calling thread."""
from __future__ import annotations

from pathlib import Path

import pymupdf
from PySide6.QtCore import QRectF
from PySide6.QtGui import QImage, QPageLayout, QPainter
from PySide6.QtPrintSupport import QPrintDialog, QPrinter

from pdf_core import PDF_LOCK
from pdf_core.rendering import MAX_PIXELS
from shared.exceptions import OperationError

DPI = 300  # enough for text; more only makes the job bigger


def ask(parent, title: str) -> QPrinter | None:
    """Let the user choose the printer, paper, copies and colour. None when cancelled."""
    p = QPrinter(QPrinter.PrinterMode.HighResolution)
    p.setDocName(title)
    d = QPrintDialog(p, parent)
    for o in (QPrintDialog.PrintDialogOption.PrintPageRange, QPrintDialog.PrintDialogOption.PrintSelection,
              QPrintDialog.PrintDialogOption.PrintCurrentPage):
        d.setOption(o, False)  # pages are chosen in the program
    return p if d.exec() == QPrintDialog.DialogCode.Accepted else None


def render(printer: QPrinter, path: Path, pages: list[int], fit: bool = True, annots: bool = True) -> int:
    """Draw 1-based `pages`; returns how many sheets sides were sent."""
    printer.setFullPage(True)
    copies = 1 if printer.supportsMultipleCopies() else max(1, printer.copyCount())
    order = pages * copies if printer.collateCopies() else [p for p in pages for _ in range(copies)]
    painter = QPainter()
    with PDF_LOCK:
        doc = pymupdf.open(path)
    try:
        for n, number in enumerate(order):
            with PDF_LOCK:
                r = doc[number - 1].rect
                w, h = r.width, r.height
            wide = w > h
            printer.setPageOrientation(QPageLayout.Orientation.Landscape if wide else QPageLayout.Orientation.Portrait)
            if n == 0:
                if not painter.begin(printer):
                    raise OperationError("ส่งงานไปที่เครื่องพิมพ์ไม่ได้ ตรวจสอบว่าเครื่องพิมพ์พร้อมใช้งาน")
            elif not printer.newPage():
                raise OperationError("เครื่องพิมพ์หยุดรับงานกลางคัน อาจพิมพ์ออกไม่ครบทุกหน้า")
            res = printer.resolution()
            paper = QRectF(printer.pageLayout().fullRectPixels(res))
            if fit:
                area = QRectF(printer.pageLayout().paintRectPixels(res))
                k = min(area.width() / w, area.height() / h)
            else:
                area, k = paper, res / 72
            target = QRectF(area.center().x() - w * k / 2, area.center().y() - h * k / 2, w * k, h * k)
            z = min(k, DPI / 72)  # device pixels per point, never finer than needed
            z = min(z, (MAX_PIXELS / 2 / (w * h)) ** 0.5)
            gray = printer.colorMode() == QPrinter.ColorMode.GrayScale
            with PDF_LOCK:
                pm = doc[number - 1].get_pixmap(matrix=pymupdf.Matrix(z, z), annots=annots, alpha=False,
                                                colorspace=pymupdf.csGRAY if gray else pymupdf.csRGB)
                data = pm.samples
            im = QImage(data, pm.width, pm.height, pm.stride,
                        QImage.Format.Format_Grayscale8 if gray else QImage.Format.Format_RGB888)
            painter.drawImage(target, im)
        return len(order)
    finally:
        if painter.isActive():
            painter.end()
        with PDF_LOCK:
            doc.close()
