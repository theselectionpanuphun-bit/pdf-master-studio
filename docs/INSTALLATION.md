# การติดตั้ง

## Windows Desktop
ต้องการ Windows 10 (1809) ขึ้นไป 64-bit, RAM 4 GB (แนะนำ 8 GB), พื้นที่ว่างประมาณ 1 GB ไม่ต้องลง Python, Tesseract หรือโปรแกรมอื่น

1. เปิด `PDF-Master-Studio-1.2.1-Setup.exe`
2. เลือกติดตั้งเฉพาะผู้ใช้นี้ (ไม่ต้องใช้สิทธิ์ผู้ดูแล) หรือทุกคนในเครื่อง
3. เลือกเพิ่มในเมนู "เปิดด้วย" ของไฟล์ PDF ได้ โปรแกรมไม่เปลี่ยนโปรแกรมเปิด PDF หลักของเครื่อง

ตัวติดตั้งยังไม่ได้ลงลายเซ็นดิจิทัล Windows SmartScreen อาจเตือน "Unknown publisher" ให้กด More info → Run anyway หากได้ไฟล์มาจากแหล่งที่เชื่อถือ องค์กรที่แจกจ่ายจริงควรลงลายเซ็นด้วยใบรับรองของตนเอง

ติดตั้งแบบเงียบ: `PDF-Master-Studio-1.2.1-Setup.exe /VERYSILENT /ALLUSERS` (หรือ `/CURRENTUSER`)

**ข้อมูลของโปรแกรม** อยู่ที่ `%LOCALAPPDATA%\PDF Master Studio` (เอกสาร ประวัติ ไฟล์สำรอง log) ตอนถอนการติดตั้งโปรแกรมจะถามก่อนลบ และค่าเริ่มต้นคือเก็บไว้

ตรวจว่าติดตั้งสมบูรณ์: รัน `"PDF Master Studio.exe" --check` แล้วดู `logs\check.json` ต้องมี `"ok": true`

## Web Server (Docker)
> ไฟล์ Docker/Compose/Nginx ชุดนี้**ยังไม่เคยถูก build หรือรันจริง** เพราะเครื่องที่ใช้พัฒนาไม่มี Docker ควรลองบนเครื่องทดสอบก่อนใช้งานจริง ตัว API และ worker ผ่านการทดสอบกับ PostgreSQL แล้วนอก Docker

ต้องการ Docker Engine 24+ พร้อม Compose v2, RAM 4 GB, อินเทอร์เน็ตตอน build
```bash
cp .env.example .env      # ตั้ง POSTGRES_PASSWORD (ใช้ตัวอักษรและตัวเลข), PMS_ADMIN_EMAIL, PMS_ADMIN_PASSWORD (10 ตัวขึ้นไป)
docker compose --env-file .env -f deployment/docker/compose.yml up -d --build
```
เปิด `http://<server>:8080` (เปลี่ยนพอร์ตด้วย `PMS_HTTP_PORT`)

- **ต้องมี HTTPS** เพราะ `PMS_COOKIE_SECURE=true` เบราว์เซอร์จะไม่ส่ง cookie ผ่าน HTTP ธรรมดา วาง TLS ไว้หน้า Nginx หรือเพิ่มใบรับรองใน `deployment/nginx/default.conf` ถ้าทดลองใน LAN ด้วย HTTP ให้ตั้งเป็น `false` ชั่วคราว
- เปลี่ยนรหัสผ่านผู้ดูแลหลังเข้าใช้ครั้งแรก และตั้ง `PMS_ALLOW_REGISTRATION=false` ถ้าไม่ให้สมัครเอง
- เพิ่มกำลังประมวลผล: `... up -d --scale worker=3`
- อัปเกรด: ดึงโค้ดใหม่แล้วสั่ง `up -d --build` ขั้น `migrate` จะปรับฐานข้อมูลให้เอง
- สำรองข้อมูล ต้องทำทั้งสองอย่างในช่วงเวลาเดียวกัน:
  ```bash
  docker compose -f deployment/docker/compose.yml --env-file .env exec db pg_dump -U pms pms > pms.sql
  docker run --rm -v pdf-master-studio_data:/data -v "$PWD":/b alpine tar czf /b/files.tgz -C /data .
  ```

## ค่าตั้ง (ตัวแปรสภาพแวดล้อม)
| ตัวแปร | ค่าเริ่มต้น | ความหมาย |
|---|---|---|
| `PMS_DATABASE_URL` | SQLite ใน storage | `postgresql+psycopg://user:pass@host/db` |
| `PMS_STORAGE_DIR` | `storage/` (Desktop: `%LOCALAPPDATA%\PDF Master Studio`) | ที่เก็บเอกสาร |
| `PMS_MAX_UPLOAD_MB` | 200 (Desktop 2000) | ขนาดไฟล์สูงสุด ถ้าเปลี่ยนต้องแก้ `client_max_body_size` ใน Nginx |
| `PMS_MAX_PAGES` | 5000 | จำนวนหน้าสูงสุดต่อไฟล์ |
| `PMS_USER_QUOTA_MB` | 5000 | พื้นที่ต่อผู้ใช้ (Web) |
| `PMS_MAX_REVISIONS` | 60 | จำนวนเวอร์ชันที่เก็บต่อเอกสาร เวอร์ชันที่ตั้งชื่อไว้ไม่ถูกลบ |
| `PMS_TEMP_TTL_HOURS` | 24 | อายุไฟล์ส่งออกและไฟล์แนบ |
| `PMS_ALLOW_REGISTRATION` | true | ให้สมัครสมาชิกเอง |
| `PMS_COOKIE_SECURE` | false (`.env.example` ตั้ง true) | ส่ง cookie เฉพาะ HTTPS |
| `PMS_SESSION_HOURS` | 12 | อายุการเข้าสู่ระบบ |
| `PMS_ADMIN_EMAIL`, `PMS_ADMIN_PASSWORD` | ว่าง | ผู้ดูแลคนแรก ใช้เมื่อยังไม่มีผู้ใช้เท่านั้น |
| `PMS_TESSERACT_PATH`, `PMS_TESSDATA_DIR` | หาเอง | ตำแหน่ง OCR |
| `PMS_FONT_DIRS` | ว่าง | โฟลเดอร์ฟอนต์เพิ่มเติม |
| `PMS_OCR_TIMEOUT_S` | 180 | เวลา OCR สูงสุดต่อหน้า |

## ติดตั้งสำหรับพัฒนา
Python 3.12+, Node.js 22+ แล้วรัน `py -3.12 scripts/setup.py` ทุกอย่างลงในโฟลเดอร์โปรเจกต์ ส่วน Tesseract 5 ต้องอยู่ใน PATH หรือ `.tools/tesseract/`
