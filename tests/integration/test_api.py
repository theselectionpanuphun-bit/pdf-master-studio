import io
import threading
import time
import zipfile

import pikepdf
import pymupdf
import pytest
from fastapi.testclient import TestClient

from apps.api.main import create_app
from batch_engine import queue, worker
from database.models import Job, StoredFile, User
from database.session import new_session
from tests.fixtures.make import scan_doc, scan_image, text_doc

H = {"x-pms-client": "test"}


@pytest.fixture(scope="session")
def app():
    a = create_app()
    with TestClient(a):
        stop = threading.Event(); t = threading.Thread(target=worker.loop, args=(stop,), daemon=True); t.start()
        yield a
        stop.set(); t.join(5)


_n = iter(range(1000))


def client(app):
    c = TestClient(app, headers=H)
    r = c.post("/api/auth/register", json={"email": f"u{next(_n)}-{time.time_ns()}@test.co", "password": "correct horse 1"}); assert r.status_code == 200, r.text
    return c


@pytest.fixture
def c(app):
    return client(app)


def up(c, doc, name="เอกสาร.pdf", **data):
    b = doc if isinstance(doc, bytes) else doc.tobytes()
    return c.post("/api/documents", files={"file": (name, b, "application/pdf")}, data=data)


def op(c, d, name, **p):
    r = c.post(f"/api/documents/{d['id']}/operations", json={"op": name, "params": p}); assert r.status_code == 200, r.text
    return wait(c, r.json()["job"]["id"]) if "job" in r.json() else r.json()


def wait(c, jid, t=60):
    end = time.time() + t
    while time.time() < end:
        j = c.get(f"/api/jobs/{jid}").json()
        if j["status"] in queue.DONE: return j
        time.sleep(0.1)
    raise AssertionError(j)


def text(c, d):
    s = c.get(f"/api/documents/{d['id']}").json()
    return pymupdf.open("pdf", c.get(f"/api/revisions/{s['revision']['id']}/file").content)[0].get_text()


def test_edit_undo_redo_branch_restore(c):
    d = up(c, text_doc()).json(); orig = d["revision"]["id"]; before = c.get(f"/api/revisions/{orig}/file").content
    pg = c.get(f"/api/revisions/{orig}/pages/1").json(); s = [s for s in pg["spans"] if "Purchase" in s["text"]][0]
    r = op(c, d, "edit_text", page=1, edits={s["id"]: "ข้อความที่แก้แล้ว"}); assert r["document"]["can_undo"]
    assert "ข้อความที่แก้แล้ว" in text(c, d)
    u = c.post(f"/api/documents/{d['id']}/undo").json(); assert u["revision"]["id"] == orig and u["can_redo"]
    assert c.post(f"/api/documents/{d['id']}/redo").json()["revision"]["id"] == r["document"]["revision"]["id"]
    c.post(f"/api/documents/{d['id']}/undo"); op(c, d, "rotate_pages", angle=90)
    st = c.get(f"/api/documents/{d['id']}").json(); assert not st["can_redo"] and st["pages"][0]["w"] > st["pages"][0]["h"]
    lost = [x for x in c.get(f"/api/documents/{d['id']}/revisions").json() if x["discarded"]]; assert len(lost) == 1
    c.post(f"/api/documents/{d['id']}/revisions/{lost[0]['id']}/restore"); assert "ข้อความที่แก้แล้ว" in text(c, d)
    assert c.get(f"/api/revisions/{orig}/file").content == before


def test_stale_base_revision_is_rejected(c):
    d = up(c, text_doc()).json(); op(c, d, "rotate_pages", angle=90)
    r = c.post(f"/api/documents/{d['id']}/operations", json={"op": "rotate_pages", "params": {"angle": 90}, "base_revision": d["revision"]["id"]})
    assert r.status_code == 409


def test_preview_changes_nothing(c):
    d = up(c, text_doc()).json()
    r = c.post(f"/api/documents/{d['id']}/preview", json={"op": "rotate_fine", "params": {"angle": 5}, "page": 1}).json()
    assert r["image"].startswith("data:image/png") and c.get(f"/api/documents/{d['id']}").json()["revision"] == d["revision"]


