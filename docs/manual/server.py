"""Demo backend for the manual's screenshots: the real program on a throw-away data folder with made-up documents.

    python docs/manual/server.py desktop|web <work folder>
Prints one JSON line with the address to open, then runs until stdin closes.
"""
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
mode, work = sys.argv[1], Path(sys.argv[2]).resolve()
os.chdir(ROOT)
sys.path[:0] = [str(ROOT / "packages"), str(ROOT)]
(work / mode).mkdir(parents=True, exist_ok=True)
os.environ.update(PMS_STORAGE_DIR=str(work / mode), PMS_FONT_CACHE=str(Path(tempfile.gettempdir()) / "pms-test-fonts.json"),
                  PYTHONUTF8="1", PYTHONPATH=os.pathsep.join([str(ROOT / "packages"), str(ROOT)]))
if mode == "desktop":
    from apps.desktop.main import configure
    configure()
else:
    os.environ.update(PMS_MODE="web", PMS_ADMIN_EMAIL="admin@example.com", PMS_ADMIN_PASSWORD="manual demo 1")

import cv2  # noqa: E402
import numpy as np  # noqa: E402
import pymupdf  # noqa: E402

from pdf_core.objects import Box, TextStyle, add_text, flatten_objects  # noqa: E402
from pdf_core.rendering import page_array  # noqa: E402
from pdf_core.shaping import FontEmbedder  # noqa: E402

INK, TEAL, MUTE = "#1e293b", "#0f766e", "#64748b"


def build(pages, toc=()):
    """pages: lists of (x, y, text, size, options)."""
    d = pymupdf.open()
    e = FontEmbedder(d)
    for items in pages:
        p = d.new_page(width=595, height=842)
        for it in items:
            if it[0] == "line":
                _, x0, y0, x1, y1 = it
                p.draw_line((x0, y0), (x1, y1), color=(.55, .6, .67), width=.8)
                continue
            x, y, text, size, *o = it
            o = {"family": "Sarabun", "color": INK, "padding": 0, **(o[0] if o else {})}
            add_text(p, text, Box(x=x, y=y, w=o.pop("w", 475), h=size * 1.7), TextStyle(size=size, **o), e, set())
    e.finish()
    for p in d:
        flatten_objects(p)
    if toc:
        d.set_toc([list(t) for t in toc])
    return pymupdf.open("pdf", d.tobytes(garbage=3))


def para(y, lines, size=14, step=26, **o):
    return [(60, y + i * step, t, size, o) for i, t in enumerate(lines)]


ROWS = [("1", "เครื่องคอมพิวเตอร์โน้ตบุ๊ก", "5", "125,000"), ("2", "จอภาพ LED 24 นิ้ว", "5", "22,500"),
        ("3", "เครื่องสแกนเอกสาร A4", "1", "18,900"), ("4", "ชุดสายสัญญาณและอุปกรณ์", "1", "3,600")]


def table(y):
    xs, out = (60, 105, 345, 420, 535), []
    rows = [("ที่", "รายการ", "จำนวน", "ราคา (บาท)"), *ROWS, ("", "รวมทั้งสิ้น", "", "170,000")]
    for r, row in enumerate(rows):
        for c, cell in enumerate(row):
            if cell:
                out.append((xs[c] + 8, y + r * 30 + 5, cell, 13, {"w": xs[c + 1] - xs[c] - 10, "bold": r in (0, len(rows) - 1)}))
    out += [("line", 60, y + r * 30, 535, y + r * 30) for r in range(len(rows) + 1)]
    return out + [("line", x, y, x, y + len(rows) * 30) for x in xs]


