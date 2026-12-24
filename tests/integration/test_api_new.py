"""API for redaction, annotations, forms, signatures and clearing data."""
import json

import pymupdf

from pdf_core.signing import signatures
from tests.fixtures.make import text_doc
from tests.integration.test_api import app, c, client, op, up  # noqa: F401
from tests.unit.test_forms import form
from tests.unit.test_redact import ID, LINES


def detail(c, d, n=1): return c.get(f"/api/revisions/{d['revision']['id']}/pages/{n}").json()


def test_redact_and_purge(c):
    from database.models import StoredFile
    from database.session import new_session
    from doc_service import storage
    d = up(c, text_doc(LINES, repeat=1)).json(); rid = d["revision"]["id"]
    r = c.post(f"/api/revisions/{rid}/sensitive", json={"kinds": ["thai_id"]}).json(); h = r["hits"][0]; assert h["text"] == ID and h["sure"]
    assert c.post(f"/api/revisions/{rid}/sensitive", json={}).status_code == 422
    r = op(c, d, "redact", areas=[{k: h[k] for k in ("page", "x", "y", "w", "h")}]); d = r["document"]
    assert c.get(f"/api/revisions/{d['revision']['id']}/search", params={"q": "2345"}).json() == [] and c.get(f"/api/revisions/{rid}/search", params={"q": "2345"}).json()
    with new_session() as db: old = [storage.path_of(f) for f in db.query(StoredFile).filter_by(kind="original") if str(f.name) == d["name"]]
    r = c.post(f"/api/documents/{d['id']}/purge-history", json={}).json(); assert r["versions"] == 1 and r["bytes"] > 0 and r["compacted"] and not r["document"]["can_undo"]
    assert c.get(f"/api/revisions/{rid}/search", params={"q": "2345"}).status_code == 404 and not old[-1].exists()
    assert len(c.get(f"/api/documents/{d['id']}/revisions").json()) == 1
    d = op(c, r["document"], "rotate_pages", angle=90)["document"]; assert d["can_undo"]  # still editable
    c.post(f"/api/documents/{d['id']}/undo"); assert c.get(f"/api/revisions/{r['document']['revision']['id']}/file").status_code == 200


def test_annotations_and_forms(c):
    d = up(c, form()).json(); assert {f["name"] for f in detail(c, d)["fields"]} == {"name", "addr", "code", "agree", "prov", "locked"}
    d = op(c, d, "annotate", page=1, kind="note", start=[50, 50], text="ตรวจแล้ว")["document"]; a = c.get(f"/api/revisions/{d['revision']['id']}/annotations").json(); assert a[0]["text"] == "ตรวจแล้ว" and a[0]["page"] == 1
    d = op(c, d, "fill_form", values={"name": "สมชาย", "agree": True})["document"]; f = {x["name"]: x for x in c.get(f"/api/revisions/{d['revision']['id']}/fields").json()}; assert f["name"]["value"] == "สมชาย" and f["agree"]["checked"]
    r = c.post(f"/api/documents/{d['id']}/operations", json={"op": "fill_form", "params": {"values": {"locked": "z"}}}); assert r.status_code == 422
    assert c.get(f"/api/revisions/{d['revision']['id']}/pages/1/render?annots=false").content != c.get(f"/api/revisions/{d['revision']['id']}/pages/1/render").content


