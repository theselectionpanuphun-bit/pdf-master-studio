"""Turning Tesseract word boxes into correctly spaced Thai/English lines."""
from __future__ import annotations

import re
from functools import lru_cache
from statistics import median

import numpy as np

from pdf_core.shaping import THAI, normalize_thai

_MARK = re.compile(r"[\u0e30-\u0e3a\u0e45-\u0e4e]")  # can never start a word
_DESC = re.compile(r"[gjpqy,;()\[\]{}|/\\Q$@_\u0e38\u0e39\u0e3a\u0e0d\u0e0e\u0e0f\u0e10\u0e24\u0e26]")


def _tokens(text: str) -> list[str]:
    from pythainlp.tokenize import word_tokenize

    return word_tokenize(text, engine="newmm", keep_whitespace=False)


@lru_cache
def _dictionary() -> frozenset:
    from pythainlp.corpus import thai_words

    return thai_words()


def is_thai_words(text: str) -> bool:
    """Every piece is a real Thai word of two or more letters."""
    t = _tokens(text)
    return bool(t) and all(len(x) > 1 and x in _dictionary() for x in t)


def fix_sara_am(text: str) -> str:
    """The small ring of SARA AM is often lost next to a tone mark. Restored only when the dictionary then finds
    a longer word: 'น้า|ใจ' becomes 'น้ำใจ', while 'น้า' or 'ค่าจ้าง' stay as they are."""
    for m in list(re.finditer("[\u0e48-\u0e4b]\u0e32", text)):
        a, b = max(0, text.rfind(" ", 0, m.start()) + 1), text.find(" ", m.end())
        b = len(text) if b < 0 else b
        i = m.end() - 1 - a
        part = text[a:b]
        new = part[:i] + "\u0e33" + part[i + 1:]
        hit, pos = "", 0
        for t in _tokens(new):
            if pos <= i < pos + len(t):
                hit = t
            pos += len(t)
        if hit in _dictionary() and len(_tokens(new)) < len(_tokens(part)):
            text = text[:a] + new + text[b:]
    return text


def ink_gap(gray: np.ndarray, a: list[float], b: list[float], px: float) -> float:
    """Widest blank gap between two word boxes in points, measured on the actual pixels."""
    y0, y1 = round(min(a[1], b[1]) * px), round(max(a[3], b[3]) * px)
    x0, x1 = round((a[0] + a[2]) / 2 * px), round((b[0] + b[2]) / 2 * px)
    crop = gray[max(y0, 0):y1, max(x0, 0):x1]
    if crop.size == 0:
        return 0.0
    best = run = 0
    for blank in (crop < 140).sum(0) == 0:
        run = run + 1 if blank else 0
        best = max(best, run)
    return best / px


def join_words(words: list[dict], gray: np.ndarray | None = None, px: float = 1) -> str:
    """Thai has no spaces between words, but Tesseract reports pieces: decide from the gap."""
    out, h = "", median(w.get("h") or w["bbox"][3] - w["bbox"][1] for w in words) if words else 0
    for i, w in enumerate(words):
        if i:
            a, b, prev = out[-1:], w["text"][:1], words[i - 1]["bbox"]
            if not (THAI.match(a) or THAI.match(b)):
                sep = True
            elif gray is not None:
                sep = ink_gap(gray, prev, w["bbox"], px) > 0.27 * h  # measured: letters <= .25, spaces >= .26
            else:
                sep = w["bbox"][0] - prev[2] > (0.38 if THAI.match(a) and THAI.match(b) else 0.15) * h
            out += " " if sep and not _MARK.match(b) else ""
        out += w["text"]
    return fix_sara_am(normalize_thai(out))


def union(boxes) -> list[float]:
    b = list(boxes)
    return [min(x[0] for x in b), min(x[1] for x in b), max(x[2] for x in b), max(x[3] for x in b)]


def baseline(line: dict) -> float:
    """Estimated baseline: bottoms of words that have nothing hanging below it."""
    flat = [w["bbox"][3] for w in line["words"] if not _DESC.search(w["text"])]
    x0, y0, x1, y1 = line["bbox"]
    return min(median(flat), y1) if flat else y1 - 0.2 * (y1 - y0)


def to_lines(words: list[dict], gray: np.ndarray | None = None, px: float = 1) -> list[dict]:
    groups: dict[tuple, list[dict]] = {}
    for w in words:
        groups.setdefault(w.pop("key"), []).append(w)
    lines = []
    for key, ws in groups.items():
        text = join_words(ws, gray, px)
        if not text.strip():
            continue
        n = sum(len(w["text"]) for w in ws)
        lines.append({"id": len(lines), "block": key[0], "par": key[1], "text": text, "words": ws,
                      "bbox": union(w["bbox"] for w in ws), "corrected": False,
                      "conf": round(sum(w["conf"] * len(w["text"]) for w in ws) / n, 1)})
    lines = [l for l in lines if not _fragment(l, lines)]
    for i, l in enumerate(lines):
        l["id"] = i
    return lines


def _fragment(l: dict, lines: list[dict]) -> bool:
    """Tone marks split off a tall Thai line come back as a bogus short line on top of it."""
    if len(l["text"].replace(" ", "")) > 6:
        return False
    x0, y0, x1, y1 = l["bbox"]
    for o in lines:
        a0, b0, a1, b1 = o["bbox"]
        if o is not l and len(o["text"]) > 2 * len(l["text"]) and a0 - 2 <= (x0 + x1) / 2 <= a1 + 2 \
                and min(y1, b1) - max(y0, b0) > 0.25 * (y1 - y0) and l["conf"] < o["conf"]:
            return True
    return False


def split_mark_rows(words: list[dict]) -> list[list[tuple]]:
    """Line keys that are really one Thai line: a flat row of tone marks sitting on its text row."""
    rows: dict[tuple, list[dict]] = {}
    for w in words:
        rows.setdefault(w["key"], []).append(w)
    box = {k: union(w["bbox"] for w in v) for k, v in rows.items()}
    out = []
    for k, (x0, y0, x1, y1) in box.items():
        for o, (a0, b0, a1, b1) in box.items():
            h = b1 - b0
            if o != k and y1 - y0 < 0.6 * h and y0 < b0 and b0 - 0.15 * h < y1 < b0 + 0.6 * h \
                    and x0 > a0 - h and x1 < a1 + h and any(THAI.search(w["text"]) for w in rows[o]):
                out.append([k, o])
                break
    return out


def plain_text(result: dict) -> str:
    out, prev = [], None
    for l in result["lines"]:
        if prev is not None and (l["block"], l["par"]) != prev:
            out.append("")
        out.append(l["text"])
        prev = (l["block"], l["par"])
    return "\n".join(out)