def memo():
    head = [(60, 50, "บริษัท ตัวอย่าง จำกัด", 20, {"bold": True, "color": TEAL}), (60, 82, "Example Company Limited", 12, {"color": MUTE}),
            ("line", 60, 108, 535, 108)]
    p1 = head + [(60, 128, "บันทึกข้อความ", 22, {"bold": True, "align": "center"})] + para(176, [
        "เรื่อง  ขออนุมัติจัดซื้ออุปกรณ์สำนักงาน", "เรียน  ผู้จัดการฝ่ายบริหาร"], bold=True) + para(242, [
            "ตามที่ฝ่ายธุรการได้สำรวจความต้องการใช้อุปกรณ์สำนักงานประจำปี",
            "พบว่าอุปกรณ์เดิมมีอายุการใช้งานเกินห้าปีและชำรุดบ่อยครั้ง",
            "จึงขออนุมัติจัดซื้ออุปกรณ์ใหม่ตามรายการต่อไปนี้"]) + table(338) + [
                (60, 540, "Purchase Order Number 2024-0158", 13, {"family": "Arial"}),
                (60, 566, "กำหนดส่งมอบภายใน 30 วัน นับจากวันที่อนุมัติ", 15, {"family": "Tahoma"}),
                *para(606, ["จึงเรียนมาเพื่อโปรดพิจารณาอนุมัติ"]), (330, 690, "ผู้เสนอ ....................................", 13, {"w": 220})]

    def page(title, lines):
        return head + [(60, 128, title, 18, {"bold": True})] + para(172, lines)
    return build([p1,
                  page("1. รายละเอียดอุปกรณ์", ["เครื่องคอมพิวเตอร์โน้ตบุ๊ก หน้าจอ 14 นิ้ว หน่วยความจำ 16 GB", "จอภาพ LED ขนาด 24 นิ้ว ความละเอียด Full HD",
                                                "เครื่องสแกนเอกสารขนาด A4 ความเร็ว 40 หน้าต่อนาที", "อุปกรณ์ทุกชิ้นรับประกันไม่น้อยกว่า 3 ปี"]),
                  page("2. กำหนดการส่งมอบ", ["งวดที่ 1  ส่งมอบอุปกรณ์คอมพิวเตอร์ภายใน 15 วัน", "งวดที่ 2  ส่งมอบอุปกรณ์สแกนและจอภาพภายใน 30 วัน", "คณะกรรมการตรวจรับอุปกรณ์ภายใน 5 วันทำการ"]),
                  page("3. เงื่อนไขการชำระเงิน", ["ชำระเงินภายใน 30 วันหลังตรวจรับอุปกรณ์ครบถ้วน", "ผู้ขายต้องออกใบกำกับภาษีเต็มรูปแบบ", "ราคานี้รวมภาษีมูลค่าเพิ่ม 7% แล้ว"]),
                  page("4. ผู้รับผิดชอบ", ["ฝ่ายธุรการเป็นผู้ประสานงานการจัดซื้อ", "ฝ่ายเทคโนโลยีสารสนเทศเป็นผู้ตรวจสอบคุณลักษณะอุปกรณ์"])],
                 [(1, "บันทึกข้อความ", 1), (1, "1. รายละเอียดอุปกรณ์", 2), (1, "2. กำหนดการส่งมอบ", 3), (1, "3. เงื่อนไขการชำระเงิน", 4), (1, "4. ผู้รับผิดชอบ", 5)])


def scan():
    """A scanned purchase order: tilted, unevenly lit, slightly noisy."""
    src = build([[(60, 60, "ใบสั่งซื้อ", 24, {"bold": True, "align": "center"}), *para(120, [
        "ผู้ขาย  ร้านตัวอย่างการค้า", "เลขที่ PO 2024-0158   วันที่ 15 มีนาคม 2567", "กรุณาจัดส่งสินค้าตามรายการต่อไปนี้"], 16, 32),
        *table(236), *para(450, ["กำหนดส่งมอบภายใน 30 วัน", "The equipment will be delivered within thirty days",
                                 "ชำระเงินภายใน 30 วันหลังตรวจรับสินค้า"], 16, 32), (330, 620, "ผู้สั่งซื้อ .............................", 14, {"w": 220})]])
    g = page_array(src[0], 200, gray=True).astype(np.float32)
    h, w = g.shape[:2]
    m = cv2.getRotationMatrix2D((w / 2, h / 2), 2.6, 1)
    g = cv2.warpAffine(g, m, (w, h), flags=cv2.INTER_CUBIC, borderValue=255)
    yy, xx = np.mgrid[0:h, 0:w]
    light = 0.80 + 0.17 * xx / w - 0.10 * (yy / h) ** 2
    g = g * light + np.random.default_rng(1).normal(0, 5, g.shape)
    img = np.dstack([np.clip(g * f, 0, 255) for f in (0.90, 0.97, 1.0)]).astype(np.uint8)
    d = pymupdf.open()
    p = d.new_page(width=595, height=842)
    p.insert_image(p.rect, stream=cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 88])[1].tobytes())
    return d


