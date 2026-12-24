"""Starts the real API and a real worker process on a throw-away storage folder."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
os.chdir(ROOT)
sys.path[:0] = [str(ROOT / "packages"), str(ROOT)]
tmp = Path(tempfile.mkdtemp(prefix="pms-e2e-"))
os.environ.update(PMS_STORAGE_DIR=str(tmp), PMS_FONT_CACHE=str(Path(tempfile.gettempdir()) / "pms-test-fonts.json"),
                  PMS_ADMIN_EMAIL="admin@test.co", PMS_ADMIN_PASSWORD="admin password 1", PYTHONUTF8="1",
                  PMS_PARENT_PID=str(os.getpid()), PYTHONPATH=os.pathsep.join([str(ROOT / "packages"), str(ROOT)]))

from tests.fixtures.make import scan_doc, scan_image, text_doc  # noqa: E402

fx = ROOT / "tests" / "fixtures" / "generated"
fx.mkdir(exist_ok=True)
if not (fx / "scan.pdf").exists():
    d = text_doc()
    for _ in range(4):
        d.insert_pdf(text_doc(repeat=1))
    d.save(fx / "text.pdf")
    scan_doc(scan_image(2.5, dpi=200, repeat=1), 200).save(fx / "scan.pdf")
    import pymupdf
    d.save(fx / "locked.pdf", encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="1234", owner_pw="1234")
    pm = pymupdf.Pixmap(pymupdf.csRGB, (0, 0, 200, 100), False)
    pm.clear_with(120)
    pm.save(fx / "logo.png")

if not (fx / "form.pdf").exists():
    from tests.unit.test_forms import form
    from tests.unit.test_redact import LINES
    form().save(fx / "form.pdf")
    text_doc(LINES, repeat=1).save(fx / "secret.pdf")

if not (fx / "table.pdf").exists():
    from PIL import Image

    from pdf_core.rendering import page_array
    from tests.fixtures.make import LINES as L
    from tests.unit.test_tables import table_doc
    table_doc().save(fx / "table.pdf")
    text_doc(L, repeat=1).save(fx / "contract_v1.pdf")
    text_doc([L[0], L[1], L[2], L[3].replace("125,000", "152,000"), L[5]], repeat=1).save(fx / "contract_v2.pdf")
    for n, i in (("photo 2.jpg", 0), ("photo 10.png", 1)):
        Image.fromarray(page_array(text_doc(L[i * 3:i * 3 + 3], repeat=1)[0], 110)).save(fx / n)
from database.session import migrate  # noqa: E402

migrate()
w = subprocess.Popen([sys.executable, "-m", "batch_engine.worker"])
try:
    import uvicorn
    uvicorn.run("apps.api.main:asgi", factory=True, host="127.0.0.1", port=8765, log_level="warning")
finally:
    w.terminate()
