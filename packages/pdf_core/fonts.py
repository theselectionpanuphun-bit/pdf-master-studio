"""Installed-font discovery, matching, and embedding permission checks."""
from __future__ import annotations

import json
import logging
import re
import threading
from dataclasses import asdict, dataclass, field
from pathlib import Path

from fontTools.ttLib import TTCollection, TTFont

from shared.config import get_settings
from shared.exceptions import FontEmbeddingForbidden, FontError

logging.getLogger("fontTools").setLevel(logging.CRITICAL)  # noisy about harmless font quirks
DEFAULT_FAMILY = "Sarabun"
# Visually compatible replacements, tried in order when a family is missing.
ALIASES = {
    "thsarabunnew": ["TH Sarabun New", "TH Sarabun", "TH SarabunPSK", "Sarabun"],
    "thsarabunpsk": ["TH SarabunPSK", "TH Sarabun New", "TH Sarabun", "Sarabun"],
    "thsarabun": ["TH Sarabun", "TH Sarabun New", "TH SarabunPSK", "Sarabun"],
    "helvetica": ["Arial", "Liberation Sans", "Sarabun"],
    "helv": ["Arial", "Liberation Sans", "Sarabun"],
    "arial": ["Arial", "Liberation Sans", "Sarabun"],
    "times": ["Times New Roman", "Liberation Serif", "Sarabun"],
    "timesroman": ["Times New Roman", "Liberation Serif", "Sarabun"],
    "timesnewroman": ["Times New Roman", "Liberation Serif", "Sarabun"],
    "courier": ["Courier New", "Liberation Mono", "Sarabun"],
}
_STYLE_WORDS = re.compile(
    r"(bold|italic|oblique|regular|normal|roman|medium|light|semibold|black|psmt|mt|ps)$", re.I
)


@dataclass(frozen=True)
class FontFace:
    family: str
    bold: bool
    italic: bool
    path: str
    index: int
    fs_type: int
    thai: bool
    weight: int = 400

    @property
    def embeddable(self) -> bool:
        # OS/2.fsType bit 1 = Restricted License; bit 9 = bitmap embedding only
        return not (self.fs_type & 0x0002 and not self.fs_type & 0x000C) and not self.fs_type & 0x0200

    @property
    def subsettable(self) -> bool:
        return not self.fs_type & 0x0100


@dataclass
class Resolved:
    face: FontFace
    synth_bold: bool = False
    synth_italic: bool = False
    substituted: bool = False
    warnings: list[str] = field(default_factory=list)


def _key(name: str) -> str:
    return re.sub(r"[^a-z0-9\u0e00-\u0e7f]", "", name.lower())


def base_family_key(pdf_font_name: str) -> str:
    """'ABCDEF+THSarabunNew-BoldItalic' -> 'thsarabunnew'."""
    n = re.sub(r"^[A-Z]{6}\+", "", pdf_font_name)
    n = re.split(r"[-,]", n)[0]
    prev = None
    while prev != n:
        prev, n = n, _STYLE_WORDS.sub("", n).strip()
    return _key(n or prev or pdf_font_name)


def style_from_name(pdf_font_name: str) -> tuple[bool, bool]:
    n = pdf_font_name.lower()
    return ("bold" in n or "black" in n), ("italic" in n or "oblique" in n)


def _read_faces(path: Path) -> list[FontFace]:
    fonts = TTCollection(str(path), lazy=True).fonts if path.suffix.lower() == ".ttc" else [
        TTFont(str(path), lazy=True, fontNumber=0)
    ]
    out = []
    for i, f in enumerate(fonts):
        if "name" not in f or "cmap" not in f or not ("glyf" in f or "CFF " in f):
            continue
        name = f["name"]
        family = name.getDebugName(16) or name.getDebugName(1)
        sub = (name.getDebugName(17) or name.getDebugName(2) or "").lower()
        if not family:
            continue
        os2 = f.get("OS/2")
        sel = os2.fsSelection if os2 else 0
        weight = os2.usWeightClass if os2 else 400
        cmap = f.getBestCmap() or {}
        out.append(FontFace(
            family=family.strip(),
            bold=bool(sel & 0x20) or "bold" in sub,
            italic=bool(sel & 1) or "italic" in sub or "oblique" in sub,
            path=str(path), index=i, fs_type=os2.fsType if os2 else 0,
            thai=0x0E01 in cmap and 0x0E48 in cmap, weight=weight,
        ))
    return out


