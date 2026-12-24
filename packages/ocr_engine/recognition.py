"""Tesseract driver (separate process, so a crash cannot take the app down)."""
from __future__ import annotations

import csv
import difflib
import io
import os
import re
import subprocess
import sys
import tempfile
from statistics import median

import cv2
import numpy as np

from pdf_core.shaping import THAI, normalize_thai
from shared.config import get_settings
from shared.exceptions import OCRUnavailable, OperationError

from . import tables as T
from .layout import is_thai_words, split_mark_rows, to_lines, union

LANGS = {"tha": "ไทย", "eng": "English"}
_NOWIN = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}


def status() -> dict:
    s = get_settings()
    exe, data = s.find_tesseract(), s.find_tessdata()
    langs = [l for l in LANGS if data and os.path.isfile(os.path.join(data, f"{l}.traineddata"))]
    return {"available": bool(exe and langs), "languages": langs}


def _tesseract(images: list[np.ndarray], dpi: float, langs: str, psm: int) -> list[dict]:
    """TSV rows for all images (page_num tells them apart), from a single process."""
    s = get_settings()
    exe, data = s.find_tesseract(), s.find_tessdata()
    if not exe or not data:
        raise OCRUnavailable("ไม่พบ Tesseract OCR หรือไฟล์ภาษา ดูวิธีติดตั้งใน INSTALLATION.md")
    if missing := [l for l in langs.split("+") if not os.path.isfile(os.path.join(data, f"{l}.traineddata"))]:
        raise OCRUnavailable(f"ไม่มีไฟล์ภาษา OCR: {', '.join(missing)}")
    env = {**os.environ, "OMP_THREAD_LIMIT": "1"}  # pages run in parallel instead
    with tempfile.TemporaryDirectory(prefix="pms-ocr-") as tmp:
        names = []
        for i, img in enumerate(images):
            names.append(f"{i}.png")
            with open(os.path.join(tmp, names[-1]), "wb") as f:
                f.write(cv2.imencode(".png", img, [cv2.IMWRITE_PNG_COMPRESSION, 1])[1].tobytes())
        with open(os.path.join(tmp, "list.txt"), "w") as f:
            f.write("\n".join(names) + "\n")
        try:
            r = subprocess.run(
                [exe, "list.txt", "-", "--tessdata-dir", os.path.abspath(data), "--dpi", str(round(dpi)),
                 "-l", langs, "--psm", str(psm), "-c", "tessedit_create_tsv=1"],
                cwd=tmp, capture_output=True, timeout=s.ocr_timeout_s, env=env, **_NOWIN)
        except subprocess.TimeoutExpired as e:
            raise OperationError("OCR ใช้เวลานานเกินกำหนด ลองลด DPI") from e
    if r.returncode:
        raise OperationError("OCR ล้มเหลว: " + r.stderr.decode("utf-8", "replace")[-300:])
    rows = csv.DictReader(io.StringIO(r.stdout.decode("utf-8")), delimiter="\t", quoting=csv.QUOTE_NONE)
    return [x for x in rows if x["level"] == "5" and (x["text"] or "").strip()]


def _word(r: dict, k: float, key: tuple, dx: int = 0, dy: int = 0) -> dict:
    x, y, w, h = (int(r[c]) for c in ("left", "top", "width", "height"))
    return {"text": normalize_thai(r["text"].strip()), "conf": round(float(r["conf"]), 1), "key": key,
            "bbox": [round(v * k, 2) for v in (x + dx, y + dy, x + dx + w, y + dy + h)]}


def _rejoin_marks(gray, dpi, langs, words, k) -> list[dict]:
    """Re-read lines whose tone marks were segmented into a row of their own."""
    pairs = split_mark_rows(words)
    if not pairs:
        return words
    crops, where, drop = [], [], set()
    for a, b in pairs:
        x0, y0, x1, y1 = union(w["bbox"] for w in words if w["key"] in (a, b))
        p = 0.12 * (y1 - y0)
        px = [max(0, round(v / k)) for v in (x0 - p, y0 - p, x1 + p, y1 + p)]
        crops.append(cv2.copyMakeBorder(gray[px[1]:px[3], px[0]:px[2]], 12, 12, 12, 12, cv2.BORDER_CONSTANT, value=255))
        where.append((b, px[0] - 12, px[1] - 12))
        drop |= {a, b}
    again: dict = {}
    for r in _tesseract(crops, dpi, langs, 7):
        key, dx, dy = where[int(r["page_num"]) - 1]
        again.setdefault(key, []).append(_word(r, k, key, dx, dy))
    out, done = [], set()
    for w in words:
        if w["key"] not in drop:
            out.append(w)
        elif w["key"] in again and w["key"] not in done:  # keep reading order
            out += again[w["key"]]
            done.add(w["key"])
        elif not any(w["key"] in p and p[1] in again for p in pairs):
            out.append(w)
    return out


