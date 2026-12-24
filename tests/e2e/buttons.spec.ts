// Presses every control of every panel once. A button that causes no visible change, no request and no dialog is a dead button.
import { expect, test, type Page } from '../../apps/web/node_modules/@playwright/test'
import path from 'node:path'

const fx = (n: string) => path.resolve('../../tests/fixtures/generated', n)
async function start(page: Page, file: string) {
  await page.goto('/')
  await page.getByRole('button', { name: /ยังไม่มีบัญชี/ }).click()
  await page.getByLabel('อีเมล').fill(`b${Date.now()}${Math.random().toString(36).slice(2)}@test.co`)
  await page.getByLabel(/รหัสผ่าน/).fill('correct horse 1')
  await page.getByRole('button', { name: 'สมัครสมาชิก', exact: true }).click()
  const c = page.waitForEvent('filechooser'); await page.getByRole('button', { name: 'เปิด PDF', exact: true }).click(); await (await c).setFiles(fx(file))
  await expect(page.locator('[data-page="1"] canvas').first()).toBeVisible({ timeout: 20_000 })
}
const idle = (page: Page) => page.waitForFunction(() => !document.querySelector('[aria-busy="true"]'), undefined, { timeout: 30_000 }).catch(() => {})

for (const [file, panels] of [['text.pdf', ['ข้อความ', 'รูปภาพ', 'หน้า', 'Crop']], ['scan.pdf', ['Crop', 'สแกน', 'OCR']], ['secret.pdf', ['ขีดเขียน', 'ปิดทับ', 'ลงนาม']], ['form.pdf', ['ฟอร์ม']]] as const)
  for (const panel of panels)
    test(`every control works: ${file} / ${panel}`, async ({ page }) => {
      test.setTimeout(100_000)
      const problems: string[] = []; let requests = 0, dialogs = 0, choosers = 0, downloads = 0
      page.on('pageerror', (e) => problems.push('page error: ' + e.message))
      page.on('response', (r) => { if (r.status() >= 500) problems.push(`${r.status()} ${r.url()}`) })
      page.on('request', () => requests++); page.on('dialog', (d) => { dialogs++; void d.dismiss() })
      page.on('filechooser', () => choosers++); page.on('download', () => downloads++)
      await start(page, file)
      const open = async () => { await page.keyboard.press('Escape'); await page.getByRole('tab', { name: panel, exact: true }).last().click() }
      await open()
      const aside = page.locator('aside').last()
      const labels: string[] = await aside.locator('button:visible').evaluateAll((b) => b.map((x) => (x.getAttribute('aria-label') || x.textContent || '').trim()))
      const seen: Record<string, number> = {}, dead: string[] = [], log: string[] = []
      for (const l of labels) {
        const nth = seen[l] = (seen[l] ?? -1) + 1
        await idle(page); await open()
        const b = aside.locator('button:visible').filter({ has: page.locator(':scope') }).and(page.getByRole('button', { name: l, exact: true }).or(page.getByRole('tab', { name: l, exact: true }))).nth(nth)
        if (!(await b.count())) { log.push(`${l}: gone`); continue }
        if (await b.isDisabled()) { if (l === 'รีเซ็ตค่า') { await aside.getByRole('slider').first().fill('10'); await b.click(); continue } log.push(`${l}: disabled`); continue }
        const html = () => page.evaluate(() => document.body.innerHTML + (document.activeElement?.closest('[data-testid="form-layer"]') ? document.activeElement.getAttribute('aria-label') : '') + [...document.querySelectorAll('input,textarea,select')].map((x: any) => x.value + x.checked).join())
        const before = await html(), n = requests + dialogs + choosers + downloads
        await b.click({ timeout: 5000 }).catch((e) => problems.push(`${l}: ${String(e).slice(0, 160)}`))
        await page.waitForTimeout(350)
        if (requests + dialogs + choosers + downloads === n && (await html()) === before && !['true'].includes((await b.getAttribute('aria-selected').catch(() => null)) ?? '')) dead.push(`${l}#${nth}`)
        else log.push(`${l}: ok`)
        const close = page.getByRole('button', { name: 'ปิดตัวอย่าง' }); if (await close.isVisible().catch(() => false)) await close.click()
      }
      console.log(file, panel, labels.length, 'controls |', log.filter((x) => !x.endsWith('ok')).join(', '), '| dead:', dead.join(', '))
      expect(problems).toEqual([]); expect(dead).toEqual([])
    })

test('every toolbar button works', async ({ page }) => {
  const problems: string[] = []; page.on('pageerror', (e) => problems.push(e.message)); page.on('response', (r) => { if (r.status() >= 500) problems.push(r.url()) })
  let events = 0; page.on('request', () => events++); page.on('dialog', (d) => { events++; void d.dismiss() }); page.on('filechooser', () => events++); page.on('download', () => events++)
  await start(page, 'text.pdf'); const dead: string[] = []
  const labels = await page.locator('header button:visible, footer button:visible').evaluateAll((b) => b.map((x) => (x.getAttribute('aria-label') || x.textContent || '').trim()))
  labels.sort((a, b) => +(a === 'ไฟล์') - +(b === 'ไฟล์'))  // leaves the editor, so last
  for (const l of labels) {
    await page.keyboard.press('Escape'); await idle(page)
    const b = page.locator('header, footer').getByRole('button', { name: l, exact: true }).first()
    if (!/กลับ|ซ้ำ/.test(l)) await expect(b).toBeEnabled({ timeout: 15_000 }).catch(() => {})
    if (!(await b.isVisible().catch(() => false)) || (await b.isDisabled()) || (l === 'เลือก' && (await b.getAttribute('aria-pressed')) === 'true')) { console.log('skip', l); continue }
    const html = () => page.evaluate(() => document.documentElement.outerHTML + String(document.fullscreenElement)); const before = await html(), n = events
    await b.click(); await page.waitForTimeout(300)
    if ((await html()) === before && events === n) dead.push(l)
    if (l === 'Language') await page.getByRole('button', { name: 'Language' }).click()
    if (await page.evaluate(() => !!document.fullscreenElement)) await page.evaluate(() => document.exitFullscreen())
  }
  console.log(labels.length, 'toolbar buttons; no effect:', dead); expect(problems).toEqual([]); expect(dead).toEqual([])
})
