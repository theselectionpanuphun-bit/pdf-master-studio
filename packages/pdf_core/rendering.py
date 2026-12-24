from __future__ import annotations

import numpy as np
import pymupdf

MAX_PIXELS = 120_000_000


def pixmap(page, dpi: float = 96, gray: bool = False, alpha: bool = False, annots: bool = True) -> pymupdf.Pixmap:
    k = dpi / 72
    area = page.rect.width * page.rect.height * k * k
    if area > MAX_PIXELS:  # guard against absurd page sizes exhausting memory
        k *= (MAX_PIXELS / area) ** 0.5
    return page.get_pixmap(matrix=pymupdf.Matrix(k, k), alpha=alpha, annots=annots,
                           colorspace=pymupdf.csGRAY if gray else pymupdf.csRGB)


def to_array(pm: pymupdf.Pixmap) -> np.ndarray:
    a = np.frombuffer(pm.samples, np.uint8).reshape(pm.height, pm.stride)[:, :pm.width * pm.n]
    return a.reshape(pm.height, pm.width) if pm.n == 1 else a.reshape(pm.height, pm.width, pm.n)


def page_array(page, dpi: float = 150, gray: bool = False) -> np.ndarray:
    return to_array(pixmap(page, dpi, gray)).copy()


def render_png(page, dpi: float = 96, annots: bool = True) -> bytes:
    return pixmap(page, dpi, annots=annots).tobytes("png")