def photo():
    """The same paper photographed at an angle on a dark desk."""
    page = page_array(memo()[0], 150, gray=False)[..., :3]
    h, w = page.shape[:2]
    out = np.full((1700, 1250, 3), (60, 72, 88), np.uint8)
    m = cv2.getPerspectiveTransform(np.float32([[0, 0], [w, 0], [w, h], [0, h]]), np.float32([[190, 170], [1090, 240], [1180, 1560], [80, 1500]]))
    warped = cv2.warpPerspective(page, m, (1250, 1700))
    mask = cv2.warpPerspective(np.full((h, w), 255, np.uint8), m, (1250, 1700))
    out[mask > 0] = warped[mask > 0]
    d = pymupdf.open()
    p = d.new_page(width=1250 * .4, height=1700 * .4)
    p.insert_image(p.rect, stream=cv2.imencode(".jpg", out[..., ::-1])[1].tobytes())
    return d


def logo(path):
    d = pymupdf.open()
    p = d.new_page(width=220, height=110)
    s = p.new_shape()
    s.draw_rect((6, 6, 214, 104), radius=.15)
    s.finish(color=(.8, .1, .15), width=5)
    s.commit()
    e = FontEmbedder(d)
    add_text(p, "อนุมัติแล้ว", Box(x=10, y=20, w=200, h=50), TextStyle(family="Sarabun", size=32, bold=True, color="#cc1a26", align="center", padding=0), e, set())
    add_text(p, "APPROVED", Box(x=10, y=68, w=200, h=26), TextStyle(family="Sarabun", size=14, bold=True, color="#cc1a26", align="center", padding=0), e, set())
    e.finish()
    p.get_pixmap(dpi=216, alpha=True).save(path)


def application():
    """A made-up job application with invented personal data."""
    return build([[(60, 60, "ใบสมัครงาน", 22, {"bold": True, "align": "center"}), *para(120, [
        "เรียน  ผู้จัดการฝ่ายบุคคล", "ชื่อผู้สมัคร  สมชาย ตัวอย่างดี", "เลขบัตรประชาชน 1-2345-67890-12-1", "โทร 081-234-5678   อีเมล somchai@example.com",
        "ตำแหน่งที่สมัคร  เจ้าหน้าที่ธุรการ", "เริ่มงานได้ตั้งแต่วันที่ 1 มีนาคม 2567", "จึงเรียนมาเพื่อโปรดพิจารณา"], 16, 34)]])


def form():
    rows = [("name", "ชื่อ-นามสกุล", "TEXT"), ("dept", "หน่วยงาน", "COMBOBOX"), ("days", "จำนวนวันลา", "TEXT"), ("reason", "เหตุผลการลา", "TEXT")]
    d = build([[(60, 60, "แบบฟอร์มขอลา", 22, {"bold": True, "align": "center"}),
                *[(60, 124 + i * 44, label, 15, {"w": 110}) for i, (_, label, _k) in enumerate(rows)], (90, 336, "ได้มอบหมายงานให้ผู้อื่นแล้ว", 15, {"w": 300})]])
    p = d[0]
    for i, (name, label, kind) in enumerate(rows):
        w = pymupdf.Widget()
        w.field_name, w.field_label, w.field_type = name, label, getattr(pymupdf, "PDF_WIDGET_TYPE_" + kind)
        w.rect, w.border_color, w.border_width = pymupdf.Rect(180, 122 + i * 44, 520, 150 + i * 44 + (28 if name == "reason" else 0)), (.4, .45, .5), 1
        if name == "reason":
            w.field_flags = pymupdf.PDF_TX_FIELD_IS_MULTILINE
        if kind == "COMBOBOX":
            w.choice_values, w.field_value = ["ฝ่ายธุรการ", "ฝ่ายบัญชี", "ฝ่ายไอที"], "ฝ่ายธุรการ"
        p.add_widget(w)
    w = pymupdf.Widget()
    w.field_name, w.field_label, w.field_type, w.field_value = "handover", "มอบหมายงานแล้ว", pymupdf.PDF_WIDGET_TYPE_CHECKBOX, False
    w.rect, w.border_color, w.border_width = pymupdf.Rect(62, 338, 80, 356), (.4, .45, .5), 1
    p.add_widget(w)
    return d


