"""Desktop shell: launch token, saving to disk with backup, and the real Qt window (offscreen)."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pymupdf
import pytest

from tests.fixtures.make import text_doc

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    e = {k: v for k, v in os.environ.items() if not k.startswith("PMS_")}
    return {**e, "PMS_STORAGE_DIR": str(tmp_path_factory.mktemp("desk")), "PMS_FONT_CACHE": os.environ["PMS_FONT_CACHE"],
            "PYTHONUTF8": "1", "PYTHONPATH": os.pathsep.join([str(ROOT / "packages"), str(ROOT)]), "QT_QPA_PLATFORM": "offscreen"}


SAVE = r'''
import sys, json, pathlib
from apps.desktop import main as M
M.configure()
from fastapi.testclient import TestClient
from apps.api.main import create_app
from apps.api import desktop
src = pathlib.Path(sys.argv[1]); before = src.read_bytes(); out = {}
H = {"x-pms-client": "t"}
with TestClient(create_app(), headers=H) as c:
    P = lambda u, **b: c.post("/api/desktop" + u, json=b)
    out["anon"] = P("/open", path=str(src)).status_code
    out["bad_token"] = c.get("/api/desktop/launch?token=x").status_code
    t = desktop.new_launch_token(); out["launch"] = c.get(f"/api/desktop/launch?token={t}").status_code
    from fastapi.testclient import TestClient as T
    out["reuse"] = T(c.app).get(f"/api/desktop/launch?token={t}").status_code
    d = P("/open", path=str(src)).json()
    r = c.post(f"/api/documents/{d['id']}/operations", headers=H, json={"op": "rotate_pages", "params": {"angle": 90}}).json()
    out["source_untouched"] = src.read_bytes() == before
    desktop.dialogs["save"] = lambda n, f: ""
    out["cancel"] = P(f"/documents/{d['id']}/save").json()
    # pictures chosen in the open dialog, read without being changed
    from PIL import Image
    pics = [src.with_name(n) for n in ("p 10.jpg", "p 2.png")]; [Image.new("RGB", (300, 400), "white").save(p) for p in pics]; was = [p.read_bytes() for p in pics]
    kinds = []; desktop.dialogs["open"] = lambda kind: (kinds.append(kind), [str(src), *map(str, pics)])[1]
    o = P("/open-dialog").json(); out["dialog"] = [len(o["paths"]), [pathlib.Path(x).name for x in o["images"]], P("/open-dialog", kind="image").status_code, kinds]
    ids = [P("/image", path=x).json()["id"] for x in o["images"]]; n = c.post("/api/documents/from-images", json={"image_ids": ids, "name": "รวม"}).json(); out["from_images"] = [n["name"], len(n["pages"]), [p.read_bytes() for p in pics] == was]
    out["no_image"] = [P("/image", path=str(src)).status_code, P("/image", path="C:/none.jpg").status_code]; c.delete("/api/documents/" + n["id"])
    s = P(f"/documents/{d['id']}/save", path=str(src)).json()
    out["backup_same"] = pathlib.Path(s["backup"]).read_bytes() == before
    import pymupdf
    with pymupdf.open(src) as x: out["rotation"] = x[0].rotation
    s = P(f"/documents/{d['id']}/save").json(); out["again"] = [s["path"] == str(src), s["backup"]]
    s = P(f"/documents/{d['id']}/save", path=str(src.with_name("noext"))).json(); out["ext"] = s["path"].endswith("noext.pdf")
    out["bad_dir"] = P(f"/documents/{d['id']}/save", path=str(src.parent / "none" / "a.pdf")).status_code
    out["titles"] = [x["title"] for x in c.get(f"/api/documents/{d['id']}").json().get("revisions", [])]
    # printing: the dialog is a stand-in and the "printer" is a file
    import functools
    from PySide6.QtWidgets import QApplication
    from PySide6.QtPrintSupport import QPrinter
    from apps.desktop import printing, scanner
    qt = QApplication([]); pr = src.with_name("printed.pdf")
    out["print_no_shell"] = P(f"/documents/{d['id']}/print").status_code
    desktop.dialogs["print"] = lambda title: None
    out["print_cancel"] = P(f"/documents/{d['id']}/print").json()
    def ask(title):
        p = QPrinter(QPrinter.PrinterMode.HighResolution); p.setOutputFormat(QPrinter.OutputFormat.PdfFormat); p.setOutputFileName(str(pr))
        return functools.partial(printing.render, p)
    desktop.dialogs["print"] = ask
    out["print"] = P(f"/documents/{d['id']}/print", pages=[1]).json()
    with pymupdf.open(pr) as x: out["printed"] = [x.page_count, x[0].rect.width > x[0].rect.height]
    out["print_bad"] = P(f"/documents/{d['id']}/print", pages=[99]).status_code
    # scanning: the real service without a device, then a stand-in for the driver
    out["scanners"] = c.get("/api/desktop/scanners").status_code
    out["scan_gone"] = P("/scan", scan={"device": "gone"}).json()["error"]["message"]
    from tests.unit.test_desktop_devices import Fake
    real = scanner._com; scanner._com = lambda fn, *a: fn(Fake(sheets=2), *a)
    s1 = P("/scan", scan={"device": "s1", "dpi": 200, "paper": "A5", "source": "feeder"}).json(); out["scan_new"] = [s1["pages"], s1["problem"], s1["document"]["name"].startswith("สแกน ")]
    s2 = P("/scan", scan={"device": "s1", "dpi": 200, "paper": "A5"}, document_id=d["id"], before=1).json(); out["scan_into"] = s2["document"]["revision"]["page_count"] if "page_count" in s2["document"]["revision"] else len(s2["document"]["pages"])
    scanner._com = lambda fn, *a: fn(Fake(sheets=5, fail=1), *a)
    s3 = P("/scan", scan={"device": "s1", "dpi": 200, "source": "feeder"}).json(); out["scan_jam"] = [s3["pages"], s3["problem"]]
    out["scan_cancel"] = P("/scan/cancel").json(); scanner._com = real
    # deleting kept data
    st = pathlib.Path(sys.argv[2]); u = c.get("/api/storage").json(); out["use"] = [u["backups"]["count"], u["history"]["count"] > 0, u["logs"]["count"] > 0]
    out["purge"] = c.post(f"/api/documents/{d['id']}/purge-history", json={"backups": True}).json()["backups"]
    (st / "backups" / "20260101-000000_x.pdf").write_bytes(b"x")
    k = c.post("/api/storage/clear", json={"targets": ["history", "exports", "backups", "logs"]}).json(); out["cleared"] = [k["usage"][n]["bytes"] for n in ("history", "exports", "backups", "logs")] + [k["problems"], k["compacted"]]
    out["still_opens"] = c.get(f"/api/revisions/{c.get('/api/documents/' + d['id']).json()['revision']['id']}/pages/1").status_code
    k = c.post("/api/storage/clear", json={"targets": ["documents"]}).json(); out["all_gone"] = [k["usage"]["documents"]["count"], len([p for p in (st / "documents").rglob("*") if p.is_file()]) if (st / "documents").is_dir() else 0]
    out["user_files_kept"] = src.is_file() and pr.is_file()
    out["left"] = [p.name for p in src.parent.glob("*.pmstmp")]
print("RESULT" + json.dumps(out))
'''


def result(p):
    line = [x for x in p.stdout.splitlines() if x.startswith("RESULT")]
    assert line, p.stdout[-2000:] + p.stderr[-4000:]
    return json.loads(line[0][6:])


def go(env, *a):
    return subprocess.run([sys.executable, *map(str, a)], env=env, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=150)


def test_open_and_save(env, tmp_path):
    src = tmp_path / "งาน.pdf"; text_doc().save(src)
    r = result(go({**env, "PMS_STORAGE_DIR": str(tmp_path / "data")}, "-c", SAVE, src, tmp_path / "data")); print(r)
    assert r["anon"] == 401 and r["bad_token"] == 401 and r["launch"] == 200 and r["reuse"] == 401
    assert r["source_untouched"] and r["cancel"] == {"cancelled": True} and r["backup_same"] and r["rotation"] == 90
    assert r["dialog"] == [1, ["p 2.png", "p 10.jpg"], 200, ["any", "image"]] and r["from_images"] == ["รวม.pdf", 2, True] and r["no_image"] == [400, 422]
    assert r["again"] == [True, None] and r["ext"] and r["bad_dir"] == 422 and r["left"] == []
    assert r["print_no_shell"] == 422 and r["print_cancel"] == {"cancelled": True} and r["print"] == {"sheets": 1} and r["printed"] == [1, True] and r["print_bad"] == 422
    assert r["scanners"] == 200 and "ไม่พบเครื่องสแกน" in r["scan_gone"] and r["scan_new"] == [2, "", True] and r["scan_jam"][0] == 1 and "กระดาษติด" in r["scan_jam"][1]
    assert r["use"][0] >= 1 and r["use"][1] and r["purge"] >= 1 and r["cleared"] == [0, 0, 0, 0, 0, True] and r["still_opens"] == 200 and r["all_gone"] == [0, 0] and r["user_files_kept"]


def test_web_server_starts_without_the_desktop_package(env, tmp_path):
    """The web image leaves apps/desktop out."""
    code = "import sys; sys.modules['apps.desktop'] = None\nfrom fastapi.testclient import TestClient\nfrom apps.api.main import create_app\nwith TestClient(create_app()) as c: print('RESULT' + str(c.get('/api/config').status_code))"
    r = result(go({**env, "PMS_MODE": "web", "PMS_STORAGE_DIR": str(tmp_path)}, "-c", code)); assert r == 200


@pytest.mark.skipif(sys.platform != "win32", reason="Windows desktop shell")
def test_window(env, tmp_path):
    src, other, out = tmp_path / "source.pdf", tmp_path / "other.pdf", tmp_path / "ผล.pdf"
    text_doc().save(src); text_doc(repeat=1).save(other)
    from PIL import Image
    for n in ("แผ่น 1.jpg", "แผ่น 2.jpg"): Image.new("RGB", (300, 400), "white").save(tmp_path / n)
    r = result(go(env, "-m", "tests.integration.desktop_window", src, out, other, os.environ.get("PMS_SHOT", tmp_path / "w.png"))); print(r)
    assert "error" not in r and "timeouts" not in r
    assert r["opened"] and r["saved"] and r["asked"] == ["source_edited.pdf"] and r["second_opened"] and r["second_exit"] == 0
    assert r["print_toast"] and r["printed"] and r["cert"] and r["scan_dialog"] and r["pictures"] and r["picture_dialog"] and r["compared"]
    assert r["stayed"] and r["worker_restarted"] and r["exit"] == 0
    with pymupdf.open(out) as d: assert "บันทึกข้อความ" in d[0].get_text()
