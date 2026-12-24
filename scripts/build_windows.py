"""Build the Windows program and its installer.

    .venv/Scripts/python.exe scripts/build_windows.py [--skip-web] [--skip-installer]

Output: dist/PDF Master Studio/ and dist/installer/. The built program is started with --check (real edit, OCR and
save) before it replaces the previous build and the installer is made; a failing check leaves the previous build alone.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STAGE, OUT, DIST = ROOT / "build" / "stage", ROOT / "build" / "out", ROOT / "dist"
APP = "PDF Master Studio"
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]["version"]


def run(cmd: list, **kw) -> None:
    print(">", " ".join(map(str, cmd)), flush=True)
    subprocess.run([str(c) for c in cmd], check=True, **kw)


def stage_tesseract() -> None:
    """tesseract.exe and only the DLLs it really loads."""
    import pefile

    src, dst = ROOT / ".tools/tesseract/Library/bin", STAGE / "tesseract"
    dst.mkdir(parents=True)
    have = {p.name.lower(): p for p in src.iterdir()}
    for p in (ROOT / ".tools/tesseract").glob("*.dll"):  # MSVC runtime lives one level up in conda packages
        have.setdefault(p.name.lower(), p)
    todo, seen = ["tesseract.exe"], set()
    while todo:
        n = todo.pop()
        if n in seen or n not in have:
            continue
        seen.add(n)
        shutil.copy2(have[n], dst)
        pe = pefile.PE(str(have[n]), fast_load=True)
        pe.parse_data_directories([pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"],
                                   pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_DELAY_IMPORT"]])
        for attr in ("DIRECTORY_ENTRY_IMPORT", "DIRECTORY_ENTRY_DELAY_IMPORT"):
            todo += [e.dll.decode().lower() for e in getattr(pe, attr, [])]
        pe.close()
    print(f"tesseract: {len(seen)} files, {sum(f.stat().st_size for f in dst.iterdir()) / 1e6:.0f} MB")
    shutil.copytree(ROOT / ".tools/tessdata", STAGE / "tessdata")


def licenses(app: Path) -> None:
    """LICENSE plus the full licence texts of everything that ended up in the program, read from the build itself."""
    import importlib.metadata as meta

    from PyInstaller.archive.readers import CArchiveReader

    inner = app / "_internal"
    names = {n.split(".")[0] for n in CArchiveReader(str(app / f"{APP}.exe")).open_embedded_archive("PYZ.pyz").toc}
    names |= {p.name.split(".")[0] for p in inner.iterdir()}
    owners = meta.packages_distributions()
    dists = sorted({d for n in names for d in owners.get(n, ())} - {"pytest"}, key=str.lower)
    wanted = re.compile(r"(licen[cs]e|copying|notice|copyright)", re.I)
    parts, missing = [(ROOT / "docs/LICENSES.md").read_text("utf-8")], []

    def add(title: str, files) -> None:
        texts = [f.read_text("utf-8", "replace").strip() for f in files]
        if not texts:
            missing.append(title)
        parts.append("\n".join(["=" * 100, title, "=" * 100, "", *texts]))

    for d in dists:
        m = meta.distribution(d)
        add(f"{m.metadata['Name']} {m.version}  {m.metadata.get('Home-page') or ''}".strip(),
            [f.locate() for f in m.files or () if wanted.search(f.name) and f.suffix not in (".py", ".pyc", ".h", ".pyi")])
    add("Qt, PySide6 and Shiboken: LGPL-3.0. Sources: https://download.qt.io/official_releases/QtForPython/ and "
        "https://download.qt.io/official_releases/qt/ . The Qt libraries are separate files in _internal/PySide6 and may be "
        "replaced. Qt WebEngine contains Chromium; its notices: https://doc.qt.io/qt-6/qtwebengine-licensing.html",
        [ROOT / "docs/licenses/LGPL-3.0.txt"])
    add("Python", [Path(sys.base_prefix) / "LICENSE.txt"])
    add("Sarabun font", [ROOT / "assets/fonts/OFL-Sarabun.txt"])
    # Tesseract and the libraries copied with it, found through the conda package that owns each file.
    have = {p.name.lower() for p in (app / "_internal/tesseract").iterdir()}
    for f in sorted((ROOT / ".tools/tesseract/conda-meta").glob("*.json")):
        c = json.loads(f.read_text("utf-8"))
        if have & {Path(x).name.lower() for x in c["files"]}:
            found = [p for p in (ROOT / ".tools/mamba/pkgs").glob(f"**/{f.stem}/info/licenses/**/*") if p.is_file()]
            add(f"{c['name']} {c['version']} ({c.get('license')})", [p for p in found if p.suffix.lower() not in (".docx", ".rtf")])
    lock = json.loads((ROOT / "apps/web/package-lock.json").read_text("utf-8"))["packages"]
    for path, p in lock.items():
        folder = ROOT / "apps/web" / path
        if path and not p.get("dev") and folder.is_dir() and "@napi-rs" not in path:  # Node only, never shipped
            add(f"{path.split('node_modules/')[-1]} {p['version']} ({p.get('license')})",
                [x for x in folder.iterdir() if x.is_file() and wanted.search(x.name)])
    out = inner / "licenses"
    out.mkdir()
    shutil.copy2(ROOT / "LICENSE", out)
    shutil.copy2(ROOT / "LICENSE", app)
    (out / "THIRD-PARTY.txt").write_text("\n\n".join(parts), "utf-8")
    print(f"licences: {len(parts)} entries; no text found for: {missing or 'none'}")


def version_file() -> None:
    v = tuple(int(x) for x in VERSION.split(".")) + (0,)
    (STAGE / "version.txt").write_text(f"""VSVersionInfo(ffi=FixedFileInfo(filevers={v}, prodvers={v}), kids=[
StringFileInfo([StringTable('040904B0', [StringStruct('FileDescription', '{APP}'), StringStruct('ProductName', '{APP}'),
StringStruct('FileVersion', '{VERSION}'), StringStruct('ProductVersion', '{VERSION}')])]),
VarFileInfo([VarStruct('Translation', [1033, 1200])])])""", "utf-8")


def check(exe: Path) -> None:
    """Run the program's self-test with a bare PATH and its own data folder, as on a clean machine."""
    with tempfile.TemporaryDirectory(prefix="pms-check-", ignore_cleanup_errors=True) as t:
        env = {k: v for k, v in os.environ.items() if not k.startswith(("PMS_", "PYTHON", "TESS", "VIRTUAL"))}
        env.update(PMS_STORAGE_DIR=t, PATH=rf"{os.environ['SYSTEMROOT']}\System32;{os.environ['SYSTEMROOT']}")
        r = subprocess.run([str(exe), "--check"], env=env, timeout=240, cwd=t)
        f = Path(t) / "logs" / "check.json"
        res = json.loads(f.read_text("utf-8")) if f.exists() else {"ok": False}
        print("check:", json.dumps(res, ensure_ascii=True))
        if r.returncode or not res["ok"]:
            log = Path(t) / "logs" / "app.log"
            print(log.read_text("utf-8")[-6000:].encode("ascii", "replace").decode() if log.exists() else "no log")
            sys.exit("The built program failed its self-test.")


