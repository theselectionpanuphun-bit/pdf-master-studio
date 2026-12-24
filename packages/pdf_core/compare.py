"""Text differences between two PDF files, with the place of each difference on both sides."""
from __future__ import annotations

import re
from bisect import bisect_left
from dataclasses import dataclass
from difflib import SequenceMatcher
from functools import lru_cache
from statistics import median
from typing import Callable

import pymupdf

from . import PDF_LOCK
from .forms import fields
from .shaping import normalize_thai
from .text import _FLAGS, is_picture

MAX_LISTED = 3000
_PIECE = re.compile(r"(?P<th>[\u0e00-\u0e4e]+)|[^\W_\u0e00-\u0e4e]+(?:[.,/:\-'][^\W_\u0e00-\u0e4e]+)*|(?P<leader>[^\w\s]|_)(?P=leader){2,}|\S")
_WORD = re.compile(r"\w")


@dataclass
class Line:
    page: int
    text: str
    chars: list[tuple[float, float, float, float]]  # box of each character
    turn: int = 0  # quarter turns clockwise of the writing direction

    def upright(self) -> tuple[float, float, float, float]:
        """The box as seen after turning the page so that this line reads from left to right."""
        x0, y0 = min(c[0] for c in self.chars), min(c[1] for c in self.chars)
        x1, y1 = max(c[2] for c in self.chars), max(c[3] for c in self.chars)
        return ((x0, y0, x1, y1), (y0, -x1, y1, -x0), (-x1, -y1, -x0, -y0), (-y1, x0, -y0, x1))[self.turn]

    @property
    def middle(self) -> tuple[float, float]:
        a, b = self.chars[0], self.chars[-1]
        return (a[0] + b[2]) / 2, (a[1] + b[3]) / 2


@dataclass
class Token:
    key: str
    line: Line
    a: int
    b: int


@lru_cache(maxsize=20_000)
def _thai(run: str) -> tuple[str, ...]:
    from pythainlp.tokenize import word_tokenize

    return tuple(word_tokenize(run, engine="newmm", keep_whitespace=False))


def _tokens(line: Line, ignore_case: bool) -> list[Token]:
    out = []
    for m in _PIECE.finditer(line.text):
        i = m.start()
        for w in _thai(m[0]) if m["th"] else (m[0],):
            key = w[0] * 3 if m["leader"] else w  # dotted lines count as equal whatever their length
            out.append(Token(key.casefold() if ignore_case else key, line, i, i + len(w)))
            i += len(w)
    return out


# --- reading -------------------------------------------------------------------------------------------

def _native(page, hidden: bool) -> list[Line]:
    out, rot = [], page.rotation_matrix
    for b in page.get_text("rawdict", flags=_FLAGS)["blocks"]:
        for l in b.get("lines", ()):
            chars = [(s, c) for s in l["spans"] if (s.get("alpha", 255) == 0) == hidden for c in s["chars"]]
            if not chars:
                continue
            raw = "".join(c["c"] for _, c in chars)
            text = normalize_thai(raw)
            if not text.strip():
                continue
            d = pymupdf.Point(l["dir"]) * pymupdf.Matrix(rot.a, rot.b, rot.c, rot.d, 0, 0)
            boxes = [pymupdf.Rect(c["bbox"]) * rot for _, c in chars]
            at = range(len(raw)) if len(text) == len(raw) else [
                min(round(i * len(raw) / len(text)), len(raw) - 1) for i in range(len(text))]
            turn = (0 if d.x > 0 else 2) if abs(d.x) >= abs(d.y) else (1 if d.y > 0 else 3)
            trimmed = []
            for q, (s, c) in zip(boxes, chars):
                if max(abs(d.x), abs(d.y)) > 0.99:  # boxes of Thai fonts are very tall: use the height of the letters
                    o, up, down = pymupdf.Point(c["origin"]) * rot, 0.9 * s["size"], 0.28 * s["size"]
                    q = ((q.x0, o.y - up, q.x1, o.y + down), (o.x - down, q.y0, o.x + up, q.y1),
                         (q.x0, o.y - down, q.x1, o.y + up), (o.x - up, q.y0, o.x + down, q.y1))[turn]
                trimmed.append(tuple(q))
            out.append(Line(page.number + 1, text, [trimmed[i] for i in at], turn))
    return out


