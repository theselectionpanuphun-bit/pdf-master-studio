import cv2
import numpy as np
import pymupdf
import pytest

from pdf_core import signing as S
from pdf_core.objects import Box
from pdf_core.rendering import page_array
from shared.exceptions import OperationError
from tests.fixtures.make import text_doc


@pytest.fixture(scope="module")
def pfx():
    return S.self_signed("สมชาย ใจดี", "บริษัท ทดสอบ จำกัด", "ลับ-1234")


def put(tmp, rotation=0):
    d = text_doc(repeat=1); d[0].set_rotation(rotation); p = tmp / "in.pdf"; d.save(p); return p


def test_certificate(pfx):
    i = S.certificate(pfx, "ลับ-1234"); assert i["name"] == "สมชาย ใจดี" and i["self_signed"]
    for bad in ((pfx, "x"), (b"junk", "x"), (b"", "")):
        with pytest.raises(OperationError): S.certificate(*bad)
    assert b"PRIVATE" not in pfx


def test_invisible_then_second_then_tamper(tmp_path, pfx):
    a, b, c = put(tmp_path), tmp_path / "b.pdf", tmp_path / "c.pdf"; raw = a.read_bytes()
    r = S.sign(a, b, pfx, "ลับ-1234", S.SignParams(reason="อนุมัติ", location="กรุงเทพ")); assert r["warnings"] and a.read_bytes() == raw and b.read_bytes().startswith(raw)
    s = S.signatures(b); assert len(s) == 1 and s[0]["intact"] and s[0]["whole_file"] and not s[0]["trusted"] and s[0]["name"] == "สมชาย ใจดี" and s[0]["reason"] == "อนุมัติ" and s[0]["time"]
    S.sign(b, c, pfx, "ลับ-1234", S.SignParams()); s = S.signatures(c); assert [x["intact"] for x in s] == [True, True] and not s[0]["changed_after"] and s[1]["whole_file"]
    bad = bytearray(b.read_bytes()); i = bad.index(b"%PDF") + 700; bad[i] ^= 1; (tmp_path / "t.pdf").write_bytes(bad)
    assert not S.signatures(tmp_path / "t.pdf")[0]["intact"]
    assert S.signatures(a) == []


def test_edit_after_signing_is_reported(tmp_path, pfx):
    a, b, c = put(tmp_path), tmp_path / "b.pdf", tmp_path / "c.pdf"; S.sign(a, b, pfx, "ลับ-1234", S.SignParams())
    d = pymupdf.open(b); d[0].insert_text((50, 50), "added later"); d.save(c, garbage=1); s = S.signatures(c); assert s and not (s[0]["intact"] and s[0]["whole_file"])
    d = pymupdf.open(b); d[0].insert_text((50, 50), "added later"); d.saveIncr() if d.can_save_incrementally() else None; s = S.signatures(b); assert not s[0]["whole_file"] and s[0]["changed_after"]


@pytest.mark.parametrize("rot", [0, 90, 180, 270])
def test_visible_mark_reads_upright(tmp_path, pfx, rot):
    a, b = put(tmp_path, rot), tmp_path / "b.pdf"; im = np.full((60, 120, 3), 255, np.uint8); cv2.line(im, (5, 50), (110, 8), (200, 0, 0), 5)
    w = 220 if rot % 180 else 60; box = Box(x=w, y=430, w=230, h=70)
    S.sign(a, b, pfx, "ลับ-1234", S.SignParams(page=1, box=box, reason="ทดสอบ"), cv2.imencode(".png", im)[1].tobytes())
    d = pymupdf.open(b); assert S.signatures(b)[0]["intact"] and d[0].rotation == rot
    g = page_array(d[0], 144); d[0].get_pixmap(dpi=110, clip=(w - 5, 425, w + 235, 505)).save(tmp_path.parent / f"sig{rot}.png")
    k = 2; left, right = g[430 * k:500 * k, w * k:(w + 96) * k].astype(int), g[430 * k:500 * k, (w + 97) * k:(w + 230) * k].astype(int)
    blue = abs(left.max(2) - left.min(2)) > 100; assert blue.sum() > 200 and (right.min(2) < 120).sum() > 300  # picture at the left, text at the right
    ys, xs = np.nonzero(blue); assert np.corrcoef(xs, ys)[0, 1] < -.9  # the stroke still rises to the right


def test_refusals(tmp_path, pfx):
    a, o = put(tmp_path), tmp_path / "o.pdf"
    for p in (S.SignParams(page=1, box=Box(x=9000, y=1, w=50, h=50)), S.SignParams(page=7, box=Box(x=1, y=1, w=50, h=50)), S.SignParams(page=1, box=Box(x=1, y=1, w=50, h=50), show_text=False)):
        with pytest.raises(OperationError): S.sign(a, o, pfx, "ลับ-1234", p)
        assert not o.exists()
