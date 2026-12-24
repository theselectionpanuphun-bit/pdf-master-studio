# คู่มือนักพัฒนา

## เริ่ม
```powershell
py -3.12 scripts/setup.py                       # สร้าง .venv ลงแพ็กเกจ โหลดโมเดล OCR และ build UI
.venv\Scripts\python scripts\run_dev.py --ui    # API + worker + Vite
$env:PYTHONPATH="packages;."; .venv\Scripts\python -m apps.desktop.main   # Desktop
```

## เทสต์
```bash
export PYTHONUTF8=1; PY=.venv/Scripts/python.exe
$PY -m pytest tests/unit -q -n 4
$PY -m pytest tests/integration -q -n 3        # รวมหน้าต่าง Qt จริงแบบ offscreen
cd apps/web && npx tsc --noEmit && npx vitest run && npm run build && npx playwright test   # ใช้ Chrome ในเครื่อง
```
- PostgreSQL: ตั้ง `PMS_TEST_DATABASE_URL` รัน `database.session.migrate()` กับฐานข้อมูลนั้นก่อน แล้วรัน integration โดยไม่ใช้ `-n`
- E2E เปิด API และ worker จริงบนที่เก็บชั่วคราว ต้อง build UI ก่อนเพราะ API เสิร์ฟ `apps/web/dist`
- `tests/unit/test_sweep.py` รันทุก operation กับ PDF ทุกลักษณะ และจะล้มถ้าเพิ่ม operation โดยไม่เพิ่มเคส
- `tests/e2e/buttons.spec.ts` กดทุกปุ่มและจะล้มถ้ามีปุ่มที่ไม่ทำอะไร

## เพิ่มคำสั่งแก้ไข
1. เขียน `class Params(BaseModel)` และ `@operation("name", "ชื่อไทย", Params, heavy=?, keeps_ocr=?)` ใช้ได้ทันทีทั้ง API, preview, job
2. ถ้าใช้ใน Batch เพิ่มชื่อใน `Step.op` ที่ `apps/api/routes.py`
3. เพิ่มเคสใน `test_sweep.py` แล้วเพิ่มปุ่มใน `apps/web/src/panels`

`heavy` = รันใน worker เสมอ · `keeps_ocr` = ตำแหน่งบนหน้าไม่เปลี่ยน ผล OCR เดิมยังใช้ได้

## ข้อควรรู้
- MuPDF ไม่ thread-safe ต้องถือ `PDF_LOCK`
- ห้ามใส่รหัสผ่านใน payload ของ job
- `get_text` คืนพิกัดก่อนหมุน ใช้ `content.view_to_pdf` แปลงพิกัด
- `apply_redactions` ลบ resource ที่ไม่ถูกใช้ ต้องครอบด้วย `content.objects_detached`
- ชั้นข้อความ OCR ที่มองไม่เห็นเขียนทีละตัวอักษรโดยไม่จัดตำแหน่งวรรณยุกต์ มิฉะนั้นเมื่อยืดให้เท่าหมึกจะเกิดช่องว่างกลางคำ
- สระ/วรรณยุกต์ไทยมีความกว้างเป็นศูนย์ `apply_redactions` ไม่ลบให้เองเมื่อใช้แถบแคบ ดู `redact._targets` และ `text._remove`
- วัตถุ COM ของเครื่องสแกนต้องถูกปล่อยก่อน `CoUninitialize` มิฉะนั้นโปรแกรมดับ ห้ามส่ง exception ที่ยังมี traceback ออกจาก `scanner._com`
- `apps/api` ต้อง import `apps/desktop` แบบ lazy เท่านั้น เพราะ Docker image ไม่มีโฟลเดอร์นั้น
- `export.py` รูปแบบ xlsx ใช้ `pdf_core/tables.py` ห้ามเขียนข้อความจากเอกสารลงเซลล์เป็นสูตร (ข้อความที่ขึ้นต้นด้วย = ต้องเป็น string)
- `pdf_core/compare.py` เทียบเป็นคำและคืนกรอบใน view space ความเร็วขึ้นกับจำนวนคำ 200 หน้าใช้ราว 3.4 วินาที
- เปลี่ยนตาราง: แก้ `database/models.py` แล้ว `alembic revision --autogenerate -m "..."` ตรวจไฟล์ก่อนใช้

## สร้างคู่มือ PDF
```powershell
node docs/manual/capture.mjs   # ขับโปรแกรมจริง ถ่ายภาพ วัดตำแหน่งปุ่ม (ประมาณ 2–3 นาที)
node docs/manual/build.mjs     # จัดหน้าและพิมพ์ docs/PDF-Master-Studio-User-Manual.pdf
```
คำอธิบายปุ่มอยู่ใน `capture.mjs` เนื้อหาอื่นอยู่ใน `content.mjs` ถ้าเพิ่มปุ่มในหน้าจอที่ถ่ายแต่ไม่ได้อธิบาย `capture.mjs` จะหยุดพร้อมบอกชื่อปุ่ม ต้อง build UI ก่อนรัน

## สร้างตัวติดตั้ง
เตรียมครั้งแรก (Windows 64-bit)
```powershell
.venv\Scripts\python -m pip install -r requirements-desktop.txt
micromamba create -y -r .tools/mamba -p .tools/tesseract -c conda-forge tesseract=5.5.6
```
และติดตั้ง [Inno Setup 6](https://jrsoftware.org/isdl.php) ที่มีไฟล์ภาษา `Languages\Thai.isl`

```powershell
.venv\Scripts\python scripts\build_windows.py
```
ใช้เวลาหลายนาที ห้าม build UI ระหว่างนั้น สคริปต์จะรัน EXE จริง (`--check`: แก้ไข รูปเป็น PDF เปรียบเทียบ Excel OCR บันทึก ลงนาม พิมพ์ลงไฟล์ เปิดหน้าต่าง) และหยุดถ้าไม่ผ่าน ผลลัพธ์อยู่ที่ `dist/installer/`

ก่อนแจกจ่าย ลงลายเซ็นทั้ง EXE และตัวติดตั้งด้วย `signtool` ดูเหตุผลใน [TROUBLESHOOTING.md](TROUBLESHOOTING.md)