def _spread(page: int, text: str, box) -> Line:
    x0, y0, x1, y1 = box
    n = max(len(text), 1)
    return Line(page, text, [(x0 + (x1 - x0) * i / n, y0, x0 + (x1 - x0) * (i + 1) / n, y1) for i in range(len(text))])


def _ocr(page: int, data: dict) -> list[Line]:
    out = []
    for l in data["lines"]:
        if not l["text"].strip():
            continue
        line, pos = _spread(page, normalize_thai(l["text"]), l["bbox"]), 0
        if not l.get("corrected"):
            for w in l.get("words", ()):  # exact places where the reading was left alone
                i = line.text.find(w["text"], pos)
                if i >= 0 and w["text"]:
                    a, _, b, _ = w["bbox"]
                    k, y0, y1 = len(w["text"]), l["bbox"][1], l["bbox"][3]
                    line.chars[i:i + k] = [(a + (b - a) * j / k, y0, a + (b - a) * (j + 1) / k, y1) for j in range(k)]
                    pos = i + k
        out.append(line)
    return out


def _forms(page, seen: list[Line]) -> list[Line]:
    """Ticked boxes, and field values that the file does not draw as text itself."""
    out = []
    for f in fields(page):
        q = f["bbox"]
        if any(q[0] <= l.middle[0] <= q[2] and q[1] <= l.middle[1] <= q[3] for l in seen):
            continue
        v = f.get("value") if not f.get("secret") else ""
        if f["type"] in ("check", "radio"):
            v = "☑" if f["checked"] else ""
        for i, t in enumerate(str(v or "").splitlines()):
            x0, y0, x1, y1 = f["bbox"]
            h = min(y1 - y0, 16)
            if t.strip():
                out.append(_spread(page.number + 1, normalize_thai(t), (x0, min(y0 + i * h, y1 - h), x1, min(y0 + (i + 1) * h, y1))))
    return out


def _in_order(lines: list[Line], page: pymupdf.Rect) -> list[Line]:
    """Reading order from the places on the page, since an edited line is stored at the end of the file."""
    out: list[Line] = []
    for turn in range(4):
        placed = [(*l.upright(), l) for l in lines if l.turn == turn]
        out += _upright_order(placed, page.height if turn % 2 else page.width)
    return out


def _upright_order(lines: list[tuple], width: float) -> list[Line]:
    left = min((l[0] for l in lines), default=0)
    left = 0 if left >= 0 else -width  # turned pages have negative places
    gutter = _gutter(lines, left, width)
    if gutter is None:
        return _rows(lines)
    wide = sorted((l for l in lines if l[0] < gutter - 4 and l[2] > gutter + 4), key=lambda l: l[1])
    cuts = [l[1] for l in wide]
    bands: list[list[tuple]] = [[] for _ in range(len(cuts) + 1)]
    for l in lines:
        if l not in wide:
            bands[bisect_left(cuts, (l[1] + l[3]) / 2)].append(l)
    out: list[Line] = []
    for b, here in enumerate(bands):
        out += _rows([l for l in here if l[2] <= gutter + 4]) + _rows([l for l in here if l[2] > gutter + 4])
        out += [wide[b][4]] if b < len(wide) else []
    return out


def _rows(lines: list[tuple]) -> list[Line]:
    rows: list[list[tuple]] = []
    for l in sorted(lines, key=lambda l: l[1] + l[3]):
        if rows and (l[1] + l[3]) / 2 - median((o[1] + o[3]) / 2 for o in rows[-1]) < 0.4 * min(
                l[3] - l[1], rows[-1][0][3] - rows[-1][0][1]):
            rows[-1].append(l)
        else:
            rows.append([l])
    return [l[4] for r in rows for l in sorted(r, key=lambda l: l[0])]


def _gutter(lines: list[tuple], start: float, width: float) -> float | None:
    """Middle of the empty strip between two columns of running text, if the page is set that way."""
    body = [l for l in lines if l[2] - l[0] > 0.22 * width]
    left, right = [l for l in body if l[2] - start < 0.56 * width], [l for l in body if l[0] - start > 0.44 * width]
    if min(len(left), len(right)) < 6 or len(left) + len(right) < 0.7 * len(body):
        return None
    a, b = max(l[2] for l in left), min(l[0] for l in right)
    return (a + b) / 2 if b - a > 6 else None