def test_users_cannot_reach_each_other(app):
    a, b = client(app), client(app); d = up(a, text_doc()).json(); did, rid = d["id"], d["revision"]["id"]
    f = wait(a, a.post(f"/api/documents/{did}/export", json={"format": "pdf"}).json()["job"]["id"]); fid = f["result"]["file_id"]
    for m, p in [("get", f"/documents/{did}"), ("delete", f"/documents/{did}"), ("post", f"/documents/{did}/undo"), ("get", f"/documents/{did}/revisions"),
                 ("get", f"/revisions/{rid}/file"), ("get", f"/revisions/{rid}/pages/1"), ("get", f"/revisions/{rid}/pages/1/render"), ("get", f"/revisions/{rid}/properties"),
                 ("get", f"/revisions/{rid}/search?q=a"), ("get", f"/revisions/{rid}/pages/1/skew"), ("get", f"/revisions/{rid}/pages/1/corners"),
                 ("get", f"/files/{fid}"), ("get", f"/jobs/{f['id']}"), ("post", f"/jobs/{f['id']}/cancel")]:
        assert getattr(b, m)("/api" + p).status_code == 404, p
        assert getattr(TestClient(app, headers=H), m)("/api" + p).status_code == 401, p
    for p, body in [("operations", {"op": "rotate_pages", "params": {"angle": 90}}), ("preview", {"op": "rotate_pages", "params": {"angle": 90}, "page": 1}), ("export", {}), ("split", {}), ("save", {"label": "x"})]:
        assert b.post(f"/api/documents/{did}/{p}", json=body).status_code == 404
    assert b.post("/api/batches", json={"document_ids": [did]}).status_code == 404
    asset = a.post("/api/assets", files={"file": ("x.pdf", text_doc().tobytes())}).json()["id"]; bd = up(b, text_doc()).json()
    assert b.post(f"/api/documents/{bd['id']}/operations", json={"op": "insert_document", "params": {"asset_id": asset, "before": 1}}).status_code == 404
    assert b.get("/api/documents").json()[0]["id"] == bd["id"] and len(b.get("/api/documents").json()) == 1
    assert b.get("/api/admin/users").status_code == 403


def test_csrf_and_headers(app, c):
    r = TestClient(app).post("/api/auth/login", json={"email": "a@b.co", "password": "x"}); assert r.status_code == 403
    assert "frame-ancestors 'none'" in c.get("/api/config").headers["content-security-policy"]


def test_upload_validation(c, monkeypatch):
    assert up(c, b"MZ fake").json()["error"]["code"] == "invalid_pdf"
    assert up(c, b"").status_code == 400
    n = up(c, text_doc(), name="../../evil\x00:name.pdf").json()["name"]; assert "/" not in n and ".." not in n and ":" not in n
    assert c.post("/api/assets", files={"file": ("x.png", b"<svg onload=x>")}).status_code == 400
    assert c.post("/api/documents", content=b"x", headers={"content-length": str(10**12)}).status_code == 413


def test_encrypted_upload_and_no_password_in_db(c):
    d = text_doc(); b = d.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="ลับมาก-xyz", owner_pw="ลับมาก-xyz")
    assert up(c, b).json()["error"]["code"] == "password_required" and up(c, b, password="no").status_code == 423
    s = up(c, b, password="ลับมาก-xyz").json(); assert s["was_encrypted"] and "บันทึกข้อความ" in text(c, s)
    r = c.post(f"/api/documents/{s['id']}/export", json={"password": "ส่งออก-secret"}).json(); out = c.get(f"/api/files/{r['file']['id']}").content
    with pytest.raises(pikepdf.PasswordError): pikepdf.open(io.BytesIO(out))
    pikepdf.open(io.BytesIO(out), password="ส่งออก-secret")
    from sqlalchemy import text as sql
    from database.models import Base
    with new_session() as db:
        dump = "".join(str(r) for t in Base.metadata.tables for r in db.execute(sql(f"select * from {t}")))
    assert "xyz" not in dump and "secret" not in dump and "correct horse" not in dump


def test_login_lockout(app):
    c = client(app); mail = c.get("/api/auth/me").json()["email"]; a = TestClient(app, headers=H)
    for _ in range(8): assert a.post("/api/auth/login", json={"email": mail, "password": "bad"}).status_code == 401
    assert a.post("/api/auth/login", json={"email": mail, "password": "correct horse 1"}).status_code == 400
    c.post("/api/auth/logout"); assert c.get("/api/auth/me").status_code == 401


def test_ocr_correct_search_export(c):
    d = up(c, scan_doc(scan_image(dpi=200, repeat=1), 200)).json(); j = op(c, d, "ocr"); assert j["status"] == "succeeded", j
    rid = d["revision"]["id"]; o = c.get(f"/api/revisions/{rid}/pages/1").json()["ocr"]; l = o["lines"][0]
    c.put(f"/api/revisions/{rid}/pages/1/ocr/{l['id']}", json={"text": "แก้ไขด้วยมือ"})
    j = op(c, d, "make_searchable"); assert j["status"] == "succeeded", j
    nr = c.get(f"/api/documents/{d['id']}").json()["revision"]["id"]
    assert len(c.get(f"/api/revisions/{nr}/search", params={"q": "แก้ไขด้วยมือ"}).json()) == 1
    j = wait(c, c.post(f"/api/documents/{d['id']}/export", json={"format": "txt"}).json()["job"]["id"])
    r = c.get(f"/api/files/{j['result']['file_id']}"); assert "แก้ไขด้วยมือ" in r.content.decode("utf-8-sig") and "attachment" in r.headers["content-disposition"]


