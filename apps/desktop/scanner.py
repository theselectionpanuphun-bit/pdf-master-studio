"""Scanning through Windows Image Acquisition (WIA), the interface scanner drivers provide to every program."""
from __future__ import annotations

import gc
import io
import logging
import sys
import threading
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from shared.exceptions import OperationError, PMSError

log = logging.getLogger("pms.scan")
BMP = "{B96B3CAB-0728-11D3-9D7B-0000F81EF32E}"
PAPER = {"A4": (8.27, 11.69), "A5": (5.83, 8.27), "Letter": (8.5, 11), "Legal": (8.5, 14)}
# WIA property numbers
CAPS, SELECT, PAGES = 3086, 3088, 3096
INTENT, XRES, YRES, XPOS, YPOS, XEXT, YEXT = 6146, 6147, 6148, 6149, 6150, 6151, 6152
FEEDER, FLATBED, DUPLEX = 1, 2, 4
PAPER_EMPTY, NO_DEVICE = 0x80210003, 0x80210015
ERRORS = {0x80210002: "กระดาษติดในเครื่องสแกน", 0x80210004: "ป้อนกระดาษมีปัญหา", 0x80210005: "เครื่องสแกนปิดอยู่หรือไม่ได้เชื่อมต่อ",
          0x80210006: "เครื่องสแกนกำลังถูกใช้งานอยู่", 0x80210007: "เครื่องสแกนกำลังอุ่นเครื่อง ลองใหม่อีกครั้ง",
          0x80210008: "ต้องแก้ไขที่ตัวเครื่องสแกนก่อน", 0x8021000A: "เชื่อมต่อเครื่องสแกนไม่ได้", 0x80210016: "ฝาเครื่องสแกนเปิดอยู่",
          0x80210017: "หลอดไฟเครื่องสแกนดับ", NO_DEVICE: "ไม่พบเครื่องสแกน"}
_busy, cancel = threading.Lock(), threading.Event()


class ScanParams(BaseModel):
    device: str
    source: Literal["flatbed", "feeder", "duplex"] = "flatbed"
    color: Literal["color", "gray", "bw"] = "color"
    dpi: Literal[150, 200, 300, 400, 600] = 300
    paper: Literal["A4", "A5", "Letter", "Legal", "max"] = "A4"
    max_pages: int = Field(200, ge=1, le=500)


def _bare(e: PMSError) -> PMSError:
    """Without its traceback, whose frames keep driver objects alive in a thread that is about to end."""
    e.__traceback__ = e.__cause__ = e.__context__ = None
    return e


def _com(fn, *args):
    """COM objects belong to the thread that made them, so each call gets a thread of its own."""
    box: dict = {}

    def run():
        import comtypes
        import comtypes.client

        comtypes.CoInitialize()
        try:
            box["v"] = fn(comtypes.client.CreateObject("WIA.DeviceManager", dynamic=True), *args)
        except PMSError as e:
            box["e"] = _bare(e)
        except Exception as e:
            log.exception("wia")
            box["e"] = _bare(_error(e))
        finally:
            gc.collect()  # releasing a driver object after the next line would crash the program
            comtypes.CoUninitialize()
    if sys.platform != "win32":
        raise OperationError("สแกนโดยตรงใช้ได้เฉพาะ Windows")
    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join()
    if "e" in box:
        raise box["e"]
    return box["v"]


def _code(e: Exception) -> int:
    """The WIA error number; automation calls report it inside the exception details."""
    seen = [getattr(e, "hresult", None), getattr(e, "winerror", None)]
    for a in getattr(e, "args", ()):
        seen += a if isinstance(a, tuple) else [a]
    codes = [x & 0xFFFFFFFF for x in seen if isinstance(x, int)]
    return next((c for c in codes if c >> 16 == 0x8021), codes[0] if codes else 0)


def _error(e: Exception) -> OperationError:
    c = _code(e)
    return OperationError(ERRORS.get(c, f"เครื่องสแกนแจ้งข้อผิดพลาด (รหัส {c:08X})"))


def _items(collection):
    return [collection.Item(i) for i in range(1, collection.Count + 1)]


def _props(obj) -> dict:
    return {p.PropertyID: p for p in _items(obj.Properties)}


def _put(props: dict, key: int, value) -> bool:
    if key not in props:
        return False
    try:
        props[key].Value = value
        return True
    except Exception as e:  # drivers refuse values they do not support
        log.info("property %s=%s refused: %08X", key, value, _code(e))
        return False


