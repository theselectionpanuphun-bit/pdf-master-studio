// Pictures to PDF, tables to Excel, comparing two documents.
import { expect, test, type Page } from '../../apps/web/node_modules/@playwright/test'
import path from 'node:path'

const fx = (n: string) => path.resolve('../../tests/fixtures/generated', n)
async function signIn(page: Page) {
  await page.goto('/'); await page.getByRole('button', { name: /ยังไม่มีบัญชี/ }).click()
  await page.getByLabel('อีเมล').fill(`n${Date.now()}${Math.random().toString(36).slice(2)}@test.co`); await page.getByLabel(/รหัสผ่าน/).fill('correct horse 1')
  await page.getByRole('button', { name: 'สมัครสมาชิก', exact: true }).click(); await expect(page.getByRole('button', { name: 'เปิด PDF', exact: true })).toBeVisible()
}
async function choose(page: Page, button: string | RegExp, ...files: string[]) { const c = page.waitForEvent('filechooser'); await page.getByRole('button', { name: button, exact: typeof button === 'string' }).click(); await (await c).setFiles(files.map(fx)) }
const problems = (page: Page) => { const e: string[] = []; page.on('pageerror', (x) => e.push(x.message)); page.on('response', (r) => { if (r.status() >= 500) e.push(`${r.status()} ${r.url()}`) }); return e }
const order = (page: Page) => page.getByTestId('pics').locator('li img').evaluateAll((x) => x.map((i) => i.closest('li')!.querySelector('[title]')!.textContent))

test('pictures: natural order, reorder, remove, create with OCR, insert into document', async ({ page }) => {
  test.setTimeout(90_000); const e = problems(page); await signIn(page)
  await page.getByRole('button', { name: 'รูปเป็น PDF' }).click(); await expect(page.getByText('ยังไม่มีรูป')).toBeVisible()
  await choose(page, 'เพิ่มรูป…', 'photo 10.png', 'photo 2.jpg', 'logo.png'); await expect(page.getByTestId('pics').locator('li')).toHaveCount(3)
  expect(await order(page)).toEqual(['logo.png', 'photo 2.jpg', 'photo 10.png'])
  await page.getByRole('button', { name: 'เอา logo.png ออก' }).click(); await page.getByRole('button', { name: 'เลื่อน photo 10.png มาก่อน' }).click(); expect(await order(page)).toEqual(['photo 10.png', 'photo 2.jpg'])
  const li = page.getByTestId('pics').locator('li'); await li.nth(0).dragTo(li.nth(1)); expect(await order(page)).toEqual(['photo 2.jpg', 'photo 10.png'])
  await page.getByRole('button', { name: 'เรียงตามชื่อ' }).click(); await page.getByLabel('ชื่อเอกสาร').fill('รวมรูป'); await page.getByLabel(/ปรับหน้าเอียง/).check(); await page.getByLabel(/ทำ OCR/).check()
  await page.screenshot({ path: 'test-results/pics.png' }); await page.getByRole('button', { name: 'สร้าง PDF 2 หน้า' }).click()
  await expect(page.getByText('รวมรูป.pdf')).toBeVisible(); await expect(page.getByTestId('status')).toContainText('สแกน + ชั้นข้อความ', { timeout: 60_000 })
  await page.getByLabel('ค้นหาข้อความ').fill('Purchase'); await page.getByLabel('ค้นหาข้อความ').press('Enter'); await expect(page.locator('aside').first()).toContainText('1 รายการ')
  await page.getByRole('tab', { name: 'หน้า', exact: true }).last().click(); await page.getByRole('button', { name: 'แทรกรูปภาพเป็นหน้า…' }).click(); await choose(page, 'เพิ่มรูป…', 'photo 2.jpg'); await expect(li).toHaveCount(1)
  await page.getByLabel('ขนาดหน้า').selectOption('A5'); await page.getByLabel('เว้นขอบ').selectOption('28'); await page.getByRole('button', { name: 'แทรก 1 หน้า' }).click()
  await expect(page.getByTestId('status')).toContainText('/ 3'); expect(e).toEqual([])
})