def read(doc, ocr: Callable[[int], dict | None] | None, ignore_case: bool) -> tuple[list[Token], list[int]]:
    """All words of a document in reading order, and the pages whose words could not be read."""
    tokens, unread = [], []
    for i in range(len(doc)):
        lines, bad = _page_lines(doc, i, ocr)
        unread += [i + 1] if bad else []
        for l in lines:
            tokens += _tokens(l, ignore_case)
    return tokens, unread


def _page_lines(doc, i: int, ocr) -> tuple[list[Line], bool]:
    data = ocr(i + 1) if ocr else None
    with PDF_LOCK:  # page by page, so that others are not kept waiting for a long document
        page = doc[i]
        lines, picture, bad = _native(page, False), is_picture(page), False
        if not lines or picture:
            if data:
                seen = [pymupdf.Rect(l.upright()) for l in lines if not l.turn]
                lines += [l for l in _ocr(i + 1, data) if not any(abs(pymupdf.Rect(l.upright()) & s) > 0.4 * abs(s) for s in seen)]
            elif hidden := _native(page, True):
                lines += hidden
            elif picture or page.get_images():
                bad = True
        return _in_order(lines + _forms(page, lines), page.rect), bad


# --- matching ---------------------------------------------------------------------------------------------

def _anchors(a: list[int], b: list[int], a0, a1, b0, b1, n: int) -> list[tuple[int, int]]:
    """Runs of n words that occur exactly once on both sides, in an order both sides share."""
    def once(s, lo, hi):
        seen: dict = {}
        for i in range(lo, hi - n + 1):
            k = tuple(s[i:i + n])
            seen[k] = -1 if k in seen else i
        return seen
    sa, sb = once(a, a0, a1), once(b, b0, b1)
    pairs = sorted((i, sb[k]) for k, i in sa.items() if i >= 0 and sb.get(k, -1) >= 0)
    tails, at, back = [], [], [-1] * len(pairs)  # longest increasing run
    for p, (_, j) in enumerate(pairs):
        k = bisect_left(tails, j)
        back[p] = at[k - 1] if k else -1
        if k == len(tails):
            tails.append(j)
            at.append(p)
        else:
            tails[k], at[k] = j, p
    out, p = [], at[-1] if at else -1
    while p >= 0:
        out.append(pairs[p])
        p = back[p]
    return out[::-1]


def matches(a: list, b: list) -> list[tuple[int, int, int]]:
    """Equal stretches (start in a, start in b, length), found quickly also in very long texts."""
    ids: dict = {}
    a, b = ([ids.setdefault(k, len(ids)) for k in s] for s in (a, b))
    out: list[tuple[int, int, int]] = []
    todo = [(0, len(a), 0, len(b), 4)]
    while todo:
        a0, a1, b0, b1, n = todo.pop()
        s = 0
        while a0 + s < a1 and b0 + s < b1 and a[a0 + s] == b[b0 + s]:
            s += 1
        if s:
            out.append((a0, b0, s))
            a0, b0 = a0 + s, b0 + s
        e = 0
        while a1 - e > a0 and b1 - e > b0 and a[a1 - e - 1] == b[b1 - e - 1]:
            e += 1
        if e:
            out.append((a1 - e, b1 - e, e))
            a1, b1 = a1 - e, b1 - e
        if a0 >= a1 or b0 >= b1:
            continue
        if (a1 - a0) * (b1 - b0) <= 40_000:
            out += [(a0 + i, b0 + j, k) for i, j, k in
                    SequenceMatcher(None, a[a0:a1], b[b0:b1], autojunk=False).get_matching_blocks() if k]
            continue
        found = _anchors(a, b, a0, a1, b0, b1, n)
        while not found and n > 1:
            n //= 2
            found = _anchors(a, b, a0, a1, b0, b1, n)
        if not found:
            if (a1 - a0) * (b1 - b0) <= 4_000_000:
                out += [(a0 + i, b0 + j, k) for i, j, k in
                        SequenceMatcher(None, a[a0:a1], b[b0:b1], autojunk=False).get_matching_blocks() if k]
            else:  # very long and very repetitive: halves are good enough
                ma, mb = (a0 + a1) // 2, (b0 + b1) // 2
                todo += [(a0, ma, b0, mb, 4), (ma, a1, mb, b1, 4)]
            continue
        pa, pb = a0, b0
        for i, j in found:
            if i < pa or j < pb:
                continue  # inside the stretch before
            k = 0
            while i + k < a1 and j + k < b1 and a[i + k] == b[j + k]:
                k += 1
            todo.append((pa, i, pb, j, n))
            out.append((i, j, k))
            pa, pb = i + k, j + k
        todo.append((pa, a1, pb, b1, n))
    out.sort()
    joined: list[tuple[int, int, int]] = []
    for i, j, k in out:
        if joined and joined[-1][0] + joined[-1][2] == i and joined[-1][1] + joined[-1][2] == j:
            joined[-1] = (joined[-1][0], joined[-1][1], joined[-1][2] + k)
        else:
            joined.append((i, j, k))
    return joined