_TONES = re.compile(r"[\u0e47-\u0e4e\s]")


def _by_line(words) -> dict[tuple, list[dict]]:
    rows: dict[tuple, list[dict]] = {}
    for w in words:
        rows.setdefault(w["key"], []).append(w)
    return rows


def _replace(words, key, old: list[dict], new: list[dict]) -> list[dict]:
    """Swap some words of a line for others, keeping the order of everything else."""
    ids, out, done = {id(w) for w in old}, [], False
    for w in words:
        if id(w) not in ids:
            out.append(w)
        elif not done:
            out += new
            done = True
    return out


def _crop(gray, box, k):
    x0, y0, x1, y1 = (round(v / k) for v in box)
    x0, y0 = max(x0, 0), max(y0, 0)
    c = gray[y0:y1, x0:x1]
    pad = max(8, round(0.12 * (y1 - y0)))
    return cv2.copyMakeBorder(c, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=255), x0 - pad, y0 - pad


def _restore_marks(gray, dpi, langs, words, k) -> list[dict]:
    """Tesseract drops the upper tone marks of lines that stand alone. The evidence is ink sitting just above
    a Thai line that belongs to no word: read those lines again on their own."""
    if "tha" not in langs:
        return words
    n, _, stats, mid = cv2.connectedComponentsWithStats((gray < 140).astype(np.uint8), connectivity=8)
    boxes = np.array([w["bbox"] for w in words]) / k if words else np.zeros((0, 4))
    todo = []
    for key, ws in _by_line(words).items():
        if not any(THAI.search(w["text"]) for w in ws):
            continue
        hs = [w["bbox"][3] - w["bbox"][1] for w in ws]
        ws_ok = [w for w, h in zip(ws, hs) if h <= 1.8 * median(hs)]
        x0, y0, x1, y1 = (v / k for v in union(w["bbox"] for w in ws_ok))
        h = y1 - y0
        cx, cy = mid[:, 0], mid[:, 1]
        c = np.flatnonzero((cx > x0) & (cx < x1) & (cy > y0 - 0.4 * h) & (cy < y0 + 0.35 * h)
                           & (stats[:, 3] < 0.4 * h) & (stats[:, 3] > 0.06 * h) & (stats[:, 2] < 0.6 * h))
        c = [i for i in c if i and not np.any((boxes[:, 0] <= cx[i]) & (cx[i] <= boxes[:, 2])
                                              & (boxes[:, 1] <= cy[i]) & (cy[i] <= boxes[:, 3]))]
        if c:
            top = min(y0, stats[c, 1].min()) - 0.04 * h
            todo.append((key, ws, _crop(gray, [x0 * k, top * k, x1 * k, (y1 + 0.04 * h) * k], k), median(hs)))
    if not todo:
        return words
    again: dict[int, list[dict]] = {}
    for r in _tesseract([t[2][0] for t in todo], dpi, langs, 7):
        i = int(r["page_num"]) - 1
        again.setdefault(i, []).append(_word(r, k, todo[i][0], *todo[i][2][1:]))
    for i, new in again.items():
        key, ws, _, h = todo[i]
        good = [w for w in ws if w["conf"] >= 75 and re.search("[A-Za-z0-9]", w["text"]) and not THAI.search(w["text"])]
        new = [w for w in new if not any(g["bbox"][0] < (w["bbox"][0] + w["bbox"][2]) / 2 < g["bbox"][2] for g in good)]
        a, b = ("".join(c for w in x for c in w["text"] if THAI.match(c)) for x in ([w for w in ws if w not in good], new))
        same = difflib.SequenceMatcher(None, _TONES.sub("", a), _TONES.sub("", b), autojunk=False).ratio()
        if len(_TONES.findall(b)) > len(_TONES.findall(a)) and same > 0.85:  # only marks may appear, not other text
            for w in new:
                w["h"] = h  # these boxes include the marks; spacing is judged on the usual height
            words = _replace(words, key, ws, sorted(good + new, key=lambda w: w["bbox"][0]))
    return words


