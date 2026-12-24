"""Printing goes to a PDF "printer" and scanning to a stand-in for the WIA driver: no real device is touched."""
import io
import sys
import types

import numpy as np
import pymupdf
import pytest
from PIL import Image

from apps.desktop import scanner as S
from pdf_core.rendering import page_array
from shared.exceptions import OperationError
from tests.fixtures.make import scan_image, text_doc


# --- scanner ---------------------------------------------------------------------------------------

class Coll:
    def __init__(self, items): self.items = items; self.Count = len(items)
    def Item(self, i): return self.items[i - 1]


class Prop:
    def __init__(self, pid, value, name="", allowed=None, top=None): self.PropertyID, self.v, self.Name, self.allowed = pid, value, name, allowed; self.SubTypeMax = top
    @property
    def Value(self): return self.v
    @Value.setter
    def Value(self, x):
        if (self.allowed and x not in self.allowed) or (self.SubTypeMax and x > self.SubTypeMax): raise OSError(0, "bad value", None, -2147024809)
        self.v = x


class WiaError(Exception):
    def __init__(self, code): super().__init__(-2147352567, "Exception", ("text", "source", None, 0, code - (1 << 32)))


class Fake:
    def __init__(self, sheets=3, caps=7, dpis=(200, 300), fail=None, glass=(2550, 3400)):
        self.sheets, self.fail, self.sent = sheets, fail, 0
        self.dev = {S.CAPS: Prop(S.CAPS, caps), S.SELECT: Prop(S.SELECT, 2), S.PAGES: Prop(S.PAGES, 1)}
        self.item = {S.INTENT: Prop(S.INTENT, 0), S.XRES: Prop(S.XRES, 200, allowed=dpis), S.YRES: Prop(S.YRES, 200, allowed=dpis), S.XPOS: Prop(S.XPOS, 9), S.YPOS: Prop(S.YPOS, 9), S.XEXT: Prop(S.XEXT, 100, top=glass[0]), S.YEXT: Prop(S.YEXT, 100, top=glass[1])}
        me = types.SimpleNamespace(Properties=Coll(list(self.item.values())), Transfer=self.transfer)
        d = types.SimpleNamespace(Properties=Coll(list(self.dev.values())), Items=Coll([me]))
        self.DeviceInfos = Coll([types.SimpleNamespace(DeviceID="cam", Type=2, Properties=Coll([])), types.SimpleNamespace(DeviceID="s1", Type=1, Properties=Coll([Prop(7, "Office Scanner", "Name")]), Connect=lambda: d)])
    def transfer(self, fmt):
        assert fmt == S.BMP; feeder = self.dev[S.SELECT].v & 1
        if self.fail is not None and self.sent == self.fail: raise WiaError(0x80210002)
        if feeder and self.sent >= self.sheets: raise WiaError(S.PAPER_EMPTY)
        self.sent += 1; b = io.BytesIO(); Image.new("RGB", (self.item[S.XEXT].v, self.item[S.YEXT].v), (200, 40 * self.sent % 255, 30)).save(b, "BMP", dpi=(self.item[S.XRES].v,) * 2)
        return types.SimpleNamespace(FileData=types.SimpleNamespace(BinaryData=tuple(b.getvalue())))


def P(**k): return S.ScanParams(**{"device": "s1", "paper": "A5", "dpi": 200, **k})


def test_list_and_sources():
    assert S._list(Fake()) == [{"id": "s1", "name": "Office Scanner", "sources": ["flatbed", "feeder", "duplex"], "ready": True}]
    assert S._list(Fake(caps=2))[0]["sources"] == ["flatbed"]


def test_flatbed_and_feeder(tmp_path):
    f = Fake(); b = S.acquire(f, P(color="gray")); assert len(b) == 1 and f.item[S.INTENT].v == 2 and f.dev[S.SELECT].v == 2 and f.item[S.XPOS].v == 0
    assert S.to_pdf(b, P(color="gray"), tmp_path / "a.pdf") == 1; d = pymupdf.open(tmp_path / "a.pdf"); assert abs(d[0].rect.width - 5.83 * 72) < 1 and abs(d[0].rect.height - 8.27 * 72) < 1 and d.extract_image(d[0].get_images()[0][0])["colorspace"] == 1
    f = Fake(sheets=3); b = S.acquire(f, P(source="duplex")); assert len(b) == 3 and f.dev[S.SELECT].v == 5
    S.to_pdf(b, P(), tmp_path / "b.pdf"); d = pymupdf.open(tmp_path / "b.pdf"); assert d.page_count == 3; g = [page_array(p, 20)[5, 5].tolist() for p in d]; assert abs(g[0][1] - 40) < 6 and abs(g[2][1] - 120) < 6
    assert len(S.acquire(Fake(sheets=9), P(source="feeder", max_pages=2))) == 2


def test_black_and_white_is_one_bit(tmp_path):
    b = io.BytesIO(); Image.fromarray(scan_image(0, dpi=150, repeat=1)).save(b, "BMP", dpi=(150, 150)); S.to_pdf([b.getvalue()], P(color="bw", dpi=150), tmp_path / "a.pdf")
    d = pymupdf.open(tmp_path / "a.pdf"); assert d[0].get_images()[0][4] == 1 and page_array(d[0], 72, gray=True).min() < 60


