// Drives the real program, takes the manual's pictures and measures where every explained control is.
//   node docs/manual/capture.mjs   (from the project root; needs `npx vite build` output in apps/web/dist)
// Fails when a visible control in a picture has no explanation.
import { spawn } from 'node:child_process'
import { mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import path from 'node:path'

const root = path.resolve(import.meta.dirname, '../..'), work = path.join(root, 'build/manual'), out = path.join(work, 'shots')
const { chromium } = createRequire(path.join(root, 'apps/web/package.json'))('@playwright/test')
for (const d of ['desktop', 'web', 'shots']) rmSync(path.join(work, d), { recursive: true, force: true }) // only this script's own output
mkdirSync(out, { recursive: true })

const server = (mode) => new Promise((res, rej) => {
  const p = spawn(path.join(root, '.venv/Scripts/python.exe'), [path.join(root, 'docs/manual/server.py'), mode, work], { env: { ...process.env, PYTHONUTF8: '1' }, stdio: ['pipe', 'pipe', 'inherit'] })
  let s = ''
  p.stdout.on('data', (d) => { s += d; if (s.includes('\n')) res({ ...JSON.parse(s), stop: () => p.stdin.end() }) })
  p.on('exit', (c) => rej(new Error(`server ${mode} exited: ${c}`)))
})

const figs = {}, missing = []
const box = async (page, x) => {
  if (Array.isArray(x)) { const b = []; for (const i of x) b.push(await box(page, i)); const l = Math.min(...b.map((i) => i.x)), t = Math.min(...b.map((i) => i.y)); return { x: l, y: t, width: Math.max(...b.map((i) => i.x + i.width)) - l, height: Math.max(...b.map((i) => i.y + i.height)) - t } }
  if (typeof x.boundingBox !== 'function') return x
  const b = await x.first().boundingBox({ timeout: 8000 })
  if (!b) throw new Error('not visible: ' + x)
  return b
}
const grow = (b, p) => ({ x: b.x - p, y: b.y - p, width: b.width + 2 * p, height: b.height + 2 * p })
/** items: [target, title, text, side?]   side: l r t b (badge in the margin) or on (badge on the picture) */
async function fig(page, id, { clip, kind = 'side', items, pad = 0, ignore = [] }) {
  await page.waitForFunction(() => !document.querySelector('[aria-live=polite] > *'), null, { timeout: 15000 }).catch(() => {})
  await page.mouse.move(2, page.viewportSize().height / 2)
  await page.waitForTimeout(250)
  const v = page.viewportSize(), c0 = grow(await box(page, clip), pad)
  const c = { x: Math.max(0, c0.x), y: Math.max(0, c0.y) }
  c.width = Math.min(v.width, c0.x + c0.width) - c.x; c.height = Math.min(v.height, c0.y + c0.height) - c.y
  const rel = (b) => ({ x: b.x - c.x, y: b.y - c.y, w: b.width, h: b.height })
  const list = []
  for (const [t, title, text, side] of items) { try { list.push({ title, text, side, ...rel(await box(page, t)) }) } catch (e) { throw new Error(`${id} / ${title}: ${e.message}`) } }
  const skip = []
  for (const i of ignore) skip.push(rel(await box(page, i)))
  const ctl = await page.evaluate(() => [...document.querySelectorAll('button,input,select,textarea,summary,a')].filter((e) => e.checkVisibility() && !e.closest('.textLayer')).map((e) => { const r = e.getBoundingClientRect(), m = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2); return { x: r.x + r.width / 2, y: r.y + r.height / 2, top: !!m && (e === m || e.contains(m)), name: `${e.tagName} ${e.getAttribute('aria-label') || e.title || e.textContent || e.placeholder || e.type}`.slice(0, 60) } }))
  for (const e of ctl) {
    const x = e.x - c.x, y = e.y - c.y
    if (!e.top || x < 0 || y < 0 || x > c.width || y > c.height) continue
    if (![...list, ...skip].some((b) => x >= b.x - 2 && x <= b.x + b.w + 2 && y >= b.y - 2 && y <= b.y + b.h + 2)) missing.push(`${id}: ${e.name}`)
  }
  await page.screenshot({ path: path.join(out, id + '.png'), clip: c })
  figs[id] = { w: c.width, h: c.height, kind, items: list }
  console.log('  ', id, `${Math.round(c.width)}x${Math.round(c.height)}`, list.length)
}