def _other_language(gray, dpi, langs, words, k, model: str) -> list[dict]:
    """With both languages loaded, an English word in a Thai line may come back as Thai digits and symbols, and
    the reverse. Doubtful words are read again with one language only and replaced when that is clearly better."""
    if set(langs.split("+")) != {"tha", "eng"}:
        return words
    odd = re.compile("[\u0e50-\u0e59|\\[\\]!]|[\u0e01-\u0e4e][A-Za-z]|[A-Za-z][\u0e01-\u0e4e]")

    def bad(w):
        if model == "tha":
            return w["conf"] < 60 and not THAI.search(w["text"])
        return w["conf"] < 60 or odd.search(w["text"])

    todo = []
    for key, ws in _by_line(words).items():
        run: list[dict] = []
        for w in [*ws, None]:
            if w and bad(w):
                run.append(w)
            elif run:
                box = union(x["bbox"] for x in run)
                if sum(len(x["text"]) for x in run) > 1 and len(todo) < 200:
                    h = box[3] - box[1]
                    todo.append((key, run, _crop(gray, [box[0] - 0.05 * h, box[1] - 0.05 * h, box[2] + 0.05 * h,
                                                        box[3] + 0.05 * h], k)))
                run = []
    if not todo:
        return words
    again: dict[int, list[dict]] = {}
    for r in _tesseract([t[2][0] for t in todo], dpi, model, 7):
        i = int(r["page_num"]) - 1
        again.setdefault(i, []).append(_word(r, k, todo[i][0], *todo[i][2][1:]))
    mean = lambda ws: sum(w["conf"] * len(w["text"]) for w in ws) / sum(len(w["text"]) for w in ws)  # noqa: E731
    for i, new in again.items():
        key, old, _ = todo[i]
        text = "".join(w["text"] for w in new)
        fits = is_thai_words(text) if model == "tha" else (
            re.search("[A-Za-z0-9]{2}", text) and not is_thai_words("".join(w["text"] for w in old)))
        if fits and mean(new) >= 80 and mean(new) > mean(old) + 5:
            words = _replace(words, key, old, new)
    return words


def _missed_cells(gray, dpi, langs, grids, words, k) -> list[dict]:
    """Page segmentation often skips table cells holding one or two characters: read those alone."""
    from image_engine.detection import ink_mask

    crops, where = [], []
    for g in grids:
        for *_, (x0, y0, x1, y1) in g["cells"]:
            if any(x0 <= (w["bbox"][0] + w["bbox"][2]) / 2 / k <= x1
                   and y0 <= (w["bbox"][1] + w["bbox"][3]) / 2 / k <= y1 for w in words):
                continue
            c = gray[y0 + 2:y1 - 2, x0 + 2:x1 - 2]
            if c.size and ink_mask(c).sum() > dpi * dpi * 0.0004 and len(crops) < 300:
                crops.append(cv2.copyMakeBorder(c, 12, 12, 12, 12, cv2.BORDER_CONSTANT, value=255))
                where.append((x0 - 10, y0 - 10))
    if not crops:
        return []
    return [_word(r, k, (10_000 + int(r["page_num"]), 1, int(r["line_num"])), *where[int(r["page_num"]) - 1])
            for r in _tesseract(crops, dpi, langs, 6)]


def recognize(gray: np.ndarray, dpi: float, langs: str = "tha+eng", psm: int = 4, clean: bool = True,
              detect_tables: bool = True) -> dict:
    """OCR one page image. Boxes in the result are view-space points."""
    k = 72 / dpi
    grids: list[dict] = []
    if detect_tables:
        grids, rules = T.find_grids(gray, dpi)
        if grids:  # rules confuse recognition: erase them, but only inside real tables
            gray = gray.copy()
            for g in grids:
                x0, y0, x1, y1 = g["bbox"]
                gray[y0:y1, x0:x1][rules[y0:y1, x0:x1] > 0] = 255
    if clean:
        from image_engine.enhancement import remove_background

        gray = remove_background(gray, 100)
    words = [_word(r, k, (int(r["block_num"]), int(r["par_num"]), int(r["line_num"])))
             for r in _tesseract([gray], dpi, langs, psm)]
    words = _rejoin_marks(gray, dpi, langs, words, k)
    words = _restore_marks(gray, dpi, langs, words, k)
    for model in ("eng", "tha"):
        words = _other_language(gray, dpi, langs, words, k, model)
    if grids:
        words += _missed_cells(gray, dpi, langs, grids, words, k)
    tables = T.fill(grids, words, k, gray)
    lines = to_lines(words, gray, 1 / k)
    chars = sum(len(l["text"]) for l in lines)
    return {"width": round(gray.shape[1] * k, 2), "height": round(gray.shape[0] * k, 2), "langs": langs,
            "confidence": round(sum(l["conf"] * len(l["text"]) for l in lines) / chars, 1) if chars else 0.0,
            "lines": lines, "tables": tables}
