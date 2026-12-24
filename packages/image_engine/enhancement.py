"""Scan clean-up filters. Each takes/returns uint8 BGR or gray; strengths are 0-100."""
from __future__ import annotations

from typing import Literal

import cv2
import numpy as np
from pydantic import BaseModel, Field

from .detection import border_box

S = Field(0, ge=0, le=100)


class EnhanceParams(BaseModel):
    remove_black_border: bool = False
    restore: int = S            # faded text and stains
    remove_shadow: int = S
    remove_background: int = S  # coloured paper / light watermarks -> white
    whiten: int = S
    denoise: int = S            # sensor grain
    remove_noise: int = S       # isolated specks
    auto_contrast: int = S
    brightness: int = Field(0, ge=-100, le=100)
    contrast: int = Field(0, ge=-100, le=100)
    sharpness: int = S
    text_sharpen: int = S
    color_mode: Literal["keep", "grayscale", "bw", "adaptive"] = "keep"
    threshold: int = Field(0, ge=0, le=255)       # bw: 0 = automatic (Otsu)
    adaptive_strength: int = Field(50, ge=0, le=100)
    upscale: float = Field(1, ge=1, le=3)

    def is_noop(self) -> bool:
        return self == EnhanceParams(threshold=self.threshold, adaptive_strength=self.adaptive_strength)


PRESETS: dict[str, dict] = {
    "document_cleanup": dict(remove_black_border=True, remove_shadow=80, whiten=60, denoise=15, remove_noise=40,
                             text_sharpen=35),
    "photo_of_document": dict(remove_shadow=100, whiten=70, denoise=25, auto_contrast=40, text_sharpen=40),
    "faded_text": dict(restore=70, auto_contrast=60, whiten=40, text_sharpen=50),
    "black_and_white": dict(remove_black_border=True, remove_shadow=80, remove_noise=50, color_mode="adaptive"),
}


def _blend(a, b, strength: float):
    return cv2.addWeighted(a, 1 - strength, b, strength, 0)


def _lum(img):
    return img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)


def _background(channel: np.ndarray) -> np.ndarray:
    """Illumination estimate: text removed by closing on a small copy, then smoothed."""
    h, w = channel.shape
    k = 400 / max(h, w)
    s = cv2.resize(channel, None, fx=k, fy=k, interpolation=cv2.INTER_AREA) if k < 1 else channel
    s = cv2.morphologyEx(s, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (15, 15)))
    s = cv2.GaussianBlur(cv2.medianBlur(s, 15), (0, 0), 5)
    return np.maximum(cv2.resize(s, (w, h), interpolation=cv2.INTER_CUBIC), 1)


def _per_channel(img, fn):
    return fn(img) if img.ndim == 2 else cv2.merge([fn(c) for c in cv2.split(img)])


def remove_shadow(img, v: int):
    """Flatten uneven lighting but keep the paper's overall colour."""
    def f(c):
        bg = _background(c)
        return cv2.divide(c, bg, scale=float(np.percentile(bg, 90)))
    return _blend(img, _per_channel(img, f), v / 100)


def remove_background(img, v: int):
    return _blend(img, _per_channel(img, lambda c: cv2.divide(c, _background(c), scale=255)), v / 100)


def levels(img, lo: float, hi: float):
    lut = np.clip((np.arange(256) - lo) * 255.0 / max(hi - lo, 1), 0, 255).astype(np.uint8)
    return cv2.LUT(img, lut)


def whiten(img, v: int):
    g = _lum(img)
    paper = float(np.bincount(g[g > 100].ravel(), minlength=256).argmax()) if (g > 100).any() else 255
    return levels(img, 0, 255 - (255 - max(paper - 12, 120)) * v / 100)


def auto_contrast(img, v: int):
    lo, hi = np.percentile(_lum(img), (1, 97))
    return _blend(img, levels(img, lo, hi), v / 100) if hi - lo > 20 else img


def unsharp(img, amount: float, sigma: float):
    return cv2.addWeighted(img, 1 + amount, cv2.GaussianBlur(img, (0, 0), sigma), -amount, 0)


def text_sharpen(img, v: int):
    """Sharpen only around strokes so paper texture is not amplified."""
    g = _lum(img)
    edge = cv2.GaussianBlur(cv2.dilate(cv2.morphologyEx(g, cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8)),
                                       np.ones((3, 3), np.uint8)), (0, 0), 1.5)
    a = np.clip((edge.astype(np.float32) - 25) / 60, 0, 1)
    a = a if img.ndim == 2 else a[..., None]
    sharp = unsharp(img, 1.8 * v / 100, 1.2).astype(np.float32)
    return (img * (1 - a) + sharp * a).astype(np.uint8)