def contract(new=False):
    """A made-up service agreement; the new one has a changed price, a dropped line and an added one."""
    lines = ["ผู้รับจ้างตกลงดูแลอุปกรณ์สำนักงานเป็นเวลา 12 เดือน", f"ค่าบริการเดือนละ {'18,500' if new else '15,000'} บาท รวมภาษีมูลค่าเพิ่มแล้ว",
             "ชำระเงินภายใน 30 วันนับจากวันที่ได้รับใบแจ้งหนี้", *([] if new else ["ผู้รับจ้างจัดหาเครื่องสำรองให้ระหว่างซ่อม"]),
             "Service hours are Monday to Friday, 08:30 to 17:30", *(["ค่าปรับกรณีเข้าซ่อมล่าช้า วันละ 500 บาท"] if new else []), "สัญญานี้ทำขึ้นสองฉบับ มีข้อความถูกต้องตรงกัน"]
    return build([[(60, 60, "สัญญาจ้างบริการ", 22, {"bold": True, "align": "center"}), *para(130, lines, 16, 36)]])


files = work / "files"
if mode == "desktop":
    files.mkdir(exist_ok=True)
    memo().save(files / "บันทึกข้อความ-จัดซื้ออุปกรณ์.pdf")
    scan().save(files / "สแกน-ใบสั่งซื้อ.pdf")
    photo().save(files / "ภาพถ่ายเอกสาร.pdf")
    simple = build([[(60, 60, "รายงานประจำเดือน", 22, {"bold": True}), *para(110, ["สรุปผลการดำเนินงานของแผนกธุรการ", "จำนวนเอกสารที่ดำเนินการแล้วเสร็จ 248 ฉบับ"])]] * 3)
    simple.save(files / "รายงานประจำเดือน.pdf")
    simple.save(files / "เอกสารลับ.pdf", encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="1234", owner_pw="1234")
    logo(files / "ตราประทับ.png")
    application().save(files / "ใบสมัครงาน.pdf")
    form().save(files / "แบบฟอร์มขอลา.pdf")
    contract().save(files / "สัญญาจ้าง ฉบับร่าง.pdf")
    contract(True).save(files / "สัญญาจ้าง ฉบับแก้ไข.pdf")
    from PIL import Image

    for i, pg in enumerate((memo()[0], memo()[2], scan()[0]), 1):
        Image.fromarray(page_array(pg, 110)).save(files / f"ใบเสร็จ {i}.jpg", quality=90)
    from pdf_core import signing

    (files / "ใบรับรอง-สมชาย.p12").write_bytes(signing.self_signed("สมชาย ตัวอย่างดี", "บริษัท ตัวอย่าง จำกัด", "manual-demo"))
    from apps.desktop import scanner

    scanner.devices = lambda: [{"id": "demo", "name": "เครื่องสแกนตัวอย่าง", "sources": ["flatbed", "feeder", "duplex"], "ready": True}]

from apps.api import desktop  # noqa: E402
from apps.desktop.main import Backend  # noqa: E402

if mode == "web":
    from database.session import migrate
    migrate()
b = Backend()
b.start()
out = {"url": b.url, "files": str(files)}
if mode == "desktop":
    ids = [b.import_file(str(files / f"{n}.pdf")) for n in ("รายงานประจำเดือน", "ภาพถ่ายเอกสาร", "สแกน-ใบสั่งซื้อ", "บันทึกข้อความ-จัดซื้ออุปกรณ์")]
    desktop.dialogs["save"] = lambda name, flt: str(files / name)
    desktop.dialogs["folder"] = lambda: r"D:\เอกสาร\ผลลัพธ์"
    out |= {"launch": f"{b.url}/api/desktop/launch?token={desktop.new_launch_token()}", "report": ids[0], "photo": ids[1], "scan": ids[2], "memo": ids[3]}
print(json.dumps(out), flush=True)
sys.stdin.read()
b.stop()
