"""Tables to Excel: ruled, unruled, scanned, typed values, and text that must never become a formula."""
import openpyxl
import pymupdf
import pytest

from ocr_engine.recognition import recognize
from ocr_engine.tables import correct
from pdf_core.export import ExportParams, export
from pdf_core.operations import Context, run
from pdf_core.rendering import page_array
from pdf_core.tables import number, page_tables
from shared.exceptions import OperationError
from tests.fixtures.make import scan_doc, text_doc

ROWS = [["ลำดับ", "รายการ", "จำนวน", "ราคา/หน่วย", "รวมเงิน"],
        ["1", "น้ำดื่มตราสิงห์ ขวดใหญ่", "12", "15.00", "180.00"],
        ["2", "กระดาษ A4 ผู้ใหญ่บ้าน", "1,250", "119.50", "149,375.00"],
        ["3", "ค่าที่ปรึกษา (ชั่วโมง)", "8", "2,500.00", "20,000.00"]]
W = [45, 170, 60, 85, 90]


def table_doc(rows=ROWS, widths=W, lines=True, family="Sarabun", size=14, h=26, x0=50, y0=80, title="ใบเสนอราคา"):
    d = pymupdf.open(); d.new_page(); y = y0
    if title: run(d, "add_text", {"page": 1, "text": title, "box": {"x": 50, "y": 40, "w": 400, "h": 26}, "style": {"family": family, "size": 18}}, Context())
    for r in rows:
        x = x0
        for c, w in zip(r, widths):
            if c: run(d, "add_text", {"page": 1, "text": c, "box": {"x": x + 3, "y": y + 2, "w": w - 4, "h": h - 4}, "style": {"family": family, "size": size, "padding": 0}}, Context())
            x += w
        y += h
    if lines:
        for i in range(len(rows) + 1): d[0].draw_line((x0, y0 + i * h), (x0 + sum(widths), y0 + i * h), width=0.7)
        for i in range(len(widths) + 1): d[0].draw_line((x0 + sum(widths[:i]), y0), (x0 + sum(widths[:i]), y0 + len(rows) * h), width=0.7)
    return pymupdf.open("pdf", d.tobytes())


def xl(d, tmp, ocr=None, **p):
    w = set(); f = export(d, ExportParams(format="xlsx", **p), tmp, "t", ocr=ocr, warnings=w)
    return openpyxl.load_workbook(f), w


@pytest.mark.parametrize("s,v,f", [("1", 1, "0"), ("1,250", 1250, "#,##0"), ("149,375.00", 149375, "#,##0.00"), ("-5.5", -5.5, "0.0"), ("(500.00)", -500, "0.00"), ("7%", .07, "0%"), ("12.5 %", .125, "0.0%"),
                                   ("๑,๒๓๔.๕๐", 1234.5, "#,##0.00"), ("฿1,000", 1000, "#,##0"), ("250 บาท", 250, "0"), ("0", 0, "0"), ("0.75", .75, "0.00"), ("−3", -3, "0"), ("100%", 1, "0%")])
def test_numbers(s, v, f): assert number(s) == (pytest.approx(v), f)


@pytest.mark.parametrize("s", ["0812345678", "001", "1-1037-01234-56-1", "1103701234561", "24/12/2569", "1,23", "12,34,567", "1.2.3", "-", "", "A4", "12 34", "1.", "10:30", "12345678901234567890", "+", "()", "%", "1e5"])
def test_not_numbers(s): assert number(s) is None


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
@pytest.mark.parametrize("lines", [True, False])
def test_native_table(tmp_path, lines, rotation):
    d = table_doc(lines=lines)
    if rotation:  # same look on screen, but stored turned
        m = pymupdf.open(); q = m.new_page(width=d[0].rect.width, height=d[0].rect.height) if rotation == 180 else m.new_page(width=d[0].rect.height, height=d[0].rect.width)
        q.show_pdf_page(q.rect, d, 0, rotate=rotation); q.set_rotation(rotation); d = pymupdf.open("pdf", m.tobytes())
        assert [s.dir[0] for s in __import__("pdf_core.text", fromlist=["x"])._spans(d[0])][0] == pytest.approx(1, abs=.01)
    wb, w = xl(d, tmp_path); assert wb.sheetnames == ["หน้า 1 ตาราง 1"]; ws = wb.active
    got = [[c.value for c in r] for r in ws.rows]
    assert got == [ROWS[0], [1, ROWS[1][1], 12, 15, 180], [2, ROWS[2][1], 1250, 119.5, 149375], [3, ROWS[3][1], 8, 2500, 20000]]
    assert ws["E3"].number_format == "#,##0.00" and any("ไม่มีเส้น" in x for x in w) == (not lines)


