"""HarfBuzz shaping, Thai-aware line breaking and Type0 font embedding."""
from __future__ import annotations

import io
import re
from dataclasses import dataclass
from functools import lru_cache

import pymupdf
import uharfbuzz as hb
from fontTools import subset
from fontTools.pens.cu2quPen import Cu2QuPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont, newTable

from .fonts import DEFAULT_FAMILY, FontFace, Resolved, get_library

THAI = re.compile(r"[\u0e00-\u0e7f]")
# Thai glyph variants that legacy Windows fonts put in the private use area
_PUA = {
    **dict(zip(range(0xF700, 0xF705), [0x0E10, 0x0E34, 0x0E35, 0x0E36, 0x0E37])),
    **dict(zip(range(0xF705, 0xF70A), range(0x0E48, 0x0E4D))),
    **dict(zip(range(0xF70A, 0xF70F), range(0x0E48, 0x0E4D))),
    0xF70F: 0x0E0D, 0xF710: 0x0E31, 0xF711: 0x0E4D, 0xF712: 0x0E47,
    **dict(zip(range(0xF713, 0xF718), range(0x0E48, 0x0E4D))),
    0xF718: 0x0E38, 0xF719: 0x0E39, 0xF71A: 0x0E3A,
}


def normalize_thai(s: str) -> str:
    """Undo PUA glyph codes and decomposed/misordered SARA AM found in real PDFs."""
    s = s.translate(_PUA)
    s = re.sub("\u0e4d([\u0e48-\u0e4b]?)\u0e32", "\\1\u0e33", s)
    s = re.sub("([\u0e48-\u0e4b])\u0e4d\u0e32", "\\1\u0e33", s)
    # tone mark typed before the vowel it sits on
    s = re.sub("([\u0e48-\u0e4c])([\u0e31\u0e34-\u0e3a\u0e47])", "\\2\\1", s)
    # OCR reads the ring of SARA AM as a second tone mark; doubled tones never occur in Thai
    s = re.sub("([\u0e48-\u0e4b])[\u0e48-\u0e4b]\u0e32", "\\1\u0e33", s)
    s = re.sub("([\u0e48-\u0e4c])[\u0e48-\u0e4c]+", "\\1", s)
    return s.replace("\u0e40\u0e40", "\u0e41")


@lru_cache(maxsize=48)
def _hb_font(path: str, index: int):
    face = hb.Face(hb.Blob.from_file_path(path), index)
    return hb.Font(face), face.upem


@lru_cache(maxsize=48)
def _tt_info(path: str, index: int):
    f = TTFont(path, fontNumber=index, lazy=True)
    cmap = f.getBestCmap() or {}
    rev: dict[int, int] = {}
    for u, g in cmap.items():
        gid = f.getGlyphID(g)
        if gid not in rev or 0xE000 <= rev[gid] <= 0xF8FF:
            rev[gid] = u
    hhea, upem = f["hhea"], f["head"].unitsPerEm
    asc, desc = hhea.ascent / upem, -hhea.descent / upem
    return frozenset(cmap), rev, asc, desc


def covers(face: FontFace, ch: str) -> bool:
    return ch.isspace() or ord(ch) in _tt_info(face.path, face.index)[0] or ord(ch) in (0x200B, 0xAD)


def metrics(face: FontFace) -> tuple[float, float]:
    """Ascent, descent as fractions of the em."""
    return _tt_info(face.path, face.index)[2:]


@dataclass
class Glyph:
    gid: int
    dx: float
    dy: float
    adv: float
    cluster: int


@dataclass
class Run:
    font: Resolved
    text: str
    clusters: list[tuple[str, list[Glyph]]]
    width: float


def _shape_one(text: str, font: Resolved, size: float, spacing: float) -> Run:
    f, upem = _hb_font(font.face.path, font.face.index)
    buf = hb.Buffer()
    buf.add_str(text)
    buf.guess_segment_properties()
    buf.cluster_level = hb.BufferClusterLevel.MONOTONE_CHARACTERS
    hb.shape(f, buf)
    k = size / upem
    by: dict[int, list[Glyph]] = {}
    for info, pos in zip(buf.glyph_infos, buf.glyph_positions):
        by.setdefault(info.cluster, []).append(
            Glyph(info.codepoint, pos.x_offset * k, pos.y_offset * k, pos.x_advance * k, info.cluster))
    starts = sorted(by) + [len(text)]
    clusters, width = [], 0.0
    for a, b in zip(starts, starts[1:]):
        gl = by[a]
        if spacing and sum(g.adv for g in gl) > 0:
            gl[-1].adv += spacing
        clusters.append((text[a:b], gl))
        width += sum(g.adv for g in gl)
    return Run(font, text, clusters, width)


