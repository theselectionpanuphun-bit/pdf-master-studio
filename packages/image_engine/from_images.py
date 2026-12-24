"""Pictures (JPG, PNG, TIFF, ...) to PDF pages."""
from __future__ import annotations

import io
import re
from pathlib import Path
from typing import Callable, Literal

import pymupdf
from PIL import Image, ImageCms, ImageOps, UnidentifiedImageError
from pydantic import BaseModel

from pdf_core import PDF_LOCK
from pdf_core.document import save_pdf
from shared.exceptions import LimitExceeded, PMSError

FORMATS = ("JPEG", "PNG", "BMP", "WEBP", "TIFF", "GIF")
SUFFIXES = (".jpg", ".jpeg", ".jfif", ".png", ".bmp", ".webp", ".tif", ".tiff", ".gif")
MAX_PIXELS = 160_000_000
PAPER = {"A4": (595.28, 841.89), "A5": (419.53, 595.28), "Letter": (612, 792)}


class ImagePages(BaseModel):
    size: Literal["fit", "A4", "A5", "Letter"] = "fit"  # fit: the page takes the shape of the picture, no border
    margin: Literal[0, 14, 28] = 0  # pt, only with a paper size


def natural(name: str) -> list:
    """Sort key that puts 'page 2' before 'page 10'."""
    return [(0, int(x), "") if x.isdigit() else (1, 0, x) for x in re.split(r"(\d+)", name.casefold()) if x]


def open_image(path: Path, name: str = "") -> Image.Image:
    name = name or path.name
    with open(path, "rb") as f:
        head = f.read(32)
    if head[4:8] == b"ftyp" and head[8:12] in (b"heic", b"heix", b"hevc", b"mif1", b"msf1", b"heim", b"avif"):
        raise PMSError(f"{name}: ไฟล์ HEIC/AVIF ยังเปิดไม่ได้ กรุณาแปลงเป็น JPG ก่อน "
                       "(iPhone: ตั้งค่า > กล้อง > รูปแบบ > ใช้งานได้มากที่สุด)")
    try:
        im = Image.open(path, formats=FORMATS)
    except Image.DecompressionBombError as e:
        raise LimitExceeded(f"{name}: รูปใหญ่เกินไป") from e
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError) as e:
        raise PMSError(f"{name}: ไม่ใช่ไฟล์รูปที่รองรับ หรือไฟล์เสียหาย (รองรับ JPG, PNG, BMP, WEBP, TIFF, GIF)") from e
    if im.width * im.height > MAX_PIXELS:
        im.close()
        raise LimitExceeded(f"{name}: รูปใหญ่เกินไป ({im.width}×{im.height} พิกเซล)")
    return im


def _frames(im: Image.Image) -> int:
    return getattr(im, "n_frames", 1) if im.format == "TIFF" else 1  # an animation gives its first picture only


def info(path: Path, name: str) -> dict:
    with open_image(path, name) as im:
        w, h = im.size
        if im.getexif().get(274, 1) in (5, 6, 7, 8):
            w, h = h, w
        return {"width": w, "height": h, "frames": _frames(im)}


def thumbnail(path: Path, side: int = 240) -> bytes:
    with open_image(path) as im:
        im.draft("RGB", (side * 2, side * 2))
        buf = io.BytesIO()
        try:
            t = _upright(im)
        except (OSError, ValueError, SyntaxError) as e:
            raise PMSError("ไฟล์รูปเสียหาย") from e
        t.thumbnail((side, side))
        _flat(t).convert("RGB").save(buf, "JPEG", quality=80)
        return buf.getvalue()


def _upright(im: Image.Image) -> Image.Image:
    return ImageOps.exif_transpose(im)


def _flat(im: Image.Image) -> Image.Image:
    """Transparent parts become white paper."""
    if im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info:
        im = im.convert("RGBA")
        bg = Image.new("RGB", im.size, "white")
        bg.paste(im, mask=im.getchannel("A"))
        return bg
    return im


def _pixels(im: Image.Image) -> Image.Image:
    """1-bit, 8-bit gray or sRGB, as the picture is meant to look."""
    icc = im.info.get("icc_profile")
    if im.mode.startswith(("I", "F")):  # 16-bit gray
        lo_hi = 65535 if im.mode.startswith("I;16") or (im.getextrema()[1] or 0) > 255 else 255
        im = im.convert("F").point(lambda v: v * (255 / lo_hi)).convert("L")
    im = _flat(im)
    if icc and im.mode in ("RGB", "CMYK", "L"):
        try:
            src = ImageCms.ImageCmsProfile(io.BytesIO(icc))
            out = "L" if im.mode == "L" else "RGB"
            if out == "RGB":
                im = ImageCms.profileToProfile(im, src, ImageCms.createProfile("sRGB"), outputMode="RGB")
        except (ImageCms.PyCMSError, OSError, ValueError):
            pass  # a broken profile: use the plain values
    return im if im.mode in ("1", "L", "RGB") else im.convert("RGB")


