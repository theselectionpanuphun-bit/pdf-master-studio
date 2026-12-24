# PyInstaller spec, one-folder (LGPL Qt stays replaceable, start-up stays fast).
# Run through scripts/build_windows.py, which prepares build/stage first.
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).parents[1]
STAGE = ROOT / "build" / "stage"

datas = [
    (str(ROOT / "assets"), "assets"),
    (str(ROOT / "apps/web/dist"), "apps/web/dist"),
    (str(ROOT / "database/migrations"), "database/migrations"),
    (str(STAGE / "tessdata"), "tessdata"),
    *collect_data_files("pythainlp", includes=["corpus/*.txt", "corpus/*.json", "corpus/*.csv"]),
    *collect_data_files("docx"),
]
hidden = [
    *collect_submodules("pdf_core"), *collect_submodules("image_engine"), *collect_submodules("ocr_engine"),
    *collect_submodules("doc_service"), *collect_submodules("batch_engine"), *collect_submodules("shared"),
    *collect_submodules("uvicorn"), "database.models", "logging.config", "apps.desktop.window",
    "apps.desktop.printing", "apps.desktop.scanner", "comtypes.client", "comtypes.client.dynamic",
    *collect_submodules("pyhanko.sign", filter=lambda n: "pkcs11" not in n and "qualified" not in n), "pyhanko.stamp",
    "pythainlp.tokenize.newmm", *collect_submodules("openpyxl"),
    "sqlalchemy.dialects.sqlite", "alembic.ddl.sqlite",
]
a = Analysis(
    [str(ROOT / "deployment/windows/entry.py")],
    pathex=[str(ROOT), str(ROOT / "packages")],
    datas=datas, hiddenimports=hidden,
    excludes=["pymupdf4llm", "pymupdf.layout", "onnxruntime", "networkx", "tkinter", "pytest", "psycopg",
              "matplotlib", "IPython", "PySide6.QtQuick3D", "PySide6.QtPdf"],
)
# --- leave out what is never loaded ---------------------------------------------------------------
DROP = ("PySide6/qml/", "PySide6/translations/qt", "qtwebengine_devtools_resources", "opengl32sw", "opencv_videoio_ffmpeg",
        "pymupdf/layout/", "wikipedia_titles", "wordnet_th")
PLUGINS = ("platforms", "imageformats", "iconengines", "styles", "tls", "networkinformation", "printsupport")


def wanted(entry):
    n = entry[0].replace("\\", "/")
    if "qtwebengine_locales" in n:
        return Path(n).stem in ("en-US", "th")
    if any(x in n for x in DROP) or n.endswith("imageformats/qpdf.dll"):
        return False
    return "PySide6/plugins/" not in n or n.split("/")[2] in PLUGINS


def loaded_qt(binaries):
    """Qt libraries reachable from the Python modules, plugins and helper programs that remain."""
    import pefile
    libs = {Path(b[0]).name.lower(): b for b in binaries if Path(b[0]).name.startswith("Qt6")}
    todo = [b for b in binaries if "PySide6" in b[0] and b not in libs.values()]
    keep = set()
    while todo:
        b = todo.pop()
        pe = pefile.PE(b[1], fast_load=True)
        pe.parse_data_directories([1, 13])  # imports, delayed imports
        for attr in ("DIRECTORY_ENTRY_IMPORT", "DIRECTORY_ENTRY_DELAY_IMPORT"):
            for e in getattr(pe, attr, []):
                n = e.dll.decode().lower()
                if n in libs and n not in keep:
                    keep.add(n)
                    todo.append(libs[n])
        pe.close()
    return [b for b in binaries if Path(b[0]).name.lower() not in libs or Path(b[0]).name.lower() in keep]


a.datas = [d for d in a.datas if wanted(d)]
a.binaries = loaded_qt([b for b in a.binaries if wanted(b)])
exe = EXE(PYZ(a.pure), a.scripts, exclude_binaries=True, name="PDF Master Studio", console=False,
          icon=str(ROOT / "assets/icon.ico"), version=str(STAGE / "version.txt"), upx=False)
COLLECT(exe, a.binaries, a.datas, name="PDF Master Studio", upx=False)
