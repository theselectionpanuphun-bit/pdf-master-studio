"""Synthetic documents with known ground truth, built with the product's own text engine."""
import cv2
import numpy as np
import pymupdf

from pdf_core.objects import Box, TextStyle, add_text, flatten_objects
from pdf_core.rendering import page_array
from pdf_core.shaping import FontEmbedder

LINES = ["บันทึกข้อความ เรื่อง ขออนุมัติจัดซื้ออุปกรณ์คอมพิวเตอร์", "ตามที่ฝ่ายเทคโนโลยีสารสนเทศได้รับมอบหมายให้ดูแลระบบ",
         "Purchase Order Number 2024-0158 dated 15 March", "จำนวนเงินทั้งสิ้น 125,000 บาท รวมภาษีมูลค่าเพิ่ม 7%",
         "The equipment will be delivered within thirty days", "จึงเรียนมาเพื่อโปรดพิจารณาอนุมัติ น้ำใจผู้ใหญ่ที่นี่"]


def text_doc(lines=LINES, family="Sarabun", size=16, repeat=2) -> pymupdf.Document:
    d = pymupdf.open(); p = d.new_page(width=595, height=842); e = FontEmbedder(d)
    for i, t in enumerate(list(lines) * repeat):
        add_text(p, t, Box(x=60, y=70 + i * 32, w=480, h=28), TextStyle(family=family, size=size), e, set())
    e.finish(); flatten_objects(p)
    return pymupdf.open("pdf", d.tobytes(garbage=3))


def rotate(img, deg_cw, bg=255):
    h, w = img.shape[:2]
    m = cv2.getRotationMatrix2D((w / 2, h / 2), -deg_cw, 1)
    return cv2.warpAffine(img, m, (w, h), flags=cv2.INTER_CUBIC, borderValue=bg)


def scan_doc(img, dpi=200) -> pymupdf.Document:
    h, w = img.shape[:2]
    d = pymupdf.open(); p = d.new_page(width=w * 72 / dpi, height=h * 72 / dpi)
    p.insert_image(p.rect, stream=cv2.imencode(".png", img)[1].tobytes())
    return pymupdf.open("pdf", d.tobytes())


def scan_image(skew=0.0, dpi=200, **kw) -> np.ndarray:
    return rotate(page_array(text_doc(**kw)[0], dpi, gray=True), skew)