def shape(text: str, font: Resolved, size: float, spacing: float = 0,
          warnings: set[str] | None = None) -> list[Run]:
    """Shape text; characters the font lacks are drawn with a covering fallback font."""
    text = "".join(c for c in text.replace("\t", "    ") if c >= " ")
    if not text:
        return []
    fallbacks: list[Resolved] | None = None
    parts: list[tuple[Resolved, str]] = []
    for ch in text:
        use = font
        if parts and ch.isspace():
            use = parts[-1][0]
        elif not covers(font.face, ch):
            if fallbacks is None:
                lib = get_library()
                fallbacks = [lib.resolve(n, font.face.bold or font.synth_bold,
                                         font.face.italic or font.synth_italic)
                             for n in (DEFAULT_FAMILY, "Tahoma", "Arial", "Segoe UI Symbol")]
            use = next((r for r in fallbacks if covers(r.face, ch)), font)
            if warnings is not None:
                warnings.add(
                    f"ฟอนต์ '{font.face.family}' ไม่มีบางตัวอักษร ใช้ '{use.face.family}' แทนเฉพาะตัวนั้น"
                    if use is not font else f"ไม่มีฟอนต์ที่แสดงอักขระ U+{ord(ch):04X} ได้")
        if parts and parts[-1][0] is use:
            parts[-1] = (use, parts[-1][1] + ch)
        else:
            parts.append((use, ch))
    return [_shape_one(t, r, size, spacing) for r, t in parts]


def break_units(paragraph: str) -> list[str]:
    """Split into pieces a line may break between (Thai words, Latin words with spaces)."""
    units: list[str] = []
    for piece in re.findall(r"\s+|[^\s]+", paragraph):
        if THAI.search(piece):
            from pythainlp.tokenize import word_tokenize  # deferred: loads a dictionary

            units += word_tokenize(piece, engine="newmm", keep_whitespace=True)
        else:
            units.append(piece)
    return units


def wrap(text: str, font: Resolved, size: float, spacing: float, width: float | None,
         warnings: set[str] | None = None) -> list[list[Run]]:
    """Lay out text into lines of shaped runs, wrapping at `width` when given."""
    def w(s: str) -> float:
        return sum(r.width for r in shape(s, font, size, spacing))

    lines: list[str] = []
    for para in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if not width or w(para) <= width:
            lines.append(para)
            continue
        cur = ""
        for unit in break_units(para):
            if not cur or w((cur + unit).rstrip()) <= width:
                cur += unit
            else:
                lines.append(cur.rstrip())
                cur = unit.lstrip()
            while w(cur.rstrip()) > width and len(cur) > 1:  # single unit wider than the box
                cut = 1
                for i in range(1, len(cur)):
                    if THAI.match(cur[i]) and cur[i] in "\u0e31\u0e33\u0e34\u0e35\u0e36\u0e37\u0e38\u0e39\u0e3a\u0e47\u0e48\u0e49\u0e4a\u0e4b\u0e4c\u0e4d":
                        continue
                    if w(cur[:i]) > width:
                        break
                    cut = i
                lines.append(cur[:cut])
                cur = cur[cut:]
        lines.append(cur.rstrip())
    return [shape(ln, font, size, spacing, warnings) for ln in lines]


def _to_truetype(f: TTFont) -> None:
    """Convert CFF outlines to glyf so every font embeds as CIDFontType2."""
    order, gs, glyphs = f.getGlyphOrder(), f.getGlyphSet(), {}
    for name in order:
        pen = TTGlyphPen(gs)
        gs[name].draw(Cu2QuPen(pen, f["head"].unitsPerEm / 1000, reverse_direction=True))
        glyphs[name] = pen.glyph()
    f["loca"], f["glyf"] = newTable("loca"), newTable("glyf")
    f["glyf"].glyphOrder, f["glyf"].glyphs = order, glyphs
    for g in glyphs.values():
        g.recalcBounds(f["glyf"])
    maxp = f["maxp"] = newTable("maxp")
    maxp.tableVersion, maxp.numGlyphs = 0x00010000, len(order)
    for a, v in dict(maxZones=1, maxTwilightPoints=0, maxStorage=0, maxFunctionDefs=0,
                     maxInstructionDefs=0, maxStackElements=0, maxSizeOfInstructions=0,
                     maxComponentElements=0, maxPoints=0, maxContours=0,
                     maxCompositePoints=0, maxCompositeContours=0, maxComponentDepth=0).items():
        setattr(maxp, a, v)
    f["post"].formatType = 3.0
    for t in ("CFF ", "CFF2", "VORG"):
        if t in f:
            del f[t]
    f.sfntVersion = "\x00\x01\x00\x00"