def test_borderless_can_be_turned_off(tmp_path):
    with pytest.raises(OperationError, match="ไม่พบตาราง"): xl(table_doc(lines=False), tmp_path, borderless=False)


def test_plain_text_is_no_table(tmp_path):
    with pytest.raises(OperationError, match="ไม่พบตาราง"): xl(text_doc(), tmp_path)


def test_two_columns_of_prose_are_no_table():
    d = pymupdf.open(); p = d.new_page()
    for i in range(20):
        for x in (50, 310): p.insert_text((x, 80 + i * 15), "This is running text set in two columns here", fontsize=10)
    assert page_tables(pymupdf.open("pdf", d.tobytes())[0]) == []


def test_formulas_stay_text(tmp_path):
    bad = [["Name", "Value"], ["=1+1", "=HYPERLINK(\"http://x\",\"y\")"], ["+cmd|' /C calc'!A0", "@SUM(A1)"], ["-abc", "ok"]]
    wb, _ = xl(table_doc(bad, [220, 250], family="Sarabun", size=11), tmp_path); ws = wb.active
    assert all(c.data_type != "f" for r in ws.rows for c in r) and ws["A2"].value == "=1+1" and ws["A2"].data_type == "s" and "SUM" in ws["B3"].value


def test_one_sheet_per_table_and_empty_cells(tmp_path):
    d = table_doc([["ก", "ข", "ค"], ["1", "", "3"], ["", "5", ""]], [80, 80, 80]); d.insert_pdf(table_doc())
    wb, _ = xl(d, tmp_path); assert wb.sheetnames == ["หน้า 1 ตาราง 1", "หน้า 2 ตาราง 1"]
    assert [[c.value for c in r] for r in wb.worksheets[0].rows] == [["ก", "ข", "ค"], [1, None, 3], [None, 5, None]]
    assert xl(d, tmp_path, pages=[2])[0].sheetnames == ["หน้า 2 ตาราง 1"]


def test_wrapped_cell(tmp_path):
    d = table_doc([["ก", "ข"], ["", "1"], ["x", "2"]], [160, 80], h=50)
    run(d, "add_text", {"page": 1, "text": "บรรทัดแรก\nบรรทัดที่สอง", "box": {"x": 54, "y": 132, "w": 150, "h": 46}, "style": {"family": "Sarabun", "size": 13, "padding": 0}}, Context())
    assert xl(pymupdf.open("pdf", d.tobytes()), tmp_path)[0].active["A2"].value == "บรรทัดแรก\nบรรทัดที่สอง"


@pytest.fixture(scope="module")
def scanned():
    d = scan_doc(page_array(table_doc()[0], 200)[:, :, ::-1], 200)
    return d, recognize(page_array(d[0], 300, gray=True), 300)


def test_scan_needs_ocr_then_works(tmp_path, scanned):
    d, r = scanned
    with pytest.raises(OperationError, match="OCR"): xl(d, tmp_path)
    wb, w = xl(d, tmp_path, ocr=lambda n: r); ws = wb.active; got = [[c.value for c in x] for x in ws.rows]
    print(got); assert [x[2:] for x in got[1:]] == [[12, 15, 180], [1250, 119.5, 149375], [8, 2500, 20000]] and any("OCR" in x for x in w)
    assert ws.sheet_properties.tabColor.rgb.endswith("F59E0B")


def test_correction_reaches_the_table(scanned):
    _, r = scanned; line = next(l for l in r["lines"] if "149,375" in l["text"])
    t = correct(r["tables"], line, line["text"].replace("149,375.00", "149,376.25"))
    assert t[0]["rows"][2][4] == "149,376.25" and t[0]["rows"][2][2] == r["tables"][0]["rows"][2][2] and t[0]["rows"][1] == r["tables"][0]["rows"][1]
    fixed = {**line, "text": line["text"].replace("149,375.00", "149,376.25")}
    assert correct(t, fixed, line["text"].replace("149,375.00", "99.00"))[0]["rows"][2][4] == "99.00"


def test_borderless_scan(tmp_path):
    d = scan_doc(page_array(table_doc(lines=False)[0], 200)[:, :, ::-1], 200); r = recognize(page_array(d[0], 300, gray=True), 300)
    ws = xl(d, tmp_path, ocr=lambda n: r)[0].active; got = [[c.value for c in x] for x in ws.rows]; print(got)
    assert [x[-1] for x in got[1:]] == [180, 149375, 20000]
