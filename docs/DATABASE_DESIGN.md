# Database Design
SQLite (Desktop) / PostgreSQL (Web) ผ่าน SQLAlchemy 2 + Alembic. PK เป็น UUID hex 32 ตัว ทุกตารางข้อมูลผู้ใช้มี `user_id` และทุก query กรองด้วย `user_id`

| ตาราง | หน้าที่ |
|---|---|
| users | บัญชี, argon2 hash, role, ตัวนับ login ผิด |
| auth_sessions | SHA-256 ของ session token, วันหมดอายุ |
| projects | กลุ่มเอกสาร |
| documents | ชื่อ, ชนิด, `current_revision_id` |
| revisions | Editing History: parent_id, op, params, ไฟล์, `ocr_base_id`, discarded, label |
| document_pages | ขนาด/หมุน/มี text layer/เป็นสแกน ของ revision ปัจจุบัน |
| ocr_results | ผลต่อหน้า (JSON lines/words/tables), confidence, corrected |
| jobs | Job queue: kind, payload, status, progress, attempts, error, batch_id |
| font_presets | Preset ของผู้ใช้ |
| export_history | รายการ export |
| user_settings | JSON settings |
| stored_files | ไฟล์ทุกไฟล์: key แบบ relative, ขนาด, sha256, purpose, expires_at |

Undo = ไปที่ `parent_id`; Redo = ลูกล่าสุดที่ไม่ `discarded`; แก้ไขหลัง Undo จะ mark กิ่งเดิมเป็น `discarded` แต่ยังกู้คืนได้จาก History
