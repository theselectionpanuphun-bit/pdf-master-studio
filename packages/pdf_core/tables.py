"""Finding tables on pages and writing them to an Excel workbook."""
from __future__ import annotations

import re
from pathlib import Path
from statistics import median
from typing import Callable

import pymupdf

from shared.exceptions import OperationError

from . import content as C
from .shaping import normalize_thai
from .text import _FLAGS, _spans, is_picture

THAI_DIGITS = str.maketrans("๐๑๒๓๔๕๖๗๘๙", "0123456789")
_NUM = re.compile(r"(?P<cur1>[฿$€£¥]\s?)?(?P<n>\d{1,3}(?:,\d{3})+|\d+)(?P<d>\.\d+)?(?P<pct>\s?%)?(?P<cur2>\s?(?:฿|บาท))?")
_CTRL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff\ud800-\udfff]")
DOUBTFUL = 80  # OCR confidence below this is marked in the sheet


def number(text: str) -> tuple[float | int, str] | None:
    """The value of a cell that holds nothing but a number, with an Excel format that keeps its look.
    Codes stay text: leading zeros, more than 11 digits without separators, and anything ambiguous."""
    s = text.strip().translate(THAI_DIGITS).replace("\u2212", "-").replace("\u2013", "-")
    neg = False
    if m := re.fullmatch(r"\((.+)\)", s):
        s, neg = m[1].strip(), True
    elif s[:1] in "+-" and s[1:2] not in ("", " "):
        s, neg = s[1:], s[0] == "-"
    m = _NUM.fullmatch(s)
    if not m:
        return None
    whole, dec = m["n"], m["d"] or ""
    if len(whole) > 1 and whole[0] == "0" or "," not in whole and len(whole) > 11 or len(whole + dec) > 17:
        return None
    v = float(whole.replace(",", "") + dec) if dec else int(whole.replace(",", ""))
    places = len(dec) - 1 if dec else 0
    fmt = ("#,##0" if "," in whole else "0") + ("." + "0" * places if places else "")
    if m["pct"]:
        v, fmt = round(v / 100, places + 2), fmt + "%"
    return -v if neg else v, fmt


# --- tables with ruled lines ----------------------------------------------------------------------------

def _rows_from_chars(page, table) -> list[list[str]]:
    """Text of each cell from the characters whose middle lies inside it, one string per line of text."""
    cells = [(r, c, pymupdf.Rect(b)) for r, row in enumerate(table.rows) for c, b in enumerate(row.cells) if b]
    out = [["" for _ in range(table.col_count)] for _ in range(table.row_count)]
    runs: dict[tuple, list[tuple]] = {}  # cell -> pieces of text (baseline, x0, x1, size, text)
    box = pymupdf.Rect(table.bbox) + (-1, -1, 1, 1)
    for b in page.get_text("rawdict", flags=_FLAGS, clip=box)["blocks"]:
        for l in b.get("lines", ()):
            for s in l["spans"]:
                if s.get("alpha", 255) == 0:
                    continue
                cell, y = None, (s["bbox"][1] + s["bbox"][3]) / 2
                for ch in s["chars"]:
                    x0, x1 = ch["bbox"][0], ch["bbox"][2]
                    if x1 - x0 > 0.01 or cell is None:  # vowels and tone marks above a letter stay with it
                        x = (x0 + x1) / 2
                        cell = next(((r, c) for r, c, q in cells if q.x0 <= x < q.x1 and q.y0 <= y < q.y1), None)
                    if not cell:
                        continue
                    had = runs.setdefault(cell, [])
                    if had and had[-1][5] is s:
                        o, a, e, z, t, _ = had[-1]
                        had[-1] = (o, min(a, x0), max(e, x1), z, t + ch["c"], s)
                    else:
                        had.append((s["origin"][1], x0, x1, s["size"], ch["c"], s))
    for (r, c), pieces in runs.items():
        rows: list[list[tuple]] = []
        for p in sorted(pieces, key=lambda x: x[0]):
            if rows and p[0] - rows[-1][0][0] < 0.35 * p[3]:
                rows[-1].append(p)
            else:
                rows.append([p])
        text = []
        for row in rows:
            t, end = "", None
            for _, x0, x1, size, s, _ in sorted(row, key=lambda x: x[1]):
                t += (" " if end is not None and x0 - end > 0.15 * size else "") + s
                end = max(end or x1, x1)
            text.append(re.sub(" {2,}", " ", normalize_thai(t)).strip())
        out[r][c] = "\n".join(x for x in text if x)
    return out


# --- tables without lines ---------------------------------------------------------------------------------