def test_sign_roundtrip_and_nothing_kept(c, tmp_path):
    from shared.config import get_settings
    d = up(c, text_doc(repeat=1)).json(); pfx = c.post("/api/certificates/self-signed", json={"name": "สมชาย ใจดี", "password": "ลับมาก-99"}).content
    F = lambda: {"file": ("me.pfx", pfx)}  # noqa: E731
    assert c.post("/api/certificates/self-signed", json={"name": "x", "password": "1"}).status_code == 422
    assert c.post("/api/certificates/inspect", files=F(), data={"password": "ลับมาก-99"}).json()["name"] == "สมชาย ใจดี" and c.post("/api/certificates/inspect", files=F(), data={"password": "no"}).status_code == 422
    r = c.post(f"/api/documents/{d['id']}/sign", files=F(), data={"password": "ลับมาก-99", "params": json.dumps({"page": 1, "box": {"x": 300, "y": 600, "w": 200, "h": 60}, "reason": "อนุมัติ"})}); assert r.status_code == 200, r.text
    b = c.get(f"/api/files/{r.json()['file']['id']}").content; (tmp_path / "s.pdf").write_bytes(b); s = signatures(tmp_path / "s.pdf"); assert s[0]["intact"] and s[0]["whole_file"]
    n = up(c, b, "signed.pdf").json(); assert c.get(f"/api/revisions/{n['revision']['id']}/signatures").json()[0]["intact"]
    assert any("ลายเซ็น" in w for w in op(c, n, "rotate_pages", angle=90)["warnings"])
    assert c.post(f"/api/documents/{d['id']}/sign", files=F(), data={"password": "bad"}).status_code == 422
    for p in get_settings().storage_dir.rglob("*"):
        if p.is_file() and p.suffix != ".log": x = p.read_bytes(); assert pfx[:200] not in x and "ลับมาก-99".encode() not in x, p


def test_clear_storage_only_own(app):
    a, b = client(app), client(app); da, dbb = up(a, text_doc(repeat=1)).json(), up(b, text_doc(repeat=1)).json(); op(a, da, "rotate_pages", angle=90); op(b, dbb, "rotate_pages", angle=90)
    u = a.get("/api/storage").json(); assert u["documents"]["count"] == 1 and u["history"]["count"] == 1 and "backups" not in u
    r = a.post("/api/storage/clear", json={"targets": ["history", "exports"]}).json(); assert r["freed"] > 0 and r["usage"]["history"]["count"] == 0 and len(a.get("/api/documents").json()) == 1
    r = a.post("/api/storage/clear", json={"targets": ["documents"]}).json(); assert r["usage"]["documents"]["count"] == 0 and a.get("/api/documents").json() == []
    assert len(b.get("/api/documents").json()) == 1 and b.get("/api/storage").json()["history"]["count"] == 1
    assert a.post("/api/storage/clear", json={"targets": ["x"]}).status_code == 422


def test_other_users_are_shut_out(app):
    a, b = client(app), client(app); d = up(a, text_doc(repeat=1)).json(); rid = d["revision"]["id"]
    for r in (b.post(f"/api/revisions/{rid}/sensitive", json={"text": "x"}), b.get(f"/api/revisions/{rid}/annotations"), b.get(f"/api/revisions/{rid}/fields"), b.get(f"/api/revisions/{rid}/signatures"),
              b.post(f"/api/documents/{d['id']}/purge-history", json={}), b.post(f"/api/documents/{d['id']}/sign", files={"file": ("a", b"x")}, data={"password": ""})): assert r.status_code == 404
    assert pymupdf


def _jpg(text="", size=(600, 800), fmt="JPEG", **k):
    import io

    from PIL import Image, ImageDraw
    im = Image.new("RGB", size, "white"); ImageDraw.Draw(im).text((40, 40), text, fill="black", font_size=40); b = io.BytesIO(); im.save(b, fmt, **k); return b.getvalue()