def test_batch_partial_failure_retry_download(c):
    a, b = up(c, text_doc(), "same.pdf").json(), up(c, text_doc(), "same.pdf").json(); s = up(c, scan_doc(scan_image(dpi=72), 72), "scan.pdf").json()
    r = c.post("/api/batches", json={"document_ids": [a["id"], b["id"], s["id"]], "steps": [{"op": "restyle_text", "params": {"style": {"family": "Arial"}}}]}).json()
    js = {j["title"] + j["document_id"]: wait(c, j["id"]) for j in c.get("/api/jobs", params={"batch_id": r["batch_id"]}).json()}
    st = sorted(j["status"] for j in js.values()); assert st == ["failed", "succeeded", "succeeded"]
    bad = [j for j in js.values() if j["status"] == "failed"][0]; assert "OCR" in bad["error"]
    assert c.post(f"/api/jobs/{bad['id']}/retry").json()["status"] == "queued"; assert wait(c, bad["id"])["status"] == "failed"
    z = zipfile.ZipFile(io.BytesIO(c.get(f"/api/batches/{r['batch_id']}/download").content)); assert sorted(z.namelist()) == ["same_processed (2).pdf", "same_processed.pdf"]
    assert c.get(f"/api/documents/{a['id']}").json()["revision"]["number"] == 0
    assert c.post("/api/batches", json={"document_ids": [a["id"]], "output_dir": "C:/"}).status_code == 422


def test_cancel_running_job(c):
    d = text_doc(); [d.insert_pdf(d.__class__("pdf", text_doc().tobytes())) for _ in range(29)]; s = up(c, d).json()
    r = c.post(f"/api/documents/{s['id']}/operations", json={"op": "enhance", "params": {"rasterize": True, "denoise": 50}}).json()["job"]
    assert c.post(f"/api/documents/{s['id']}/undo").status_code == 409
    while c.get(f"/api/jobs/{r['id']}").json()["status"] == "queued": time.sleep(.05)
    c.post(f"/api/jobs/{r['id']}/cancel"); assert wait(c, r["id"])["status"] == "cancelled"
    assert c.get(f"/api/documents/{s['id']}").json()["revision"]["number"] == 0


def test_delete_removes_files(c):
    d = up(c, text_doc()).json(); op(c, d, "rotate_pages", angle=90); used = c.get("/api/auth/me").json()["used_bytes"]; assert used > 0
    c.get(f"/api/revisions/{d['revision']['id']}/pages/1/render"); c.delete(f"/api/documents/{d['id']}")
    assert c.get("/api/auth/me").json()["used_bytes"] == 0


def test_split_projects_presets_properties(c):
    d = text_doc(); d.insert_pdf(text_doc()); s = up(c, d).json(); assert len(c.post(f"/api/documents/{s['id']}/split", json={"every": 1}).json()) == 2
    p = c.post("/api/projects", json={"name": "งาน"}).json()["id"]; c.patch(f"/api/documents/{s['id']}", json={"project_id": p})
    assert len(c.get("/api/documents", params={"project_id": p}).json()) == 1; c.delete(f"/api/projects/{p}"); assert len(c.get("/api/documents").json()) == 3
    c.post("/api/presets", json={"name": "ของฉัน", "style": {"family": "Tahoma", "size": 11}}); assert [x["name"] for x in c.get("/api/presets").json()][-1] == "ของฉัน"
    assert c.get(f"/api/revisions/{s['revision']['id']}/properties").json()["page_count"] == 2
    r = c.get(f"/api/revisions/{s['revision']['id']}/file", headers={"range": "bytes=0-9"}); assert r.status_code == 206 and r.content.startswith(b"%PDF-")


def test_dead_worker_job_is_requeued():
    import datetime as dt
    from database.models import utcnow
    with new_session() as db:
        u = User(email=f"x{time.time_ns()}@t.co", password_hash="x"); db.add(u); db.commit()
        j = Job(user_id=u.id, kind="export", title="t", payload={}, status="running", attempts=3, heartbeat=utcnow() - dt.timedelta(minutes=9)); db.add(j); db.commit()
        queue.recover_stale(db); db.refresh(j); assert j.status == "failed"


def test_damaged_file_is_flagged(app):
    c = client(app); data = text_doc().tobytes()
    r = c.post("/api/documents", files={"file": ("cut.pdf", data[:len(data) * 2 // 3], "application/pdf")})
    if r.status_code == 200: assert "เสียหาย" in r.json()["revision"]["title"]
    else: assert r.status_code == 400
    assert "เสียหาย" not in up(c, text_doc()).json()["revision"]["title"]
