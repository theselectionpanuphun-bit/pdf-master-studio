import { expect, test, type Page } from '../../apps/web/node_modules/@playwright/test'
import { readFileSync } from 'node:fs'
import path from 'node:path'

const fx = (n: string) => path.resolve('../../tests/fixtures/generated', n)
let n = 0
async function signIn(page: Page) {
  await page.goto('/')
  await page.getByRole('button', { name: /ยังไม่มีบัญชี/ }).click()
  await page.getByLabel('อีเมล').fill(`e${Date.now()}${process.pid}${n++}@test.co`)
  await page.getByLabel(/รหัสผ่าน/).fill('correct horse 1')
  await page.getByRole('button', { name: 'สมัครสมาชิก', exact: true }).click()
  await expect(page.getByRole('button', { name: 'เปิด PDF', exact: true })).toBeVisible()
}
async function open(page: Page, file: string) {
  const c = page.waitForEvent('filechooser')
  await page.getByRole('button', { name: 'เปิด PDF', exact: true }).click()
  await (await c).setFiles(fx(file))
  await expect(page.locator('[data-page="1"] canvas').first()).toBeVisible({ timeout: 20_000 })
}
const rev = (page: Page) => page.getByTestId('status').getByRole('status')
const errors = (page: Page) => { const e: string[] = []; page.on('pageerror', (x) => e.push(x.message)); page.on('console', (m) => m.type() === 'error' && e.push(m.text())); return e }

