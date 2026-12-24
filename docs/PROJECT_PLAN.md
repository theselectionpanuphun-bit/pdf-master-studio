# PDF MASTER STUDIO — Project Plan

## เป้าหมาย
โปรแกรมจัดการ PDF แบบ Hybrid (Windows Desktop + Web) ที่ใช้ Processing Core ชุดเดียวกัน รองรับภาษาไทย ทำงาน Offline ได้บน Desktop

## ขอบเขตหลัก
Viewer · Font Engine · OCR ไทย/อังกฤษ · Scan Enhancement · Smart Crop · Text/Image objects · Page Management · Batch · Export · Revision History

## การตัดสินใจสำคัญ
| เรื่อง | ทางเลือกที่ใช้ | เหตุผล |
|---|---|---|
| UI ของ Desktop | PySide6 + QtWebEngine เปิด React UI ชุดเดียวกับ Web | หน้าตาตรงกันทั้งสองแพลตฟอร์ม ไม่เขียน UI/Logic ซ้ำ |
| Backend ของ Desktop | FastAPI ฝังใน process เดียวกัน ฟังเฉพาะ 127.0.0.1 พอร์ตสุ่ม + launch token | Offline 100% เรียก Core โดยตรงในเครื่อง |
| Job Queue | ตาราง `jobs` ในฐานข้อมูล + worker process แยก | ใช้ได้ทั้ง SQLite และ PostgreSQL ไม่ต้องมี Redis บน Windows (ข้อกำหนดเปิดให้ใช้ queue ที่เหมาะสม) |
| ทุกการแก้ไข | `Operation` (ชื่อ + Pydantic params) ลงทะเบียนที่เดียว | API, Preview, Batch และ Undo ใช้โค้ดเดียวกัน |
| Undo/Redo | 1 การแก้ไข = 1 ไฟล์ revision; revision 0 = ต้นฉบับ ไม่ถูกแตะ | กู้คืนได้เสมอ แม้โปรแกรมปิดกะทันหัน |
| ข้อความไทย | HarfBuzz shaping แล้วเขียน glyph + ToUnicode/ActualText เอง | API insert_text ของ PyMuPDF ไม่ทำ shaping สระ/วรรณยุกต์ |
| Deskew | หมุนด้วย transformation matrix ไม่ resample | ความละเอียดภาพเท่าต้นฉบับ |

## ข้อจำกัดด้าน License (ต้องอ่านก่อนขายเชิงพาณิชย์)
ดู [LICENSES.md](LICENSES.md) — **PyMuPDF เป็น AGPL-3.0 หรือ Commercial** ผลิตภัณฑ์แบบปิดซอร์สต้องซื้อสัญญาอนุญาตจาก Artifex
