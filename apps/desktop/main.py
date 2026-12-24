"""PDF MASTER STUDIO for Windows: Qt window + embedded API + separate worker process.

    python -m apps.desktop.main [file.pdf ...]
    --worker   internal: run the job worker
    --check    start everything hidden, run a real round trip, print the result and exit (used by the build)
"""
from __future__ import annotations

import json
import logging
import os
import socket
import subprocess
import sys
import threading
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

APP, SOCKET = "PDF MASTER STUDIO", "pdf-master-studio"


def configure() -> Path:
    """Environment for desktop mode. Must run before settings are first read."""
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share") / "PDF Master Studio"
    os.environ["PMS_MODE"] = "desktop"
    data = Path(os.environ.setdefault("PMS_STORAGE_DIR", str(base)))
    os.environ.setdefault("PMS_MAX_UPLOAD_MB", "2000")
    (data / "logs").mkdir(parents=True, exist_ok=True)
    return data


def setup_logging(data: Path, name: str) -> None:
    h = RotatingFileHandler(data / "logs" / f"{name}.log", maxBytes=2_000_000, backupCount=2, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[h], force=True)


def worker_command() -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, "--worker"]
    return [sys.executable, "-m", "apps.desktop.main", "--worker"]


class Backend:
    """API server thread and worker process."""

    def __init__(self):
        import uvicorn

        from apps.api.main import create_app

        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.bind(("127.0.0.1", 0))  # never reachable from the network
        self.port = self.sock.getsockname()[1]
        self.server = uvicorn.Server(uvicorn.Config(create_app(), log_config=None, access_log=False,
                                                    timeout_graceful_shutdown=2))
        self.thread = threading.Thread(target=self.server.run, kwargs={"sockets": [self.sock]}, daemon=True)
        self.worker: subprocess.Popen | None = None

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self, timeout: float = 60) -> None:
        self.thread.start()
        end = time.monotonic() + timeout
        while not self.server.started:
            if not self.thread.is_alive() or time.monotonic() > end:
                raise RuntimeError("API ไม่เริ่มทำงาน ดูรายละเอียดใน logs/app.log")
            time.sleep(0.05)
        self.ensure_worker()  # after start-up: the API has migrated the database

    def ensure_worker(self) -> None:
        if self.worker and self.worker.poll() is None:
            return
        if self.worker:
            logging.getLogger("pms.desktop").error("worker exited with %s; restarting", self.worker.returncode)
        env = {**os.environ, "PMS_PARENT_PID": str(os.getpid()), "PYTHONUTF8": "1"}
        self.worker = subprocess.Popen(worker_command(), env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                       stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    def stop(self) -> None:
        self.server.should_exit = True
        if self.worker:
            self.worker.terminate()
            self.worker.wait(10)
        self.thread.join(5)

    def import_file(self, path: str, password: str | None = None) -> str:
        """Open a file from the command line or Explorer; returns the document id."""
        from sqlalchemy import select

        from database.models import User
        from database.session import new_session
        from doc_service import documents as D

        with new_session() as db:
            u = db.scalar(select(User).order_by(User.created_at).limit(1))
            p = Path(path)
            return D.create(db, u.id, p, p.name, password).id

    def import_images(self, paths: list[str]) -> str:
        """Pictures opened from Explorer become one new document, in the order of their names."""
        from sqlalchemy import select

        from database.models import User
        from database.session import new_session
        from doc_service import documents as D
        from image_engine.from_images import natural

        with new_session() as db:
            u = db.scalar(select(User).order_by(User.created_at).limit(1))
            files = sorted(((Path(p), Path(p).name) for p in paths), key=lambda f: natural(f[1]))
            return D.create_from_images(db, u.id, files).id


def check(backend: Backend) -> dict:
    """Real end-to-end check of an installed or built program: edit, OCR through the worker, export."""
    import http.cookiejar
    import tempfile
    import urllib.error
    import urllib.request

    import pymupdf

    from apps.api import desktop
    from shared.config import get_settings

    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def call(method, path, body=None):
        r = urllib.request.Request(backend.url + path, None if body is None else json.dumps(body).encode(),
                                   {"x-pms-client": "check", "content-type": "application/json"}, method=method)
        return json.loads(op.open(r, timeout=120).read())

    html = op.open(f"{backend.url}/api/desktop/launch?token={desktop.new_launch_token()}").read()
    out = {"ui": b'id="root"' in html, "tesseract": get_settings().find_tesseract()}
    with tempfile.TemporaryDirectory() as t:
        src = Path(t) / "check.pdf"
        d = pymupdf.open()
        d.new_page()
        d.save(src)
        d.close()
        doc = call("POST", "/api/desktop/open", {"path": str(src)})
        text = "ทดสอบน้ำใจผู้ใหญ่ที่นี่ Invoice 2024"
        doc = call("POST", f"/api/documents/{doc['id']}/operations", {
            "op": "add_text", "params": {"page": 1, "text": text, "box": {"x": 60, "y": 80, "w": 450, "h": 40},
                                         "style": {"family": "Sarabun", "size": 20}},
            "base_revision": doc["revision"]["id"]})["document"]
        out["edit"] = len(call("GET", f"/api/revisions/{doc['revision']['id']}/search?q=Invoice")) == 1
        job = call("POST", f"/api/documents/{doc['id']}/operations", {
            "op": "ocr", "params": {"force": True}, "base_revision": doc["revision"]["id"]})["job"]
        end = time.monotonic() + 120
        while job["status"] in ("queued", "running") and time.monotonic() < end:
            time.sleep(0.3)
            job = next(j for j in call("GET", "/api/jobs") if j["id"] == job["id"])
        page = call("GET", f"/api/revisions/{doc['revision']['id']}/pages/1")
        out["ocr"] = " ".join(x["text"] for x in (page.get("ocr") or {}).get("lines", ()))
        out["job"] = job["status"] + (": " + job["error"] if job.get("error") else "")
        dst = Path(t) / "ผลลัพธ์.pdf"
        out["save"] = call("POST", f"/api/desktop/documents/{doc['id']}/save", {"path": str(dst)})["path"] == str(dst)
        call("DELETE", f"/api/documents/{doc['id']}")
        from pdf_core import signing

        signing.sign(dst, Path(t) / "signed.pdf", signing.self_signed("ทดสอบ", "", "check-only"), "check-only",
                     signing.SignParams(page=1, box={"x": 60, "y": 200, "w": 220, "h": 60}))
        out["sign"] = [s["intact"] and s["whole_file"] for s in signing.signatures(Path(t) / "signed.pdf")] == [True]
        from PIL import Image

        Image.new("RGB", (300, 200), "white").save(Path(t) / "รูป.jpg")
        pic = call("POST", "/api/desktop/image", {"path": str(Path(t) / "รูป.jpg")})
        other = call("POST", "/api/documents/from-images", {"image_ids": [pic["id"]]})
        out["images"] = len(other["pages"]) == 1
        grid = pymupdf.open()
        page = grid.new_page()
        for i in range(3):
            page.draw_line((50, 50 + 30 * i), (250, 50 + 30 * i))
            page.draw_line((50 + 100 * i, 50), (50 + 100 * i, 110))
        for i, s in enumerate(("Item", "Price", "Pen", "1,250.50")):
            page.insert_text((55 + 100 * (i % 2), 70 + 30 * (i // 2)), s)
        grid.save(Path(t) / "table.pdf")
        grid.close()
        table = call("POST", "/api/desktop/open", {"path": str(Path(t) / "table.pdf")})
        r = call("POST", "/api/compare", {"a": other["revision"]["id"], "b": table["revision"]["id"]})
        out["compare"] = r["counts"] == {"changed": 0, "added": 1, "deleted": 0} and r["unread"]["a"] == [1]
        import openpyxl

        from pdf_core.export import ExportParams, export

        with pymupdf.open(Path(t) / "table.pdf") as g:
            book = openpyxl.load_workbook(export(g, ExportParams(format="xlsx"), Path(t), "table"))
        out["excel"] = book.active["B2"].value == 1250.5
        for x in (other, table):
            call("DELETE", f"/api/documents/{x['id']}")
        import comtypes.client  # noqa: F401  (a missing module must fail here, not at the user's scanner)

        try:
            out["scanners"] = len(call("GET", "/api/desktop/scanners"))
        except urllib.error.HTTPError as e:  # Windows without its scanning service
            out["scanners"] = json.loads(e.read())["error"]["message"]
    out["ok"] = bool(out["ui"] and out["edit"] and out["save"] and out["sign"] and out["images"] and out["compare"]
                     and out["excel"] and job["status"] == "succeeded"
                     and "Invoice 2024" in out["ocr"] and "ทดสอบ" in out["ocr"])
    return out


def print_check(folder: Path) -> bool:
    """Print two pages into a file (never to a printer)."""
    import pymupdf
    from PySide6.QtPrintSupport import QPrinter

    from .printing import render

    src, dst = folder / "print-in.pdf", folder / "print-out.pdf"
    with pymupdf.open() as d:
        d.new_page()
        d.new_page()
        d.save(src)
    try:
        p = QPrinter(QPrinter.PrinterMode.HighResolution)
        p.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
        p.setOutputFileName(str(dst))
        render(p, src, [1, 2])
        with pymupdf.open(dst) as d:
            return d.page_count == 2
    finally:
        src.unlink(missing_ok=True)
        dst.unlink(missing_ok=True)


def window_check(data: Path) -> str:
    """Open the real window (not on screen) and wait until the UI has drawn itself."""
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    try:
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication

        from .window import run

        state, end = {"v": "the UI did not appear"}, time.monotonic() + 60

        def poll(win):
            def got(n):
                if n and int(n) > 0:
                    try:
                        state["v"] = "shown" if print_check(data / "logs") else "printing failed"
                    except Exception as e:
                        logging.exception("print check")
                        state["v"], n = repr(e), 0
                if state["v"] == "shown" or time.monotonic() > end:
                    win.close()
                    QApplication.quit()
                else:
                    QTimer.singleShot(200, lambda: poll(win))
            win.view.page().runJavaScript("document.querySelectorAll('#root button').length", got)

        run(data, [], poll)
        return state["v"]
    except Exception as e:
        logging.exception("window check")
        return repr(e)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    data = configure()
    if "--worker" in argv:
        setup_logging(data, "worker")
        from batch_engine import worker

        worker.loop(parent_pid=int(os.environ.get("PMS_PARENT_PID") or 0) or None)
        return 0
    setup_logging(data, "app")
    if "--check" in argv:
        b = Backend()
        try:
            b.start()
            r = check(b)
        except Exception as e:
            logging.exception("check")
            r = {"ok": False, "error": repr(e)}
        finally:
            b.stop()
        if r["ok"]:
            r["window"] = window_check(data)
            r["ok"] = r["window"] == "shown"
        (data / "logs" / "check.json").write_text(json.dumps(r, ensure_ascii=False, indent=1), "utf-8")
        if sys.stdout:
            print(json.dumps(r, ensure_ascii=False))
        return 0 if r["ok"] else 1
    from .window import run

    files = [str(Path(a).resolve()) for a in argv if not a.startswith("--")]
    os.chdir(data)  # do not keep the folder of an opened file locked
    return run(data, files)



if __name__ == "__main__":
    sys.exit(main())
