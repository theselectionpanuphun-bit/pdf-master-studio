// Facebook picture (4:5). Uses the manual's screenshots: node docs/promo/build.mjs
import { createRequire } from 'node:module'
import path from 'node:path'
import { writeFileSync } from 'node:fs'
import { fileURLToPath, pathToFileURL } from 'node:url'
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..'), req = createRequire(path.join(root, 'apps/web/package.json'))
const { chromium } = req('@playwright/test'), React = req('react'), { renderToStaticMarkup } = req('react-dom/server'), L = req('lucide-react')
const url = (p) => pathToFileURL(path.join(root, p)).href
const icon = (n) => renderToStaticMarkup(React.createElement(L[n], { size: 40, strokeWidth: 2 }))
const items = [
  ['FilePenLine', 'แก้ข้อความใน PDF', 'แก้คำเดิม เพิ่มข้อความ ใส่รูป'],
  ['ScanText', 'OCR ไทย + อังกฤษ', 'ถอดข้อความจากเอกสารสแกน'],
  ['Images', 'รูปถ่ายเป็น PDF', 'รวมหลายรูป ปรับเอียง ลบเงา'],
  ['Sheet', 'ส่งออก Word / Excel', 'ดึงตารางไปคำนวณต่อได้'],
  ['FileDiff', 'เทียบเอกสาร 2 ฉบับ', 'ชี้จุดที่ข้อความต่างกัน'],
  ['EyeOff', 'ปิดทับข้อมูลลับ', 'ลบออกจากไฟล์จริง ไม่ใช่แค่บัง'],
]
const html = `<!doctype html><meta charset="utf-8"><style>
@font-face{font-family:S;src:url(${url('assets/fonts/Sarabun-Regular.ttf')})}@font-face{font-family:S;font-weight:700;src:url(${url('assets/fonts/Sarabun-Bold.ttf')})}
*{box-sizing:border-box;margin:0}body{width:1080px;height:1350px;font-family:S;background:#f3f8f6;color:#12302c;position:relative;overflow:hidden}
.top{position:absolute;inset:0 0 auto;height:640px;background:#0b4a43}
.in{position:relative;padding:52px 60px 0}
.brand{display:flex;align-items:center;gap:14px;color:#fff;font-size:30px;font-weight:700}.brand img{width:52px;background:#fff;border-radius:12px;padding:5px}
.free{margin-left:auto;background:#ffc93c;color:#2b2100;font-size:32px;line-height:1;padding:14px 26px 16px;border-radius:14px}
h1{color:#fff;white-space:nowrap;font-size:78px;line-height:1.28;margin-top:22px}
.sub{color:#bfe9e0;font-size:33px;line-height:1.5;margin-top:4px}
.shot{margin-top:28px;height:520px;border-radius:16px;overflow:hidden;box-shadow:0 18px 44px #06302b59;border:1px solid #cfdeda;background:#fff}.shot img{width:100%;display:block}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:26px 36px;margin-top:38px}
.f{display:flex;gap:18px;align-items:center}.f i{flex:none;width:72px;height:72px;border-radius:16px;background:#d5f0e9;color:#0f766e;display:grid;place-items:center}
.f b{display:block;font-size:32px;line-height:1.35}.f span{font-size:25px;line-height:1.4;color:#47625d}
.foot{position:absolute;left:0;right:0;bottom:0;height:112px;padding:0 60px;background:#0b4a43;color:#fff;display:flex;align-items:center;justify-content:space-between;font-size:28px}.foot b{font-size:30px}.foot span{color:#bfe9e0}
</style><div class="top"></div><div class="in">
<div class="brand"><img src="${url('assets/icon.png')}">PDF Master Studio<div class="free">ใช้ฟรี</div></div>
<h1>งาน PDF จบในโปรแกรมเดียว</h1><p class="sub">ทำงานในเครื่องคุณ ไม่ต้องต่อเน็ต ไม่ส่งเอกสารขึ้นคลาวด์</p>
<div class="shot"><img src="${url('build/manual/shots/editor.png')}"></div>
<div class="grid">${items.map(([i, a, b]) => `<div class="f"><i>${icon(i)}</i><div><b>${a}</b><span>${b}</span></div></div>`).join('')}</div>
</div><div class="foot"><b>สำหรับ Windows 10 / 11 (64-bit)</b><span>สร้างด้วย Claude Opus 5.6</span></div>`
const work = path.join(root, 'build/tmp/promo.html'); writeFileSync(work, html)
const b = await chromium.launch({ channel: 'chrome' }), p = await b.newPage({ viewport: { width: 1080, height: 1350 }, deviceScaleFactor: 2 })
await p.goto(pathToFileURL(work).href); await p.evaluate(() => document.fonts.ready)
console.log(await p.evaluate(() => { const r = document.createRange(); r.selectNodeContents(document.querySelector('h1')); return r.getBoundingClientRect().right }), await p.evaluate(() => [document.querySelector('.grid').getBoundingClientRect().bottom, document.querySelector('.foot').getBoundingClientRect().top, document.querySelector('h1').getBoundingClientRect().height]))
await p.screenshot({ path: path.join(root, 'docs/promo/facebook-post.png') }); await b.close()
