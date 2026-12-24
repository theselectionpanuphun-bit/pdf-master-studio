# API

Base path `/api` · OpenAPI ที่ `/api/openapi.json` · Swagger UI ที่ `/api/docs` (เฉพาะ Web และหน้านี้โหลดสคริปต์จาก CDN)

## กติกา
- **Auth**: cookie `pms_session` (HttpOnly, SameSite=Strict) จาก `POST /auth/login`
- **CSRF**: คำขอที่ไม่ใช่ GET ต้องมี header `x-pms-client` ค่าใดก็ได้
- **Error**: `{"error": {"code": "...", "message": "..."}}`

| HTTP | code | ความหมาย |
|---|---|---|
| 401 / 403 | `unauthorized` / `forbidden`, `csrf` | ไม่ได้ล็อกอิน / ไม่มีสิทธิ์ |
| 404 | `not_found` | ไม่พบ หรือเป็นของผู้ใช้อื่น |
| 409 | `conflict` | เอกสารเปลี่ยนไปแล้ว หรือมีงานทำอยู่ |
| 413 | `limit_exceeded` | เกินขนาดหรือโควตา |
| 422 | `invalid_request`, `operation_failed` | พารามิเตอร์ผิด หรือทำไม่ได้ |
| 423 | `password_required` | PDF ต้องใช้รหัสผ่าน |

- **พิกัด**: หน่วย point จุดเริ่มมุมบนซ้ายของหน้าตามที่แสดง (หลังหมุนและ CropBox) เลขหน้าเริ่มที่ 1
- **Revision เปลี่ยนไม่ได้**: `/revisions/{id}/...` แคชได้

## ตัวอย่าง
```bash
B=http://127.0.0.1:8000/api; H='x-pms-client: cli'
curl -c jar -H "$H" -H 'content-type: application/json' -d '{"email":"me@example.com","password":"..."}' $B/auth/login
curl -b jar -H "$H" -F file=@in.pdf $B/documents                       # -> {"id": DID, "revision": {"id": RID}, "pages": [...]}
curl -b jar -H "$H" -H 'content-type: application/json' $B/documents/DID/operations \
  -d '{"op":"rotate_pages","params":{"angle":90,"pages":[1]},"base_revision":"RID"}'
curl -b jar -H "$H" -H 'content-type: application/json' $B/documents/DID/export -d '{"format":"pdf","compress":"medium"}'
curl -b jar $B/jobs/JID                                                 # รอ status = succeeded
curl -b jar -OJ $B/files/FILE_ID
```

## เอกสาร
| Method | Path | |
|---|---|---|
| GET, POST | `/documents` | ค้น (`q`, `project_id`) / อัปโหลด (`file`, `password`, `project_id`) |
| POST | `/images` | อัปโหลดรูปหนึ่งรูป (`file`) สำหรับ `from-images` |
| GET, DELETE | `/images/{id}/thumbnail`, `/images/{id}` | ภาพย่อ / ลบรูปที่ไม่ใช้ |
| POST | `/documents/from-images` | `image_ids` (ตามลำดับหน้า), `name`, `pages`, `project_id` ใส่ `document_id` + `before` เพื่อแทรกในเอกสารเดิม |
| POST | `/compare` | `a`, `b` เป็น revision id (เดิม, ใหม่), `ignore_case` คืนรายการความต่างพร้อมกรอบ |
| GET, PATCH, DELETE | `/documents/{id}` | สถานะ / เปลี่ยนชื่อ, โปรเจกต์ / ลบพร้อมประวัติ |
| POST | `/documents/{id}/operations` | แก้ไข ตอบ `{document, warnings, result}` หรือ `{job}` เมื่อเป็นงานหนักหรือเกิน 25 หน้า |
| POST | `/documents/{id}/preview` | ภาพผลลัพธ์ของหน้าเดียว ไม่บันทึก |
| POST | `/documents/{id}/undo`, `/redo` | |
| GET | `/documents/{id}/revisions` | ประวัติ |
| POST | `/documents/{id}/revisions/{rid}/restore` | กู้คืนเป็นเวอร์ชันใหม่ |
| POST | `/documents/{id}/save` | ตั้งชื่อเวอร์ชัน (`label`) เพื่อไม่ให้ถูกลบ |
| POST | `/documents/{id}/split` | `mode`: `every` + `every` หรือ `ranges` + `ranges` |
| POST | `/documents/{id}/sign` | multipart: `file` (.pfx/.p12), `password`, `params` (JSON), `image` ไม่เก็บใบรับรองและรหัสผ่าน |
| POST | `/documents/{id}/purge-history` | ลบเวอร์ชันเก่าทั้งหมด (`backups`: ลบไฟล์สำรองด้วย) |
| POST | `/documents/{id}/export` | `format, pages, dpi, quality, compress, password` ถ้ามีรหัสผ่านจะทำทันทีและตอบ `{file}` · `xlsx` รับ `borderless` (รวมตารางไม่มีเส้น ค่าเริ่มต้น true) |