def _side(tokens: list[Token], i: int, j: int) -> dict:
    """Words i..j as text with the boxes to mark; for an empty range, the place next to the word before it."""
    if i == j:
        t = tokens[i - 1] if i else tokens[0] if tokens else None
        return {"text": "", "rects": [], "at": [t.line.page, round(t.line.chars[t.a][1], 1)] if t else [1, 0]}
    groups: list[list] = []
    for t in tokens[i:j]:
        if groups and groups[-1][0] is t.line:
            groups[-1][2] = t.b
        else:
            groups.append([t.line, t.a, t.b])
    rects = []
    for l, a, b in groups:
        c = l.chars[a:b]
        rects.append({"page": l.page, "bbox": [round(min(q[0] for q in c) - 1, 1), round(min(q[1] for q in c), 1),
                                               round(max(q[2] for q in c) + 1, 1), round(max(q[3] for q in c), 1)]})
    text = " ".join(l.text[a:b] for l, a, b in groups)
    return {"text": text if len(text) <= 400 else text[:400] + "…", "rects": rects,
            "at": [groups[0][0].page, rects[0]["bbox"][1]]}


def differences(a: list[Token], b: list[Token]) -> tuple[list[dict], int]:
    """What changed from a to b, in reading order, and the number of equal words."""
    same = matches([t.key for t in a], [t.key for t in b])
    gaps, pa, pb = [], 0, 0
    for i, j, k in [*same, (len(a), len(b), 0)]:
        if i > pa or j > pb:
            gaps.append([pa, i, pb, j])
        pa, pb = i + k, j + k
    merged: list[list[int]] = []
    for g in gaps:  # a comma or a single letter between two changes does not separate them
        if merged:
            between = [t.key for t in a[merged[-1][1]:g[0]]]
            if len(between) <= 2 and (not any(map(_WORD.search, between)) or sum(map(len, between)) < 2):
                merged[-1][1], merged[-1][3] = g[1], g[3]
                continue
        merged.append(g)
    out = []
    for i0, i1, j0, j1 in merged:
        if "".join(t.key for t in a[i0:i1]) == "".join(t.key for t in b[j0:j1]):
            continue  # only divided into words differently
        out.append({"kind": "added" if i0 == i1 else "deleted" if j0 == j1 else "changed",
                    "a": _side(a, i0, i1), "b": _side(b, j0, j1)})
    return out, sum(k for *_, k in same)


def compare(da, db, ocr_a=None, ocr_b=None, ignore_case: bool = False) -> dict:
    (a, ua), (b, ub) = read(da, ocr_a, ignore_case), read(db, ocr_b, ignore_case)
    diffs, same = differences(a, b)
    with PDF_LOCK:
        sizes = {k: [[round(p.rect.width, 2), round(p.rect.height, 2)] for p in d] for k, d in (("a", da), ("b", db))}
    n = max(len(a), len(b))
    return {"differences": diffs[:MAX_LISTED], "total": len(diffs),
            "counts": {k: sum(d["kind"] == k for d in diffs) for k in ("changed", "added", "deleted")},
            "same": 100.0 if not diffs else min(99.9, round(100 * same / n, 1)) if n else 0.0, "words": [len(a), len(b)],
            "unread": {"a": ua, "b": ub},
            "pages": sizes}