def swap() -> None:
    """Put the checked build in place of the previous one."""
    new, live, old = OUT / APP, DIST / APP, OUT / f"{APP}.old"
    DIST.mkdir(exist_ok=True)
    shutil.rmtree(old, ignore_errors=True)
    try:
        if live.exists():
            live.rename(old)
        new.rename(live)
    except OSError as e:
        if old.exists() and not live.exists():
            old.rename(live)
        sys.exit(f"Close {APP} and run again; the new build is in {new} ({e})")
    shutil.rmtree(old, ignore_errors=True)


def main() -> None:
    a = argparse.ArgumentParser()
    a.add_argument("--skip-web", action="store_true")
    a.add_argument("--skip-installer", action="store_true")
    o = a.parse_args()
    if not o.skip_web:
        run(["npm.cmd", "run", "build"], cwd=ROOT / "apps/web")
    if not (ROOT / "apps/web/dist/index.html").is_file():
        sys.exit("apps/web/dist is missing; run without --skip-web")
    shutil.rmtree(STAGE, ignore_errors=True)  # only ever holds copies made below
    STAGE.mkdir(parents=True)
    stage_tesseract()
    version_file()
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(ROOT / "packages"), str(ROOT)])}
    run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--log-level", "WARN", "--distpath", OUT,
         "--workpath", ROOT / "build/pyinstaller", ROOT / "deployment/windows/app.spec"], env=env, cwd=ROOT)
    # Copied afterwards: PyInstaller would otherwise pull a second set of its DLLs into the program folder.
    shutil.copytree(STAGE / "tesseract", OUT / APP / "_internal" / "tesseract")
    licenses(OUT / APP)
    check(OUT / APP / f"{APP}.exe")
    swap()
    if o.skip_installer:
        return
    iscc = next((p for p in (ROOT / ".tools/innosetup/tools/ISCC.exe",
                             Path(r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe")) if p.is_file()), None)
    if not iscc:
        sys.exit("Inno Setup (ISCC.exe) not found; see docs/INSTALLATION.md")
    run([iscc, "/Qp", f"/DVersion={VERSION}", ROOT / "deployment/windows/installer.iss"])


if __name__ == "__main__":
    main()
