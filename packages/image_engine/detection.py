"""Skew, content bounds, black borders and page boundary detection on grayscale/BGR arrays."""
from __future__ import annotations

import cv2
import numpy as np


def ink_mask(gray: np.ndarray) -> np.ndarray:
    """True where there is foreground, robust to uneven lighting."""
    g = cv2.GaussianBlur(gray, (3, 3), 0)
    bg = cv2.medianBlur(cv2.dilate(g, np.ones((9, 9), np.uint8)), 21)
    return cv2.subtract(bg, g) > 40


def border_box(gray: np.ndarray, dark: int = 70) -> tuple[int, int, int, int]:
    """(x0, y0, x1, y1) left after trimming solid dark scanner borders from the edges."""
    h, w = gray.shape
    d = gray < dark

    def trim(frac: np.ndarray) -> int:
        n, last, limit = 0, 0, max(3, len(frac) // 150)
        for i in range(int(len(frac) * 0.35)):
            if frac[i] > 0.6:
                last, n = i + 1, 0
            else:
                n += 1
                if n > limit:
                    break
        return last

    rows, cols = d.mean(1), d.mean(0)
    t, b = trim(rows), trim(rows[::-1])
    if t + b < h:
        cols = d[t:h - b].mean(0)
    l, r = trim(cols), trim(cols[::-1])
    return l, t, w - r, h - b


def content_box(gray: np.ndarray, borders: bool = True) -> tuple[int, int, int, int] | None:
    x0, y0, x1, y1 = border_box(gray) if borders else (0, 0, gray.shape[1], gray.shape[0])
    inset = 2 if borders and (x0, y0, x1, y1) != (0, 0, gray.shape[1], gray.shape[0]) else 0
    sub = gray[y0 + inset:y1 - inset, x0 + inset:x1 - inset]
    if sub.size == 0:
        return None
    m = ink_mask(sub) | (sub < 110)
    n, _, stats, _ = cv2.connectedComponentsWithStats(m.astype(np.uint8), connectivity=8)
    min_area = max(4, sub.size // 400_000)  # ignore dust
    keep = stats[1:][stats[1:, cv2.CC_STAT_AREA] >= min_area] if n > 1 else []
    if len(keep) == 0:
        return None
    l, t = keep[:, 0].min(), keep[:, 1].min()
    r, b = (keep[:, 0] + keep[:, 2]).max(), (keep[:, 1] + keep[:, 3]).max()
    return int(l + x0 + inset), int(t + y0 + inset), int(r + x0 + inset), int(b + y0 + inset)


def _profile_score(xs, ys, deg: float) -> float:
    a = np.deg2rad(deg)
    r = ys * np.cos(a) - xs * np.sin(a)
    r -= r.min()
    h = np.bincount(r.astype(np.int32)).astype(np.float64)
    return float(np.sum(np.diff(h) ** 2))


def _edge_skew(gray: np.ndarray) -> float | None:
    """Angle of long straight edges (page borders, table rules)."""
    lines = cv2.HoughLinesP(cv2.Canny(gray, 50, 150), 1, np.pi / 1800, 120,
                            minLineLength=min(gray.shape) // 3, maxLineGap=8)
    if lines is None:
        return None
    ang, wt = [], []
    for x0, y0, x1, y1 in np.asarray(lines).reshape(-1, 4).astype(float):
        a = (np.degrees(np.arctan2(y1 - y0, x1 - x0)) + 45) % 90 - 45
        if abs(a) <= 16:
            ang.append(a)
            wt.append(np.hypot(x1 - x0, y1 - y0))
    if not ang:
        return None
    o = np.argsort(ang)
    c = np.cumsum(np.array(wt)[o])
    return float(np.array(ang)[o][np.searchsorted(c, c[-1] / 2)])


def detect_skew(gray: np.ndarray, limit: float = 15.0) -> dict:
    """Clockwise skew of the content in degrees, with a 0-1 confidence and the method used."""
    k = 1100 / max(gray.shape)
    g = cv2.resize(gray, None, fx=k, fy=k, interpolation=cv2.INTER_AREA) if k < 1 else gray
    x0, y0, x1, y1 = border_box(g)
    m = ink_mask(g)
    pad = 6
    mask = np.zeros_like(m)
    mask[y0 + pad:y1 - pad, x0 + pad:x1 - pad] = m[y0 + pad:y1 - pad, x0 + pad:x1 - pad]
    # drop big blobs (photos, borders) that carry no text direction
    n, lab, st, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8))
    big = np.where((st[:, 3] > g.shape[0] * 0.08) & (st[:, 2] > 4))[0]
    big = big[big != 0]
    text = mask & ~np.isin(lab, big) if len(big) else mask
    ys, xs = np.nonzero(text)
    if len(xs) > 400:
        if len(xs) > 60_000:
            sel = np.random.default_rng(0).choice(len(xs), 60_000, replace=False)
            xs, ys = xs[sel], ys[sel]
        xs, ys = xs.astype(np.float64), ys.astype(np.float64)
        coarse = np.arange(-limit, limit + 0.01, 0.5)
        sc = np.array([_profile_score(xs, ys, a) for a in coarse])
        best = coarse[sc.argmax()]
        fine = np.arange(best - 0.6, best + 0.601, 0.05)
        fs = np.array([_profile_score(xs, ys, a) for a in fine])
        i = int(fs.argmax())
        angle = float(fine[i])
        if 0 < i < len(fine) - 1:  # parabolic refinement
            a, b, c = fs[i - 1:i + 2]
            if a - 2 * b + c:
                angle += 0.05 * 0.5 * (a - c) / (a - 2 * b + c)
        conf = float(np.clip((sc.max() / (np.median(sc) + 1e-9) - 1.15) / 1.5, 0, 1))
        if conf >= 0.15:
            return {"angle": round(float(np.clip(angle, -limit, limit)), 2), "confidence": round(conf, 2),
                    "method": "text"}
    e = _edge_skew(g)
    if e is not None and abs(e) <= limit:
        return {"angle": round(e, 2), "confidence": 0.5, "method": "edges"}
    return {"angle": 0.0, "confidence": 0.0, "method": "none"}


def order_corners(p: np.ndarray) -> np.ndarray:
    """-> top-left, top-right, bottom-right, bottom-left"""
    p = np.asarray(p, np.float32).reshape(4, 2)
    s, d = p.sum(1), p[:, 0] - p[:, 1]
    return np.array([p[s.argmin()], p[d.argmax()], p[s.argmax()], p[d.argmin()]], np.float32)


def page_boundary(bgr: np.ndarray) -> np.ndarray | None:
    """Corners of a sheet photographed against a background, or None when not clear."""
    k = 900 / max(bgr.shape[:2])
    s = cv2.resize(bgr, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
    g = cv2.GaussianBlur(cv2.cvtColor(s, cv2.COLOR_BGR2GRAY), (5, 5), 0)
    total, best, area = g.size, None, 0.0
    _, otsu = cv2.threshold(g, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    edges = cv2.dilate(cv2.Canny(g, 40, 120), np.ones((3, 3), np.uint8))
    for img in (cv2.morphologyEx(otsu, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8)), edges):
        for c in cv2.findContours(img, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]:
            hull = cv2.convexHull(c)
            a = cv2.contourArea(hull)
            if not 0.2 * total < a < 0.985 * total or a <= area:
                continue
            for eps in (0.02, 0.03, 0.05):
                q = cv2.approxPolyDP(hull, eps * cv2.arcLength(hull, True), True)
                if len(q) == 4 and cv2.contourArea(q) > 0.9 * a:
                    best, area = order_corners(q) / k, a
                    break
    return best
