"""Reading and replacing the scan image behind a PDF page at its native resolution."""
from __future__ import annotations

import io
from dataclasses import dataclass

import cv2
import numpy as np
import pymupdf
from PIL import Image

from pdf_core import content as C
from pdf_core.rendering import page_array, to_array


@dataclass
class ScanImage:
    xref: int
    name: str
    dpi: float
    rect: pymupdf.Rect  # view space


def scan_image(page, min_cover: float = 0.6) -> ScanImage | None:
    """The single image that covers most of the page, if the page is a scan."""
    with C.objects_detached(page):
        names = {i[0]: i[7] for i in page.get_images(full=True) if i[9] == 0}
        best, cover = None, min_cover
        for i in page.get_image_info(xrefs=True):
            r = pymupdf.Rect(i["bbox"]) * page.rotation_matrix
            frac = abs(r & page.rect) / max(abs(page.rect), 1)
            if i["xref"] in names and frac > cover:
                sideways = abs(i["transform"][1]) > abs(i["transform"][0])
                w_pt = pymupdf.Rect(i["bbox"]).height if sideways else pymupdf.Rect(i["bbox"]).width
                best, cover = ScanImage(i["xref"], names[i["xref"]], i["width"] / w_pt * 72, r), frac
        return best


def read_image(doc, xref: int) -> np.ndarray:
    pm = pymupdf.Pixmap(doc, xref)
    if pm.colorspace is None or pm.colorspace.n not in (1, 3):
        pm = pymupdf.Pixmap(pymupdf.csRGB, pm)
    if pm.alpha:
        pm = pymupdf.Pixmap(pm, 0)
    a = to_array(pm)
    return a.copy() if a.ndim == 2 else cv2.cvtColor(a, cv2.COLOR_RGB2BGR)


def embed(doc, img: np.ndarray, quality: int = 92) -> int:
    """Store pixels as an image XObject: 1-bit lossless for B&W, high-quality JPEG otherwise."""
    h, w = img.shape[:2]
    head = f"/Type/XObject/Subtype/Image/Width {w}/Height {h}"
    if img.ndim == 2 and not np.any((img != 0) & (img != 255)):
        return C.new_stream(doc, np.packbits(img > 0, axis=1).tobytes(),
                            f"{head}/ColorSpace/DeviceGray/BitsPerComponent 1")
    pil = Image.fromarray(img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
    buf = io.BytesIO()
    pil.save(buf, "JPEG", quality=quality, subsampling=0, optimize=True)
    x = doc.get_new_xref()
    doc.update_object(x, f"<<{head}/ColorSpace/{'DeviceGray' if img.ndim == 2 else 'DeviceRGB'}/BitsPerComponent 8>>")
    doc.update_stream(x, buf.getvalue(), compress=False)
    doc.xref_set_key(x, "Filter", "/DCTDecode")
    return x


def swap_image(page, scan: ScanImage, img: np.ndarray, quality: int = 92) -> None:
    """Point this page's image name at new pixels; other pages sharing the image are unaffected."""
    C.add_resource(page, "XObject", scan.name, embed(page.parent, img, quality))


def rasterize_page(page, dpi: float) -> np.ndarray:
    with C.objects_detached(page):
        return cv2.cvtColor(page_array(page, dpi), cv2.COLOR_RGB2BGR)


def set_page_image(page, img: np.ndarray, size: tuple[float, float] | None = None, quality: int = 92) -> None:
    """Replace the page's own content with one full-page image (objects stay on top)."""
    doc = page.parent
    _, objs = C.split_contents(page)
    if size:
        page.set_rotation(0)
        for key in ("MediaBox", "CropBox"):
            C.set_box(page, key, [0, 0, *size])
    w, h = page.rect.width, page.rect.height
    x = embed(doc, img, quality)
    C.add_resource(page, "XObject", f"PMSI{x}", x)
    m = pymupdf.Matrix(w, 0, 0, -h, 0, h) * C.view_to_pdf(page)
    C.set_contents(page, [C.new_stream(doc, f"q {C.mat_str(m)} cm /PMSI{x} Do Q\n".encode())], objs)