def denoise(img, v: int):
    h = 1 + v * 0.14
    if img.ndim == 2:
        return cv2.fastNlMeansDenoising(img, None, h, 5, 15)
    return cv2.fastNlMeansDenoisingColored(img, None, h, h, 5, 15)


def remove_specks(img, v: int):
    """Whiten tiny isolated blobs; dots close to larger strokes (Thai marks, i-dots) are kept."""
    g = _lum(img)
    _, m = cv2.threshold(g, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    n, lab, st, _ = cv2.connectedComponentsWithStats(m, connectivity=8)
    if n < 2:
        return img
    limit = max(2, (max(g.shape) / 3500) ** 2 * (4 + v * 0.45))
    small = st[:, cv2.CC_STAT_AREA] <= limit
    small[0] = False
    big = np.isin(lab, np.where(~small)[0][1:]) if (~small).sum() > 1 else np.zeros_like(lab, bool)
    r = max(3, round(max(g.shape) / 350))
    near = cv2.dilate(big.astype(np.uint8), np.ones((2 * r + 1, 2 * r + 1), np.uint8)) > 0
    protected = np.zeros(n, bool)
    protected[np.unique(lab[near])] = True
    kill = np.isin(lab, np.where(small & ~protected)[0])
    if not kill.any():
        return img
    kill = cv2.dilate(kill.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    out = img.copy()
    out[kill] = _per_channel(img, _background)[kill]
    return out


def remove_black_border(img):
    x0, y0, x1, y1 = border_box(_lum(img))
    h, w = img.shape[:2]
    if (x0, y0, x1, y1) == (0, 0, w, h):
        return img
    out, p = img.copy(), max(1, round(max(h, w) / 1200))
    for sl in ((slice(0, y0 + p if y0 else 0),), (slice(y1 - p if y1 < h else h, h),),
               (slice(None), slice(0, x0 + p if x0 else 0)), (slice(None), slice(x1 - p if x1 < w else w, w))):
        out[sl] = 255
    return out


def restore(img, v: int):
    base = remove_background(img, 100)
    lab = base if base.ndim == 2 else cv2.cvtColor(base, cv2.COLOR_BGR2LAB)
    l = lab if lab.ndim == 2 else lab[..., 0]
    # darken faint strokes: gamma on the ink side only
    lut = (255 * (np.arange(256) / 255.0) ** (1 + v / 40)).astype(np.uint8)
    l2 = cv2.LUT(l, lut)
    if lab.ndim == 3:
        lab = lab.copy()
        lab[..., 0] = l2
        l2 = cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)
    return _blend(img, l2, min(1, 0.3 + v / 100))


def enhance(img: np.ndarray, p: EnhanceParams) -> np.ndarray:
    if p.color_mode != "keep":
        img = _lum(img)
    if p.upscale > 1:
        img = cv2.resize(img, None, fx=p.upscale, fy=p.upscale, interpolation=cv2.INTER_LANCZOS4)
        img = unsharp(img, 0.5, p.upscale * 0.7)
    if p.remove_black_border:
        img = remove_black_border(img)
    for value, fn in ((p.restore, restore), (p.remove_shadow, remove_shadow),
                      (p.remove_background, remove_background), (p.denoise, denoise),
                      (p.remove_noise, remove_specks), (p.auto_contrast, auto_contrast), (p.whiten, whiten)):
        if value:
            img = fn(img, value)
    if p.brightness or p.contrast:
        k = 1 + p.contrast / 100 if p.contrast < 0 else 1 + p.contrast / 50
        img = cv2.LUT(img, np.clip((np.arange(256) - 128) * k + 128 + p.brightness * 1.28, 0, 255).astype(np.uint8))
    if p.sharpness:
        img = unsharp(img, p.sharpness / 50, 1.0)
    if p.text_sharpen:
        img = text_sharpen(img, p.text_sharpen)
    if p.color_mode == "bw":
        flag = cv2.THRESH_BINARY + (0 if p.threshold else cv2.THRESH_OTSU)
        img = cv2.threshold(img, p.threshold, 255, flag)[1]
    elif p.color_mode == "adaptive":
        block = max(15, round(max(img.shape) / 60)) | 1
        img = cv2.adaptiveThreshold(cv2.GaussianBlur(img, (3, 3), 0), 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                                    cv2.THRESH_BINARY, block, 22 - p.adaptive_strength * 0.2)
    return img


def warp_perspective(img: np.ndarray, corners: np.ndarray) -> np.ndarray:
    tl, tr, br, bl = c = np.asarray(corners, np.float32)
    w = round(max(np.linalg.norm(tr - tl), np.linalg.norm(br - bl)))
    h = round(max(np.linalg.norm(bl - tl), np.linalg.norm(br - tr)))
    m = cv2.getPerspectiveTransform(c, np.array([[0, 0], [w, 0], [w, h], [0, h]], np.float32))
    return cv2.warpPerspective(img, m, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