def test_pictures_to_pdf(c, app):
    from database.models import StoredFile
    from database.session import new_session
    up1 = lambda n, b: c.post("/api/images", files={"file": (n, b)})  # noqa: E731
    a, b = up1("หน้า 2.jpg", _jpg("TWO")).json(), up1("หน้า 1.png", _jpg("ONE", fmt="PNG")).json(); assert a["width"] == 600 and b["frames"] == 1 and b["name"] == "หน้า 1.png"
    t = c.get(f"/api/images/{a['id']}/thumbnail"); assert t.status_code == 200 and t.content[:2] == b"\xff\xd8"
    assert up1("x.jpg", b"nope").status_code == 400 and "x.jpg" in up1("x.jpg", b"nope").json()["error"]["message"] and up1("e.jpg", b"").status_code == 400
    other = client(app); assert other.get(f"/api/images/{a['id']}/thumbnail").status_code == 404 and other.delete(f"/api/images/{a['id']}").status_code == 404 and other.post("/api/documents/from-images", json={"image_ids": [a["id"]]}).status_code == 404
    d = c.post("/api/documents/from-images", json={"image_ids": [b["id"], a["id"]], "name": "ใบเสร็จ"}).json(); assert d["name"] == "ใบเสร็จ.pdf" and len(d["pages"]) == 2 and not d["can_undo"]
    assert c.get(f"/api/images/{a['id']}/thumbnail").status_code == 404  # not kept outside the document
    with new_session() as db: assert not db.get(StoredFile, a["id"])
    x = up1("m.png", _jpg("MID", (800, 600), "PNG")).json(); e = c.post("/api/documents/from-images", json={"image_ids": [x["id"]], "document_id": d["id"], "before": 2, "pages": {"size": "A4", "margin": 28}}).json()
    assert [p["w"] > p["h"] for p in e["pages"]] == [False, True, False] and e["can_undo"] and e["id"] == d["id"]
    assert c.post("/api/documents/from-images", json={"image_ids": []}).status_code == 422 and c.post("/api/documents/from-images", json={"image_ids": ["zz"]}).status_code == 404
    y = up1("drop.jpg", _jpg()).json(); assert c.delete(f"/api/images/{y['id']}").json() == {"ok": True} and c.delete(f"/api/images/{y['id']}").status_code == 404


def test_compare_api(c, app):
    from tests.fixtures.make import LINES as L
    a, b = up(c, text_doc(repeat=1)).json(), up(c, text_doc([x.replace("125,000", "152,000") for x in L], repeat=1)).json(); body = {"a": a["revision"]["id"], "b": b["revision"]["id"]}
    r = c.post("/api/compare", json=body).json(); assert r["counts"] == {"changed": 1, "added": 0, "deleted": 0} and r["differences"][0]["b"]["text"] == "152,000" and r["a"]["document_id"] == a["id"] and r["b"]["current"]
    assert client(app).post("/api/compare", json=body).status_code == 404 and c.post("/api/compare", json={"a": "x", "b": "y"}).status_code == 404
    n = op(c, a, "rotate_pages", angle=90)["document"]; r = c.post("/api/compare", json={"a": a["revision"]["id"], "b": n["revision"]["id"]}).json(); assert r["total"] == 0 and not r["a"]["current"]


def test_excel_api(c):
    import io

    import openpyxl
    from tests.integration.test_api import wait
    from tests.unit.test_tables import table_doc
    d = up(c, table_doc()).json(); j = wait(c, c.post(f"/api/documents/{d['id']}/export", json={"format": "xlsx"}).json()["job"]["id"]); assert j["status"] == "succeeded", j
    ws = openpyxl.load_workbook(io.BytesIO(c.get(f"/api/files/{j['result']['file_id']}").content)).active; assert ws["E3"].value == 149375
    e = up(c, text_doc(repeat=1)).json(); j = wait(c, c.post(f"/api/documents/{e['id']}/export", json={"format": "xlsx"}).json()["job"]["id"]); assert j["status"] == "failed" and "ไม่พบตาราง" in j["error"]


def test_ocr_correction_reaches_excel(c):
    import io

    import openpyxl
    from pdf_core.rendering import page_array
    from tests.fixtures.make import scan_doc
    from tests.integration.test_api import wait
    from tests.unit.test_tables import table_doc
    d = up(c, scan_doc(page_array(table_doc()[0], 200)[:, :, ::-1], 200)).json(); op(c, d, "ocr"); rid = d["revision"]["id"]
    l = next(x for x in detail(c, d)["ocr"]["lines"] if "149,375" in x["text"]); r = c.put(f"/api/revisions/{rid}/pages/1/ocr/{l['id']}", json={"text": l["text"].replace("149,375.00", "149,000.00")}); assert r.status_code == 200, r.text
    j = wait(c, c.post(f"/api/documents/{d['id']}/export", json={"format": "xlsx"}).json()["job"]["id"]); assert openpyxl.load_workbook(io.BytesIO(c.get(f"/api/files/{j['result']['file_id']}").content)).active["E3"].value == 149000