def _bare_jpeg(data: bytes) -> bytes | None:
    """The same compressed picture without EXIF (camera, place, time), comments or thumbnails. None if unusual."""
    out, i = bytearray(b"\xff\xd8"), 2
    while i + 4 <= len(data):
        if data[i] != 0xFF:
            return None
        m = data[i + 1]
        if m == 0xFF:
            i += 1
            continue
        n = int.from_bytes(data[i + 2:i + 4], "big")
        if m == 0xDA:
            end = data.rfind(b"\xff\xd9")
            return bytes(out + data[i:end + 2]) if end > i else None
        if not (0xE1 <= m <= 0xEF and m != 0xEE or m == 0xFE):  # APP14 tells how the colours are stored
            out += data[i:i + 2 + n]
        i += 2 + n
    return None


def _is_srgb(im: Image.Image) -> bool:
    icc = im.info.get("icc_profile")
    if not icc:
        return True
    try:
        return "sRGB" in ImageCms.getProfileDescription(ImageCms.ImageCmsProfile(io.BytesIO(icc)))
    except (ImageCms.PyCMSError, OSError):
        return True


def _stream(im: Image.Image, path: Path) -> tuple[bytes, tuple[int, int]]:
    """Image file to embed: the original JPEG data where possible, lossless for lossless sources."""
    im.load()  # finds truncated files
    if im.format == "JPEG" and im.mode in ("L", "RGB") and im.getexif().get(274, 1) == 1 and _is_srgb(im):
        if raw := _bare_jpeg(path.read_bytes()):
            return raw, im.size
    lossy = im.format in ("JPEG", "WEBP")
    out = _pixels(_upright(im))
    out.info = {}
    buf = io.BytesIO()
    if lossy:
        out.save(buf, "JPEG", quality=95, subsampling=0)
    else:
        out.save(buf, "PNG")
    return buf.getvalue(), out.size


def _dpi(im: Image.Image) -> float | None:
    try:
        x, y = (float(v) for v in im.info.get("dpi", (0, 0)))
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    return x if 100 <= x <= 2400 and abs(x - y) < 0.05 * x else None  # 72 and 96 are only defaults


def _page_size(w: int, h: int, dpi: float | None, p: ImagePages) -> tuple[float, float, pymupdf.Rect]:
    """Page width and height, and where the picture goes."""
    if p.size == "fit":
        if dpi and max(w, h) / dpi <= 17 and min(w, h) / dpi >= 1:  # a real scan, up to A3
            s = 72 / dpi
        else:
            a, b = sorted(PAPER["A4"])
            s = min(a / min(w, h), b / max(w, h))
        pw, ph = max(w * s, 36), max(h * s, 36)
        room, m = (pw, ph), 0
    else:
        a, b = PAPER[p.size]
        pw, ph = (b, a) if w > h else (a, b)
        m = p.margin
        room = (pw - 2 * m, ph - 2 * m)
        s = min(room[0] / w, room[1] / h)
    x, y = m + (room[0] - w * s) / 2, m + (room[1] - h * s) / 2
    return pw, ph, pymupdf.Rect(x, y, x + w * s, y + h * s)


def build(files: list[tuple[Path, str]], p: ImagePages, dst: Path, max_pages: int = 5000,
          progress: Callable[[int, int], None] = lambda a, b: None) -> int:
    """One page per picture (per frame of a TIFF), in the given order. Returns the number of pages."""
    with PDF_LOCK:
        doc = pymupdf.open()
    try:
        for n, (path, name) in enumerate(files):
            progress(n, len(files))
            with open_image(path, name) as im:
                for f in range(_frames(im)):
                    if doc.page_count >= max_pages:
                        raise LimitExceeded(f"เกินขีดจำกัด {max_pages} หน้า")
                    try:
                        im.seek(f)
                        dpi = _dpi(im)
                        data, (w, h) = _stream(im, path)
                    except (OSError, ValueError, SyntaxError, EOFError) as e:
                        raise PMSError(f"{name}: ไฟล์รูปเสียหายหรือไม่ครบ") from e
                    with PDF_LOCK:
                        pw, ph, box = _page_size(w, h, dpi, p)
                        page = doc.new_page(width=pw, height=ph)
                        page.insert_image(box, stream=data, keep_proportion=False)
        with PDF_LOCK:
            save_pdf(doc, dst)
            return doc.page_count
    finally:
        with PDF_LOCK:
            doc.close()
