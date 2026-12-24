import io

import pikepdf
import pymupdf
import pytest

from pdf_core.forms import fields
from pdf_core.operations import Context, run
from pdf_core.rendering import page_array
from shared.exceptions import NotFound, OperationError
from tests.fixtures.make import text_doc

T = "สมชาย ใจดี ผู้ใหญ่น้ำใจ"


def form(rotation=0):
    d = text_doc(repeat=1); p = d[0]
    def add(name, kind, y, h=22, **k):
        w = pymupdf.Widget(); w.field_name, w.field_type, w.rect = name, kind, pymupdf.Rect(60, y, 300, y + h)
        if kind in (pymupdf.PDF_WIDGET_TYPE_CHECKBOX, pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON): w.rect = pymupdf.Rect(60, y, 78, y + 18)
        w.border_color, w.border_width = (0, 0, 0), 1
        for a, b in k.items(): setattr(w, a, b)
        p.add_widget(w)
    P = pymupdf
    add("name", P.PDF_WIDGET_TYPE_TEXT, 300); add("addr", P.PDF_WIDGET_TYPE_TEXT, 330, 70, field_flags=1 << 12, text_fontsize=12)
    add("code", P.PDF_WIDGET_TYPE_TEXT, 410, field_flags=1 << 24, text_maxlen=6); add("agree", P.PDF_WIDGET_TYPE_CHECKBOX, 440); add("prov", P.PDF_WIDGET_TYPE_COMBOBOX, 470, choice_values=["กรุงเทพ", "Chiang Mai"], field_value="Chiang Mai")
    add("locked", P.PDF_WIDGET_TYPE_TEXT, 500, field_value="x", field_flags=1)
    p.set_rotation(rotation)
    return pymupdf.open("pdf", d.tobytes(garbage=1))


def radios():
    b = io.BytesIO(); pdf = pikepdf.new(); pdf.add_blank_page(page_size=(400, 300)); D, N, A = pikepdf.Dictionary, pikepdf.Name, pikepdf.Array
    dot = lambda c: pdf.make_stream(c, {"/Type": N.XObject, "/Subtype": N.Form, "/BBox": A([0, 0, 20, 20])})  # noqa: E731
    par = pdf.make_indirect(D(FT=N.Btn, T=pikepdf.String("เพศ"), Ff=1 << 15, V=N.Off, Kids=A()))
    for i, on in enumerate(("Male", "Female")):
        k = pdf.make_indirect(D(Type=N.Annot, Subtype=N.Widget, Rect=A([50 + i * 60, 100, 70 + i * 60, 120]), Parent=par, AS=N.Off, F=4, P=pdf.pages[0].obj, AP=D(N=D({"/" + on: dot(b"0 0 20 20 re f"), "/Off": dot(b"0 0 20 20 re S")}))))
        par.Kids.append(k)
    pdf.pages[0].Annots = A(list(par.Kids)); pdf.Root.AcroForm = pdf.make_indirect(D(Fields=A([par]))); pdf.save(b); return pymupdf.open("pdf", b.getvalue())


def fill(d, op="fill_form", **values):
    ctx = Context(); run(d, op, {"values": values} if values else {}, ctx); n = pymupdf.open("pdf", d.tobytes(garbage=1))
    with pikepdf.open(io.BytesIO(n.tobytes())) as p: assert not p.check_pdf_syntax()
    return n


def by(d): return {f["name"]: f for f in fields(d[0])}


@pytest.mark.parametrize("rot", [0, 90, 180, 270])
def test_fill_thai_and_keep_after_reopen(rot):
    d = form(rot); f = by(d); assert f["prov"]["options"] == [{"value": x, "label": x} for x in ("กรุงเทพ", "Chiang Mai")] and f["locked"]["readonly"] and f["code"]["max_len"] == 6
    before = page_array(d[0], 100, gray=True); n = fill(d, name=T, addr="บ้านเลขที่ 1\nถนนสุขุมวิท", code="AB12", agree=True, prov="กรุงเทพ"); f = by(n)
    assert (f["name"]["value"], f["addr"]["value"], f["code"]["value"], f["prov"]["value"], f["agree"]["checked"]) == (T, "บ้านเลขที่ 1\nถนนสุขุมวิท", "AB12", "กรุงเทพ", True)
    after = page_array(n[0], 100, gray=True)
    for k in ("name", "addr", "code", "agree", "prov"):
        x0, y0, x1, y1 = (int(v * 100 / 72) for v in f[k]["bbox"]); assert abs(after[y0:y1, x0:x1].astype(int) - before[y0:y1, x0:x1]).max() > 100, k
    ix = n[0].get_text("text", clip=None); assert "ผู้จัดการ" not in ix
    flat = fill(n, "flatten_form"); assert not list(flat[0].widgets()) and T.replace(" ", "") in "".join(flat[0].get_text().split())
    assert abs(page_array(flat[0], 100, gray=True).astype(int) - after).max() < 90
    with pytest.raises(OperationError): fill(flat, "flatten_form")


def test_long_text_shrinks_to_fit():
    n = fill(form(), name="ข้อความยาวมาก " * 6, addr="บรรทัดยาว ๆ " * 30); f = by(n); flat = fill(n, "flatten_form")
    a = flat[0].get_text("dict"); xs = [s["bbox"] for b in a["blocks"] for l in b.get("lines", ()) for s in l["spans"] if s["origin"][1] > 300]
    assert xs and max(b[2] for b in xs) <= 301 and f


def test_uncheck_clear_and_refusals():
    n = fill(form(), agree=True, name="x"); n = fill(n, agree=False, name=""); f = by(n); assert not f["agree"]["checked"] and f["name"]["value"] == ""
    with pytest.raises(OperationError): fill(form(), locked="y")
    with pytest.raises(OperationError): fill(form(), code="1234567")
    with pytest.raises(OperationError): fill(form(), prov="ไม่มี")
    with pytest.raises(NotFound): fill(form(), nothing="y")
    with pytest.raises(OperationError): fill(text_doc(repeat=1), name="y")


def test_radio_group():
    d = radios(); a = fields(d[0]); assert [(x["name"], x["type"], x["on"], x["checked"]) for x in a] == [("เพศ", "radio", "Male", False), ("เพศ", "radio", "Female", False)]
    n = fill(d, **{"เพศ": "Female"}); assert [x["checked"] for x in fields(n[0])] == [False, True]
    n = fill(n, **{"เพศ": "Male"}); assert [x["checked"] for x in fields(n[0])] == [True, False]
    with pikepdf.open(io.BytesIO(n.tobytes())) as p: assert p.Root.AcroForm.Fields[0].V == "/Male"
