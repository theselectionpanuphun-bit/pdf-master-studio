# Architecture

```
 React UI (apps/web) ──HTTP──▶ FastAPI (apps/api) ──▶ services ──▶ pdf_core / image_engine / ocr_engine
      ▲                            │                                       ▲
 QtWebEngine (apps/desktop)        └─ jobs (DB) ◀── batch_engine.worker ───┘
```

## Modules
- `packages/shared` — settings, exceptions
- `packages/pdf_core` — document, rendering, text, fonts, objects, pages, metadata, export, `operations` (registry)
- `packages/image_engine` — deskew, enhancement, detection, page_images (ดึง/แทนที่ภาพสแกนในหน้า PDF)
- `packages/ocr_engine` — recognition (Tesseract), layout (รวมคำไทย), tables, text_layer
- `packages/doc_service` — เอกสาร revision undo/redo preview export และที่เก็บไฟล์ ใช้ร่วมกันทั้ง API และ worker
- `packages/batch_engine` — queue, worker
- `database` — SQLAlchemy models, Alembic migrations
- `apps/api` — HTTP, auth · `apps/desktop` — Qt shell (เปิด API ที่ 127.0.0.1 พอร์ตสุ่ม และ worker เป็น process แยก) · `apps/web` — React

ทิศทาง dependency: `apps → batch_engine → doc_service → ocr_engine/image_engine → pdf_core → shared` ห้ามย้อนกลับ

## Operation model
`Operation(name, Params, func, heavy)`; `func(doc, params, ctx)` แก้ `pymupdf.Document` ใน memory
1. **Apply** — เปิด revision ปัจจุบัน → run → บันทึกเป็นไฟล์ revision ใหม่ → เลื่อน pointer
2. **Preview** — run บนสำเนาชั่วคราวเฉพาะหน้านั้น → คืน PNG ไม่บันทึก
3. **Job/Batch** — worker process เรียก code path เดียวกับ Apply พร้อม progress/cancel

## พิกัด
API ใช้ *view space*: หน่วย point จุดเริ่มมุมบนซ้ายของหน้าที่ผู้ใช้เห็น (หลัง rotation และ CropBox) Core แปลงเป็น PDF user space ภายใน

## Objects (ข้อความ/ภาพที่เพิ่ม)
แต่ละ object เป็น content stream ของตัวเองใน `/Contents` พร้อม key `/PMSObject` เก็บ JSON จึงย้าย/แก้/ลบ/จัดลำดับชั้นภายหลังได้ แม้บันทึกแล้วเปิดใหม่ Flatten จะลบ key นี้

## Concurrency
MuPDF ไม่ thread-safe: ทุกการใช้งานใน process เดียวถือ `PDF_LOCK`; งานหนักอยู่ใน worker process