class _Embedded:
    def __init__(self, doc: pymupdf.Document, face: FontFace):
        self.face, self.xref = face, doc.get_new_xref()
        doc.update_object(self.xref, "<<>>")
        self.name = f"PMSF{self.xref}"
        self.cids: dict[tuple[int, str], int] = {}

    def cid(self, gid: int, text: str) -> int:
        return self.cids.setdefault((gid, text), len(self.cids) + 1)


class FontEmbedder:
    """Collects glyph usage during one operation, then writes each font once."""

    def __init__(self, doc: pymupdf.Document):
        self.doc = doc
        self.fonts: dict[tuple[str, int], _Embedded] = {}

    def get(self, face: FontFace) -> _Embedded:
        k = (face.path, face.index)
        if k not in self.fonts:
            self.fonts[k] = _Embedded(self.doc, face)
        return self.fonts[k]

    def _stream(self, data: bytes, extra: str = "") -> int:
        x = self.doc.get_new_xref()
        self.doc.update_object(x, f"<<{extra}>>")
        self.doc.update_stream(x, data)
        return x

    def finish(self) -> None:
        for e in self.fonts.values():
            self._write(e)
        self.fonts.clear()

    def _write(self, e: _Embedded) -> None:
        doc = self.doc
        f = TTFont(e.face.path, fontNumber=e.face.index)
        gids = {g for g, _ in e.cids}
        tag = ""
        if e.face.subsettable:
            o = subset.Options()
            o.retain_gids, o.notdef_outline, o.hinting = True, True, False
            o.layout_features, o.name_IDs, o.glyph_names = [], [], False
            o.drop_tables += ["GSUB", "GPOS", "GDEF", "DSIG", "meta", "STAT"]
            s = subset.Subsetter(o)
            s.populate(gids=gids)
            s.subset(f)
            tag = "".join(chr(65 + (e.xref * 7919 >> (4 * i)) % 26) for i in range(6)) + "+"
        upem = f["head"].unitsPerEm
        k = 1000 / upem
        order, hmtx = f.getGlyphOrder(), f["hmtx"]
        widths = {c: hmtx[order[g]][0] * k for (g, _), c in e.cids.items()}
        head, hhea, os2 = f["head"], f["hhea"], f.get("OS/2")
        bbox = [round(v * k) for v in (head.xMin, head.yMin, head.xMax, head.yMax)]
        angle = f["post"].italicAngle if "post" in f else 0
        if "glyf" not in f:
            _to_truetype(f)
        buf = io.BytesIO()
        f.save(buf)
        ps = tag + re.sub(r"[^A-Za-z0-9]", "", e.face.family) + (
            "-" + "Bold" * e.face.bold + "Italic" * e.face.italic if e.face.bold or e.face.italic else "")
        if ps == tag:
            ps += "Font"
        ff = self._stream(buf.getvalue(), f"/Length1 {buf.tell()}")
        desc = doc.get_new_xref()
        cap = getattr(os2, "sCapHeight", 0) or hhea.ascent
        doc.update_object(desc, (
            f"<</Type/FontDescriptor/FontName/{ps}/Flags {4 | (64 if e.face.italic else 0)}"
            f"/FontBBox[{' '.join(map(str, bbox))}]/ItalicAngle {angle:g}/Ascent {round(hhea.ascent * k)}"
            f"/Descent {round(hhea.descent * k)}/CapHeight {round(cap * k)}"
            f"/StemV {140 if e.face.bold else 80}/FontFile2 {ff} 0 R>>"))
        cidmap = bytearray(2 * (len(e.cids) + 1))
        for (g, _), c in e.cids.items():
            cidmap[2 * c:2 * c + 2] = g.to_bytes(2, "big")
        c2g = self._stream(bytes(cidmap))
        w = " ".join(f"{widths[c]:.4g}" if widths[c] < 1000 else f"{widths[c]:.0f}" for c in sorted(widths))
        cidfont = doc.get_new_xref()
        doc.update_object(cidfont, (
            f"<</Type/Font/Subtype/CIDFontType2/BaseFont/{ps}"
            "/CIDSystemInfo<</Registry(Adobe)/Ordering(Identity)/Supplement 0>>"
            f"/FontDescriptor {desc} 0 R/DW 1000/W[1[{w}]]/CIDToGIDMap {c2g} 0 R>>"))
        rows = [f"<{c:04X}> <{t.encode('utf-16-be').hex().upper()}>" for (_, t), c in e.cids.items() if t]
        blocks = "".join(f"{len(rows[i:i + 100])} beginbfchar\n" + "\n".join(rows[i:i + 100]) + "\nendbfchar\n"
                         for i in range(0, len(rows), 100))
        tou = self._stream((
            "/CIDInit /ProcSet findresource begin\n12 dict begin\nbegincmap\n"
            "/CIDSystemInfo <</Registry (Adobe) /Ordering (UCS) /Supplement 0>> def\n"
            "/CMapName /Adobe-Identity-UCS def\n/CMapType 2 def\n"
            "1 begincodespacerange\n<0000> <FFFF>\nendcodespacerange\n" + blocks +
            "endcmap\nCMapName currentdict /CMap defineresource pop\nend\nend").encode())
        doc.update_object(e.xref, (
            f"<</Type/Font/Subtype/Type0/BaseFont/{ps}/Encoding/Identity-H"
            f"/DescendantFonts[{cidfont} 0 R]/ToUnicode {tou} 0 R>>"))


