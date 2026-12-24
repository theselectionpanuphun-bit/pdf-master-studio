// Print, redaction, clearing data, annotations, forms and signatures through the real UI.
import { expect, test, type Page } from '../../apps/web/node_modules/@playwright/test'
import { readFileSync } from 'node:fs'
import path from 'node:path'

const fx = (n: string) => path.resolve('../../tests/fixtures/generated', n)
let n = 0
async function start(page: Page, file: string) {
  const errs: string[] = []; page.on('pageerror', (x) => errs.push(x.message)); page.on('console', (m) => m.type() === 'error' && errs.push(m.text()))
  await page.goto('/'); await page.getByRole('button', { name: /ยังไม่มีบัญชี/ }).click()
  await page.getByLabel('อีเมล').fill(`m${Date.now()}${process.pid}${n++}@test.co`); await page.getByLabel(/รหัสผ่าน/).fill('correct horse 1'); await page.getByRole('button', { name: 'สมัครสมาชิก', exact: true }).click()
  await openFile(page, fx(file)); return errs
}
async function openFile(page: Page, f: string | { name: string; mimeType: string; buffer: Buffer }) {
  const c = page.waitForEvent('filechooser'); await page.getByRole('button', { name: 'เปิด PDF', exact: true }).click(); await (await c).setFiles(f as any)
  await expect(page.locator('[data-page="1"] canvas[data-rev]').first()).toBeVisible({ timeout: 20_000 })
}
const rev = (page: Page) => page.getByTestId('status').getByRole('status')
const tab = (page: Page, l: string) => page.getByRole('tab', { name: l, exact: true }).click()
async function drag(page: Page, a: [number, number], b: [number, number]) { // points of page 1
  const el = page.locator('[data-page="1"]'), r = (await el.boundingBox())!, k = r.width / 595
  await page.mouse.move(r.x + a[0] * k, r.y + a[1] * k); await page.mouse.down(); await page.mouse.move(r.x + (a[0] + b[0]) / 2 * k, r.y + (a[1] + b[1]) / 2 * k, { steps: 4 }); await page.mouse.move(r.x + b[0] * k, r.y + b[1] * k, { steps: 4 }); await page.mouse.up()
}
const text = (page: Page) => page.evaluate(async () => { const id = new URLSearchParams(location.search).get('doc'); const d = await (await fetch(`/api/documents/${id}`)).json(); return JSON.stringify(await (await fetch(`/api/revisions/${d.revision.id}/pages/1`)).json()) })

test('redact: find, review, apply, purge history', async ({ page }) => {
  const errs = await start(page, 'secret.pdf'); await tab(page, 'ปิดทับ')
  await page.getByRole('checkbox', { name: 'อีเมล' }).check(); await page.getByRole('button', { name: 'ค้นหา', exact: true }).click()
  await expect(page.getByTestId('redactions').locator('li')).toHaveCount(2); await expect(page.locator('[data-redact]')).toHaveCount(2)
  await drag(page, [60, 195], [160, 230]); await expect(page.locator('[data-redact]')).toHaveCount(3)
  await page.getByRole('button', { name: 'เอากรอบนี้ออก' }).last().click(); await expect(page.locator('[data-redact]')).toHaveCount(2)
  await page.getByRole('button', { name: 'ดูตัวอย่าง' }).click(); await expect(page.getByTestId('preview')).toBeVisible(); await page.screenshot({ path: 'test-results/redact-preview.png' }); await page.getByRole('button', { name: 'ปิดตัวอย่าง' }).click()
  await page.getByRole('button', { name: 'ปิดทับถาวร' }).click(); await expect(rev(page)).toContainText('(#1)')
  const t = await text(page); expect(t).not.toContain('2345-67890'); expect(t).not.toContain('somchai'); expect(t).toContain('ของผู้สมัคร')
  page.once('dialog', (d) => d.accept()); await page.getByRole('button', { name: 'ลบประวัติเก่าของเอกสารนี้' }).click()
  await expect(page.getByRole('button', { name: 'ย้อนกลับ (Ctrl+Z)' })).toBeDisabled(); await page.waitForTimeout(500); await page.screenshot({ path: 'test-results/redact.png' }); expect(errs).toEqual([])
})