const [srv, web] = await Promise.all([server('desktop'), server('web')])
const browser = await chromium.launch({ channel: 'chrome' })
let failed
try {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 }, deviceScaleFactor: 2, locale: 'th-TH' })
  const page = await ctx.newPage()
  page.setDefaultTimeout(15000)
  const errs = []; page.on('pageerror', (e) => errs.push(e.message))
  const size = (w, h) => page.setViewportSize({ width: w, height: h })
  const btn = (n, exact = true) => page.getByRole('button', { name: n, exact })
  const head = page.locator('header').first(), left = page.locator('aside').first(), panel = page.locator('aside').last(), body = panel.getByRole('tabpanel')
  const pb = (n, exact = true) => body.getByRole('button', { name: n, exact })
  const row = (n) => body.locator('label').filter({ hasText: n })
  const tab = (n) => panel.getByRole('tab', { name: n }).click()
  const dlg = page.getByRole('dialog'), db = (n, exact = true) => dlg.getByRole('button', { name: n, exact }), dr = (n) => dlg.locator('label').filter({ hasText: n })
  const H = (n) => body.locator('h3').filter({ hasText: n })
  const status = page.getByTestId('status'), p1 = page.locator('[data-page="1"]')
  const idle = async () => {
    await page.waitForFunction(() => !/กำลัง|%|รอคิว/.test(document.querySelector('[data-testid=status] [role=status]')?.textContent ?? ''), null, { timeout: 90000 })
    await page.waitForTimeout(900)
  }
  const step = async (n) => { await page.waitForFunction((x) => document.querySelector('[data-testid=status] [role=status]')?.textContent.includes(`(#${x})`), n, { timeout: 90000 }); await idle() }
  const rev = async () => +(await status.getByRole('status').textContent()).match(/#(\d+)/)[1]
  const run = async (f) => { const n = await rev(); await f(); await step(n + 1) }
  const open = async (id) => { await page.goto(`${srv.url}/?doc=${id}`); await p1.locator('canvas').first().waitFor(); await page.waitForTimeout(900) }
  const close = async () => { await page.keyboard.press('Escape'); await dlg.waitFor({ state: 'detached' }) }
  const scope = body.locator('fieldset').filter({ hasText: 'ใช้กับ' })
  const S = 'กำหนดว่าคำสั่งจะทำกับหน้าใด ดูหัวข้อ “เลือกหน้าที่จะทำ”'
  const STY = 'ฟอนต์ ขนาด สี ตัวหนา/เอียง/ขีดเส้นใต้ และระยะตัวอักษร รายละเอียดทุกปุ่มอยู่ในหัวข้อ “รูปแบบตัวอักษร”'
  const PV = 'แสดงผลให้ดูก่อน เอกสารยังไม่เปลี่ยน', AP = 'ทำจริงและเก็บเป็นเวอร์ชันใหม่ กด Ctrl+Z ย้อนได้'
  // the part of the right panel from one element to another
  const part = async (from, to) => { const a = await panel.boundingBox(), t = from ? (await box(page, from)).y - 8 : a.y, b = await box(page, to); return { x: a.x, y: t, width: a.width, height: b.y + b.height + 10 - t } }
  const style = async (first, last) => [await box(page, first), await box(page, last)]
  const presetSel = body.locator('select').first()

  // ---------- home
  await page.goto(srv.launch)
  await btn('เปิด PDF').waitFor()
  page.once('dialog', (d) => d.accept('งานจัดซื้อ 2567'))
  await btn('สร้างโปรเจกต์').click(); await page.waitForTimeout(900)
  const docs = page.locator('main ul')
  await fig(page, 'home', { clip: { x: 0, y: 0, width: 1280, height: 470 }, kind: 'wide', items: [
    [btn('เปิด PDF'), 'เปิด PDF', 'เลือกไฟล์ PDF หรือรูปภาพจากเครื่อง เลือกพร้อมกันหลายไฟล์ได้ ถ้าเลือก PDF ไฟล์เดียวจะเปิดเข้าหน้าแก้ไขทันที', 't'],
    [btn('รูปเป็น PDF'), 'รูปเป็น PDF', 'รวมรูป JPG, PNG, TIFF เป็น PDF ไฟล์เดียว', 't'],
    [btn('เปรียบเทียบ'), 'เปรียบเทียบ', 'หาข้อความที่ต่างกันของเอกสาร 2 ฉบับ', 't'],
    [btn('สแกนจากเครื่อง'), 'สแกนจากเครื่อง', 'สแกนกระดาษจากเครื่องสแกนที่ต่อกับคอมพิวเตอร์นี้', 't'],
    [btn('งาน Batch'), 'งาน Batch', 'ทำงานซ้ำ ๆ กับหลายไฟล์พร้อมกัน เช่น OCR ทั้งชุด', 't'],
    [page.getByLabel('ค้นหาเอกสาร'), 'ค้นหาเอกสาร', 'พิมพ์ส่วนหนึ่งของชื่อไฟล์เพื่อกรองรายการ', 't'],
    [page.getByLabel('โปรเจกต์', { exact: true }), 'ตัวกรองโปรเจกต์', 'แสดงเฉพาะเอกสารในโปรเจกต์ที่เลือก', 't'],
    [btn('สร้างโปรเจกต์'), 'สร้างโปรเจกต์', 'ตั้งชื่อกลุ่มใหม่สำหรับจัดเก็บเอกสาร', 't'],
    [docs.getByRole('checkbox').first(), 'ช่องเลือก', 'ทำเครื่องหมายเพื่อย้ายโปรเจกต์หรือลบหลายไฟล์พร้อมกัน', 'l'],
    [docs.locator('li').nth(1), 'รายการเอกสาร', 'คลิกเพื่อเปิดทำงานต่อ แสดงภาพหน้าแรก ชื่อ จำนวนหน้า ขนาด และเวลาที่แก้ล่าสุด', 'r'],
    [btn('สลับธีม'), 'สลับธีม', 'เปลี่ยนหน้าจอสว่าง/มืด', 't'],
    [btn('Language'), 'เปลี่ยนภาษา', 'สลับเมนูไทย/อังกฤษ', 't'],
    [btn('ตั้งค่า'), 'ตั้งค่า', 'เปิดหน้าต่างตั้งค่าโปรแกรม', 't'],
  ], ignore: [docs] })
  await btn('รูปเป็น PDF').click(); await dlg.waitFor()
  { const pics = ['ใบเสร็จ 1.jpg', 'ใบเสร็จ 2.jpg', 'ใบเสร็จ 3.jpg'].map((n) => [n, readFileSync(path.join(srv.files, n)).toString('base64')])
    const d = await page.evaluateHandle((l) => { const d = new DataTransfer(); for (const [n, b] of l) d.items.add(new File([Uint8Array.from(atob(b), (c) => c.charCodeAt(0))], n, { type: 'image/jpeg' })); return d }, pics)
    await page.getByTestId('pics').dispatchEvent('drop', { dataTransfer: d }) }
  const pics = page.getByTestId('pics').locator('li'); await pics.nth(2).locator('img').waitFor(); await page.waitForTimeout(700)
  await dr('ขนาดหน้า').locator('select').selectOption('A4'); await dr('ทำ OCR').locator('input').check()
  await fig(page, 'images', { clip: dlg, pad: 6, kind: 'wide', items: [
    [db('เพิ่มรูป…'), 'เพิ่มรูป…', 'เลือกรูปได้หลายไฟล์ หรือลากไฟล์มาวางในหน้าต่างนี้', 'l'], [db('เรียงตามชื่อ'), 'เรียงตามชื่อ', 'กลับไปเรียงตามชื่อไฟล์ (2 มาก่อน 10)', 't'], [pics.nth(0).locator('img'), 'รูปแต่ละหน้า', 'ลากรูปเพื่อสลับลำดับ', 'l'],
    [db(/^เลื่อน ใบเสร็จ 1.jpg ไปหลัง/), 'ลูกศรซ้าย/ขวา', 'เลื่อนรูปมาก่อนหรือไปหลังทีละตำแหน่ง ตัวเลขคือลำดับหน้า', 'b'], [db('เอา ใบเสร็จ 3.jpg ออก'), 'กากบาท', 'เอารูปนี้ออก ไฟล์ในเครื่องไม่ถูกลบ', 't'],
    [dr('ชื่อเอกสาร'), 'ชื่อเอกสาร', 'เว้นว่างได้ โปรแกรมจะตั้งให้', 'l'], [dr('ขนาดหน้า'), 'ขนาดหน้า', 'ตามรูป = ไม่มีขอบขาว, A4/A5/Letter = วางรูปกลางกระดาษ', 'l'], [dr('เว้นขอบ'), 'เว้นขอบ', 'ใช้เมื่อเลือกขนาดกระดาษ', 'l'],
    [dr('ปรับหน้าเอียง'), 'ปรับหน้าเอียงให้ตรง', 'หมุนรูปที่ถ่ายเอียงเล็กน้อยให้ตรงทันที', 'r'], [dr('ทำ OCR'), 'ทำ OCR', 'ทำให้ค้นหาและคัดลอกข้อความได้ทันที', 'r'], [dr('ภาษา'), 'ภาษา', 'ภาษาของเอกสารที่จะอ่าน', 'r'], [db(/^สร้าง PDF/), 'สร้าง PDF', 'รวมทุกรูปเป็นเอกสารใหม่แล้วเปิดให้ทำงานต่อ', 'l'],
  ], ignore: [page.getByTestId('pics'), db('ปิด')] })
  await page.keyboard.press('Escape'); await dlg.waitFor({ state: 'detached' })
  await docs.getByRole('checkbox').nth(0).check(); await docs.getByRole('checkbox').nth(1).check()
  const selbar = page.locator('main .panel').first()
  await fig(page, 'home-select', { clip: [selbar, docs.locator('li').nth(1)], pad: 10, kind: 'wide', items: [
    [page.getByText('เลือก 2 ไฟล์'), 'จำนวนที่เลือก', 'บอกจำนวนไฟล์ที่ทำเครื่องหมายไว้', 't'],
    [page.getByLabel('ย้ายไปโปรเจกต์'), 'ย้ายไปโปรเจกต์…', 'เลือกโปรเจกต์ปลายทาง หรือ “ไม่มีโปรเจกต์” เพื่อนำออก', 't'],
    [page.locator('main').getByRole('button', { name: 'ลบ', exact: true }), 'ลบ', 'ลบเอกสารและประวัติออกจากโปรแกรม (มีการถามยืนยัน) ไฟล์ต้นฉบับในเครื่องไม่ถูกลบ', 't'],
  ], ignore: [docs] })
  const locked = readFileSync(path.join(srv.files, 'เอกสารลับ.pdf')).toString('base64')
  const dt = await page.evaluateHandle((b) => { const d = new DataTransfer(); d.items.add(new File([Uint8Array.from(atob(b), (c) => c.charCodeAt(0))], 'เอกสารลับ.pdf', { type: 'application/pdf' })); return d }, locked)
  await page.locator('main').dispatchEvent('drop', { dataTransfer: dt })
  await dlg.waitFor()
  await dlg.locator('input').fill('1234')
  await fig(page, 'password', { clip: dlg, pad: 6, items: [
    [dlg.locator('input'), 'รหัสผ่าน', 'พิมพ์รหัสผ่านของไฟล์ ตัวอักษรถูกซ่อน และโปรแกรมไม่เก็บรหัสไว้', 'l'],
    [db('ยกเลิก'), 'ยกเลิก', 'ไม่เปิดไฟล์นี้', 'b'], [db('เปิดไฟล์'), 'เปิดไฟล์', 'เปิดเอกสาร ถ้ารหัสผิดจะถามใหม่', 'b'], [db('ปิด'), 'ปิด', 'เหมือนยกเลิก (กด Esc ก็ได้)', 'r'],
  ] })
  await close()

  // ---------- editor
  await open(srv.memo)
  const mid = page.getByTestId('viewer')
  await fig(page, 'editor', { clip: { x: 0, y: 0, width: 1280, height: 800 }, kind: 'wide', items: [
    [head, 'แถบเครื่องมือบน', 'เปิด บันทึก ย้อนกลับ เครื่องมือหลัก และส่งออก', 'on'],
    [left, 'แถบซ้าย', 'ค้นหาข้อความ ภาพย่อหน้า สารบัญ และผลค้นหา', 'on'],
    [mid, 'พื้นที่เอกสาร', 'ดูและแก้เอกสารตรงนี้ เลื่อนด้วยล้อเมาส์ ซูมด้วย Ctrl + ล้อเมาส์', 'on'],
    [panel, 'แถบขวา', 'เครื่องมือ 10 แท็บ เช่น ข้อความ หน้า สแกน OCR ปิดทับ ลงนาม', 'on'],
    [status, 'แถบสถานะ', 'เลขหน้า ข้อมูลหน้า ความคืบหน้างาน และการซูม', 'on'],
  ] })
  const hb = (n) => head.getByRole('button', { name: n, exact: true })
  const sepEnd = await box(page, hb('เพิ่มข้อความ')), exp = await box(page, hb('ส่งออก'))
  await fig(page, 'toolbar-left', { clip: { x: 0, y: 0, width: sepEnd.x + sepEnd.width + 10, height: 48 }, kind: 'bar', items: [
    [hb('แถบซ้าย'), 'แถบซ้าย', 'ซ่อนหรือแสดงแถบซ้าย'], [hb('ไฟล์'), 'ไฟล์', 'กลับไปหน้าแรก งานที่ทำถูกเก็บไว้แล้ว'], [hb('เปิด (Ctrl+O)'), 'เปิด', 'เปิดไฟล์ PDF หรือรูปอื่น (Ctrl+O)'],
    [hb('บันทึก (Ctrl+S)'), 'บันทึก', 'เขียนลงไฟล์ในเครื่อง (Ctrl+S) ครั้งแรกจะถามที่เก็บ'], [hb('บันทึกเป็น…'), 'บันทึกเป็น…', 'บันทึกเป็นไฟล์ชื่อใหม่ (Ctrl+Shift+S)'],
    [hb('พิมพ์ (Ctrl+P)'), 'พิมพ์', 'พิมพ์ออกเครื่องพิมพ์ (Ctrl+P)'],
    [hb('ย้อนกลับ (Ctrl+Z)'), 'ย้อนกลับ', 'ยกเลิกการแก้ล่าสุด (Ctrl+Z) สีจาง = ไม่มีอะไรให้ย้อน'], [hb('ทำซ้ำ (Ctrl+Y)'), 'ทำซ้ำ', 'ทำสิ่งที่เพิ่งย้อนอีกครั้ง (Ctrl+Y)'], [hb('ประวัติเวอร์ชัน'), 'ประวัติเวอร์ชัน', 'ดูและกู้คืนเวอร์ชันเก่า'], [hb('เปรียบเทียบกับเอกสารอื่น'), 'เปรียบเทียบ', 'หาข้อความที่ต่างกันระหว่างเอกสารนี้กับอีกฉบับ'],
    [hb('เลือก'), 'เลือก', 'เลือกข้อความเพื่อคัดลอก หรือคลิกกล่องข้อความ/รูปที่เพิ่มไว้'], [hb('เลื่อนหน้า'), 'เลื่อนหน้า', 'ใช้มือจับลากหน้าเอกสาร'], [hb('แก้ข้อความเดิม'), 'แก้ข้อความเดิม', 'แก้ตัวอักษรที่มีอยู่ใน PDF'], [hb('เพิ่มข้อความ'), 'เพิ่มข้อความ', 'วางกล่องข้อความใหม่'],
  ] })
  await fig(page, 'toolbar-right', { clip: { x: exp.x - 250, y: 0, width: 1280 - exp.x + 250, height: 48 }, kind: 'bar', items: [
    [head.locator('span[title]'), 'ชื่อเอกสาร', 'ไฟล์ที่กำลังเปิดอยู่'], [hb('ส่งออก'), 'ส่งออก', 'สร้างไฟล์ PDF, PDF/A, PNG, JPG, TXT, Word หรือ Excel'], [hb('คุณสมบัติเอกสาร'), 'คุณสมบัติเอกสาร', 'ข้อมูลไฟล์ ฟอนต์ รูปภาพ และแก้ Metadata'], [hb('เต็มจอ'), 'เต็มจอ', 'เข้า/ออกโหมดเต็มจอ'],
    [hb('สลับธีม'), 'สลับธีม', 'หน้าจอสว่าง/มืด'], [hb('Language'), 'เปลี่ยนภาษา', 'ไทย/อังกฤษ'], [hb('ตั้งค่า'), 'ตั้งค่า', 'เปิดหน้าต่างตั้งค่า'], [hb('แถบขวา'), 'แถบขวา', 'ซ่อนหรือแสดงแถบเครื่องมือขวา'],
  ] })
  const st = (n) => status.getByRole('button', { name: n, exact: true })
  const sb = await status.boundingBox(), pageNo = status.locator('input'), role = status.getByRole('status')
  const kids = await status.evaluate((e) => [...e.children].map((c) => { const r = c.getBoundingClientRect(); return { x: r.x, y: r.y, width: r.width, height: r.height, text: c.textContent } }))
  await size(1024, 800); await page.waitForTimeout(500)
  await fig(page, 'status', { clip: status, kind: 'bar', items: [
    [pageNo, 'เลขหน้า', 'พิมพ์เลขแล้วกด Enter เพื่อไปหน้านั้น'],
    [status.locator(':scope > *').nth(kids.findIndex((k) => /MB|KB/.test(k.text))), 'ข้อมูลหน้า', 'ขนาดกระดาษ ชนิดหน้า (ข้อความ/สแกน) และขนาดไฟล์'],
    [role.locator('span').first(), 'การแก้ไขล่าสุด', 'ชื่อและเลขเวอร์ชันปัจจุบัน ขณะประมวลผลจะแสดงความคืบหน้าพร้อมปุ่ม “ยกเลิก”'],
    [st('พอดีหน้า'), 'พอดีหน้า', 'ย่อ/ขยายให้เห็นทั้งหน้า (Ctrl+0)'], [st('พอดีกว้าง'), 'พอดีกว้าง', 'ขยายเต็มความกว้าง อ่านง่าย'],
    [st('ซูมออก'), 'ซูมออก', 'Ctrl + −'], [status.locator('button[title="100%"]'), 'ระดับซูม', 'คลิกเพื่อกลับไป 100%'], [st('ซูมเข้า'), 'ซูมเข้า', 'Ctrl + +'],
  ] })
  await size(1280, 800)
  const lb = async (h) => ({ ...(await left.boundingBox()), height: h })
  await page.locator('[data-thumb="1"]').click(); await page.locator('[data-thumb="2"]').click({ modifiers: ['Control'] }); await page.waitForTimeout(900)
  await fig(page, 'left-pages', { clip: await lb(480), items: [
    [page.locator('#search'), 'ค้นหาข้อความ', 'พิมพ์แล้วกด Enter (Ctrl+F)', 'l'],
    [left.getByRole('tab', { name: 'หน้า' }), 'แท็บหน้า', 'ภาพย่อของทุกหน้า', 'l'], [left.getByRole('tab', { name: 'สารบัญ' }), 'แท็บสารบัญ', 'หัวข้อที่ฝังใน PDF คลิกเพื่อไปหน้านั้น', 'l'], [left.getByRole('tab', { name: 'ผลค้นหา' }), 'แท็บผลค้นหา', 'รายการที่ค้นพบ', 'r'],
    [page.locator('[data-thumb="1"]'), 'ภาพย่อหน้า', 'คลิก = ไปหน้านั้น • Ctrl+คลิก = เลือกหลายหน้า • Shift+คลิก = เลือกเป็นช่วง • ลาก = ย้ายลำดับหน้า พื้นสีเขียวอ่อนคือหน้าที่เลือก', 'r'],
  ], ignore: [page.getByTestId('thumbs')] })
  await left.getByRole('tab', { name: 'สารบัญ' }).click(); await left.getByText('1. รายละเอียดอุปกรณ์').waitFor()
  await fig(page, 'left-outline', { clip: await lb(260), items: [[left.getByText('1. รายละเอียดอุปกรณ์'), 'หัวข้อสารบัญ', 'คลิกเพื่อไปยังหน้าของหัวข้อนั้น', 'r']], ignore: [left] })
  await page.locator('#search').fill('อุปกรณ์'); await page.keyboard.press('Enter'); await left.getByText(/รายการ/).first().waitFor(); await page.waitForTimeout(900)
  const vb = await mid.boundingBox(), pg = await p1.boundingBox()
  await size(1280, 1000); await page.waitForTimeout(700)
  await fig(page, 'search', { clip: { x: 0, y: vb.y, width: 850, height: 620 }, kind: 'wide', items: [
    [page.locator('#search'), 'คำที่ค้นหา', 'Enter = ผลถัดไป • Shift+Enter = ผลก่อนหน้า', 'l'], [left.getByText(/\d+ รายการ/), 'จำนวนที่พบ', 'นับทั้งเอกสาร', 'r'],
    [left.locator('button.block').nth(1), 'ผลแต่ละรายการ', 'แสดงเลขหน้าและข้อความรอบ ๆ คลิกเพื่อไปที่จุดนั้น', 'r'],
    [p1.locator('div.pointer-events-none').first(), 'ตำแหน่งบนหน้า', 'สีส้มคือผลที่กำลังดู สีเหลืองคือผลอื่น', 'r'],
  ], ignore: [left] })
  await page.locator('#search').fill(''); await page.keyboard.press('Enter'); await left.getByRole('tab', { name: 'หน้า' }).click(); await page.locator('[data-thumb="1"]').click()
  await size(1280, 1000)

  // ---------- text
  await tab('ข้อความ'); await btn('เพิ่มข้อความ').last().click(); await row('ฟอนต์').locator('select').selectOption('Sarabun'); await page.waitForTimeout(300)
  const biu = [pb('Bold'), pb('Italic'), pb('Underline')], al = [pb('Align left'), pb('Align right')]
  await body.getByLabel('พื้นหลัง').first().check(); await body.getByLabel('เส้นขอบ').first().check()
  await fig(page, 'style', { clip: await part(null, body.getByLabel(/ความทึบ/)), items: [
    [pb('แก้ข้อความเดิม'), 'แก้ข้อความเดิม', 'สลับไปโหมดแก้ข้อความที่มีอยู่', 'l'], [pb('เพิ่มข้อความ'), 'เพิ่มข้อความ', 'สลับไปโหมดวางกล่องข้อความใหม่ (ปุ่มสีเขียว = ใช้อยู่)', 'r'],
    [presetSel, 'Preset', 'เลือกชุดรูปแบบที่บันทึกไว้', 'l'], [pb('บันทึกเป็น Preset'), 'บันทึกเป็น Preset', 'ตั้งชื่อและเก็บรูปแบบปัจจุบันไว้ใช้ครั้งต่อไป', 'r'],
    [row('ฟอนต์'), 'ฟอนต์', 'แยกกลุ่ม “รองรับภาษาไทย” และ “อื่น ๆ” ฟอนต์สีจางห้ามฝังในไฟล์ตามลิขสิทธิ์', 'l'], [row('ขนาด (pt)'), 'ขนาด (pt)', 'พิมพ์ตัวเลขหรือกดลูกศร ปรับทีละ 0.5', 'l'], [body.locator('label').filter({ hasText: /^สี$/ }), 'สี', 'คลิกแถบสีเพื่อเลือกสีตัวอักษร', 'l'],
    [biu, 'หนา / เอียง / ขีดเส้นใต้', 'กดเพื่อเปิด กดซ้ำเพื่อปิด', 'l'], [al, 'จัดแนว', 'ชิดซ้าย กึ่งกลาง ชิดขวา ภายในกล่อง', 'r'],
    [row('ระยะตัวอักษร'), 'ระยะตัวอักษร', 'เพิ่มหรือลดช่องไฟ', 'l'], [row('ระยะบรรทัด'), 'ระยะบรรทัด', '1 = ปกติ', 'l'],
    [body.getByLabel('พื้นหลัง').first().locator('xpath=../..'), 'พื้นหลัง', 'ทำเครื่องหมายแล้วเลือกสีพื้นกล่อง', 'l'], [body.getByLabel('เส้นขอบ').first().locator('xpath=../..'), 'เส้นขอบ', 'ทำเครื่องหมายแล้วเลือกสีเส้นรอบกล่อง', 'l'],
    [body.getByLabel(/ความทึบ/).locator('xpath=..'), 'ความทึบ %', '100 = ทึบ น้อยลง = จางลง', 'l'],
  ], ignore: [panel.getByRole('tablist')] })
  await fig(page, 'tabs', { clip: panel.getByRole('tablist'), kind: 'bar', items: [['ข้อความ', 'แก้และเพิ่มข้อความ ปรับฟอนต์'], ['รูปภาพ', 'โลโก้ ลายเซ็น ตราประทับ ลายน้ำ'], ['หน้า', 'หมุน ลบ ย้าย แทรก แบ่ง ปรับขนาด เลขหน้า'], ['Crop', 'ตัดขอบหน้า'], ['สแกน', 'แก้เอียง แก้มุมมอง ปรับภาพให้ชัด'], ['OCR', 'อ่านข้อความจากภาพ'], ['ขีดเขียน', 'ไฮไลต์ ปากกา รูปทรง ความเห็น'], ['ปิดทับ', 'ลบข้อมูลลับออกจากไฟล์ถาวร'], ['ฟอร์ม', 'กรอกแบบฟอร์ม PDF'], ['ลงนาม', 'ลายเซ็นดิจิทัล']].map(([n, d], i) => [panel.getByRole('tab', { name: n }), n, d, i < 5 ? 't' : 'b']) })
  await body.getByLabel('พื้นหลัง').first().uncheck(); await body.getByLabel('เส้นขอบ').first().uncheck()

  await pb('แก้ข้อความเดิม').click(); await page.waitForTimeout(300)
  await fig(page, 'normalize', { clip: await part(H('ปรับฟอนต์'), pb('นำไปใช้')), items: [
    [[presetSel, row('ระยะตัวอักษร')], 'รูปแบบที่ต้องการ', STY, 'l'], [row('เปลี่ยนขนาดด้วย'), 'เปลี่ยนขนาดด้วย', 'เอาออก = คงขนาดเดิมของแต่ละข้อความ', 'l'], [row('เปลี่ยนสีด้วย'), 'เปลี่ยนสีด้วย', 'เอาออก = คงสีเดิม', 'l'], [row('เปลี่ยนตัวหนา/เอียงด้วย'), 'เปลี่ยนตัวหนา/เอียงด้วย', 'เอาออก = หัวข้อที่หนายังหนาเหมือนเดิม', 'l'],
    [scope, 'ใช้กับ', S, 'l'], [pb('ดูตัวอย่าง'), 'ดูตัวอย่าง', PV, 'l'], [pb('นำไปใช้'), 'นำไปใช้', AP, 'r'],
  ] })
  const line = p1.getByRole('button', { name: /Purchase Order/ })
  await line.click(); await page.waitForTimeout(400)
  await fig(page, 'span', { clip: await part(H('ข้อความที่เลือก'), pb('ลบข้อความ')), items: [
    [body.getByText(/ฟอนต์เดิม/), 'ฟอนต์เดิม', 'ชื่อฟอนต์และขนาดที่อยู่ในไฟล์', 'l'], [body.locator('textarea'), 'ข้อความ', 'แก้ถ้อยคำที่นี่ก็ได้', 'l'], [[presetSel, row('ระยะตัวอักษร')], 'รูปแบบ', STY + ' เปลี่ยนเฉพาะค่าที่คุณแก้', 'l'],
    [[body.getByLabel('X', { exact: true }), body.getByLabel('Y', { exact: true })], 'เลื่อน X / Y', 'ขยับตำแหน่งเป็น pt (X บวก = ขวา, Y บวก = ลง)', 'r'], [pb('ดูตัวอย่าง'), 'ดูตัวอย่าง', PV, 'l'], [pb('นำไปใช้'), 'นำไปใช้', AP + ' ปุ่มใช้ได้เมื่อมีการแก้', 'r'], [pb('ลบข้อความ'), 'ลบข้อความ', 'ลบข้อความที่เลือก (Delete)', 'l'],
  ] })
  await line.dblclick(); const inp = page.getByRole('textbox', { name: 'แก้ไขข้อความ' }); await inp.fill('Purchase Order Number 2024-0200'); await page.waitForTimeout(300)
  const near = async (t, l, u, w, h) => { const b = await box(page, t); return { x: b.x - l, y: b.y - u, width: w, height: h } }
  const nx = p1.getByRole('button', { name: /กำหนดส่งมอบ/ })
  await fig(page, 'inline', { clip: await near(inp, 20, 50, 470, 130), kind: 'wide', items: [[inp, 'ช่องแก้ข้อความ', 'ดับเบิลคลิกข้อความแล้วพิมพ์แก้ได้เลย Enter = ตกลง, Esc = ยกเลิก', 'l'], [nx, 'กรอบเส้นประ', 'ข้อความแต่ละชิ้นที่แก้ได้ คลิกเพื่อเลือก, Shift/Ctrl+คลิก = เลือกหลายชิ้น หรือลากคลุม', 'l']], ignore: [p1] })
  await run(() => inp.press('Enter'))
  await btn('เพิ่มข้อความ').last().click()
  const q = await p1.boundingBox(), kx = q.width / 595, at = (x, y) => [q.x + x * kx, q.y + y * kx]
  await page.mouse.move(...at(60, 640)); await page.mouse.down(); await page.mouse.move(...at(290, 672), { steps: 5 }); await page.mouse.up()
  const ta = page.getByRole('textbox', { name: 'พิมพ์ข้อความ' }); await ta.fill('ตรวจสอบแล้ว ถูกต้อง'); await page.waitForTimeout(300)
  await fig(page, 'draw', { clip: await near(ta, 30, 60, 420, 150), kind: 'wide', items: [[ta, 'กล่องข้อความใหม่', 'ลากกรอบบนหน้าแล้วพิมพ์ กด Ctrl+Enter หรือคลิกที่อื่นเพื่อวาง, Esc = ยกเลิก', 'l']], ignore: [p1] })
  await run(() => ta.press('Control+Enter'))
  await page.getByTestId('object-stage').waitFor(); await page.waitForTimeout(500)
  const ob = { x: at(60, 640)[0], y: at(60, 640)[1], width: 230 * kx, height: 32 * kx }, dot = (x, y) => ({ x: x - 8, y: y - 8, width: 16, height: 16 })
  await fig(page, 'object', { clip: { x: ob.x - 40, y: ob.y - 80, width: ob.width + 120, height: 170 }, kind: 'wide', items: [
    [dot(ob.x + ob.width / 2, ob.y - 50), 'จุดหมุน', 'ลากเพื่อหมุน จะหยุดตรงทุก 45° ให้เอง', 'r'], [dot(ob.x, ob.y), 'จุดมุม', 'ลากเพื่อย่อ/ขยายกล่อง', 'l'], [dot(ob.x + ob.width, ob.y + ob.height / 2), 'จุดข้าง', 'ลากเพื่อปรับความกว้าง', 'r'], [{ x: ob.x + 24, y: ob.y + 10, width: ob.width - 48, height: ob.height - 20 }, 'ตัวกล่อง', 'ลากเพื่อย้าย ดับเบิลคลิกเพื่อแก้ข้อความในแถบขวา', 'b'],
  ], ignore: [p1] })
  const acts = (what) => [[pb('Copy'), 'คัดลอก', `คัดลอก${what} (Ctrl+C)`, 'b'], [pb('Paste'), 'วาง', 'วางในหน้าที่กำลังดู (Ctrl+V) ใช้วางซ้ำในหน้าอื่นได้', 'b'], [pb('Front'), 'นำไปไว้หน้าสุด', 'ให้อยู่เหนือวัตถุอื่น', 'b'], [pb('Back'), 'นำไปไว้หลังสุด', 'ให้อยู่ใต้วัตถุอื่น', 'b'], [pb('Delete'), 'ลบ', `ลบ${what} (Delete)`, 'b']]
  await fig(page, 'object-panel', { clip: await part(H('กล่องข้อความ'), pb('Copy')), items: [
    [body.locator('#object-text'), 'ข้อความ', 'แก้คำ ขึ้นบรรทัดใหม่ได้ด้วย Enter', 'l'], [[presetSel, body.getByLabel(/ความทึบ/)], 'รูปแบบ', 'เหมือนหัวข้อ “รูปแบบตัวอักษร” ทุกปุ่ม', 'l'], [pb('ดูตัวอย่าง'), 'ดูตัวอย่าง', PV, 'l'], [pb('นำไปใช้'), 'นำไปใช้', 'ต้องกดหลังแก้ข้อความหรือรูปแบบ', 'r'], ...acts('กล่องที่เลือก'),
  ] })

  // ---------- image
  await tab('รูปภาพ')
  await run(async () => { const c = page.waitForEvent('filechooser'); await pb('เพิ่มรูปภาพ').click(); await (await c).setFiles(path.join(srv.files, 'ตราประทับ.png')) })
  await page.getByTestId('object-stage').waitFor()
  await fig(page, 'image-panel', { clip: await part(pb('เพิ่มรูปภาพ'), pb('Copy')), items: [
    [pb('เพิ่มรูปภาพ'), 'เพิ่มรูปภาพ', 'เลือกไฟล์ JPG, PNG, BMP หรือ WEBP วางกลางหน้า', 'l'], [body.getByLabel(/ความทึบ/).locator('xpath=..'), 'ความทึบ %', 'ลดลงเพื่อให้รูปจาง เห็นตัวหนังสือด้านหลัง', 'l'], [row('หมุน (°)'), 'หมุน (°)', 'ใส่มุมที่แน่นอน', 'l'],
    [[body.getByLabel('ซ้าย').locator('xpath=..'), body.getByLabel('ล่าง').locator('xpath=..')], 'Crop รูป (%)', 'ตัดขอบรูปแต่ละด้านเป็นเปอร์เซ็นต์', 'l'], [pb('ดูตัวอย่าง'), 'ดูตัวอย่าง', PV, 'l'], [pb('นำไปใช้'), 'นำไปใช้', AP, 'r'], ...acts('รูปที่เลือก'),
  ] })
  // put the stamp beside the signature with real mouse moves
  await body.locator('input[type=number]').first().fill('-8'); await run(() => pb('นำไปใช้').click())
  const c1 = at(297, 421); await page.mouse.move(...c1); await run(async () => { await page.mouse.down(); await page.mouse.move(c1[0] + 20, c1[1] + 20, { steps: 4 }); await page.mouse.move(...at(430, 640), { steps: 8 }); await page.mouse.up() })
  await fig(page, 'image-page', { clip: { x: at(20, 0)[0], y: at(0, 525)[1], width: 555 * kx, height: 210 * kx }, kind: 'wide', items: [[{ x: at(306, 0)[0], y: at(0, 562)[1], width: 248 * kx, height: 156 * kx }, 'รูปที่เลือก', 'ลากเพื่อย้าย จุดมุมใช้ย่อ/ขยายโดยคงสัดส่วน จุดบนใช้หมุน', 'l']], ignore: [p1] })
  await page.keyboard.press('Escape')
  await body.locator('summary').click(); await page.waitForTimeout(300)
  await body.getByLabel('ข้อความ').fill('สำเนา')
  const wm = body.locator('details')
  await fig(page, 'watermark', { clip: await part(wm, pb('ลบลายน้ำทั้งหมด')), items: [
    [body.locator('summary'), 'ลายน้ำข้อความ', 'คลิกเพื่อกางหรือพับส่วนนี้', 'l'], [row('ข้อความ'), 'ข้อความ', 'คำที่จะพาดบนหน้า เช่น สำเนา, ร่าง, CONFIDENTIAL', 'l'], [row('มุม (°)'), 'มุม (°)', '−45 = เฉียงขึ้น, 0 = แนวนอน', 'l'], [[wm.locator('select').first(), wm.getByLabel(/ความทึบ/)], 'รูปแบบ', 'ฟอนต์ ขนาด สี และความทึบ (แนะนำ 20–40%)', 'l'],
    [wm.locator('fieldset'), 'ใช้กับ', S, 'l'], [pb('ดูตัวอย่าง'), 'ดูตัวอย่าง', PV, 'l'], [pb('นำไปใช้'), 'นำไปใช้', AP, 'r'], [pb('ลบลายน้ำทั้งหมด'), 'ลบลายน้ำทั้งหมด', 'ลบลายน้ำที่ใส่ด้วยโปรแกรมนี้ทุกหน้า', 'l'],
  ] })
  await wm.getByRole('button', { name: 'ดูตัวอย่าง' }).click(); await page.getByTestId('preview').waitFor(); await page.waitForTimeout(600)
  await size(1280, 800); await st('พอดีหน้า').click(); await page.waitForTimeout(900);
  await fig(page, 'watermark-result', { clip: p1, kind: 'wide', items: [], ignore: [p1] })
  await page.getByRole('button', { name: 'ปิดตัวอย่าง' }).click(); await size(1280, 1000)

  await st('พอดีกว้าง').click()

  // ---------- pages
  await tab(/^หน้า$/); await page.waitForTimeout(300)
  const nums = body.locator('input[type=number]')
  await fig(page, 'pages', { clip: await part(scope, pb(/เลขหน้า \/ Header/, false)), items: [
    [scope, 'ใช้กับ', S, 'l'], [pb('หมุนซ้าย'), 'หมุนซ้าย', 'หมุนหน้า 90° ทวนเข็ม', 'l'], [pb('หมุนขวา'), 'หมุนขวา', 'หมุนหน้า 90° ตามเข็ม', 'r'], [pb('ทำสำเนา'), 'ทำสำเนา', 'เพิ่มสำเนาของหน้าที่เลือก', 'l'], [pb('ลบหน้า'), 'ลบหน้า', 'ลบหน้าที่เลือก (Ctrl+Z คืนได้)', 'r'], [pb('แยกเป็นไฟล์ใหม่'), 'แยกเป็นไฟล์ใหม่', 'สร้างเอกสารใหม่จากหน้าที่เลือก ดูได้ที่หน้าแรก ไฟล์เดิมไม่เปลี่ยน', 'l'], [pb('แบ่งเอกสาร…'), 'แบ่งเอกสาร…', 'แบ่งทั้งไฟล์เป็นหลายไฟล์', 'r'],
    [nums.first(), 'ไปไว้ก่อนหน้า', 'เลขหน้าปลายทางของการย้าย ใส่จำนวนหน้า+1 เพื่อย้ายไปท้ายสุด', 'l'], [pb('ย้าย'), 'ย้าย', 'ย้ายหน้าที่เลือกไปยังตำแหน่งนั้น', 'r'],
    [pb('หน้าว่าง'), 'หน้าว่าง', 'แทรกหน้าเปล่าต่อจากหน้าที่กำลังดู', 'l'], [pb('แทรก PDF'), 'แทรก PDF', 'รวมไฟล์ PDF อื่นต่อจากหน้าที่กำลังดู', 'r'], [pb('แทรกรูปภาพเป็นหน้า…'), 'แทรกรูปภาพเป็นหน้า…', 'เพิ่มรูป JPG/PNG เป็นหน้าใหม่ต่อจากหน้าที่กำลังดู', 'l'], [pb('แทนที่หน้าปัจจุบันจาก PDF…'), 'แทนที่หน้าปัจจุบัน', 'เลือกไฟล์ PDF แล้วระบุเลขหน้าที่จะนำมาแทน', 'l'],
    [row(/^ขนาด/), 'ขนาด', 'A4, A3, A5, Letter, Legal หรือ Custom (กำหนดเอง)', 'l'], [row('แนว'), 'แนว', 'ตามเดิม แนวตั้ง หรือแนวนอน', 'l'], [row('ย่อ/ขยายเนื้อหา'), 'ย่อ/ขยายเนื้อหาให้พอดี', 'เอาออก = เปลี่ยนเฉพาะขนาดกระดาษ', 'l'], [pb('ดูตัวอย่าง'), 'ดูตัวอย่าง', PV, 'l'], [pb('นำไปใช้'), 'นำไปใช้', 'ปรับขนาดหน้าที่เลือก', 'r'],
    [pb(/เลขหน้า \/ Header/, false), 'เลขหน้า / Header / Footer…', 'เปิดหน้าต่างใส่เลขหน้าและหัว/ท้ายกระดาษ', 'l'],
  ] })
  await scope.getByLabel('เลือกหน้า').check(); await scope.locator('input.field').fill('1-3, 5'); await page.waitForTimeout(200)
  await fig(page, 'scope', { clip: await part(scope, scope), items: [[scope.locator('label').nth(0), 'หน้านี้', 'เฉพาะหน้าที่กำลังดู', 't'], [scope.locator('label').nth(1), 'ทุกหน้า', 'ทั้งเอกสาร', 't'], [scope.locator('label').nth(2), 'เลือกหน้า', 'ระบุเอง ถ้าเลือกภาพย่อไว้ด้วย Ctrl/Shift เลขหน้าจะเติมให้', 't'], [scope.locator('input.field'), 'ช่วงหน้า', 'เช่น 1-3, 5 คือหน้า 1, 2, 3 และ 5 ถ้าพิมพ์ผิดปุ่มจะกดไม่ได้', 'l']] })
  await pb('แบ่งเอกสาร…').click(); await dlg.waitFor(); await dlg.getByText('ตามช่วงหน้า').click(); await dlg.locator('textarea').fill('1-3\n4, 5')
  await fig(page, 'split', { clip: dlg, pad: 6, items: [[dr('ทุก ๆ'), 'ทุก ๆ … หน้า', 'เช่น 1 = แยกหน้าละไฟล์, 2 = ไฟล์ละสองหน้า', 'l'], [dr('ตามช่วงหน้า'), 'ตามช่วงหน้า', 'กำหนดเองว่าไฟล์ไหนมีหน้าใด', 'l'], [dlg.locator('textarea'), 'ช่วงหน้า', 'หนึ่งบรรทัด = หนึ่งไฟล์ ตัวอย่างนี้ได้ 2 ไฟล์', 'l'], [db('แบ่ง'), 'แบ่ง', 'สร้างเอกสารใหม่ในหน้าแรก ไฟล์เดิมไม่เปลี่ยน', 'l'], [db('ปิด'), 'ปิด', 'ปิดโดยไม่ทำอะไร', 'r']] })
  await close()
  await pb(/เลขหน้า \/ Header/, false).click(); await dlg.waitFor()
  const dsty = [dlg.locator('select').nth(1), dr('ระยะตัวอักษร')], dscope = dlg.locator('fieldset').filter({ hasText: 'ใช้กับ' })
  await fig(page, 'pagenum', { clip: dlg, pad: 6, items: [
    [db('เลขหน้า'), 'แท็บเลขหน้า', 'ใส่เลขหน้าอัตโนมัติ', 'l'], [db('Header / Footer'), 'แท็บ Header / Footer', 'ใส่ข้อความหัวและท้ายกระดาษ', 'r'], [dr('รูปแบบ'), 'รูปแบบ', 'เช่น {n} / {total} จะได้ 1 / 5 หรือพิมพ์ หน้า {n}', 'l'], [dr('ตำแหน่ง'), 'ตำแหน่ง', 'top = บน, bottom = ล่าง, left/center/right = ซ้าย/กลาง/ขวา', 'l'], [dr('เริ่มที่'), 'เริ่มที่', 'เลขของหน้าแรกที่ใส่', 'l'], [dr('ระยะขอบ'), 'ระยะขอบ (pt)', 'ห่างจากขอบกระดาษ (72 pt = 1 นิ้ว)', 'l'],
    [dsty, 'รูปแบบตัวอักษร', STY, 'l'], [dscope, 'ใช้กับ', S, 'l'], [db('นำไปใช้'), 'นำไปใช้', AP, 'l'], [db('ลบที่เคยใส่ไว้'), 'ลบที่เคยใส่ไว้', 'ลบเลขหน้าที่ใส่ด้วยโปรแกรมนี้', 'l'], [db('ปิด'), 'ปิด', 'ปิดหน้าต่าง', 'r'],
  ] })
  await db('Header / Footer').click()
  await dlg.getByLabel('header left').fill('บริษัท ตัวอย่าง จำกัด'); await dlg.getByLabel('header right').fill('{date_th}'); await dlg.getByLabel('footer center').fill('หน้า {n} จาก {total}')
  await fig(page, 'header', { clip: [dlg, dlg], pad: 6, items: [
    [[dlg.getByLabel('header left'), dlg.getByLabel('header right')], 'Header', 'ข้อความหัวกระดาษ ช่องซ้าย กลาง ขวา เว้นว่างช่องที่ไม่ใช้', 'l'], [[dlg.getByLabel('footer left'), dlg.getByLabel('footer right')], 'Footer', 'ข้อความท้ายกระดาษ ซ้าย กลาง ขวา', 'l'], [dlg.getByText(/ใช้ตัวแปร/), 'ตัวแปร', 'พิมพ์ลงในช่องได้ โปรแกรมจะแทนค่าให้แต่ละหน้า ดูตารางด้านล่าง', 'l'],
    [[dr('ระยะขอบ'), dscope], 'ตั้งค่าเหมือนแท็บเลขหน้า', 'ระยะขอบ รูปแบบตัวอักษร และหน้าที่จะใส่', 'l'], [[db('นำไปใช้'), db('ลบที่เคยใส่ไว้')], 'นำไปใช้ / ลบที่เคยใส่ไว้', 'ใส่ หรือลบหัว/ท้ายกระดาษที่ใส่ด้วยโปรแกรมนี้', 'l'],
  ], ignore: [[db('เลขหน้า'), db('Header / Footer')], db('ปิด')] })
  await dlg.locator('select').nth(1).selectOption('Sarabun'); await run(() => db('นำไปใช้').click())
  await dlg.waitFor({ state: 'detached' })

  // ---------- crop
  await tab('Crop'); await page.waitForTimeout(400)
  for (const [l, v] of [['บน', 40], ['ล่าง', 90], ['ซ้าย', 35], ['ขวา', 35]]) await body.getByLabel(l, { exact: true }).last().fill(String(v))
  await fig(page, 'crop', { clip: await part(body.getByLabel('บน', { exact: true }).locator('xpath=..'), pb('คืนค่า Crop เดิม')), items: [
    [[body.getByLabel('บน', { exact: true }), body.getByLabel('ขวา', { exact: true })], 'บน / ล่าง / ซ้าย / ขวา', 'ระยะที่จะตัดออกแต่ละด้าน (pt)', 'l'], [row('ตามขนาด'), 'ตามขนาด', 'ตั้งกรอบตามกระดาษมาตรฐาน กึ่งกลางหน้า', 'l'], [row('Custom กว้าง×สูง'), 'Custom กว้าง×สูง', 'ขนาดที่ใช้เมื่อเลือก Custom ในช่อง “ตามขนาด”', 'l'], [scope, 'ใช้กับ', S, 'l'],
    [body.locator('label').filter({ hasText: 'ปรับกรอบหน้า' }), 'ปรับกรอบหน้า', 'ซ่อนส่วนนอกกรอบ คืนค่าได้ เนื้อหายังอยู่ในไฟล์', 'l'], [body.locator('label').filter({ hasText: 'ตัดถาวร' }), 'ตัดถาวร', 'ลบเนื้อหานอกกรอบออกจากไฟล์จริง ใช้เมื่อต้องการปิดข้อมูล', 'l'],
    [pb('ดูตัวอย่าง').first(), 'ดูตัวอย่าง', PV, 'l'], [pb('นำไปใช้').first(), 'นำไปใช้', AP, 'r'], [pb('ล้างกรอบ'), 'ล้างกรอบ', 'ยกเลิกกรอบที่กำลังวาด', 'l'], [pb('คืนค่า Crop เดิม'), 'คืนค่า Crop เดิม', 'นำส่วนที่ซ่อนด้วย “ปรับกรอบหน้า” กลับมา', 'r'],
  ] })
  await fig(page, 'autocrop', { clip: await part(H('Auto Crop'), pb('นำไปใช้').last()), items: [
    [row('ตัดออก'), 'ตัดออก', 'ขอบขาว ขอบดำ (จากเครื่องสแกน) หรือทั้งสองอย่าง', 'l'], [row('เว้นขอบ (pt)'), 'เว้นขอบ (pt)', 'เหลือที่ว่างรอบเนื้อหาเท่านี้', 'l'], [row('ทุกหน้าขนาดเท่ากัน'), 'ทุกหน้าขนาดเท่ากัน', 'ใช้กรอบเดียวกันทุกหน้า เหมาะกับหนังสือ', 'l'], [pb('ดูตัวอย่าง').last(), 'ดูตัวอย่าง', PV, 'l'], [pb('นำไปใช้').last(), 'นำไปใช้', 'หาขอบและตัดให้อัตโนมัติ ใช้ “ใช้กับ” และ “วิธี Crop” จากด้านบน', 'r'],
  ] })
  await size(1280, 800); await st('พอดีหน้า').click(); await page.waitForTimeout(900);
  const cp = await p1.boundingBox(), ck = cp.width / 595, frame = { x: cp.x + 35 * ck, y: cp.y + 40 * ck, width: 525 * ck, height: (842 - 130) * ck }
  await fig(page, 'crop-page', { clip: { x: cp.x - 10, y: cp.y - 10, width: cp.width + 20, height: cp.height + 20 }, items: [[frame, 'กรอบสีส้ม', 'ส่วนที่จะเก็บไว้ ลากจุดเพื่อปรับ หรือลากกลางกรอบเพื่อย้าย', 'l'], [{ x: cp.x + 4, y: cp.y + cp.height - 60 * ck, width: cp.width - 8, height: 50 * ck }, 'พื้นที่สีเข้ม', 'ส่วนที่จะถูกตัดออก', 'l']], ignore: [p1] })
  await pb('ล้างกรอบ').click()

  // ---------- properties, export, history
  await size(1280, 1000)
  await hb('คุณสมบัติเอกสาร').click(); await dlg.getByText('รุ่น PDF').waitFor()
  await dr('ชื่อเรื่อง').locator('input').fill('ขออนุมัติจัดซื้ออุปกรณ์สำนักงาน'); await dr('ผู้เขียน').locator('input').fill('ฝ่ายธุรการ')
  const tb = dlg.locator('table')
  await fig(page, 'props', { clip: dlg, pad: 6, kind: 'wide', items: [
    [[dr('ชื่อเรื่อง'), dr('คำสำคัญ')], 'Metadata', 'ชื่อเรื่อง ผู้เขียน หัวเรื่อง คำสำคัญ ที่ฝังในไฟล์', 'l'], [db('บันทึก Metadata'), 'บันทึก Metadata', 'บันทึกค่าที่แก้ ลบข้อความในช่องได้ถ้าไม่ต้องการเปิดเผย', 'l'], [dlg.locator('dl'), 'ข้อมูลไฟล์', 'รุ่น PDF จำนวนหน้า ขนาด โปรแกรมที่สร้าง และสถานะรหัสผ่าน', 'r'], [tb.nth(0), 'ตารางฟอนต์', 'ฟอนต์ที่ใช้ และฝังในไฟล์หรือไม่ “ไม่ฝัง” อาจแสดงผิดในเครื่องอื่น', 'l'], [tb.nth(1), 'ตารางรูปภาพ', 'ขนาดและความละเอียด (DPI) ของรูปแต่ละหน้า', 'l'], [db('ปิด'), 'ปิด', 'ปิดหน้าต่าง', 'r'],
  ] })
  await close()
  await hb('ส่งออก').click(); await dlg.waitFor()
  const goExp = db('ส่งออก')
  await fig(page, 'export', { clip: dlg, pad: 6, items: [[dr('รูปแบบ'), 'รูปแบบ', 'ชนิดไฟล์ที่ต้องการ ดูตารางด้านล่าง', 'l'], [dr('บีบอัด'), 'บีบอัด', 'ลดขนาดไฟล์โดยลดความละเอียดรูป', 'l'], [dr('ตั้งรหัสผ่าน'), 'ตั้งรหัสผ่าน', 'ไม่บังคับ ผู้เปิดไฟล์ต้องใส่รหัสนี้ (AES-256) โปรแกรมกู้รหัสให้ไม่ได้', 'l'], [dscope, 'ใช้กับ', S, 'l'], [goExp, 'ส่งออก', 'สร้างไฟล์แล้วถามที่เก็บ', 'l'], [db('ปิด'), 'ปิด', 'ปิดหน้าต่าง', 'r']] })
  await dr('รูปแบบ').locator('select').selectOption('jpg')
  await fig(page, 'export-image', { clip: dlg, pad: 6, items: [[dr('DPI'), 'DPI', '150 = ดูบนจอ, 300 = พิมพ์ทั่วไป, 600 = คมสุดแต่ไฟล์ใหญ่ (มีเฉพาะรูปแบบภาพ)', 'l'], [dlg.getByLabel('คุณภาพ').locator('xpath=..'), 'คุณภาพ', 'คุณภาพ JPG มาก = ชัดและไฟล์ใหญ่ (มีเฉพาะ JPG และ PDF แบบภาพ)', 'l']], ignore: [dlg] })
  await close()
  await hb('ส่งออก').click(); await dlg.waitFor(); await dr('รูปแบบ').locator('select').selectOption('xlsx')
  await fig(page, 'export-xlsx', { clip: dlg, pad: 6, items: [[dr('รูปแบบ'), 'รูปแบบ', 'เลือก Excel (XLSX) เฉพาะตาราง', 'l'], [dr('รวมตารางที่ไม่มีเส้น'), 'รวมตารางที่ไม่มีเส้น', 'แบ่งช่องจากแนวข้อความ เอาออกถ้าได้ตารางที่ไม่ต้องการ', 'l'], [dlg.locator('fieldset'), 'ใช้กับ', S, 'l'], [db('ส่งออก'), 'ส่งออก', 'สร้างไฟล์ แล้วเลือกที่เก็บ', 'l']], ignore: [db('ปิด')] })
  await close()
  await hb('ประวัติเวอร์ชัน').click(); await dlg.waitFor(); await dlg.locator('li').nth(1).waitFor(); await dlg.locator('li button').first().click(); await page.waitForTimeout(1200)
  await fig(page, 'history', { clip: dlg, pad: 6, kind: 'wide', items: [[dlg.locator('li').nth(1).locator('button').first(), 'รายการเวอร์ชัน', 'หมายเลข สิ่งที่ทำ เวลา และขนาด คลิกเพื่อดูภาพหน้าแรก', 'l'], [dlg.getByText('ปัจจุบัน', { exact: true }), 'ปัจจุบัน', 'เวอร์ชันที่ใช้อยู่ (พื้นสีเขียวอ่อน)', 'r'], [db('เทียบกับปัจจุบัน').nth(1), 'เทียบกับปัจจุบัน', 'ดูข้อความที่ต่างจากเวอร์ชันที่ใช้อยู่', 't'], [db('กู้คืน').nth(1), 'กู้คืน', 'กลับไปใช้เวอร์ชันนั้น เวอร์ชันอื่นยังอยู่ครบ', 'r'], [dlg.locator('img'), 'ภาพตัวอย่าง', 'หน้าแรกของเวอร์ชันที่คลิก', 'r'], [db('ปิด'), 'ปิด', 'ปิดหน้าต่าง', 't']], ignore: [dlg.locator('ul')] })
  await close()

  // ---------- scan
  await size(1280, 1500)
  await open(srv.photo); await tab('สแกน'); await pb('หาขอบเอกสาร').click(); await page.getByTestId('corner-stage').waitFor(); await size(1280, 800); await st('พอดีหน้า').click(); await page.waitForTimeout(900);
  const ph = await p1.boundingBox()
  const cn = await page.evaluate(async ([rid]) => (await fetch(rid, { headers: { 'x-pms-client': 'web' } })).json(), [await page.evaluate(() => document.querySelector('[data-thumb] img').src.replace(/\/pages\/.*/, '/pages/1/corners'))])
  const pk = ph.width / 500, cd = cn.corners.map(([x, y]) => dot(ph.x + x * pk, ph.y + y * pk))
  await fig(page, 'perspective', { clip: { x: ph.x - 10, y: ph.y - 10, width: ph.width + 20, height: ph.height + 20 }, items: [[cd[0], 'จุดมุมทั้งสี่', 'โปรแกรมหาให้อัตโนมัติ ถ้าไม่ตรงให้ลากไปวางที่มุมกระดาษ', 'l'], [cd[2], 'กรอบสีส้ม', 'พื้นที่ที่จะยืดให้เป็นหน้าตรง', 'r']], ignore: [p1] })
  await size(1280, 1500); await page.waitForTimeout(400)
  await fig(page, 'perspective-panel', { clip: await part(H('แก้มุมมอง'), pb('ยกเลิก')), items: [[row('ขนาดผลลัพธ์'), 'ขนาดผลลัพธ์', 'Auto = ตามสัดส่วนกระดาษ หรือบังคับ A4 / Letter', 'l'], [pb('ดูตัวอย่าง').nth(1), 'ดูตัวอย่าง', PV, 'l'], [pb('นำไปใช้').nth(1), 'นำไปใช้', 'ปรับหน้านี้ให้ตรง', 'r'], [pb('ยกเลิก'), 'ยกเลิก', 'ออกโดยไม่เปลี่ยน', 'l']] })
  await size(1280, 800); await pb('ดูตัวอย่าง').nth(1).click(); await page.getByTestId('preview').waitFor(); await page.waitForTimeout(700)
  await fig(page, 'perspective-result', { clip: { x: ph.x - 10, y: ph.y - 10, width: ph.width + 20, height: ph.height + 20 }, items: [], ignore: [p1, page.getByText('กำลังดูตัวอย่าง').locator('xpath=..')] })
  await page.getByRole('button', { name: 'ปิดตัวอย่าง' }).click()

  await open(srv.scan); await size(1280, 1500); await tab('สแกน'); await page.waitForTimeout(600)
  const f0 = body.locator('fieldset').first(), f1 = body.locator('fieldset').last(), slider = (n) => body.getByLabel(n, { exact: true }).first().locator('xpath=..')
  await fig(page, 'deskew', { clip: await part(H('ปรับความเอียง'), pb('หาขอบเอกสาร')), items: [
    [slider('หมุน (องศา)'), 'หมุน (องศา)', 'เลื่อนเพื่อหมุนทีละน้อย −15 ถึง 15°', 'l'], [body.getByLabel('องศา', { exact: true }), 'ช่ององศา', 'พิมพ์มุมเอง', 'l'], [pb('ตรวจมุม'), 'ตรวจมุม', 'วัดความเอียงของหน้านี้แล้วใส่ค่าให้', 'r'], [f0, 'ใช้กับ', S, 'l'], [pb('ดูตัวอย่าง').first(), 'ดูตัวอย่าง', PV, 'l'], [pb('นำไปใช้').first(), 'นำไปใช้', 'หมุนตามองศาที่ตั้ง', 'r'], [pb('Auto Deskew แต่ละหน้า'), 'Auto Deskew แต่ละหน้า', 'แก้เอียงอัตโนมัติ วัดแยกแต่ละหน้า (แนะนำ)', 'l'], [pb('หาขอบเอกสาร'), 'หาขอบเอกสาร', 'เริ่มแก้มุมมองภาพถ่ายที่เบี้ยว', 'l'],
  ] })
  const pre = ['ทำความสะอาดเอกสาร', 'ภาพถ่ายเอกสาร', 'ฟื้นฟูตัวอักษรจาง', 'ขาวดำคมชัด']
  await fig(page, 'enhance-1', { clip: await part(H('ปรับปรุงภาพ'), slider('ฟื้นฟูภาพ')), items: [
    [pb(pre[0]), pre[0], 'ใช้กับสแกนทั่วไป: ลบขอบดำ เงา จุด และทำพื้นขาว', 'l'], [pb(pre[1]), pre[1], 'ถ่ายจากมือถือ: เน้นลบเงาและ Noise', 'r'], [pb(pre[2]), pre[2], 'ตัวหนังสือจาง อ่านยาก', 'l'], [pb(pre[3]), pre[3], 'เหลือแค่ขาวกับดำ ไฟล์เล็ก เหมาะกับเอกสารตัวอักษรล้วน', 'r'],
    ...[['ความสว่าง', 'ลบ = มืดลง บวก = สว่างขึ้น'], ['คอนทราสต์', 'ความต่างระหว่างส่วนมืดกับสว่าง'], ['คอนทราสต์อัตโนมัติ', 'ให้โปรแกรมปรับตามภาพ'], ['ความคม', 'เพิ่มความคมทั้งภาพ'], ['เพิ่มความคมตัวอักษร', 'เน้นเฉพาะเส้นตัวอักษร'], ['ลด Noise', 'ลดเม็ดหยาบจากการสแกนหรือถ่าย'], ['ลบจุดรบกวน', 'ลบจุดเล็ก ๆ ค่าสูงอาจลบจุดทศนิยม'], ['ลบเงา', 'ทำแสงให้เสมอกันทั้งหน้า'], ['ลบพื้นหลัง', 'ลดลายหรือสีพื้นกระดาษ'], ['ทำพื้นขาว', 'ทำกระดาษเหลืองหรือเทาให้ขาว'], ['ฟื้นฟูภาพ', 'เพิ่มความเข้มเส้นที่จาง']].map(([n, d]) => [slider(n), n, d, 'l']),
  ] })
  await fig(page, 'enhance-2', { clip: await part(row('ลบขอบดำ'), pb('รีเซ็ตค่า')), items: [
    [row('ลบขอบดำ'), 'ลบขอบดำ', 'ลบแถบดำรอบหน้าที่เกิดจากฝาสแกนเปิด', 'l'], [row('โหมดสี'), 'โหมดสี', 'ตามเดิม, ขาวเทา, ขาวดำ (มีช่อง “จุดตัด”) หรือขาวดำปรับตามแสง (มีช่อง “ความเข้มเส้น”)', 'l'], [row('เพิ่มความละเอียด'), 'เพิ่มความละเอียด', 'ขยายภาพ 1.5–3 เท่า ช่วยให้ OCR ตัวเล็กดีขึ้น', 'l'], [row('แปลงหน้าที่ไม่ใช่สแกน'), 'แปลงหน้าที่ไม่ใช่สแกนเป็นภาพ', 'ปกติไม่ต้องเลือก ถ้าเลือก หน้าข้อความจะกลายเป็นภาพและแก้คำไม่ได้', 'l'], [f1, 'ใช้กับ', S, 'l'], [pb('ดูตัวอย่าง').last(), 'ดูตัวอย่าง', PV, 'l'], [pb('นำไปใช้').last(), 'นำไปใช้', AP, 'r'], [pb('รีเซ็ตค่า'), 'รีเซ็ตค่า', 'ตั้งทุกค่ากลับเป็นศูนย์', 'l'],
  ] })
  await run(() => pb('Auto Deskew แต่ละหน้า').click())
  await pb(pre[0]).click(); await size(1280, 800); await st('พอดีหน้า').click(); await page.waitForTimeout(900);
  await pb('ดูตัวอย่าง').last().click(); const pv = page.getByTestId('preview'); await pv.waitFor(); await page.waitForTimeout(900)
  const pvb = await pv.boundingBox(); await page.mouse.move(pvb.x + 5, pvb.y + 200); await page.mouse.down(); await page.mouse.move(pvb.x + pvb.width / 2, pvb.y + 200, { steps: 6 }); await page.mouse.up()
  const bar = page.getByText('กำลังดูตัวอย่าง').locator('xpath=..'), ln = pv.locator('div.bg-orange-500')
  await fig(page, 'preview', { clip: { x: vb.x, y: vb.y, width: vb.width, height: vb.height }, kind: 'wide', items: [
    [pv.getByText('ก่อน', { exact: true }), 'ก่อน', 'ด้านซ้ายคือภาพเดิม', 'l'], [ln.locator('span'), 'เส้นเทียบ', 'กดบนหน้าแล้วลากซ้าย/ขวาเพื่อเทียบก่อนกับหลัง', 'l'], [pv.getByText(/ตัวอย่างหลังปรับ/), 'หลังปรับ', 'ด้านขวาคือผลที่จะได้', 'r'], [bar.getByRole('button', { name: 'ปิดตัวอย่าง' }), 'ปิดตัวอย่าง', 'ไม่เปลี่ยนอะไร (Esc)', 'l'], [bar.getByRole('button', { name: 'นำไปใช้' }), 'นำไปใช้', 'ทำจริงตามตัวอย่างนี้', 'r'],
  ], ignore: [p1] })
  await run(() => bar.getByRole('button', { name: 'นำไปใช้' }).click())

  // ---------- OCR
  await size(1280, 1000); await tab('OCR'); await page.waitForTimeout(300)
  await fig(page, 'ocr-run', { clip: await part(row(/^ภาษา/), pb('สร้าง Searchable PDF')), items: [
    [row(/^ภาษา/), 'ภาษา', 'เลือกให้ตรงกับเอกสาร ถ้ามีภาษาเดียวให้เลือกภาษาเดียวจะแม่นขึ้น', 'l'], [row('DPI'), 'DPI', '300 เหมาะกับงานทั่วไป ตัวเล็กมากใช้ 400–600 (ช้ากว่า)', 'l'], [row('รูปแบบหน้า'), 'รูปแบบหน้า', 'คอลัมน์เดียว/ตาราง, หลายคอลัมน์, ก้อนเดียว หรือข้อความกระจาย', 'l'], [row('ปรับพื้นหลังก่อนอ่าน'), 'ปรับพื้นหลังก่อนอ่าน', 'ทำภาพให้สะอาดเฉพาะตอนอ่าน ภาพในเอกสารไม่เปลี่ยน', 'l'], [row('บังคับ OCR'), 'บังคับ OCR แม้มีข้อความแล้ว', 'ใช้เมื่อข้อความเดิมในไฟล์เพี้ยนหรือคัดลอกไม่ได้', 'l'], [body.locator('fieldset').first(), 'ใช้กับ', S, 'l'], [pb('เริ่ม OCR'), 'เริ่ม OCR', 'อ่านข้อความเพื่อตรวจและแก้ก่อน เอกสารยังไม่เปลี่ยน', 'l'], [pb('สร้าง Searchable PDF'), 'สร้าง Searchable PDF', 'วางข้อความที่อ่านได้ไว้ใต้ภาพ ให้ค้นหาและคัดลอกได้ หน้าตาเหมือนเดิม', 'l'],
  ] })
  await pb('เริ่ม OCR').click()
  await status.getByRole('button', { name: 'ยกเลิก' }).waitFor({ timeout: 5000 }).then(() => fig(page, 'progress', { clip: { x: 300, y: 1000 - sb.height, width: 640, height: sb.height }, kind: 'bar', items: [[status.locator('progress'), 'ความคืบหน้า', 'ทำงานอื่นในโปรแกรมต่อได้ระหว่างรอ'], [status.getByRole('button', { name: 'ยกเลิก' }), 'ยกเลิก', 'หยุดงานที่กำลังทำ']] }), () => console.log('  progress: too fast'))
  await page.getByTestId('ocr-lines').waitFor({ timeout: 90000 }); await page.waitForTimeout(500)
  const ocrLines = page.getByTestId('ocr-lines').locator('button')
  console.log((await ocrLines.allTextContents()).join(' | '))
  await ocrLines.nth(2).click(); await size(1280, 1500); await page.waitForTimeout(500)
  await fig(page, 'ocr-result', { clip: await part(H('ผล OCR'), pb('ส่งออก Word/Excel/TXT')), items: [
    [H('ผล OCR').locator('span'), 'ความมั่นใจเฉลี่ย', 'เขียว ≥ 85, ส้ม 70–84, แดง < 70', 'r'], [body.getByLabel('แก้ข้อความ OCR'), 'แก้ข้อความ OCR', 'แก้คำของบรรทัดที่เลือกให้ถูก', 'l'], [pb('บันทึกคำแก้ไข'), 'บันทึกคำแก้ไข', 'บรรทัดที่แก้แล้วจะแสดง ✓ สีน้ำเงิน', 'l'], [ocrLines.nth(2), 'รายการบรรทัด', 'คลิกเพื่อเลือกและเลื่อนไปยังตำแหน่งบนหน้า ตัวเลขคือความมั่นใจ', 'l'], [pb('คัดลอกข้อความ'), 'คัดลอกข้อความ', 'คัดลอกทั้งหน้าไปวางในโปรแกรมอื่น', 'l'], [pb('ส่งออก Word/Excel/TXT'), 'ส่งออก Word/Excel/TXT', 'เปิดหน้าต่างส่งออก', 'r'],
  ], ignore: [page.getByTestId('ocr-lines')] })
  const rs = body.locator('select').filter({ hasText: 'Preset' }), secs = pb('นำไปใช้')
  await fig(page, 'ocr-replace', { clip: await part(H('แทนที่ข้อความ'), secs.last()), items: [
    [[H('แทนที่ข้อความ').locator('xpath=following-sibling::div[1]'), row('ระยะตัวอักษร')], 'รูปแบบ', STY, 'l'], [row('ขนาดอัตโนมัติ'), 'ขนาดอัตโนมัติให้เท่าของเดิม', 'ใช้ขนาดตามตัวหนังสือในภาพแทนขนาดที่ตั้ง', 'l'], [slider('ข้ามบรรทัดที่มั่นใจต่ำกว่า %'), 'ข้ามบรรทัดที่มั่นใจต่ำกว่า %', 'บรรทัดที่ไม่แน่ใจจะคงภาพเดิมไว้', 'l'], [pb('ดูตัวอย่าง').first(), 'เฉพาะบรรทัดที่เลือก: ดูตัวอย่าง', 'แสดงเมื่อเลือกบรรทัดอยู่', 'l'], [secs.first(), 'เฉพาะบรรทัดที่เลือก: นำไปใช้', 'แทนที่บรรทัดเดียว', 'r'], [pb('ดูตัวอย่าง').last(), 'ทั้งหน้า: ดูตัวอย่าง', PV, 'l'], [secs.last(), 'ทั้งหน้า: นำไปใช้', 'ลบหมึกเดิมแล้วพิมพ์ใหม่ทุกบรรทัดที่ผ่านเกณฑ์', 'r'],
  ] })
  await size(1280, 800); await page.waitForTimeout(900); await st('พอดีกว้าง').click(); await page.locator('[data-thumb="1"]').click(); await page.waitForTimeout(900)
  const ov = p1.locator('button[title*="%"]')
  await ocrLines.nth(1).click(); await mid.evaluate((e) => { e.scrollTop = 0 }); await page.waitForTimeout(500)
  await fig(page, 'ocr-page', { clip: { x: vb.x, y: vb.y, width: vb.width - 12, height: 560 }, kind: 'wide', items: [[ov.nth(1), 'บรรทัดที่เลือก', 'กรอบหนา ตรงกับรายการในแถบขวา', 'l'], [ov.nth(0), 'กรอบแต่ละบรรทัด', 'สีบอกความมั่นใจ เขียว = ดี ส้ม/แดง = ควรตรวจ น้ำเงิน = แก้แล้ว คลิกเพื่อเลือก', 'r']], ignore: [p1] })
  await st('พอดีหน้า').click()
  await run(() => pb('สร้าง Searchable PDF').click())

  // ---------- batch, settings
  await hb('ไฟล์').click(); await btn('งาน Batch').click(); await dlg.waitFor(); await size(1280, 1000); await page.waitForTimeout(500)
  await db('เลือกทั้งหมด').click(); if (!/[34] ไฟล์/.test(await dlg.textContent())) await db('เลือกทั้งหมด').click()
  for (const n of ['Auto Deskew', 'Auto Crop', 'ปรับปรุงภาพสแกน', 'OCR → Searchable PDF']) await dlg.locator('label').filter({ hasText: n }).first().click()
  await db('…').click(); await page.waitForTimeout(300)
  const dl = (n) => dlg.locator('label').filter({ hasText: n }).first(), blk = (n) => dl(n).locator('xpath=..')
  await fig(page, 'batch', { clip: dlg, pad: 6, kind: 'wide', items: [
    [db('งานใหม่'), 'งานใหม่', 'ตั้งค่างานชุดใหม่', 'l'], [db(/คิวและประวัติ/, false), 'คิวและประวัติ', 'ดูงานที่กำลังทำและที่ทำเสร็จ', 't'], [db('เพิ่มไฟล์…'), 'เพิ่มไฟล์…', 'นำไฟล์จากเครื่องเข้ามา', 'l'], [db('เลือกทั้งหมด'), 'เลือกทั้งหมด', 'เลือก/ไม่เลือกทุกไฟล์', 't'], [dlg.locator('ul'), 'รายการไฟล์', 'ทำเครื่องหมายไฟล์ที่จะทำ', 'l'],
    [dl('Auto Deskew'), 'Auto Deskew', 'แก้หน้าเอียง', 'r'], [blk('Auto Crop'), 'Auto Crop', 'ตัดขอบ กำหนดระยะเว้นขอบได้', 'r'], [blk('ปรับปรุงภาพสแกน'), 'ปรับปรุงภาพสแกน', 'เลือกชุดค่า เช่น document cleanup = ทำความสะอาดเอกสาร', 'r'], [blk('OCR → Searchable PDF'), 'OCR → Searchable PDF', 'ทำให้ค้นหาข้อความได้ เลือกภาษา', 'r'], [dl('ปรับฟอนต์ให้เหมือนกัน'), 'ปรับฟอนต์ให้เหมือนกัน', 'เปลี่ยนฟอนต์ทุกหน้า', 'r'],
    [[dr('รูปแบบ').last(), dr('บีบอัด')], 'ผลลัพธ์', 'รูปแบบไฟล์และการบีบอัด เหมือนหน้าต่างส่งออก', 'r'], [dlg.getByText('โฟลเดอร์', { exact: true }).locator('xpath=..'), 'โฟลเดอร์', 'กด … เพื่อเลือกที่เก็บ ไม่เลือก = กดดาวน์โหลดจากคิวภายหลัง', 'r'], [db(/เริ่มประมวลผล/, false), 'เริ่มประมวลผล', 'เริ่มงานตามลำดับจากบนลงล่าง', 'r'], [db('ปิด'), 'ปิด', 'ปิดได้ระหว่างงานทำอยู่', 't'],
  ] })
  await close(); await btn('งาน Batch').click(); await dlg.waitFor(); await page.waitForTimeout(500)
  for (const n of ['รายงานประจำเดือน', 'สแกน-ใบสั่งซื้อ']) await dlg.locator('ul label').filter({ hasText: n }).first().click()
  await dl('Auto Deskew').click(); await db(/เริ่มประมวลผล/, false).click()
  const jobs = dlg.getByTestId('jobs'); await jobs.locator('li').nth(1).waitFor()
  await page.waitForFunction(() => !/รอคิว|กำลังทำ/.test(document.querySelector('[data-testid=jobs]').textContent), null, { timeout: 90000 }); await page.waitForTimeout(400)
  await fig(page, 'batch-jobs', { clip: dlg, pad: 6, kind: 'wide', items: [[dlg.locator('progress').first(), 'ความคืบหน้ารวม', 'ระหว่างทำจะมีปุ่ม “ยกเลิกทั้งหมด” ทางขวา', 'l'], [jobs.locator('li').first(), 'รายการงาน', 'สถานะ: รอคิว กำลังทำ สำเร็จ ล้มเหลว ยกเลิก ถ้าล้มเหลวจะบอกสาเหตุ', 'l'], [jobs.getByRole('button', { name: 'ดาวน์โหลด' }).first(), 'ปุ่มของงาน', 'สำเร็จ = ดาวน์โหลด, ล้มเหลว = ลองใหม่, กำลังทำ = ยกเลิก', 'r'], [db('ล้างประวัติงานที่จบแล้ว'), 'ล้างประวัติงานที่จบแล้ว', 'เอารายการที่จบแล้วออกจากคิว', 'l']], ignore: [jobs, [db('งานใหม่'), db(/คิวและประวัติ/, false)], db('ปิด')] })
  await close()
  await page.evaluate(async () => { await fetch('/api/presets', { method: 'POST', headers: { 'content-type': 'application/json', 'x-pms-client': 'web' }, body: JSON.stringify({ name: 'หนังสือราชการ 16', style: { family: 'TH Sarabun New', size: 16 } }) }) })
  await page.reload(); await btn('ตั้งค่า').click(); await dlg.waitFor(); await page.waitForTimeout(400)
  await fig(page, 'settings', { clip: dlg, pad: 6, items: [[dr('ธีม'), 'ธีม', 'สว่างหรือมืด', 'l'], [dr('ภาษา'), 'ภาษา', 'ภาษาของเมนู', 'l'], [dr(/^OCR/), 'OCR', 'ภาษาที่อ่านได้ในเครื่องนี้', 'l'], [dlg.getByText('หนังสือราชการ 16').locator('xpath=..'), 'Preset ฟอนต์', 'รูปแบบที่บันทึกไว้ กดถังขยะเพื่อลบ', 'l'], [db('เพิ่มฟอนต์ TTF/OTF…'), 'เพิ่มฟอนต์ TTF/OTF…', 'นำไฟล์ฟอนต์มาใช้ในโปรแกรม', 'l'], [db('เกี่ยวกับโปรแกรม'), 'เกี่ยวกับโปรแกรม', 'เวอร์ชัน ลิขสิทธิ์ ซอร์สโค้ด และสัญญาอนุญาต', 'l'], [db('ปิด'), 'ปิด', 'ค่าถูกบันทึกทันทีที่เปลี่ยน', 'r'], [db('ข้อมูลที่โปรแกรมเก็บไว้', false), 'ข้อมูลที่โปรแกรมเก็บไว้', 'ดูและล้างข้อมูลในเครื่อง ดูบท “ความปลอดภัยของข้อมูล”', 'l']] })
  const dataBtn = db('ข้อมูลที่โปรแกรมเก็บไว้', false)
  await dataBtn.click(); await dlg.getByText('เวอร์ชันเก่าของทุกเอกสาร').waitFor(); await page.waitForTimeout(400)
  await dr('เวอร์ชันเก่าของทุกเอกสาร').locator('input').check()
  await page.evaluate(() => { for (const e of document.querySelectorAll('[role=dialog] *')) if (!e.children.length && /[A-Z]:\\/.test(e.textContent)) e.textContent = e.textContent.replace(/[A-Z]:\\.*/, '%LOCALAPPDATA%\\PDF Master Studio') })
  await fig(page, 'data', { clip: dlg, pad: 6, kind: 'wide', items: [
    [dr('เวอร์ชันเก่าของทุกเอกสาร'), 'เวอร์ชันเก่า', 'เก็บเฉพาะเวอร์ชันล่าสุดของแต่ละเอกสาร หลังลบจะย้อนกลับไม่ได้', 'l'], [dr('ไฟล์ส่งออกและไฟล์แนบชั่วคราว'), 'ไฟล์ส่งออกชั่วคราว', 'สำเนาในโปรแกรม ไฟล์ที่คุณบันทึกไว้เองไม่หาย', 'r'],
    [dr('ไฟล์สำรองก่อนบันทึกทับ'), 'ไฟล์สำรอง', 'สำเนาของไฟล์เดิมที่เก็บไว้ก่อนบันทึกทับ', 'l'], [dr('บันทึกการทำงานของโปรแกรม'), 'บันทึกการทำงาน', 'ใช้หาสาเหตุเมื่อมีปัญหา', 'r'],
    [dr('เอกสารทั้งหมดในโปรแกรม'), 'เอกสารทั้งหมด', 'ล้างคลังให้ว่าง <b>งานที่ยังไม่ได้บันทึกเป็นไฟล์จะหาย</b>', 'l'], [db('ลบสิ่งที่เลือก'), 'ลบสิ่งที่เลือก', 'ถามยืนยันก่อนลบ กู้คืนไม่ได้', 'r'],
  ], ignore: [db('ปิด')] })
  await close()

  // ---------- scanner, print, marks, redaction, forms, signing
  await btn('สแกนจากเครื่อง').click(); await dr('แหล่งกระดาษ').waitFor()
  await fig(page, 'scanner', { clip: dlg, pad: 6, items: [
    [dr('เครื่องสแกน'), 'เครื่องสแกน', 'เลือกเครื่อง ปุ่มลูกศรวนใช้ค้นหาใหม่หลังเปิดเครื่องหรือเสียบสาย', 'l'], [dr('แหล่งกระดาษ'), 'แหล่งกระดาษ', 'แผ่นกระจก (ทีละแผ่น) ถาดป้อน (หลายแผ่น) หรือถาดป้อนสองหน้า แสดงเท่าที่เครื่องมี', 'l'], [dr('สี'), 'สี', 'สี ขาวเทา หรือขาวดำ (ไฟล์เล็กที่สุด)', 'l'],
    [dr('ความละเอียด'), 'ความละเอียด', '300 DPI เหมาะกับ OCR', 'l'], [dr('กระดาษ').last(), 'กระดาษ', 'ขนาดที่จะสแกน', 'l'], [db('เริ่มสแกน'), 'เริ่มสแกน', 'ระหว่างสแกนปุ่มนี้ใช้หยุดหลังแผ่นปัจจุบัน', 'l'],
  ], ignore: [db('ปิด')] })
  await close()
  const load = (name) => page.evaluate(async (p) => (await (await fetch('/api/desktop/open', { method: 'POST', headers: { 'content-type': 'application/json', 'x-pms-client': 'web' }, body: JSON.stringify({ path: p }) })).json()).id, path.join(srv.files, name))
  const op = (id, o, params) => page.evaluate(async ([id, op, params]) => { const r = await fetch(`/api/documents/${id}/operations`, { method: 'POST', headers: { 'content-type': 'application/json', 'x-pms-client': 'web' }, body: JSON.stringify({ op, params }) }); if (!r.ok) throw new Error(await r.text()) }, [id, o, params])
  const app = await load('ใบสมัครงาน.pdf'), formId = await load('แบบฟอร์มขอลา.pdf')
  await size(1280, 900); await open(app)
  await hb('พิมพ์ (Ctrl+P)').click(); await dlg.waitFor()
  await fig(page, 'print', { clip: dlg, pad: 6, items: [
    [dlg.locator('fieldset').first(), 'ใช้กับ', 'ทุกหน้า หน้านี้ หรือช่วงหน้า เช่น 1-3, 5', 'l'], [dlg.locator('fieldset').nth(1), 'ขนาด', 'พอดีกระดาษ = ไม่ถูกตัดขอบ, ขนาดจริง = ใช้กับแบบฟอร์มที่ต้องตรงมาตราส่วน', 'l'], [dr('พิมพ์ไฮไลต์'), 'พิมพ์ไฮไลต์และความเห็นด้วย', 'เอาออกเพื่อพิมพ์เฉพาะตัวเอกสาร', 'l'], [db('เลือกเครื่องพิมพ์…'), 'เลือกเครื่องพิมพ์…', 'เปิดหน้าต่างของ Windows เพื่อเลือกเครื่อง จำนวนชุด สี และพิมพ์สองหน้า', 'l'],
  ], ignore: [db('ปิด')] })
  await close()
  const ax = [['highlight', { rects: [[60, 154, 250, 180]] }], ['ink', { strokes: [[[70, 340], [90, 326], [112, 344], [134, 326], [156, 342], [180, 328]]], color: '#e53935', width: 2.5 }], ['arrow', { start: [430, 330], end: [330, 262], color: '#e53935', width: 2.5 }], ['note', { start: [440, 318], text: 'ขอเอกสารยืนยันวันเริ่มงานเพิ่ม' }]]
  for (const [kind, p] of ax) await op(app, 'annotate', { page: 1, kind, ...p })
  await open(app); await tab('ขีดเขียน'); await st('พอดีกว้าง').click(); await page.waitForTimeout(900)
  const ab = await p1.boundingBox(), ak = ab.width / 595, ar = (x0, y0, x1, y1) => ({ x: ab.x + x0 * ak, y: ab.y + y0 * ak, width: (x1 - x0) * ak, height: (y1 - y0) * ak })
  await fig(page, 'annot-page', { clip: ar(20, 40, 560, 370), kind: 'wide', items: [[ar(60, 154, 250, 180), 'ไฮไลต์', 'ลากผ่านข้อความ', 'l'], [ar(66, 322, 184, 348), 'ปากกา', 'กดค้างแล้วเขียน', 'l'], [ar(326, 258, 434, 334), 'ลูกศร', 'ลากจากต้นไปปลาย', 't'], [ar(440, 318, 460, 338), 'ความเห็น', 'คลิกไอคอนเพื่ออ่านหรือแก้', 'r']], ignore: [p1] })
  const annots = page.getByTestId('annots'); await annots.locator('button').last().click(); await size(1280, 1100); await page.waitForTimeout(500)
  const kn = (a) => a.map((n) => pb(n, true).first())
  await fig(page, 'annot-panel', { clip: await part(pb('เลือก').first(), pb('ลบทั้งหมดในหน้าที่เลือก')), items: [
    [pb('เลือก').first(), 'เลือก', 'คลิกรายการบนหน้าเพื่ออ่าน แก้ หรือลบ', 'l'], [kn(['ไฮไลต์', 'ขีดเส้นใต้', 'ขีดฆ่า']), 'ไฮไลต์ / ขีดเส้นใต้ / ขีดฆ่า', 'ลากผ่านข้อความ ใช้กับหน้าที่มีตัวหนังสือจริง', 't'], [pb('ปากกา').first(), 'ปากกา', 'เขียนด้วยเมาส์หรือปากกา บันทึกเองเมื่อหยุดเขียน', 'r'], [pb('ความเห็น').first(), 'ความเห็น', 'คลิกตำแหน่งบนหน้าแล้วพิมพ์', 'l'], [kn(['สี่เหลี่ยม', 'วงกลม', 'เส้นตรง', 'ลูกศร']), 'รูปทรง', 'ลากบนหน้าเพื่อวาด เลือกสี ความหนา และความทึบได้หลังกดเครื่องมือ', 'r'],
    [body.getByLabel('สีของรายการ'), 'สี', 'เปลี่ยนสีรายการที่เลือก', 'r'], [body.getByLabel('ข้อความความเห็น'), 'ข้อความ', 'อ่านหรือแก้ความเห็น ไฮไลต์ก็ใส่ข้อความได้', 'l'], [body.getByRole('button', { name: 'ลบ', exact: true }), 'ลบ', 'ลบรายการนี้', 'l'], [pb('บันทึกความเห็น'), 'บันทึกความเห็น', 'เก็บข้อความที่แก้', 'r'],
    [annots, 'รายการทั้งหมด', 'คลิกเพื่อไปยังจุดนั้น', 'l'], [scope, 'ใช้กับ', S, 'l'], [pb('ลบทั้งหมดในหน้าที่เลือก'), 'ลบทั้งหมด', 'ลบทุกรายการในหน้าที่เลือก กด Ctrl+Z ย้อนได้', 'l'],
  ], ignore: [panel.getByRole('tablist')] })
  await op(app, 'clear_annotations', {}); await size(1280, 1250); await open(app); await tab('ปิดทับ')
  await row('เบอร์โทรศัพท์').locator('input').check(); await pb('ค้นหา').click(); await page.getByTestId('redactions').waitFor(); await page.waitForTimeout(500)
  await fig(page, 'redact-panel', { clip: await part(H('ค้นหาข้อมูลลับ'), pb('ดูข้อมูลทั้งหมดที่โปรแกรมเก็บ…')), items: [
    [[row('เลขบัตรประชาชน'), row('เลขบัตร 16')], 'ชนิดข้อมูล', 'ให้โปรแกรมช่วยหาเลขบัตรประชาชน เบอร์โทร อีเมล เลขบัตร 16 หลัก', 'l'], [row('คำอื่น ๆ'), 'คำอื่น ๆ', 'พิมพ์ชื่อหรือคำที่ต้องการหา', 'l'], [scope, 'ใช้กับ', S, 'l'], [pb('ค้นหา'), 'ค้นหา', 'สร้างกรอบให้ตรวจ ยังไม่ลบข้อมูล', 'l'],
    [page.getByTestId('redactions'), 'กรอบที่จะปิดทับ', 'คลิกเพื่อดูตำแหน่ง ถังขยะ = เอากรอบนั้นออก', 'l'], [pb('เอากรอบออกทั้งหมด'), 'เอากรอบออกทั้งหมด', 'เริ่มเลือกใหม่', 'l'], [row('สีที่ปิดทับ'), 'สีที่ปิดทับ', 'ดำ ขาว หรือเทา', 'l'], [pb('ดูตัวอย่าง'), 'ดูตัวอย่าง', PV, 'l'], [pb('ปิดทับถาวร'), 'ปิดทับถาวร', 'ลบข้อมูลใต้กรอบออกจากเอกสารจริง', 'r'],
    [pb('ลบประวัติเก่าของเอกสารนี้'), 'ลบประวัติเก่า', 'ลบเวอร์ชันก่อนปิดทับและไฟล์สำรองออกจากโปรแกรม ใช้ได้หลังปิดทับแล้ว', 'l'], [pb('ดูข้อมูลทั้งหมดที่โปรแกรมเก็บ…'), 'ดูข้อมูลทั้งหมด', 'เปิดหน้าต่างล้างข้อมูล', 'l'],
  ] })
  await size(1280, 800); await st('พอดีกว้าง').click(); await page.waitForTimeout(900)
  const rclip = async () => { const b = await p1.boundingBox(), z = b.width / 595; return { x: b.x + 40 * z, y: b.y + 50 * z, width: 500 * z, height: 270 * z } }
  const boxes = page.getByTestId('redact-layer').locator('div')
  await fig(page, 'redact-before', { clip: await rclip(), items: [], ignore: [p1] })
  await run(() => pb('ปิดทับถาวร').click()); await page.waitForTimeout(600)
  await fig(page, 'redact-after', { clip: await rclip(), items: [], ignore: [p1] })
  await size(1280, 1000); await open(formId); await tab('ฟอร์ม'); await body.getByTestId('fields').waitFor()
  const fl = page.getByTestId('form-layer'); await fl.getByLabel('ชื่อ-นามสกุล').fill('สมชาย ตัวอย่างดี'); await fl.getByLabel('จำนวนวันลา').fill('2'); await fl.getByLabel('เหตุผลการลา').fill('ไปทำธุระส่วนตัวที่ต่างจังหวัด'); await fl.getByLabel('มอบหมายงานแล้ว').check()
  await fig(page, 'form-page', { clip: ar(20, 40, 560, 380), kind: 'wide', items: [[fl.getByLabel('ชื่อ-นามสกุล'), 'ช่องข้อความ', 'คลิกแล้วพิมพ์ ช่องที่กรอกได้เป็นสีฟ้า', 'r'], [fl.getByLabel('หน่วยงาน'), 'ช่องตัวเลือก', 'เลือกจากรายการ', 'r'], [fl.getByLabel('มอบหมายงานแล้ว'), 'ช่องติ๊ก', 'คลิกเพื่อเลือก', 'l']], ignore: [p1] })
  await fig(page, 'form-panel', { clip: await part(pb('บันทึกค่าที่กรอก', false), pb('รวมแบบฟอร์มเข้ากับหน้า')), items: [
    [pb('บันทึกค่าที่กรอก', false), 'บันทึกค่าที่กรอก', 'ต้องกดก่อนบันทึกไฟล์หรือพิมพ์ ตัวเลขคือจำนวนช่องที่ยังไม่บันทึก', 'l'], [pb('ยกเลิกค่าที่ยังไม่บันทึก'), 'ยกเลิกค่าที่ยังไม่บันทึก', 'กลับเป็นค่าเดิม', 'l'], [body.getByTestId('fields'), 'รายการช่อง', 'กรอกจากตรงนี้ก็ได้ คลิกชื่อช่องเพื่อไปที่ช่องนั้นบนหน้า', 'l'], [pb('รวมแบบฟอร์มเข้ากับหน้า'), 'รวมแบบฟอร์มเข้ากับหน้า', 'ผู้รับจะแก้คำตอบไม่ได้อีก', 'l'],
  ], ignore: [body.getByTestId('fields')] })
  await run(() => pb('บันทึกค่าที่กรอก', false).click())
  await tab('ลงนาม'); await size(1280, 1350); await page.waitForTimeout(700)
  { const c = page.waitForEvent('filechooser'); await pb('เลือกไฟล์ .pfx หรือ .p12…').click(); await (await c).setFiles(path.join(srv.files, 'ใบรับรอง-สมชาย.p12')) }
  await body.getByLabel('รหัสผ่านใบรับรอง').fill('manual-demo'); await pb('ตรวจใบรับรอง').click(); await body.getByTestId('cert').waitFor()
  const sg = await p1.boundingBox(), sk = sg.width / 595; await page.mouse.move(sg.x + 300 * sk, sg.y + 420 * sk); await page.mouse.down(); await page.mouse.move(sg.x + 520 * sk, sg.y + 480 * sk, { steps: 5 }); await page.mouse.up()
  await row('เหตุผล').locator('input').fill('อนุมัติ'); await body.locator('summary').click(); await page.waitForTimeout(300)
  await fig(page, 'sign-panel', { clip: await part(H('1. ใบรับรองของคุณ'), pb('ลงลายเซ็นและบันทึกไฟล์')), items: [
    [pb('ใบรับรอง-สมชาย.p12'), 'ไฟล์ใบรับรอง', 'เลือกไฟล์ .pfx หรือ .p12 ของคุณ', 'l'], [row('รหัสผ่าน').first(), 'รหัสผ่าน', 'รหัสของไฟล์ใบรับรอง โปรแกรมไม่เก็บไว้', 'l'], [pb('ตรวจใบรับรอง'), 'ตรวจใบรับรอง', 'แสดงชื่อเจ้าของและวันหมดอายุ', 'l'], [row('แสดงลายเซ็นบนหน้าเอกสาร'), 'แสดงลายเซ็นบนหน้า', 'ทำเครื่องหมาย แล้วลากกรอบบนหน้าตรงที่จะวาง เอาออก = ลงนามแบบไม่มีภาพ', 'l'], [row('ใส่ชื่อและเวลา'), 'ใส่ชื่อและเวลา', 'พิมพ์ชื่อผู้ลงนามและวันเวลาในกรอบ', 'l'], [pb('ใส่รูปลายเซ็น…'), 'ใส่รูปลายเซ็น…', 'เพิ่มภาพลายมือชื่อ', 'l'],
    [[row('เหตุผล'), row('สถานที่')], 'เหตุผล / สถานที่', 'ไม่บังคับ', 'l'], [pb('ลงลายเซ็นและบันทึกไฟล์'), 'ลงลายเซ็นและบันทึกไฟล์', 'สร้างไฟล์ใหม่ที่ลงนามแล้ว ไฟล์เดิมไม่เปลี่ยน', 'l'],
  ] })
  await fig(page, 'sign-new', { clip: await part(body.locator('summary'), pb('สร้างและบันทึกไฟล์ใบรับรอง')), items: [[[row('ชื่อ-นามสกุล'), row('หน่วยงาน')], 'ชื่อและหน่วยงาน', 'ข้อมูลที่ผู้รับจะเห็นในลายเซ็น', 'l'], [row('ตั้งรหัสผ่าน'), 'ตั้งรหัสผ่าน', '8 ตัวขึ้นไป ถ้าลืมต้องสร้างใหม่', 'l'], [pb('สร้างและบันทึกไฟล์ใบรับรอง'), 'สร้างและบันทึก', 'เก็บไฟล์และรหัสไว้เป็นความลับ ใครมีทั้งสองอย่างจะลงนามแทนคุณได้', 'l']], ignore: [body.locator('summary')] })
  const signed = page.waitForResponse((r) => /\/files\/.*\/save/.test(r.url())); await pb('ลงลายเซ็นและบันทึกไฟล์').click(); const sr = await (await signed).json()
  await size(1280, 900); await open(await load(path.basename(sr.path))); await tab('ลงนาม'); const sig = body.getByTestId('signature').first(); await sig.waitFor()
  await fig(page, 'sign-check', { clip: sig, pad: 8, items: [[sig.locator('p').nth(0), 'สถานะเอกสาร', 'เขียว = ไม่ถูกแก้หลังลงนาม แดง = ลายเซ็นใช้ไม่ได้', 'l'], [sig.locator('p').nth(1), 'สถานะผู้ลงนาม', 'สีส้มแปลว่าเครื่องนี้ไม่รู้จักผู้ออกใบรับรอง', 'l']] })
  await load('สัญญาจ้าง ฉบับร่าง.pdf'); await load('สัญญาจ้าง ฉบับแก้ไข.pdf')
  await size(1280, 800); await page.goto(srv.url); await docs.locator('li').nth(1).waitFor(); await docs.getByRole('checkbox').nth(0).check(); await docs.getByRole('checkbox').nth(1).check(); await btn('เปรียบเทียบ').click(); await dlg.waitFor(); await dlg.locator('option:checked', { hasText: 'ฉบับร่าง' }).waitFor({ state: 'attached' })
  await fig(page, 'compare-pick', { clip: dlg, pad: 6, items: [[dr('ฉบับเดิม').first(), 'ฉบับเดิม', 'เอกสารที่ใช้เป็นหลัก', 'l'], [dr('ฉบับใหม่').first(), 'ฉบับใหม่', 'เอกสารที่ต้องการดูว่าเปลี่ยนตรงไหน', 'l'], [db('เปิดไฟล์สำหรับ ฉบับใหม่'), 'ปุ่มโฟลเดอร์', 'เปิดไฟล์ PDF อื่นที่ยังไม่อยู่ในคลัง', 'r'], [db('เปรียบเทียบ'), 'เปรียบเทียบ', 'เริ่มเทียบ', 'l']], ignore: [db('ปิด')] })
  await db('เปรียบเทียบ').click(); const diffs = page.getByTestId('diffs').locator('li'); await diffs.nth(2).waitFor(); await diffs.first().locator('button').click(); await page.waitForTimeout(1500)
  await fig(page, 'compare', { clip: { x: 0, y: 0, width: 1280, height: 620 }, kind: 'wide', items: [
    [btn('กลับ'), 'กลับ', 'ออกจากหน้าเปรียบเทียบ (Esc)', 't'], [btn('สลับฝั่ง'), 'สลับฝั่ง', 'สลับฉบับเดิมกับฉบับใหม่', 't'], [[btn('จุดก่อนหน้า'), btn('จุดถัดไป')], 'จุดก่อนหน้า / จุดถัดไป', 'ไปทีละจุด (ปุ่ม P และ N) ตัวเลขด้านซ้ายบอกว่าอยู่จุดที่เท่าไร', 't'], [[btn('ซูมออก'), btn('ซูมเข้า')], 'ซูม', 'ย่อหรือขยายทั้งสองฝั่ง', 't'],
    [btn('เลื่อนพร้อมกัน'), 'เลื่อนพร้อมกัน', 'เลื่อนฝั่งหนึ่งแล้วอีกฝั่งเลื่อนตาม', 't'], [btn('รายการความต่าง'), 'รายการความต่าง', 'ซ่อนหรือแสดงรายการด้านขวา', 't'],
    [page.getByTestId('pane-a').locator('[data-mark="0"]'), 'ส่วนที่เปลี่ยน', 'ส้ม = แก้ไข เขียว = เพิ่ม แดง = ลบออก คลิกเพื่อเลือก', 'l'], [page.locator('aside button[aria-pressed]'), 'ตัวกรอง', 'แสดงเฉพาะแก้ไข เพิ่ม หรือลบออก กดซ้ำเพื่อดูทั้งหมด', 'r'], [page.getByText('ไม่สนใจตัวพิมพ์เล็ก/ใหญ่'), 'ไม่สนใจตัวพิมพ์เล็ก/ใหญ่', 'ถือว่า ABC กับ abc เหมือนกัน', 'r'], [diffs.first(), 'รายการความต่าง', 'คลิกแล้วทั้งสองฝั่งจะเลื่อนไปจุดนั้น ขีดฆ่า = ข้อความเดิม เขียว = ข้อความใหม่', 'r'],
  ], ignore: [page.getByTestId('pane-a'), page.getByTestId('pane-b'), page.locator('aside')] })
  await page.goto(srv.url); await btn('ตั้งค่า').click(); await dlg.waitFor()
  await dr('ธีม').locator('select').selectOption('dark'); await dlg.getByLabel(/ภาษา/).selectOption('en'); await page.keyboard.press('Escape')
  await size(1280, 800); await open(srv.memo)
  await fig(page, 'dark-en', { clip: { x: 0, y: 0, width: 1280, height: 800 }, kind: 'wide', items: [], ignore: [{ x: 0, y: 0, width: 1280, height: 800 }] })
  if (errs.length) throw new Error('page errors: ' + errs.join('; '))

  // ---------- web version
  const w = await (await browser.newContext({ viewport: { width: 1280, height: 800 }, deviceScaleFactor: 2, locale: 'th-TH' })).newPage()
  await w.goto(web.url); const wb = (n) => w.getByRole('button', { name: n, exact: true })
  await w.getByLabel('อีเมล').fill('admin@example.com'); await w.getByLabel(/รหัสผ่าน/).fill('manual demo 1')
  await fig(w, 'web-login', { clip: w.locator('form'), pad: 10, items: [[w.getByLabel('อีเมล'), 'อีเมล', 'บัญชีที่ผู้ดูแลให้ หรือที่สมัครไว้', 'l'], [w.getByLabel(/รหัสผ่าน/), 'รหัสผ่าน', 'ใส่ผิดหลายครั้งบัญชีจะถูกพักชั่วคราว', 'l'], [wb('เข้าสู่ระบบ'), 'เข้าสู่ระบบ', 'เข้าใช้งาน', 'l'], [w.getByRole('button', { name: /ยังไม่มีบัญชี/ }), 'สมัครสมาชิก', 'มีเฉพาะเมื่อผู้ดูแลเปิดให้สมัครเอง', 'l']] })
  await wb('เข้าสู่ระบบ').click(); await wb('จัดการผู้ใช้').click(); const wd = w.getByRole('dialog'); await wd.waitFor()
  await w.evaluate(async () => { await fetch('/api/admin/users', { method: 'POST', headers: { 'content-type': 'application/json', 'x-pms-client': 'web' }, body: JSON.stringify({ email: 'user@example.com', password: 'manual demo 2', name: 'ผู้ใช้ตัวอย่าง', role: 'user' }) }) })
  await wd.getByRole('button', { name: 'ปิด' }).click()
  await fig(w, 'web-header', { clip: { x: 780, y: 0, width: 500, height: 56 }, kind: 'bar', items: [[wb('จัดการผู้ใช้'), 'จัดการผู้ใช้', 'เห็นเฉพาะผู้ดูแล (admin)'], [wb('สลับธีม'), 'สลับธีม', 'สว่าง/มืด'], [wb('Language'), 'เปลี่ยนภาษา', 'ไทย/อังกฤษ'], [wb('ตั้งค่า'), 'ตั้งค่า', 'มีส่วนเปลี่ยนรหัสผ่านและพื้นที่ที่ใช้ไปเพิ่มจากรุ่น Windows'], [wb('ออกจากระบบ'), 'ออกจากระบบ', 'ควรกดทุกครั้งเมื่อใช้เครื่องร่วมกับผู้อื่น']] })
  await wb('จัดการผู้ใช้').click(); await wd.getByText('user@example.com').waitFor()
  const r2 = wd.locator('tr').filter({ hasText: 'user@example.com' }), fm = wd.locator('form')
  await fig(w, 'web-users', { clip: wd, pad: 6, kind: 'wide', items: [[r2.locator('td').first(), 'บัญชีผู้ใช้', 'อีเมล ชื่อ และพื้นที่ที่ใช้', 'l'], [r2.locator('select'), 'สิทธิ์', 'user = ใช้งานทั่วไป, admin = จัดการผู้ใช้และฟอนต์ได้', 'b'], [r2.getByRole('button', { name: 'ตั้งรหัสใหม่' }), 'ตั้งรหัสใหม่', 'กำหนดรหัสผ่านให้ผู้ใช้ที่ลืม', 'b'], [r2.getByRole('button', { name: 'ระงับ' }), 'ระงับ / เปิดใช้', 'หยุดการเข้าใช้โดยไม่ลบเอกสาร', 'r'], [fm, 'เพิ่มผู้ใช้', 'กรอกอีเมล ชื่อ รหัสผ่าน (10 ตัวขึ้นไป) แล้วกด “เพิ่ม”', 'l'], [wd.getByRole('button', { name: 'ปิด' }), 'ปิด', 'ปิดหน้าต่าง', 'r']], ignore: [wd.locator('tr').first()] })
} catch (e) { failed = e; for (const c of browser.contexts()) await c.pages()[0].screenshot({ path: path.join(work, 'failed.png') }) } finally {
  await browser.close(); srv.stop(); web.stop()
}
writeFileSync(path.join(work, 'figures.json'), JSON.stringify(figs, null, 1))
if (failed) { console.error(failed); process.exitCode = 1 }
if (missing.length) { console.error('controls without an explanation:\n  ' + missing.join('\n  ')); process.exitCode = 1 }
process.exit()
