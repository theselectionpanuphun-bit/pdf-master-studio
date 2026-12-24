"""Child process for test_desktop: opens the real window, drives the real UI, prints JSON."""
import json
import sys
import time
from pathlib import Path

from PySide6.QtCore import QEventLoop, QTimer

from apps.desktop import main as M


def wait(ms):
    loop = QEventLoop(); QTimer.singleShot(ms, loop.quit); loop.exec()


def drive(win, out: Path, other: Path, res: dict):
    def js(code):
        box, loop = [], QEventLoop()
        win.view.page().runJavaScript(code, lambda v: (box.append(v), loop.quit())); QTimer.singleShot(5000, loop.quit); loop.exec()
        return box[0] if box else None

    def until(code, timeout=30):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if js(code): return True
            wait(150)
        res.setdefault("timeouts", []).append(code + " | " + str(js("document.body.innerText.slice(0,300)"))); return False
    click = lambda label: js(f"(()=>{{const b=[...document.querySelectorAll('button')].find(b=>(b.getAttribute('aria-label')||b.textContent).trim().startsWith({json.dumps(label)}));if(!b)return false;b.click();return true}})()")
    from PySide6.QtWidgets import QApplication
    try:
        res["opened"] = until("!!document.querySelector('[data-page=\"1\"] canvas[data-rev]') && document.body.innerText.includes('source.pdf')")
        win.ask_save = None
        from apps.api import desktop
        asked = []
        gui = desktop.dialogs["save"]
        from apps.desktop.window import GuiCalls
        res["_g"] = g = GuiCalls(); desktop.dialogs["save"] = g.wrap(lambda name, flt: (asked.append(name), str(out))[1])
        res["save_clicked"] = click("บันทึกเป็น")
        end = time.monotonic() + 20
        while not out.exists() and time.monotonic() < end: wait(100)
        res["saved"], res["asked"] = out.exists(), asked
        # printing through the real buttons, into a file
        import functools
        from PySide6.QtPrintSupport import QPrinter
        from apps.desktop import printing
        pr = out.with_name("printed.pdf")
        def ask(title):
            p = QPrinter(QPrinter.PrinterMode.HighResolution); p.setOutputFormat(QPrinter.OutputFormat.PdfFormat); p.setOutputFileName(str(pr)); return functools.partial(printing.render, p)
        desktop.dialogs["print"] = g.wrap(ask)
        until("!document.querySelector('[aria-label^=\"พิมพ์ (\"]').disabled"); click("พิมพ์ ("); until("document.body.innerText.includes('เลือกเครื่องพิมพ์')"); click("เลือกเครื่องพิมพ์")
        res["print_toast"] = until("document.body.innerText.includes('ส่งไปเครื่องพิมพ์แล้ว')"); res["printed"] = pr.exists() and pr.stat().st_size > 1000
        # a file made inside the page (the certificate) goes through the save dialog
        cert = out.with_name("cert.pfx"); win.ask_save = lambda name, flt: str(cert)
        js("(()=>{const a=document.createElement('a');a.href=URL.createObjectURL(new Blob(['abc']));a.download='c.pfx';document.body.append(a);a.click();a.remove()})()")
        end = time.monotonic() + 10
        while not cert.exists() and time.monotonic() < end: wait(100)
        wait(200); res["cert"] = cert.exists() and cert.read_bytes() == b"abc"
        # a second start hands its file to this window
        import subprocess
        p = subprocess.Popen([sys.executable, "-m", "apps.desktop.main", str(other)])
        res["second_opened"] = until("document.body.innerText.includes('other.pdf')")
        while p.poll() is None and time.monotonic() < end + 60: wait(100)
        res["second_exit"] = p.poll()
        # pictures from Explorer become one document; the open dialog leads to the picture dialog; two files are compared
        win.open_files([str(other.with_name(n)) for n in ("แผ่น 2.jpg", "แผ่น 1.jpg")]); res["pictures"] = until("document.body.innerText.includes('/ 2') && document.body.innerText.includes('รูปภาพ 20')")
        desktop.dialogs["open"] = g.wrap(lambda kind: [str(other.with_name("แผ่น 1.jpg"))]); click("เปิด (Ctrl+O)"); res["picture_dialog"] = until("document.querySelectorAll('[data-testid=pics] img').length==1"); click("ปิด")
        desktop.dialogs["open"] = g.wrap(lambda kind: [str(other)]); click("เปรียบเทียบกับ"); until("document.querySelectorAll('[role=dialog] select').length==2"); click("เปิดไฟล์สำหรับ ฉบับเดิม"); until("!!document.querySelector('[role=dialog] select').value"); js("[...document.querySelectorAll('[role=dialog] button')].pop().click()")
        res["compared"] = until("document.body.innerText.includes('ต่างกัน') && document.body.innerText.includes('ยังอ่านข้อความไม่ได้')"); click("กลับ")
        until("[...document.querySelectorAll('button')].some(b=>b.textContent.trim()=='ไฟล์')"); click("ไฟล์"); until("document.body.innerText.includes('สแกนจากเครื่อง')"); click("สแกนจากเครื่อง"); res["scan_dialog"] = until("/ไม่พบเครื่องสแกน|DPI/.test(document.body.innerText)")
        win.view.page().runJavaScript("location.href='http://example.invalid/'"); wait(500)
        res["stayed"] = win.view.url().toString().startswith(win.backend.url)
        win.backend.worker.terminate(); win.backend.worker.wait(10); wait(3500)
        res["worker_restarted"] = win.backend.worker.poll() is None
        if len(sys.argv) > 4: win.grab().save(sys.argv[4])
    except Exception as e:
        res["error"] = repr(e)
    res.pop("_g", None); win.close(); QApplication.quit()


if __name__ == "__main__":
    data = M.configure(); M.setup_logging(data, "app")
    from apps.desktop.window import run
    res: dict = {}
    res["exit"] = run(data, [sys.argv[1]], lambda w: QTimer.singleShot(0, lambda: drive(w, Path(sys.argv[2]), Path(sys.argv[3]), res)))
    print("RESULT" + json.dumps(res))