test('annotate: highlight, pen, shape, comment, edit, delete', async ({ page }) => {
  const errs = await start(page, 'secret.pdf'); await tab(page, 'ขีดเขียน')
  await drag(page, [70, 82], [200, 84]); await expect(rev(page)).toContainText('(#1)')
  const aside = page.locator('aside').last(), kind = (l: string) => aside.getByRole('button', { name: l, exact: true }).first().click()
  await kind('ปากกา'); await drag(page, [100, 300], [300, 340]); await drag(page, [100, 340], [300, 300]); await expect(rev(page)).toContainText('(#2)', { timeout: 10_000 })
  await kind('ลูกศร'); await drag(page, [350, 400], [450, 350]); await expect(rev(page)).toContainText('(#3)')
  await kind('ความเห็น'); await drag(page, [400, 200], [400, 200]); await page.getByLabel('ความเห็นใหม่').fill('ตรวจตรงนี้ น้ำใจ'); await page.getByRole('button', { name: 'วางความเห็น' }).click(); await expect(rev(page)).toContainText('(#4)')
  await expect(page.getByTestId('annots').locator('li')).toHaveCount(4)
  await page.getByTestId('annots').getByText('ตรวจตรงนี้ น้ำใจ').click(); await page.getByLabel('ข้อความความเห็น').fill('แก้แล้ว'); await page.getByRole('button', { name: 'บันทึกความเห็น' }).click(); await expect(rev(page)).toContainText('(#5)')
  await expect(page.getByTestId('annots').getByText('แก้แล้ว')).toBeVisible(); await page.waitForTimeout(700); await page.screenshot({ path: 'test-results/annot.png' })
  await page.locator('[data-annot="ink"]').click(); await expect(page.getByLabel('ข้อความความเห็น')).toHaveValue(''); await aside.getByRole('button', { name: 'ลบ', exact: true }).click(); await expect(page.getByTestId('annots').locator('li')).toHaveCount(3)
  await page.getByRole('button', { name: 'เลือก', exact: true }).first().click(); await page.locator('[data-annot="note"]').click(); await expect(page.getByLabel('ข้อความความเห็น')).toHaveValue('แก้แล้ว')
  expect(errs).toEqual([])
})

test('a pen stroke is saved when leaving the tool at once', async ({ page }) => {
  const errs = await start(page, 'secret.pdf'); await tab(page, 'ขีดเขียน'); await page.locator('aside').last().getByRole('button', { name: 'ปากกา', exact: true }).click()
  await drag(page, [100, 300], [300, 340]); await tab(page, 'หน้า').catch(async () => page.getByRole('tab', { name: 'หน้า', exact: true }).last().click()); await expect(rev(page)).toContainText('(#1)'); expect(errs).toEqual([])
})

test('form: type on the page, in the list, save, flatten', async ({ page }) => {
  const errs = await start(page, 'form.pdf'); await tab(page, 'ฟอร์ม'); const on = page.getByTestId('form-layer').first()
  await on.getByLabel('name').fill('สมชาย ใจดี'); await on.getByLabel('agree').check(); await page.getByTestId('fields').getByLabel('prov').selectOption('กรุงเทพ'); await page.getByTestId('fields').getByLabel('addr').fill('บรรทัดหนึ่ง\nบรรทัดสอง')
  await expect(on.getByLabel('locked')).toBeDisabled(); await page.screenshot({ path: 'test-results/form.png' })
  await page.getByRole('button', { name: 'บันทึกค่าที่กรอก (4 ช่อง)' }).click(); await expect(rev(page)).toContainText('(#1)'); await expect(on.getByLabel('name')).toHaveValue('สมชาย ใจดี'); await expect(on.getByLabel('agree')).toBeChecked()
  await page.getByRole('button', { name: 'รวมแบบฟอร์มเข้ากับหน้า' }).click(); await expect(page.getByText('เอกสารนี้ไม่มีช่องแบบฟอร์ม')).toBeVisible(); expect(await text(page)).toContain('สมชาย ใจดี'); await page.waitForTimeout(600); await page.screenshot({ path: 'test-results/form-flat.png' }); expect(errs).toEqual([])
})

