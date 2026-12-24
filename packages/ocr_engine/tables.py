"""Ruled-table detection on scans."""
from __future__ import annotations

import difflib

import cv2
import numpy as np

from .layout import join_words


def rule_masks(gray: np.ndarray, dpi: float) -> tuple[np.ndarray, np.ndarray]:
    ink = (cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 31, 12))
    n = max(20, round(dpi * 0.4))
    hor = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((1, n), np.uint8))
    ver = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((n, 1), np.uint8))
    return hor, ver


def _cluster(vals: list[float], tol: float) -> list[float]:
    out: list[list[float]] = []
    for v in sorted(vals):
        if out and v - out[-1][-1] <= tol:
            out[-1].append(v)
        else:
            out.append([v])
    return [sum(c) / len(c) for c in out]


def find_grids(gray: np.ndarray, dpi: float) -> tuple[list[dict], np.ndarray]:
    """Tables as {bbox, xs, ys, cells:[(r, c, rowspan, colspan, box)]} in pixels, plus the rule mask."""
    hor, ver = rule_masks(gray, dpi)
    rules = cv2.dilate(hor | ver, np.ones((3, 3), np.uint8))
    contours, tree = cv2.findContours(rules, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    tables, tol = [], max(5, dpi * 0.05)
    if tree is None:
        return tables, rules
    tree = np.asarray(tree).reshape(-1, 4)
    for i in range(len(contours)):
        if tree[i][3] != -1:
            continue
        cells, k = [], tree[i][2]
        while k != -1:
            x, y, w, h = cv2.boundingRect(contours[k])
            if w > dpi * 0.12 and h > dpi * 0.08:
                cells.append((x, y, x + w, y + h))
            k = tree[k][0]
        if len(cells) < 4:
            continue
        xs = _cluster([c[0] for c in cells] + [c[2] for c in cells], tol)
        ys = _cluster([c[1] for c in cells] + [c[3] for c in cells], tol)
        if len(xs) < 3 or len(ys) < 3:
            continue

        def at(v, edges):
            return int(np.argmin([abs(v - e) for e in edges]))

        placed = []
        for c in cells:
            r0, r1, c0, c1 = at(c[1], ys), at(c[3], ys), at(c[0], xs), at(c[2], xs)
            placed.append((r0, c0, max(r1 - r0, 1), max(c1 - c0, 1), c))
        x, y, w, h = cv2.boundingRect(contours[i])
        tables.append({"bbox": (x, y, x + w, y + h), "rows": len(ys) - 1, "cols": len(xs) - 1, "cells": placed})
    return sorted(tables, key=lambda t: t["bbox"][1]), rules


def fill(grids: list[dict], words: list[dict], scale: float, gray: np.ndarray) -> list[dict]:
    """Assign words (points) to cells (pixels * scale). Empty rows/columns made of rules are dropped."""
    out = []
    for g in grids:
        rows = [["" for _ in range(g["cols"])] for _ in range(g["rows"])]
        conf = [[100.0 for _ in range(g["cols"])] for _ in range(g["rows"])]
        used_r, used_c, boxes = set(), set(), []
        for r, c, rs, cs, box in g["cells"]:
            b = [v * scale for v in box]
            used_r.add(r)
            used_c.add(c)
            inside = [w for w in words if b[0] <= (w["bbox"][0] + w["bbox"][2]) / 2 <= b[2]
                      and b[1] <= (w["bbox"][1] + w["bbox"][3]) / 2 <= b[3]]
            by: dict = {}
            for w in inside:
                by.setdefault(w["key"], []).append(w)
            rows[r][c] = "\n".join(join_words(v, gray, 1 / scale) for v in by.values())
            conf[r][c] = min((w["conf"] for w in inside), default=100.0)
            boxes.append((r, c, [round(v, 2) for v in b]))
        rs, cs = sorted(used_r), sorted(used_c)
        out.append({"bbox": [round(v * scale, 2) for v in g["bbox"]],
                    "rows": [[rows[r][c] for c in cs] for r in rs], "conf": [[conf[r][c] for c in cs] for r in rs],
                    "cells": [[rs.index(r), cs.index(c), *b] for r, c, b in boxes]})
    return out


def _parts(line: dict, text: str, cells: list) -> dict[tuple[int, int], str]:
    """How `text`, the reading of a whole line, divides over the table cells its words lie in."""
    def cell(b):
        x, y = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        return next(((r, c) for r, c, x0, y0, x1, y1 in cells if x0 <= x <= x1 and y0 <= y <= y1), None)

    old, owner = "", []
    for w in line.get("words", ()):
        old += w["text"]
        owner += [cell(w["bbox"])] * len(w["text"])
    if not old:
        return {}
    at = [i for i, ch in enumerate(text) if ch != " "]
    new, own = "".join(text[i] for i in at), {}
    for _, i1, i2, j1, j2 in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        for j in range(j1, j2):
            k = i1 + (j - j1) * max(i2 - i1, 1) // max(j2 - j1, 1) if i2 > i1 else max(i1 - 1, 0)
            own[at[j]] = owner[min(k, len(owner) - 1)]
    out: dict = {}
    for i, ch in enumerate(text):
        k = own.get(i) if ch != " " else None
        if k:
            out[k] = out.get(k, "") + ch
        elif ch == " " and i and own.get(i - 1) and own.get(i - 1) == own.get(i + 1):
            out[own[i - 1]] += " "
    return out


def correct(tables: list[dict], line: dict, text: str) -> list[dict]:
    """Carry a corrected line over into the table cells it belongs to."""
    out = []
    for t in tables:
        if not t.get("cells"):  # results stored by versions before 1.2
            out.append(t)
            continue
        before, after = (_parts(line, x, t["cells"]) for x in (line["text"], text))
        rows, conf = [list(r) for r in t["rows"]], [list(r) for r in t["conf"]]
        for k in before.keys() | after.keys():
            r, c = k
            pieces = rows[r][c].split("\n")
            i = max(range(len(pieces)), key=lambda n: difflib.SequenceMatcher(None, pieces[n], before.get(k, "")).ratio())
            pieces[i] = after.get(k, "")
            rows[r][c] = "\n".join(p for p in pieces if p)
            conf[r][c] = 100.0
        out.append({**t, "rows": rows, "conf": conf})
    return out