def aligned(words: list[tuple[float, float, float, float, str]]) -> list[dict]:
    """Tables recognised only by columns of text that line up. `words` are (x0, y0, x1, y1, text)."""
    words = [w for w in words if w[4].strip()]
    if len(words) < 6:
        return []
    h = median(w[3] - w[1] for w in words) * 0.75
    rows: list[list[tuple]] = []
    for w in sorted(words, key=lambda w: (w[1] + w[3]) / 2):
        if rows and (w[1] + w[3]) / 2 - median((x[1] + x[3]) / 2 for x in rows[-1]) < 0.5 * h:
            rows[-1].append(w)
        else:
            rows.append([w])

    def segments(row) -> list[list[tuple]]:
        out: list[list[tuple]] = []
        for w in sorted(row):
            if out and w[0] - max(x[2] for x in out[-1]) < 0.7 * h:
                out[-1].append(w)
            else:
                out.append([w])
        return out

    y = [(min(w[1] for w in r), max(w[3] for w in r)) for r in rows]
    many = [len(segments(r)) > 1 for r in rows]
    out, i = [], 0
    while i < len(rows):
        if not many[i]:
            i += 1
            continue
        j = i  # one row with a single text (a label, a second line) may sit between table rows
        while j + 1 < len(rows) and y[j + 1][0] - y[j][1] < 2 * h and (
                many[j + 1] or (many[j] and j + 2 < len(rows) and many[j + 2])):
            j += 1
        if t := _columns([segments(r) for r in rows[i:j + 1]]):
            t["bbox"] = [min(w[0] for r in rows[i:j + 1] for w in r), y[i][0],
                         max(w[2] for r in rows[i:j + 1] for w in r), y[j][1]]
            out.append(t)
        i = j + 1
    return out


