// Lays out the manual from build/manual/figures.json and prints docs/PDF-Master-Studio-User-Manual.pdf
//   node docs/manual/capture.mjs && node docs/manual/build.mjs
import { spawnSync } from 'node:child_process'
import { readFileSync, writeFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import path from 'node:path'
import { pathToFileURL } from 'node:url'
import { chapters, cover } from './content.mjs'

const root = path.resolve(import.meta.dirname, '../..'), work = path.join(root, 'build/manual'), out = path.join(root, 'docs/PDF-Master-Studio-User-Manual.pdf')
const { chromium } = createRequire(path.join(root, 'apps/web/package.json'))('@playwright/test')
const figs = JSON.parse(readFileSync(path.join(work, 'figures.json'), 'utf8')), used = new Set()
const url = (...p) => pathToFileURL(path.join(root, ...p)).href
const RED = '#d6204e'

function picture(id, maxH = 235) {
  const f = figs[id]
  if (!f) throw new Error('no figure ' + id)
  used.add(id)
  const it = f.items.map((x, i) => {

    const side = x.side ?? 'b'
    const x0 = Math.max(0, x.x) // a control may start outside the picture
    return { ...x, x: x0, w: x.w - (x0 - x.x), n: i + 1, side, cx: x0 + (x.w - (x0 - x.x)) / 2, cy: x.y + x.h / 2 }
  })
  // badges are drawn in picture pixels: keep them the same size on paper
  const wide = f.w > 400, gl = it.some((x) => x.side === 'l'), gr = it.some((x) => x.side === 'r'), gt = it.some((x) => x.side === 't'), gb = it.some((x) => x.side === 'b')
  let mm = wide ? Math.min(174 / (f.w * 1.04), 0.2) : 0.22
  mm = Math.min(mm, maxH / (f.h * 1.05))
  if (f.kind === 'bar') mm = 168 / f.w > 0.32 ? 0.32 : 168 / f.w
  const R = 2.35 / mm, G = R * 3.4, L = gl ? G : R * .4, T = gt ? G : R * .4, Rr = gr ? G : R * .4, B = gb ? G : R * .4
  const W = f.w + L + Rr, H = f.h + T + B
  const spread = (list, key, lo, hi) => {
    list.sort((a, b) => a[key] - b[key]); let last = lo - 9e9
    for (const x of list) { x.p = Math.max(x[key], last + R * 2.25, lo); last = x.p }
    let next = hi + R * 2.25
    for (const x of [...list].reverse()) { x.p = Math.min(x.p, next - R * 2.25); next = x.p }
  }
  for (const s of ['l', 'r']) spread(it.filter((x) => x.side === s), 'cy', -T + R, f.h + B - R)
  for (const s of ['t', 'b']) spread(it.filter((x) => x.side === s), 'cx', -L + R, f.w + Rr - R)
  const sw = .35 / mm, g = []
  for (const x of it) {
    const pad = .3 / mm, pl = x.side === 'l' ? .9 / mm : pad, big = x.side === 'on'
    g.push(`<rect x="${x.x - pl}" y="${x.y - pad}" width="${x.w + pad + pl}" height="${x.h + 2 * pad}" rx="${.7 / mm}" fill="none" stroke="${RED}" stroke-width="${big ? sw * 1.4 : sw}"/>`)
    let bx, by, ex, ey
    if (x.side === 'l') { bx = -L + R * 1.2; by = x.p; ex = x.x - pl; ey = Math.min(Math.max(by, x.y + 2), x.y + x.h - 2) }
    else if (x.side === 'r') { bx = f.w + Rr - R * 1.2; by = x.p; ex = x.x + x.w + pad; ey = Math.min(Math.max(by, x.y + 2), x.y + x.h - 2) }
    else if (x.side === 't') { bx = x.p; by = -T + R * 1.2; ey = x.y - pad; ex = Math.min(Math.max(bx, x.x + 2), x.x + x.w - 2) }
    else if (x.side === 'b') { bx = x.p; by = f.h + B - R * 1.2; ey = x.y + x.h + pad; ex = Math.min(Math.max(bx, x.x + 2), x.x + x.w - 2) }
    else { bx = Math.min(x.cx, x.x + R * 3); by = x.cy < R * 3 ? x.cy : x.y + R * 2.2; if (x.h < R * 4) { bx = x.cx; by = x.cy } }
    if (x.side !== 'on') g.push(`<path d="M${bx} ${by}L${ex} ${ey}" stroke="${RED}" stroke-width="${sw}"/><circle cx="${ex}" cy="${ey}" r="${sw * 1.5}" fill="${RED}"/>`)
    x.badge = `<circle cx="${bx}" cy="${by}" r="${big ? R * 1.35 : R}" fill="${RED}" stroke="#fff" stroke-width="${sw}"/><text x="${bx}" y="${by}" dy=".36em" text-anchor="middle" font-size="${R * (big ? 1.6 : 1.2)}" font-weight="700" fill="#fff">${x.n}</text>`
  }
  const svg = `<svg viewBox="${-L} ${-T} ${W} ${H}" style="width:${W * mm}mm;height:${H * mm}mm" role="img" aria-label="ภาพหน้าจอ ${id}"><image href="${url('build/manual/shots', id + '.png')}" width="${f.w}" height="${f.h}"/><rect width="${f.w}" height="${f.h}" fill="none" stroke="#cbd5e1" stroke-width="${sw * .7}"/>${g.join('')}${it.map((x) => x.badge).join('')}</svg>`
  return { svg, items: it, wide: wide || f.kind === 'bar' }
}
const legend = (items, two) => items.length ? `<ol class="legend ${two ? 'two' : ''}">${items.map((x) => `<li><b class="n">${x.n}</b><span><b>${x.title}</b> ${x.text}</span></li>`).join('')}</ol>` : ''
/** A picture with its numbered explanation; extra HTML goes under the legend. */
export const F = (id, caption, extra = '', maxH) => {
  const p = picture(id, maxH), cap = `<figcaption>${caption}</figcaption>`
  return p.wide ? `<div class="group"><figure class="stack">${p.svg}${cap}</figure>${legend(p.items, p.items.length > 3)}</div>${extra}` : `<div class="beside"><figure>${p.svg}${cap}</figure><div>${legend(p.items)}${extra}</div></div>`
}
const row = (...ids) => `<div class="pair">${ids.map(([id, cap, h]) => { const p = picture(id, h); return `<figure>${p.svg}<figcaption>${cap}</figcaption>${legend(p.items)}</figure>` }).join('')}</div>`

const list = chapters({ F, row })
const toc = (pages = {}) => `<section class="toc"><h1>สารบัญ</h1>${list.map((c, i) => `<a class="c" href="#c${i}"><span>${i + 1}. ${c.title}</span><i></i><b>${pages['c' + i] ?? ''}</b></a>${c.parts.filter((p) => p.title).map((p, j) => `<a href="#c${i}s${c.parts.indexOf(p)}"><span>${p.title}</span><i></i><b>${pages[`c${i}s${c.parts.indexOf(p)}`] ?? ''}</b></a>`).join('')}`).join('')}</section>`
const html = (pages) => `<!doctype html><html lang="th"><head><meta charset="utf-8"><title>คู่มือการใช้งาน PDF MASTER STUDIO</title><style>
@font-face{font-family:Sarabun;src:url(${url('assets/fonts/Sarabun-Regular.ttf')})}
@font-face{font-family:Sarabun;font-weight:700;src:url(${url('assets/fonts/Sarabun-Bold.ttf')})}
@page{size:A4;margin:16mm 16mm 17mm;@bottom-left{content:"PDF MASTER STUDIO 1.2.1 • คู่มือการใช้งาน";font:8.5pt Sarabun;color:#64748b}@bottom-right{content:"หน้า " counter(page);font:8.5pt Sarabun;color:#64748b}}
@page cover{margin:0;@bottom-left{content:""}@bottom-right{content:""}}
*{box-sizing:border-box}body{margin:0;font:10.5pt/1.55 Sarabun;color:#1e293b;print-color-adjust:exact;-webkit-print-color-adjust:exact}
h1{font-size:20pt;line-height:1.3;color:#0f766e;margin:0 0 3mm;padding:2mm 0;border-bottom:.6mm solid #0f766e}h2{font-size:14pt;line-height:1.35;margin:5mm 0 2mm;padding-top:2mm;break-after:avoid}h3{font-size:11.5pt;margin:4mm 0 1mm;break-after:avoid}
p{margin:0 0 2.5mm}section.ch{break-before:page}
figure{margin:2mm 0;break-inside:avoid}figure.stack{text-align:center;break-after:avoid}figcaption{font-size:9pt;color:#64748b;text-align:center;margin-top:.5mm}svg{display:inline-block;max-width:100%}
.beside{display:grid;grid-template-columns:auto 1fr;gap:5mm;align-items:start;break-inside:avoid;margin:2mm 0 4mm}.beside figure{margin:0}
.legend{break-before:avoid;list-style:none;margin:0 0 3mm;padding:0}.legend li{display:flex;gap:2mm;margin-bottom:1.6mm;break-inside:avoid;line-height:1.45;font-size:10pt}.legend.two{columns:2;column-gap:7mm}.n{flex:none;width:4.9mm;height:4.9mm;border-radius:50%;background:${RED};color:#fff;font-size:8pt;line-height:4.9mm;text-align:center;margin-top:.3mm}
ol.steps{margin:0 0 3mm;padding-left:6mm}ol.steps li{margin-bottom:1mm;padding-left:1mm}ol.steps li::marker{font-weight:700;color:#0f766e}ul{margin:0 0 3mm;padding-left:5mm}
.note,.warn{border-radius:2mm;padding:2.2mm 3.5mm;margin:2.5mm 0 3.5mm;break-inside:avoid}.note{background:#e6f5f3}.warn{background:#fff3e0}.note:before{content:"เคล็ดลับ  ";font-weight:700;color:#0f766e}.warn:before{content:"ข้อควรระวัง  ";font-weight:700;color:#b45309}
table{border-collapse:collapse;width:100%;margin:1.5mm 0 4mm}th,td{border:.25mm solid #cbd5e1;padding:1.3mm 2.5mm;text-align:left;vertical-align:top;font-size:10pt;line-height:1.45}th{background:#0f766e;color:#fff}tr{break-inside:avoid}thead{display:table-header-group}td:first-child{font-weight:700;white-space:nowrap}
.group,.pair,table{break-inside:avoid}.group{padding-bottom:.1mm}.pair{display:flex;gap:8mm;justify-content:center;align-items:flex-start}.pair figure{text-align:center}.pair .legend{text-align:left;margin-top:2mm;max-width:80mm}
kbd{font:700 9.5pt Sarabun;border:.25mm solid #94a3b8;border-radius:1mm;padding:0 1.4mm;background:#f8fafc;white-space:nowrap}
.cover{page:cover;height:297mm;padding:52mm 24mm 24mm;background:#0f766e;color:#fff;display:flex;flex-direction:column}.cover .ico{width:30mm;height:30mm;background:#fff;border-radius:5mm;padding:4mm;margin-bottom:12mm}.cover .ico img{width:100%}.cover h1{border:0;color:#fff;font-size:34pt;margin:0;padding:0}.cover p{font-size:15pt;margin:2mm 0}.cover .pic{margin-top:14mm;border-radius:2mm;overflow:hidden;box-shadow:0 4mm 12mm #0006}.cover .pic img{width:100%;margin:0;display:block}.cover small{margin-top:auto;font-size:10.5pt}
.toc{break-before:page}.toc h1{column-span:all}.toc{columns:2;column-gap:9mm}.toc a{break-inside:avoid;display:flex;align-items:baseline;color:inherit;text-decoration:none;padding-left:6mm;line-height:1.5;font-size:10pt}.toc a.c{padding-left:0;font-weight:700;margin-top:1.4mm;font-size:11pt}.toc i{flex:1;border-bottom:.25mm dotted #94a3b8;margin:0 2mm}.toc b{font-weight:inherit}
</style></head><body>${cover({ icon: url('apps/web/public/icon.svg'), shot: url('build/manual/shots/editor.png') })}${toc(pages)}${list.map((c, i) => `<section class="ch" id="c${i}"><h1>${i + 1}. ${c.title}</h1>${c.intro ?? ''}${c.parts.map((p, j) => `<section id="c${i}s${j}">${p.title ? `<h2>${p.title}</h2>` : ''}${p.html}</section>`).join('')}</section>`).join('')}</body></html>`

const browser = await chromium.launch({ channel: 'chrome' }), page = await browser.newPage(), file = path.join(work, 'manual.html')
const print = async (pages) => { writeFileSync(file, html(pages)); await page.goto(pathToFileURL(file).href); await page.evaluate(() => document.fonts.ready); await page.pdf({ path: out, preferCSSPageSize: true, printBackground: true, outline: true, tagged: true }) }
// first pass finds the page numbers, second prints them
const probe = () => JSON.parse(spawnSync(path.join(root, '.venv/Scripts/python.exe'), ['-c', `
import json,sys,pymupdf
d=pymupdf.open(sys.argv[1]); r=[]
for p in d:
    r += [l.get('page', d.resolve_link(l.get('uri') or '#'+(l.get('nameddest') or ''))[0]) + 1 for l in p.get_links() if l['kind'] in (pymupdf.LINK_GOTO, pymupdf.LINK_NAMED)]
print(json.dumps({'links': r, 'pages': len(d)}))`, out], { encoding: 'utf8' }).stdout)
const ids = list.flatMap((c, i) => [`c${i}`, ...c.parts.flatMap((p, j) => p.title ? [`c${i}s${j}`] : [])])
await print({})
const a = probe(); if (a.links.length !== ids.length) throw new Error(`TOC links ${a.links.length} != ${ids.length}`)
const nums = Object.fromEntries(ids.map((x, i) => [x, a.links[i]]))
await print(nums)
const b = probe(); await browser.close()
if (JSON.stringify(a) !== JSON.stringify(b)) throw new Error('page numbers moved between passes')
const unused = Object.keys(figs).filter((x) => !used.has(x)); if (unused.length) throw new Error('pictures not used: ' + unused)
console.log(out, b.pages, 'pages')
