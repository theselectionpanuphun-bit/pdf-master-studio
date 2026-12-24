# Third-party Licenses
โปรแกรมนี้เผยแพร่ภายใต้ AGPL-3.0-only ตารางนี้คือไลบรารีที่ใช้ ข้อความสัญญาฉบับเต็มของทุกตัวที่อยู่ในโปรแกรม Windows สร้างตอน build ที่ `_internal/licenses/THIRD-PARTY.txt` และเปิดดูได้ที่ ตั้งค่า > เกี่ยวกับโปรแกรม

| Library | License | หมายเหตุ |
|---|---|---|
| **PyMuPDF / MuPDF** | **AGPL-3.0 หรือ Artifex Commercial** | ใช้ภายใต้ AGPL-3.0 หากจะแจกจ่ายหรือให้บริการแบบปิดซอร์ส **ต้องซื้อ Commercial License** |
| PySide6 / Qt (รวม QtWebEngine) | LGPL-3.0 / Commercial | ต้องให้ผู้ใช้เปลี่ยน Qt library ได้ — จึง build แบบ one-folder ไม่ใช่ one-file |
| psycopg | LGPL-3.0 | ใช้เฉพาะ Web |
| pikepdf (libqpdf) | MPL-2.0 (qpdf Apache-2.0) | |
| Tesseract + tessdata_best | Apache-2.0 | |
| pythainlp, uharfbuzz, OpenCV | Apache-2.0 | |
| fontTools, python-docx, openpyxl, et-xmlfile, FastAPI, SQLAlchemy, Alembic, Pydantic, argon2-cffi | MIT | |
| pymupdf-layout, pymupdf4llm | ดูเงื่อนไขของ Artifex | ติดมากับ PyMuPDF ตอนติดตั้งแพ็กเกจ โปรแกรมไม่ได้เรียกใช้ และไม่รวมอยู่ใน EXE |
| Pillow | MIT-CMU | |
| pyHanko, pyhanko-certvalidator, asn1crypto, oscrypto, uritools, tzlocal, attrs, PyYAML | MIT | ลายเซ็นดิจิทัล |
| comtypes | MIT | ติดต่อเครื่องสแกน (Windows) |
| cryptography, aiohttp, yarl, multidict, frozenlist, propcache, aiosignal, tzdata | Apache-2.0 (บางตัวมี BSD/MIT ร่วม) | ส่วนประกอบของ pyHanko โปรแกรมไม่ใช้ส่วนที่ต่อเครือข่าย |
| aiohappyeyeballs | PSF-2.0 | |
| lxml, idna, pycparser | BSD-3-Clause | |
| certifi | MPL-2.0 | |
| React, Konva, Zustand, Tailwind, Vite | MIT | |
| PDF.js, Playwright, TypeScript | Apache-2.0 | |
| lucide-react | ISC | |
| Sarabun font | SIL OFL 1.1 | ฝังมากับโปรแกรม |
| Inno Setup | Inno Setup License | ใช้ตอน build |

ฟอนต์ของระบบ (Arial, Times New Roman, TH Sarabun ฯลฯ) **ไม่ได้แจกจ่ายไปกับโปรแกรม** โปรแกรมอ่านจากเครื่องผู้ใช้และตรวจ `OS/2.fsType` ก่อนฝังทุกครั้ง

ตารางนี้สรุปจาก metadata ของแพ็กเกจ ไม่ใช่คำปรึกษาทางกฎหมาย
