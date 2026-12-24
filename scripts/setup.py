"""Prepare a development checkout: virtual environment, Python and npm packages, OCR models, web build.

    py -3.12 scripts/setup.py

Installs only inside the project folder. Tesseract itself must be on PATH or in .tools/ (see docs/INSTALLATION.md).
"""
import hashlib
import os
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENV = ROOT / ".venv"
PY = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
TESSDATA = "https://github.com/tesseract-ocr/tessdata_best/raw/4.1.0/"
MODELS = {"tha": "ee8adab6dc69eb8df3d3c8307ae8295471b7bd7d86a06d9267aa8f479b064eac",
          "eng": "8280aed0782fe27257a68ea10fe7ef324ca0f8d85bd2fd145d1c2b560bcb66ba",
          "osd": "9cf5d576fcc47564f11265841e5ca839001e7e6f38ff7f7aacf46d15a96b00ff"}


def run(*cmd, cwd=ROOT) -> None:
    print(">", *cmd, flush=True)
    subprocess.run([str(c) for c in cmd], cwd=cwd, check=True)


def models() -> None:
    d = ROOT / ".tools" / "tessdata"
    d.mkdir(parents=True, exist_ok=True)
    for lang, want in MODELS.items():
        f = d / f"{lang}.traineddata"
        if not f.exists():
            print("downloading", f.name, flush=True)
            data = urllib.request.urlopen(TESSDATA + f.name, timeout=120).read()
            if hashlib.sha256(data).hexdigest() != want:
                sys.exit(f"{f.name}: checksum mismatch, file not saved")
            f.write_bytes(data)
        elif hashlib.sha256(f.read_bytes()).hexdigest() != want:
            sys.exit(f"{f} differs from the tested model; delete it to download again")


def main() -> None:
    if sys.version_info < (3, 12):
        sys.exit("Python 3.12 or newer is required")
    if not PY.exists():
        run(sys.executable, "-m", "venv", VENV)
    if subprocess.run([str(PY), "-m", "pip", "--version"], capture_output=True).returncode == 0:
        run(PY, "-m", "pip", "install", "-r", "requirements-dev.txt")
    else:  # environment made by uv has no pip
        uv = shutil.which("uv") or ROOT / ".tools/dl/uv/uv.exe"
        run(uv, "pip", "install", "--python", PY, "-r", "requirements-dev.txt")
    models()
    npm = shutil.which("npm") or sys.exit("Node.js 22 or newer is required")
    if not (ROOT / "apps/web/node_modules").exists():
        run(npm, "ci", cwd=ROOT / "apps/web")
    run(npm, "run", "build", cwd=ROOT / "apps/web")
    print("ready:  scripts/run_dev.py (web)   python -m apps.desktop.main (desktop)")


if __name__ == "__main__":
    main()