test('pictures dropped on the start page, bad file reported, cancel cleans up', async ({ page }) => {
  await signIn(page); const gone: string[] = []; page.on('request', (r) => { if (r.method() === 'DELETE') gone.push(r.url()) })
  const dt = await page.evaluateHandle(async () => { const d = new DataTransfer(); const c = document.createElement('canvas'); c.width = c.height = 50; const b = await new Promise<Blob>((r) => c.toBlob((x) => r(x!))); d.items.add(new File([b], 'a.png', { type: 'image/png' })); d.items.add(new File(['bad'], 'b.jpg', { type: 'image/jpeg' })); d.items.add(new File(['t'], 'c.txt')); return d })
  await page.locator('main').dispatchEvent('drop', { dataTransfer: dt }); await expect(page.getByTestId('pics').locator('li img')).toHaveCount(1); await expect(page.getByText(/b\.jpg: ไม่ใช่ไฟล์รูป/)).toBeVisible(); await expect(page.getByText('รองรับเฉพาะ PDF และรูปภาพ')).toBeVisible()
  await page.getByRole('dialog').getByRole('button', { name: 'ปิด', exact: true }).click(); await expect(page.getByRole('dialog')).toHaveCount(0); await expect.poll(() => gone.length).toBe(1)
})

test('table to Excel', async ({ page }) => {
  await signIn(page); await choose(page, 'เปิด PDF', 'table.pdf'); await page.getByRole('button', { name: 'ส่งออก', exact: true }).click()
  await page.getByLabel('รูปแบบ').selectOption('xlsx'); await expect(page.getByLabel(/รวมตารางที่ไม่มีเส้น/)).toBeChecked(); await page.screenshot({ path: 'test-results/xlsx.png' })
  const d = page.waitForEvent('download'); await page.getByRole('dialog').getByRole('button', { name: 'ส่งออก', exact: true }).click(); expect((await d).suggestedFilename()).toBe('table.xlsx')
})

test('compare two documents and an earlier version', async ({ page }) => {
  test.setTimeout(60_000); const e = problems(page); await signIn(page); await choose(page, 'เปิด PDF', 'contract_v1.pdf', 'contract_v2.pdf'); await expect(page.locator('main li')).toHaveCount(2)
  for (const c of await page.locator('main li input').all()) await c.check()
  await page.getByRole('button', { name: 'เปรียบเทียบ', exact: true }).click(); const dlg = page.getByRole('dialog'); await expect(dlg.getByLabel('ฉบับเดิม', { exact: true })).toHaveText(/v1/); await expect(dlg.getByLabel('ฉบับเดิม', { exact: true }).locator('option:checked')).toContainText('v1'); await expect(dlg.getByLabel('ฉบับใหม่', { exact: true }).locator('option:checked')).toContainText('v2')
  await dlg.getByRole('button', { name: 'เปรียบเทียบ', exact: true }).click(); await expect(page.getByText('ต่างกัน 2 จุด')).toBeVisible()
  const list = page.getByTestId('diffs'); await expect(list.locator('li').first()).toContainText('125,000152,000'); await expect(list.locator('li').nth(1)).toContainText('The equipment will be delivered')
  await list.locator('button').first().click(); await expect(page.getByRole('status').first()).toHaveText('1 / 2'); await page.waitForTimeout(700); await page.screenshot({ path: 'test-results/compare.png' })
  await page.getByRole('button', { name: 'จุดถัดไป' }).click(); await expect(page.getByRole('status').first()).toHaveText('2 / 2'); await page.keyboard.press('n'); await expect(page.getByRole('status').first()).toHaveText('1 / 2')
  await page.getByTestId('pane-b').locator('[data-mark="0"]').click(); await page.getByRole('button', { name: /^ลบออก 1$/ }).click(); await expect(list.locator('li')).toHaveCount(1); await page.getByRole('button', { name: /^ลบออก 1$/ }).click()
  await page.getByLabel(/ไม่สนใจตัวพิมพ์/).check(); await expect(page.getByText('ต่างกัน 2 จุด')).toBeVisible(); await page.getByRole('button', { name: 'สลับฝั่ง' }).click(); await expect(page.getByRole('button', { name: /^เพิ่ม 1$/ })).toBeVisible()
  for (const l of ['ซูมเข้า', 'เลื่อนพร้อมกัน', 'เลื่อนพร้อมกัน']) await page.getByRole('button', { name: l }).click(); await expect(page.getByText('125%')).toBeVisible()
  await page.getByTestId('pane-a').evaluate((x) => { x.scrollTop = 300 }); const top = (s: string) => page.getByTestId(s).evaluate((x) => x.scrollTop); await expect.poll(async () => (await top('pane-a')) > 100 && Math.abs((await top('pane-a')) - (await top('pane-b'))) < 3).toBe(true)
  await page.getByRole('button', { name: 'รายการความต่าง' }).click(); await expect(list).toHaveCount(0); await page.keyboard.press('Escape')
  await page.locator('main li button').first().click(); await page.getByRole('tab', { name: 'หน้า', exact: true }).last().click(); await page.getByRole('button', { name: 'หมุนขวา' }).click(); await expect(page.getByRole('button', { name: 'ย้อนกลับ (Ctrl+Z)' })).toBeEnabled()
  await page.getByRole('button', { name: 'ประวัติเวอร์ชัน' }).click(); await page.getByRole('button', { name: 'เทียบกับปัจจุบัน' }).click(); await expect(page.getByText('ข้อความตรงกันทุกคำ')).toBeVisible(); await page.getByRole('button', { name: 'กลับ', exact: true }).click(); await expect(page.locator('[data-page="1"]')).toBeVisible(); expect(e).toEqual([])
})