def _describe(info) -> dict:
    name = next((str(p.Value) for p in _items(info.Properties) if p.Name == "Name"), info.DeviceID)
    out = {"id": info.DeviceID, "name": name, "sources": ["flatbed"], "ready": True}
    try:
        c = _props(info.Connect()).get(CAPS)
        caps = int(c.Value) if c else FLATBED
        out["sources"] = (["flatbed"] if caps & FLATBED or not caps & FEEDER else []) + ["feeder"] * bool(caps & FEEDER) \
            + ["duplex"] * bool(caps & DUPLEX)
    except Exception as e:
        out |= {"ready": False, "problem": _error(e).message}
    return out


def _list(manager) -> list[dict]:
    return [_describe(i) for i in _items(manager.DeviceInfos) if i.Type == 1]


def devices() -> list[dict]:
    return _com(_list)


def acquire(manager, p: ScanParams) -> list[bytes]:
    """Scan with a WIA device manager; returns one BMP per page side."""
    info = next((i for i in _items(manager.DeviceInfos) if i.DeviceID == p.device), None)
    if info is None:
        raise OperationError(ERRORS[NO_DEVICE])
    dev = info.Connect()
    dp = _props(dev)
    if p.source != "flatbed":
        if not _put(dp, SELECT, FEEDER | (DUPLEX if p.source == "duplex" else 0)):
            raise OperationError("เครื่องนี้เลือกถาดป้อนกระดาษแบบนี้ไม่ได้")
        _put(dp, PAGES, 1)
    elif SELECT in dp:
        _put(dp, SELECT, FLATBED)
    if not dev.Items.Count:
        raise OperationError("เครื่องสแกนไม่มีแหล่งภาพให้ใช้")
    item = dev.Items.Item(1)
    ip = _props(item)
    _put(ip, INTENT, {"color": 1, "gray": 2, "bw": 4}[p.color])
    if not (_put(ip, XRES, p.dpi) and _put(ip, YRES, p.dpi)) and XRES in ip and int(ip[XRES].Value) != p.dpi:
        raise OperationError(f"เครื่องสแกนไม่รองรับ {p.dpi} DPI ลองเลือกค่าอื่น")
    if p.paper != "max":
        w, h = (int(v * p.dpi) for v in PAPER[p.paper])
        for pos, ext, size in ((XPOS, XEXT, w), (YPOS, YEXT, h)):
            _put(ip, pos, 0)
            if not _put(ip, ext, size) and ext in ip:  # slightly smaller glass: take all of it
                top = getattr(ip[ext], "SubTypeMax", None)
                if isinstance(top, int) and 0 < top < size:
                    _put(ip, ext, top)
    out: list[bytes] = []
    while len(out) < (1 if p.source == "flatbed" else p.max_pages) and not cancel.is_set():
        try:
            im = item.Transfer(BMP)
        except Exception as e:
            if _code(e) == PAPER_EMPTY and p.source != "flatbed":
                if out:
                    break
                raise OperationError("ไม่มีกระดาษในถาดป้อน") from e
            if out:  # keep what was scanned before a jam
                log.warning("stopped after %s pages: %08X", len(out), _code(e))
                raise Partial(out, _error(e).message) from e
            raise
        out.append(bytes(bytearray(im.FileData.BinaryData)))
    return out


class Partial(OperationError):
    def __init__(self, pages: list[bytes], why: str):
        super().__init__(why)
        self.pages = pages


def to_pdf(images: list[bytes], p: ScanParams, dst: Path) -> int:
    import numpy as np
    import pymupdf
    from PIL import Image

    from image_engine.page_images import set_page_image

    d = pymupdf.open()
    for b in images:
        im = Image.open(io.BytesIO(b))
        real = im.info.get("dpi", (0, 0))[0]
        dpi = real if real and abs(real - p.dpi) < 0.1 * p.dpi else p.dpi
        if p.color == "bw":
            a = np.where(np.asarray(im.convert("L")) > 127, 255, 0).astype(np.uint8)
        elif p.color == "gray":
            a = np.asarray(im.convert("L"))
        else:
            a = np.asarray(im.convert("RGB"))[:, :, ::-1]
        page = d.new_page(width=im.width * 72 / dpi, height=im.height * 72 / dpi)
        set_page_image(page, a)
    d.save(dst, garbage=1, deflate=True)
    n = d.page_count
    d.close()
    return n


def scan(p: ScanParams, dst: Path) -> tuple[int, str]:
    """Scan to a PDF file. Returns (pages, problem that stopped the feeder early)."""
    if not _busy.acquire(blocking=False):
        raise OperationError(ERRORS[0x80210006])
    try:
        cancel.clear()
        why = ""
        try:
            images = _com(acquire, p)
        except Partial as e:
            images, why = e.pages, e.message
        if not images:
            raise OperationError("ยกเลิกการสแกนแล้ว")
        return to_pdf(images, p, dst), why
    finally:
        _busy.release()