## ดูเอกสาร
| GET | |
|---|---|
| `/revisions/{rid}/file` | PDF |
| `/revisions/{rid}/pages/{n}` | ข้อความ วัตถุ และผล OCR ของหน้า |
| `/revisions/{rid}/pages/{n}/render?dpi=` | PNG (10–300 DPI) |
| `/revisions/{rid}/search?q=` | ค้นหา |
| `POST /revisions/{rid}/sensitive` | ค้นหาข้อมูลลับ คืนกรอบสำหรับ `redact` |
| `/revisions/{rid}/annotations`, `/fields`, `/signatures` | ความเห็น / ช่องฟอร์ม / ผลตรวจลายเซ็น |
| `/revisions/{rid}/properties` | metadata ฟอนต์ สารบัญ |
| `/revisions/{rid}/pages/{n}/skew`, `/corners` | มุมเอียง / มุมเอกสารที่ตรวจพบ |

`PUT /revisions/{rid}/pages/{n}/ocr/{line}` แก้คำ OCR (`{"text": "..."}`)

## Operations
`GET /operations` คืนทุกคำสั่งพร้อม JSON Schema ของพารามิเตอร์

- **ข้อความ/วัตถุ**: `edit_text` `restyle_text` `add_text` `add_image` `update_object` `delete_object` `reorder_object` `paste_object`
- **หน้า**: `insert_blank` `delete_pages` `duplicate_pages` `extract_pages` `rotate_pages` `move_pages` `insert_document` `replace_page` `resize_pages` `rotate_fine` `crop` `reset_crop`
- **ตกแต่ง**: `page_numbers` `header_footer` `watermark` `remove_group` `set_metadata`
- **ความเห็น/ฟอร์ม/ปิดทับ**: `annotate` `update_annotation` `delete_annotation` `clear_annotations` `fill_form` `flatten_form` `redact`
- **สแกน** (งานเบื้องหลัง): `deskew` `enhance` `auto_crop` `ocr` `make_searchable` `ocr_replace` · ทำทันที: `perspective`

ส่ง `base_revision` ทุกครั้งเพื่อกันการแก้ทับกัน

## งานและ Batch
| Method | Path | |
|---|---|---|
| GET, DELETE | `/jobs` | รายการ (`batch_id`, `active`) / ล้างงานที่จบแล้ว |
| GET | `/jobs/{id}` | `status`: queued, running, succeeded, failed, cancelled |
| POST | `/jobs/{id}/cancel`, `/retry` | |
| POST | `/batches` | `document_ids`, `steps: [{op, params}]`, `export`, `suffix` |
| POST | `/batches/{id}/cancel` | |
| GET | `/batches/{id}/download` | ZIP |

## อื่น ๆ
`/storage` · `/storage/clear` (`targets`: history, exports, documents; Desktop เพิ่ม backups, logs) · `/certificates/{inspect,self-signed}` · `/config` · `/about` · `/licenses/{program,libraries}` · `/auth/{register,login,logout,me,password}` · `/settings` · `/projects` · `/assets` (รูปหรือ PDF แนบ อายุ 24 ชม.) · `/files/{id}` · `/exports` · `/fonts` · `/presets` · `/enhance-presets` · `/admin/users` (ผู้ดูแล)

`/desktop/*` (`open`, `source`, `save`, `print`, `scanners`, `scan`, `scan/cancel`) มีเฉพาะในโปรแกรม Windows และรับเฉพาะ session ที่โปรแกรมสร้าง