test('comparing a scan offers OCR', async ({ page }) => {
  test.setTimeout(90_000); await signIn(page); await choose(page, 'เปิด PDF', 'contract_v1.pdf', 'scan.pdf'); await expect(page.locator('main li')).toHaveCount(2)
  await page.getByRole('button', { name: 'เปรียบเทียบ', exact: true }).click(); const dlg = page.getByRole('dialog'); const pick = async (l: string, n: string) => dlg.getByLabel(l, { exact: true }).selectOption({ label: await dlg.getByLabel(l, { exact: true }).locator('option', { hasText: n }).innerText() })
  await pick('ฉบับเดิม', 'contract_v1'); await pick('ฉบับใหม่', 'scan'); await dlg.getByRole('button', { name: 'เปรียบเทียบ', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('ฉบับใหม่ หน้า 1'); await page.getByRole('button', { name: /ทำ OCR แล้วเทียบใหม่/ }).click(); await expect(page.getByRole('alert')).toHaveCount(0, { timeout: 60_000 }); await expect(page.locator('aside')).toContainText(/คำที่ตรงกัน (9\d|100)/)
  await page.setViewportSize({ width: 420, height: 800 }); await page.screenshot({ path: 'test-results/compare-narrow.png' }); expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(420)
})

test('theme and language chosen while settings are still loading are kept', async ({ page }) => {
  await page.route(/\/api\/(settings|fonts)$/, async (r) => { if (r.request().method() === 'GET') await new Promise((ok) => setTimeout(ok, 1500)); await r.continue() })
  await signIn(page); const late = page.waitForResponse((r) => /\/api\/settings$/.test(r.url()) && r.request().method() === 'GET')
  await page.getByRole('button', { name: 'สลับธีม' }).click(); await page.getByRole('button', { name: 'Language' }).click(); await late; await page.waitForTimeout(300)
  await expect(page.getByRole('button', { name: 'Open PDF' })).toBeVisible(); await expect(page.locator('html')).toHaveClass(/dark/)
  await page.unroute(/\/api\/(settings|fonts)$/); await page.reload(); await expect(page.getByRole('button', { name: 'Open PDF' })).toBeVisible(); await expect(page.locator('html')).toHaveClass(/dark/)
})

test('about: version, source code and licence texts', async ({ page }) => {
  await signIn(page); await page.getByRole('button', { name: 'ตั้งค่า' }).click(); await page.getByRole('button', { name: 'เกี่ยวกับโปรแกรม' }).click()
  const d = page.getByRole('dialog'); await expect(d.getByText(/Copyright \(C\) 2026/)).toBeVisible(); await expect(d.getByRole('link')).toHaveAttribute('href', /^https:\/\/github\.com\//)
  await expect(d.locator('pre')).toContainText('GNU AFFERO GENERAL PUBLIC LICENSE'); await page.screenshot({ path: 'test-results/about.png' })
  await d.locator('select').selectOption('libraries'); await expect(d.locator('pre')).toContainText('PyMuPDF')
})