class FontLibrary:
    def __init__(self, dirs: list[Path], cache_file: Path | None = None):
        self._faces: dict[str, list[FontFace]] = {}
        cache: dict = {}
        if cache_file and cache_file.is_file():
            try:
                cache = json.loads(cache_file.read_text("utf-8"))
            except ValueError:
                cache = {}
        new_cache = {}
        for d in dirs:
            for p in sorted(d.rglob("*")):
                if p.suffix.lower() not in (".ttf", ".otf", ".ttc"):
                    continue
                stamp = f"{p.stat().st_mtime_ns}:{p.stat().st_size}"
                hit = cache.get(str(p))
                if hit and hit["stamp"] == stamp:
                    faces = [FontFace(**x) for x in hit["faces"]]
                else:
                    try:
                        faces = _read_faces(p)
                    except Exception:  # damaged font file on the user's machine: skip it
                        faces = []
                new_cache[str(p)] = {"stamp": stamp, "faces": [asdict(x) for x in faces]}
                for x in faces:
                    self._faces.setdefault(_key(x.family), []).append(x)
        if cache_file and new_cache != cache:
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            tmp = cache_file.with_suffix(f".{threading.get_ident()}.tmp")
            tmp.write_text(json.dumps(new_cache), "utf-8")
            try:
                tmp.replace(cache_file)
            except OSError:
                tmp.unlink(missing_ok=True)

    def families(self) -> list[dict]:
        out = []
        for faces in self._faces.values():
            out.append({
                "family": faces[0].family,
                "thai": any(f.thai for f in faces),
                "embeddable": any(f.embeddable for f in faces),
                "bold": any(f.bold for f in faces),
                "italic": any(f.italic for f in faces),
            })
        return sorted(out, key=lambda x: (not x["thai"], x["family"].lower()))

    def _pick(self, key: str, bold: bool, italic: bool) -> FontFace | None:
        faces = self._faces.get(key)
        if not faces:
            return None
        target = 700 if bold else 400
        return min(faces, key=lambda f: (
            not f.embeddable, f.italic != italic, f.bold != bold, abs(f.weight - target)))

    def resolve(self, family: str, bold: bool = False, italic: bool = False) -> Resolved:
        """Find a face for a family name or a raw PDF font name. Never silently substitutes."""
        key = _key(family)
        face, substituted = self._pick(key, bold, italic), False
        if not face:
            bkey = base_family_key(family)
            face = self._pick(bkey, bold, italic)
            for alt in ALIASES.get(bkey, []) if not face else []:
                if face := self._pick(_key(alt), bold, italic):
                    substituted = _key(alt) != bkey
                    break
        if not face:
            face, substituted = self._pick(_key(DEFAULT_FAMILY), bold, italic), True
        if not face:
            raise FontError(f"ไม่พบฟอนต์ '{family}' และไม่มีฟอนต์สำรอง")
        if not face.embeddable:
            raise FontEmbeddingForbidden(
                f"ฟอนต์ '{face.family}' ไม่อนุญาตให้ฝังในเอกสาร (Restricted License)", family=face.family)
        r = Resolved(face, bold and not face.bold, italic and not face.italic, substituted)
        if substituted:
            r.warnings.append(f"ไม่พบฟอนต์ '{family}' ในเครื่อง ใช้ '{face.family}' แทน")
        return r


_lib: tuple[tuple, FontLibrary] | None = None
_lib_lock = threading.Lock()


def get_library() -> FontLibrary:
    """Process-wide library; rebuilt when fonts are added to or removed from a font folder."""
    global _lib
    s = get_settings()
    dirs = s.all_font_dirs()
    stamp = tuple((str(d), d.stat().st_mtime_ns) for d in dirs)
    with _lib_lock:
        if _lib is None or _lib[0] != stamp:
            cache = Path(s.font_cache) if s.font_cache else s.storage_dir / "temporary" / "font-cache.json"
            _lib = (stamp, FontLibrary(dirs, cache))
        return _lib[1]