test('sign: create certificate, place mark, sign, verify', async ({ page }) => {
  const errs = await start(page, 'secret.pdf'); await tab(page, 'ลงนาม')
  await page.getByText('ยังไม่มีใบรับรอง?').click(); await page.getByLabel('ชื่อ-นามสกุล').fill('สมชาย ใจดี'); await page.getByLabel('ตั้งรหัสผ่าน').fill('ลับมาก-99')
  let dl = page.waitForEvent('download'); await page.getByRole('button', { name: 'สร้างและบันทึกไฟล์ใบรับรอง' }).click(); let d = await dl; expect(d.suggestedFilename()).toBe('สมชาย ใจดี.p12'); const pfx = readFileSync(await d.path())
  const c = page.waitForEvent('filechooser'); await page.getByRole('button', { name: /เลือกไฟล์ .pfx/ }).click(); await (await c).setFiles({ name: 'me.p12', mimeType: 'application/x-pkcs12', buffer: pfx })
  await page.getByLabel('รหัสผ่านใบรับรอง').fill('ผิด'); await page.getByRole('button', { name: 'ตรวจใบรับรอง' }).click(); await expect(page.getByText(/เปิดไฟล์ใบรับรองไม่ได้/)).toBeVisible()
  await page.getByLabel('รหัสผ่านใบรับรอง').fill('ลับมาก-99'); await page.getByRole('button', { name: 'ตรวจใบรับรอง' }).click(); await expect(page.getByTestId('cert')).toContainText('สมชาย ใจดี')
  await expect(page.getByRole('button', { name: 'ลงลายเซ็นและบันทึกไฟล์' })).toBeDisabled(); await drag(page, [300, 500], [520, 570]); await expect(page.getByTestId('sign-box')).toBeVisible(); await page.getByLabel('เหตุผล').fill('อนุมัติ')
  dl = page.waitForEvent('download'); await page.getByRole('button', { name: 'ลงลายเซ็นและบันทึกไฟล์' }).click(); d = await dl; expect(d.suggestedFilename()).toBe('secret_signed.pdf')
  await page.getByRole('button', { name: 'ไฟล์', exact: true }).click(); await openFile(page, { name: 'signed.pdf', mimeType: 'application/pdf', buffer: readFileSync(await d.path()) }); await tab(page, 'ลงนาม')
  await expect(page.getByTestId('signature')).toContainText('เอกสารไม่ถูกแก้ไขหลังลงนาม'); await page.waitForTimeout(600); await page.screenshot({ path: 'test-results/sign.png' })
  expect(errs.filter((e) => !e.includes('422'))).toEqual([])
})

test('print in the browser', async ({ page }) => {
  await page.addInitScript(() => { (window as any).print = () => { (window as any).printed = [...document.querySelectorAll<HTMLImageElement>('#print-pages img')].map((i) => i.naturalWidth); } })
  const errs = await start(page, 'text.pdf'); await page.keyboard.press('Control+p'); await page.getByRole('dialog').getByRole('radio', { name: 'เลือกหน้า' }).check(); await page.getByLabel('ช่วงหน้า').fill('1-3')
  await page.getByRole('button', { name: 'พิมพ์ 3 หน้า' }).click(); await expect.poll(() => page.evaluate(() => (window as any).printed)).toEqual([1405, 1405, 1405])
  const pdf = await page.pdf({ preferCSSPageSize: true }); expect((pdf.toString('latin1').match(/\/Type\s*\/Page\b/g) ?? []).length).toBe(3)
  await page.evaluate(() => dispatchEvent(new Event('afterprint'))); await expect(page.locator('#print-pages')).toHaveCount(0); expect(errs).toEqual([])
})

test('clear stored data', async ({ page }) => {
  const errs = await start(page, 'text.pdf'); await page.getByRole('tab', { name: 'หน้า', exact: true }).last().click(); await page.getByRole('button', { name: 'หมุนขวา' }).click(); await expect(rev(page)).toContainText('(#1)')
  await page.getByRole('button', { name: 'ตั้งค่า', exact: true }).click(); await page.getByRole('button', { name: /ล้างข้อมูล/ }).click(); await page.getByRole('checkbox', { name: 'เวอร์ชันเก่าของทุกเอกสาร' }).check(); await page.screenshot({ path: 'test-results/data.png' })
  page.once('dialog', (d) => d.accept()); await page.getByRole('button', { name: 'ลบสิ่งที่เลือก' }).click(); await expect(page.getByText(/ได้พื้นที่คืน/)).toBeVisible(); await expect(page.getByRole('button', { name: 'ย้อนกลับ (Ctrl+Z)' })).toBeDisabled()
  await page.getByRole('checkbox', { name: 'เอกสารทั้งหมดในโปรแกรม' }).check(); page.once('dialog', (d) => d.accept()); await page.getByRole('button', { name: 'ลบสิ่งที่เลือก' }).click(); await page.keyboard.press('Escape'); await expect(page.getByText(/ลากไฟล์ PDF หรือรูปภาพมาวางที่นี่/)).toBeVisible(); expect(errs).toEqual([])
})