test('edit text in place, undo, redo, history', async ({ page }) => {
  const errs = errors(page)
  await signIn(page); await open(page, 'text.pdf')
  await page.screenshot({ path: 'test-results/editor.png' })
  await page.getByRole('button', { name: 'แก้ข้อความเดิม' }).first().click()
  await page.getByRole('button', { name: /Purchase Order/ }).first().dblclick()
  const i = page.getByRole('textbox', { name: 'แก้ไขข้อความ' })
  await i.fill('แก้ไขแล้ว น้ำใจ'); await i.press('Enter')
  await expect(rev(page)).toContainText('(#1)')
  await expect(page.getByRole('button', { name: 'แก้ไขแล้ว น้ำใจ' })).toBeVisible()
  await page.keyboard.press('Control+z'); await expect(rev(page)).toContainText('ต้นฉบับ (#0)')
  await page.keyboard.press('Control+y'); await expect(rev(page)).toContainText('(#1)')
  await page.getByRole('button', { name: 'ประวัติเวอร์ชัน' }).click()
  await page.getByRole('button', { name: 'กู้คืน', exact: true }).click(); await expect(page.getByText(/กู้คืนเวอร์ชัน #0/).first()).toBeVisible()
  expect(errs).toEqual([])
})

test('add text box, drag it, delete it', async ({ page }) => {
  const errs = errors(page)
  await signIn(page); await open(page, 'text.pdf')
  await page.getByRole('button', { name: 'เพิ่มข้อความ' }).first().click()
  const p1 = (await page.locator('[data-page="1"]').boundingBox())!
  await page.mouse.move(p1.x + 300, p1.y + 60); await page.mouse.down(); await page.mouse.move(p1.x + 560, p1.y + 110, { steps: 4 }); await page.mouse.up()
  const ta = page.getByRole('textbox', { name: 'พิมพ์ข้อความ' }); await ta.fill('ผู้ใหญ่ที่นี่'); await ta.press('Control+Enter')
  await expect(page.getByTestId('object-stage')).toBeVisible()
  await expect(page.locator('[data-page="1"] canvas[data-rev]')).toHaveCount(1)
  await page.waitForTimeout(600); await page.screenshot({ path: 'test-results/object.png' })
  await page.mouse.move(p1.x + 400, p1.y + 75); await page.mouse.down(); await page.mouse.move(p1.x + 420, p1.y + 95, { steps: 4 }); await page.mouse.move(p1.x + 300, p1.y + 5 + 75, { steps: 6 }); await page.mouse.up()
  await expect(rev(page)).toContainText('แก้ไขวัตถุ (#2)')
  await page.keyboard.press('Delete'); await expect(rev(page)).toContainText('ลบวัตถุ (#3)')
  expect(errs).toEqual([])
})

test('image, preview does not modify, crop by drag', async ({ page }) => {
  const errs = errors(page)
  await signIn(page); await open(page, 'text.pdf')
  await page.getByRole('tab', { name: 'รูปภาพ' }).click()
  const c = page.waitForEvent('filechooser'); await page.getByRole('button', { name: 'เพิ่มรูปภาพ' }).click(); await (await c).setFiles(fx('logo.png'))
  await expect(page.getByText('รูปภาพที่เลือก')).toBeVisible()
  await page.getByRole('tab', { name: 'Crop' }).click()
  const p = (await page.locator('[data-page="1"]').boundingBox())!
  await page.mouse.move(p.x + 60, p.y + 60); await page.mouse.down(); await page.mouse.move(p.x + p.width - 80, p.y + 500, { steps: 6 }); await page.mouse.up()
  expect(+(await page.getByRole('spinbutton', { name: 'ซ้าย', exact: true }).inputValue())).toBeGreaterThan(10)
  await page.screenshot({ path: 'test-results/crop.png' })
  await page.getByRole('button', { name: 'ดูตัวอย่าง' }).first().click()
  await expect(page.getByTestId('preview')).toBeVisible(); await expect(rev(page)).toContainText('(#1)')
  await page.getByRole('button', { name: 'ปิดตัวอย่าง' }).click()
  await page.getByRole('button', { name: 'นำไปใช้' }).first().click(); await expect(rev(page)).toContainText('Crop หน้า (#2)')
  expect(errs).toEqual([])
})

test('scan: deskew, OCR, correct, searchable, find', async ({ page }) => {
  const errs = errors(page)
  await signIn(page); await open(page, 'scan.pdf')
  await expect(page.getByTestId('status')).toContainText('สแกน ไม่มีข้อความ')
  await page.getByRole('tab', { name: 'สแกน' }).click()
  await page.getByRole('button', { name: 'ตรวจมุม' }).click(); await expect(page.getByRole('spinbutton', { name: 'องศา', exact: true })).toHaveValue('-2.5')
  await page.getByRole('button', { name: /Auto Deskew/ }).click(); await expect(rev(page)).toContainText('Auto Deskew (#1)', { timeout: 20_000 })
  await page.getByRole('button', { name: 'ทำความสะอาดเอกสาร' }).click()
  await page.getByRole('button', { name: 'ดูตัวอย่าง' }).last().click(); await expect(page.getByTestId('preview')).toBeVisible({ timeout: 30_000 })
  await page.screenshot({ path: 'test-results/scan.png' }); await page.getByRole('button', { name: 'ปิดตัวอย่าง' }).click()
  await page.getByRole('tab', { name: 'OCR' }).click(); await page.getByRole('button', { name: 'เริ่ม OCR' }).click()
  const line = page.getByTestId('ocr-lines').getByRole('button').first(); await expect(line).toContainText('บันทึกข้อความ', { timeout: 40_000 })
  await line.click(); await page.getByRole('textbox', { name: 'แก้ข้อความ OCR' }).fill('คำที่แก้แล้ว'); await page.getByRole('button', { name: 'บันทึกคำแก้ไข' }).click(); await expect(line).toContainText('คำที่แก้แล้ว')
  await page.screenshot({ path: 'test-results/ocr.png' })
  await page.getByRole('button', { name: 'สร้าง Searchable PDF' }).click(); await expect(rev(page)).toContainText('(#2)', { timeout: 30_000 })
  await page.getByRole('textbox', { name: 'ค้นหาข้อความ' }).fill('คำที่แก้แล้ว'); await page.keyboard.press('Enter'); await expect(page.getByText('1 รายการ')).toBeVisible()
  expect(errs).toEqual([])
})

test('page tools and export download', async ({ page }) => {
  const errs = errors(page)
  await signIn(page); await open(page, 'text.pdf')
  await page.getByRole('tab', { name: 'หน้า' }).last().click()
  await page.getByRole('button', { name: 'ทำสำเนา' }).click(); await expect(page.getByTestId('status')).toContainText('/ 6')
  await page.getByRole('button', { name: 'หมุนขวา' }).click(); await expect(rev(page)).toContainText('หมุนหน้า (#2)')
  await page.locator('[data-thumb="3"]').dragTo(page.locator('[data-thumb="1"]'), { targetPosition: { x: 60, y: 8 } }); await expect(rev(page)).toContainText('ย้ายหน้า (#3)')
  await page.getByRole('button', { name: 'ส่งออก', exact: true }).click()
  await page.getByLabel('รูปแบบ').selectOption('txt')
  const d = page.waitForEvent('download'); await page.getByRole('dialog').getByRole('button', { name: 'ส่งออก', exact: true }).click()
  expect(readFileSync(await (await d).path(), 'utf8')).toContain('บันทึกข้อความ')
  expect(errs).toEqual([])
})

test('locked file asks for password; batch; dark theme; English', async ({ page }) => {
  await signIn(page)
  const c = page.waitForEvent('filechooser'); await page.getByRole('button', { name: 'เปิด PDF', exact: true }).click(); await (await c).setFiles(fx('locked.pdf'))
  const pw = page.getByLabel('รหัสผ่านของไฟล์ PDF'); await expect(pw).toHaveAttribute('type', 'password'); await pw.fill('wrong'); await pw.press('Enter')
  await expect(page.getByRole('dialog')).toContainText('รหัสผ่านไม่ถูกต้อง'); await pw.fill('1234'); await pw.press('Enter')
  await expect(page.locator('[data-page="1"] canvas').first()).toBeVisible({ timeout: 20_000 })
  await page.getByRole('button', { name: 'ไฟล์', exact: true }).click()
  await page.getByRole('button', { name: 'งาน Batch' }).click(); await page.getByRole('dialog').getByRole('checkbox', { name: /locked/ }).check(); await page.getByRole('checkbox', { name: 'ปรับฟอนต์ให้เหมือนกัน' }).check()
  await page.screenshot({ path: 'test-results/batch.png' })
  await page.getByRole('button', { name: /เริ่มประมวลผล 1/ }).click(); await expect(page.getByTestId('jobs').getByText('สำเร็จ')).toBeVisible({ timeout: 30_000 })
  await page.keyboard.press('Escape'); await page.getByRole('button', { name: 'สลับธีม' }).click(); await expect(page.locator('html')).toHaveClass(/dark/)
  await page.getByRole('button', { name: 'Language' }).click(); await expect(page.getByRole('button', { name: 'Open PDF' })).toBeVisible()
  await page.screenshot({ path: 'test-results/dark.png' })
})

test('narrow screen has no horizontal page overflow', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 800 }); await signIn(page); await open(page, 'text.pdf')
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true); await page.screenshot({ path: 'test-results/mobile.png' })
})

test('insert a locked PDF asks for its password', async ({ page }) => {
  await signIn(page); await open(page, 'scan.pdf'); await page.getByRole('tab', { name: 'หน้า' }).last().click()
  const c = page.waitForEvent('filechooser'); await page.getByRole('button', { name: 'แทรก PDF' }).click(); await (await c).setFiles(fx('locked.pdf'))
  const pw = page.getByLabel('รหัสผ่านของไฟล์ PDF'); await pw.fill('1234'); await pw.press('Enter')
  await expect(page.getByTestId('status')).toContainText('/ 6')
})