def run_operators(run: Run, emb: FontEmbedder, size: float, x: float, y: float,
                  hscale: float = 1.0, invisible: bool = False) -> bytes:
    """Text operators for one run at baseline (x, y) in y-down space."""
    e = emb.get(run.font.face)
    rev = _tt_info(run.font.face.path, run.font.face.index)[1]
    skew = 0.2126 if run.font.synth_italic else 0
    if invisible:
        # One glyph per character with natural advances: nothing is seen, and stretching the layer over the ink
        # cannot open gaps that make readers split a word (positioned marks and ActualText clusters do).
        cmap = _char_gids(run.font.face)
        codes = "".join(f"{e.cid(cmap.get(ord(c), 0), c):04X}" for text, _ in run.clusters for c in text)
        return (f"BT /{e.name} {size:g} Tf\n3 Tr\n{hscale:.5g} 0 0 -1 {x:.3f} {y:.3f} Tm\n<{codes}>Tj\n0 Tr ET\n").encode()
    out = [f"BT /{e.name} {size:g} Tf"]
    if run.font.synth_bold:
        out.append(f"2 Tr {size * 0.03:.3g} w")
    out.append(f"{hscale:.5g} 0 {skew * hscale:g} -1 {x:.3f} {y:.3f} Tm")
    pen = cur = rise = 0.0  # pen: ideal position; cur: where the viewer's cursor is
    tj: list[str] = []
    widths = _advances(run.font.face)

    def flush():
        if tj:
            out.append("[" + "".join(tj) + "]TJ")
            tj.clear()

    for text, glyphs in run.clusters:
        actual = len(glyphs) > 1
        if actual:
            flush()
            out.append(f"/Span<</ActualText<FEFF{text.encode('utf-16-be').hex().upper()}>>>BDC")
        for g in glyphs:
            uni = text if not actual else (chr(rev[g.gid]) if g.gid in rev else "")
            if abs(g.dy - rise) > 1e-3:
                flush()
                out.append(f"{g.dy:.3f} Ts")
                rise = g.dy
            want = pen + g.dx
            if abs(want - cur) > 0.004:
                tj.append(f"{-(want - cur) / size * 1000:.2f}")
            tj.append(f"<{e.cid(g.gid, uni):04X}>")
            cur = want + widths(g.gid) * size
            pen += g.adv
        if actual:
            flush()
            out.append("EMC")
    flush()
    if rise:
        out.append("0 Ts")
    out.append("0 Tr ET" if run.font.synth_bold else "ET")
    return ("\n".join(out) + "\n").encode()


@lru_cache(maxsize=48)
def _advances(face: FontFace):
    f = TTFont(face.path, fontNumber=face.index, lazy=True)
    order, hmtx, upem = f.getGlyphOrder(), f["hmtx"].metrics, f["head"].unitsPerEm
    return lambda gid: hmtx[order[gid]][0] / upem


@lru_cache(maxsize=48)
def _char_gids(face: FontFace) -> dict[int, int]:
    f = TTFont(face.path, fontNumber=face.index, lazy=True)
    return {u: f.getGlyphID(n) for u, n in (f.getBestCmap() or {}).items()}


def plain_width(run: Run, size: float) -> float:
    """Width of the run as written by the invisible layer (no shaping)."""
    cmap, adv = _char_gids(run.font.face), _advances(run.font.face)
    return sum(adv(cmap.get(ord(c), 0)) for text, _ in run.clusters for c in text) * size