def _columns(rows: list[list[list[tuple]]]) -> dict | None:
    if len(rows) < 3:
        return None
    x0 = min(s[0][0] for r in rows for s in r)
    x1 = max(w[2] for r in rows for s in r for w in s)
    n = int(x1 - x0) + 2
    ink = [0] * n
    for r in rows:
        for s in r:
            for k in range(max(0, int(s[0][0] - x0)), min(n, int(max(w[2] for w in s) - x0) + 1)):
                ink[k] += 1
    limit = 0 if len(rows) < 6 else max(1, len(rows) // 10)  # a long text may run across a gap now and then
    edges, k = [], 0
    while k < n:
        if ink[k] <= limit:
            a = k
            while k < n and ink[k] <= limit:
                k += 1
            if k - a >= 3 and a > 0 and k < n:
                edges.append(x0 + (a + k) / 2)
        k += 1
    if not edges:
        return None
    out = []
    for r in rows:
        cells: list[list[tuple]] = [[] for _ in range(len(edges) + 1)]
        for s in r:
            for w in s:
                cells[sum((w[0] + w[2]) / 2 > e for e in edges)].append(w)
        out.append([_join(c) for c in cells])
    if sum(sum(map(bool, r)) > 1 for r in out) < max(3, 0.6 * len(out)):
        return None
    prose = [c for c in range(len(edges) + 1) if median(len(r[c]) for r in out if r[c]) > 35]
    if len(prose) > 1:  # two columns of running text, not a table
        return None
    return {"rows": out}


def _join(words: list[tuple]) -> str:
    t, end = "", 0.0
    for x0, y0, x1, y1, s in sorted(words):
        t += (" " if t and x0 - end > 0.08 * (y1 - y0) else "") + s
        end = x1
    return normalize_thai(t).strip()


# --- one page -----------------------------------------------------------------------------------------------

def page_tables(page, ocr: dict | None = None, borderless: bool = True) -> list[dict]:
    """Tables as {bbox, rows, kind: ruled|aligned, ocr: bool, conf?}, top to bottom."""
    if page.rotation:
        page.remove_rotation()
    C.split_contents(page)
    spans = _spans(page)
    visible = any(not s.hidden for s in spans)
    out: list[dict] = []
    if visible:
        for t in page.find_tables(use_layout=False).tables:
            if t.row_count > 1 and t.col_count > 1:
                out.append({"bbox": list(t.bbox), "rows": _rows_from_chars(page, t), "kind": "ruled", "ocr": False})
    stamped = visible and not out and ocr and is_picture(page)  # a scan with some typed text on it
    if visible and not stamped or (spans and not ocr):  # a text layer made by another program counts as OCR
        words = [w[:5] for w in page.get_text("words", flags=_FLAGS)]
        src = not visible
    elif ocr:
        out = [{"bbox": t["bbox"], "rows": t["rows"], "conf": t.get("conf"), "kind": "ruled", "ocr": True}
               for t in ocr["tables"]]
        words = [(*w["bbox"], w["text"]) for l in ocr["lines"] for w in _line_words(l)]
        src = True
    else:
        return []
    if borderless:
        free = [w for w in words if not any(t["bbox"][0] <= (w[0] + w[2]) / 2 <= t["bbox"][2]
                                            and t["bbox"][1] <= (w[1] + w[3]) / 2 <= t["bbox"][3] for t in out)]
        out += [{**t, "kind": "aligned", "ocr": src} for t in aligned(free)]
    out = [t for t in map(_tidy, out) if t]
    return sorted(out, key=lambda t: (t["bbox"][1], t["bbox"][0]))


def _line_words(l: dict) -> list[dict]:
    """Words of an OCR line; after a correction the new text is spread over the line."""
    if not l.get("corrected") or not l.get("words"):
        return l.get("words") or [{"text": l["text"], "bbox": l["bbox"]}]
    parts = l["text"].split()
    if len(parts) == len(l["words"]):
        return [{"text": p, "bbox": w["bbox"]} for p, w in zip(parts, l["words"])]
    x0, y0, x1, y1 = l["bbox"]
    n, pos, out = max(len(l["text"]), 1), 0, []
    for m in re.finditer(r"\S+", l["text"]):
        out.append({"text": m[0], "bbox": [x0 + (x1 - x0) * m.start() / n, y0, x0 + (x1 - x0) * m.end() / n, y1]})
    return out


def _tidy(t: dict) -> dict | None:
    """Drop rows and columns that are empty throughout."""
    rows, conf = t["rows"], t.get("conf")
    keep_r = [i for i, r in enumerate(rows) if any((c or "").strip() for c in r)]
    keep_c = [j for j in range(max(map(len, rows), default=0)) if any((r[j] or "").strip() for r in rows if j < len(r))]
    if not keep_r or not keep_c or len(keep_r) * len(keep_c) < 2:
        return None

    def pick(m, empty):
        return [[m[i][j] if j < len(m[i]) and m[i][j] is not None else empty for j in keep_c] for i in keep_r]
    return {**t, "rows": pick(rows, ""), "conf": pick(conf, 100) if conf else None}


# --- workbook -------------------------------------------------------------------------------------------------

def write_xlsx(doc, idx: list[int], out: Path, ocr: Callable[[int], dict | None] | None, borderless: bool,
               progress: Callable[[int, int], None], warnings: set[str]) -> Path:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    wb.remove(wb.active)
    line = Side(style="thin", color="B7BDC6")
    border, doubt = Border(line, line, line, line), PatternFill("solid", fgColor="FFF2A8")
    unread, aligned_pages, scanned, marked = [], [], False, 0
    for n, i in enumerate(idx):
        progress(n, len(idx))
        page = doc[i]
        r = ocr(i + 1) if ocr else None
        tables = page_tables(page, r, borderless)
        if not tables and not r and not page.get_text("text").strip() and page.get_images():
            unread.append(i + 1)
        for k, t in enumerate(tables, 1):
            if len(wb.sheetnames) >= 500:
                raise OperationError("พบตารางมากกว่า 500 ตาราง กรุณาเลือกช่วงหน้าให้น้อยลง")
            ws = wb.create_sheet(f"หน้า {i + 1} ตาราง {k}")
            scanned |= t["ocr"]
            if t["ocr"]:
                ws.sheet_properties.tabColor = "F59E0B"
            if t["kind"] == "aligned":
                aligned_pages.append(i + 1)
            widths: dict[int, float] = {}
            for a, row in enumerate(t["rows"], 1):
                for b, text in enumerate(row, 1):
                    text = _CTRL.sub("", text)[:32767]
                    c = ws.cell(a, b)
                    c.border, c.font = border, Font(name="Sarabun", size=11)
                    c.alignment = Alignment(vertical="top", wrap_text=True)
                    if t["conf"] and text and t["conf"][a - 1][b - 1] < DOUBTFUL:
                        c.fill, marked = doubt, marked + 1
                    if v := number(text):
                        c.value, c.number_format = v
                    elif text:
                        c.value = text
                        c.data_type = "s"  # never a formula, whatever the document says
                        if text[0] in "=+-@":
                            c.quotePrefix = True
                    if text:
                        widest = max(sum(not 0x0E31 <= ord(x) <= 0x0E4E or ord(x) in (0x0E32, 0x0E33) or
                                         0x0E40 <= ord(x) <= 0x0E46 for x in s) for s in text.split("\n"))
                        widths[b] = max(widths.get(b, 0), widest)
            for b, w in widths.items():
                ws.column_dimensions[get_column_letter(b)].width = min(max(w * 1.15 + 2, 7), 60)
    if unread:
        warnings.add(f"หน้า {_pages(unread)}: เป็นภาพสแกนที่ยังไม่ได้ทำ OCR จึงไม่มีตารางจากหน้าเหล่านี้")
    if not wb.sheetnames:
        raise OperationError("ไม่พบตารางในหน้าที่เลือก" + (" หน้าที่เป็นภาพสแกนต้องทำ OCR ก่อน" if unread else ""))
    if aligned_pages:
        warnings.add(f"หน้า {_pages(aligned_pages)}: มีตารางที่ไม่มีเส้น แบ่งคอลัมน์จากแนวข้อความ ควรตรวจว่าตรงช่อง")
    if scanned:
        warnings.add("มีตารางที่อ่านด้วย OCR (แท็บสีส้ม) ต้องตรวจตัวเลขเทียบกับต้นฉบับก่อนใช้งาน"
                     + (f" ช่องที่ไม่มั่นใจ {marked} ช่องระบายสีเหลืองไว้" if marked else ""))
    wb.save(out)
    return out


def _pages(p: list[int]) -> str:
    p = sorted(set(p))
    return ", ".join(map(str, p[:12])) + ("…" if len(p) > 12 else "")