def test_problems(tmp_path):
    with pytest.raises(OperationError, match="ไม่มีกระดาษ"): S.acquire(Fake(sheets=0), P(source="feeder"))
    with pytest.raises(OperationError, match="ไม่พบเครื่องสแกน"): S.acquire(Fake(), P(device="gone"))
    with pytest.raises(OperationError, match="DPI"): S.acquire(Fake(), P(dpi=600))
    with pytest.raises(S.Partial, match="กระดาษติด") as e: S.acquire(Fake(sheets=5, fail=2), P(source="feeder"))
    assert len(e.value.pages) == 2
    f = Fake(glass=(1000, 1200)); S.acquire(f, P()); assert f.item[S.XEXT].v == 1000 and f.item[S.YEXT].v == 1200
    S.cancel.set(); assert S.acquire(Fake(), P(source="feeder")) == []; S.cancel.clear()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows")
def test_real_wia_service():
    """The service itself answers, and collections and binary data work through the same calls as with a scanner."""
    assert isinstance(S.devices(), list)
    for _ in range(5):  # an error must not keep driver objects past the end of their thread (that crashed the program)
        with pytest.raises(OperationError) as e: S._com(S.acquire, P(device="gone"))
        assert not e.value.__context__
    def probe(_):
        import comtypes.client as c
        p, v = c.CreateObject("WIA.ImageProcess", dynamic=True), c.CreateObject("WIA.Vector", dynamic=True); v.Add(65); v.Add(300 - 235)
        i = c.CreateObject("WIA.ImageFile", dynamic=True); return [x.Name for x in S._items(p.FilterInfos)], v.Count, i is not None
    names, n, _ = S._com(probe); assert "Convert" in names and n == 2


# --- printer -------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def qt():
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    yield QApplication.instance() or QApplication([])


def printer(path, gray=False, copies=1):
    from PySide6.QtGui import QPageSize
    from PySide6.QtPrintSupport import QPrinter
    p = QPrinter(QPrinter.PrinterMode.HighResolution); p.setOutputFormat(QPrinter.OutputFormat.PdfFormat); p.setOutputFileName(str(path)); p.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    p.setColorMode(QPrinter.ColorMode.GrayScale if gray else QPrinter.ColorMode.Color); p.setCopyCount(copies); return p


def test_print_pages_orientation_and_place(qt, tmp_path):
    from apps.desktop import printing
    d = text_doc(repeat=1); q = d.new_page(width=842, height=595); q.draw_rect(pymupdf.Rect(20, 20, 822, 575), color=(1, 0, 0), width=6); q = d.new_page(); q.insert_text((100, 100), "third"); d.save(tmp_path / "a.pdf")
    n = printing.render(printer(tmp_path / "o.pdf"), tmp_path / "a.pdf", [1, 2]); o = pymupdf.open(tmp_path / "o.pdf")
    assert n == 2 and o.page_count == 2 and o[0].rect.width < o[0].rect.height and o[1].rect.width > o[1].rect.height
    a, b = page_array(o[1], 40), page_array(pymupdf.open(tmp_path / "a.pdf")[1], 40); red = lambda x: np.argwhere((x[..., 0].astype(int) - x[..., 1]) > 100)  # noqa: E731
    (y0, x0), (y1, x1) = red(a).min(0), red(a).max(0); assert abs((y1 - y0) / (x1 - x0) - 555 / 802) < .02 and abs((x0 + x1) / 2 - a.shape[1] / 2) < 3 and len(red(b))
    printing.render(printer(tmp_path / "s.pdf"), tmp_path / "a.pdf", [1], fit=False); s = page_array(pymupdf.open(tmp_path / "s.pdf")[0], 72, gray=True); t = page_array(pymupdf.open(tmp_path / "a.pdf")[0], 72, gray=True)
    ink = lambda x: np.argwhere(x < 140); assert np.abs(ink(s).min(0) - ink(t).min(0)).max() <= 2 and np.abs(ink(s).max(0) - ink(t).max(0)).max() <= 2  # noqa: E731


def test_print_gray_copies_and_annotations(qt, tmp_path):
    from apps.desktop import printing
    d = text_doc(repeat=1); p = d[0]; h = p.add_highlight_annot(pymupdf.Rect(60, 70, 300, 95)); h.update(); d.save(tmp_path / "a.pdf")
    colour = lambda f: (np.ptp(page_array(pymupdf.open(f)[0], 60).astype(int), axis=2) > 60).sum()  # noqa: E731
    printing.render(printer(tmp_path / "c.pdf"), tmp_path / "a.pdf", [1]); assert colour(tmp_path / "c.pdf") > 100
    printing.render(printer(tmp_path / "n.pdf"), tmp_path / "a.pdf", [1], annots=False); assert colour(tmp_path / "n.pdf") == 0
    printing.render(printer(tmp_path / "g.pdf", gray=True), tmp_path / "a.pdf", [1]); assert colour(tmp_path / "g.pdf") == 0
    x = printer(tmp_path / "x.pdf", copies=2); n = printing.render(x, tmp_path / "a.pdf", [1]); assert n == (1 if x.supportsMultipleCopies() else 2) == pymupdf.open(tmp_path / "x.pdf").page_count
