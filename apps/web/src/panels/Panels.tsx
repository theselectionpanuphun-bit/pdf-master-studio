import { FilePlus2, ImagePlus, RotateCcw, RotateCw, ScanLine, Trash2 } from 'lucide-react'
import { useEffect, useState } from 'react'
import { api } from '../api'
import { insertAsset } from '../components/Viewer'
import { askPassword, get, goto, guard, loadDetail, runOp, set, t, toast, useStore } from '../store'
import type { DocItem } from '../types'
import { Check, Num, OpButtons, pickFile, Row, Slider, useScope } from '../ui'
import { ObjectActions, StyleEditor, useSelectedObject } from './TextPanel'

const sizes = ['A4', 'A3', 'A5', 'Letter', 'Legal', 'Custom']

export function ImagePanel() {
  const obj = useSelectedObject()
  return (
    <div>
      <button className="btn btn-primary w-full" onClick={async () => { const [f] = await pickFile('image/png,image/jpeg,image/bmp,image/webp'); if (f) await insertAsset(f, get().page) }}><ImagePlus size={16} />{t('เพิ่มรูปภาพ', 'Add image')}</button>
      <p className="mute my-3">{t('JPG, PNG, BMP, WEBP — โลโก้ ลายเซ็น ตราประทับ หรือลากไฟล์มาวางบนหน้าได้เลย', 'JPG, PNG, BMP, WEBP — logo, signature, stamp. You can also drop files on the page')}</p>
      {obj?.type === 'image' ? <ImageProps key={obj.id} /> : <p className="mute">{t('คลิกรูปบนหน้าเพื่อแก้ไข', 'Click an image on the page to edit it')}</p>}
      <Watermark />
    </div>
  )
}

function ImageProps() {
  const obj = useSelectedObject()!, n = useStore((s) => s.selObj!.page)
  const [op, setOp] = useState(Math.round((obj.opacity ?? 1) * 100)), [crop, setCrop] = useState((obj.crop ?? [0, 0, 0, 0]).map((v) => Math.round(v * 100))), [rot, setRot] = useState(Math.round(obj.box.rotation * 10) / 10)
  useEffect(() => { setRot(Math.round(obj.box.rotation * 10) / 10) }, [obj])
  return (
    <div>
      <h3 className="h">{t('รูปภาพที่เลือก', 'Selected image')}</h3>
      <Slider label={t('ความทึบ %', 'Opacity %')} value={op} onChange={setOp} />
      <Row label={t('หมุน (°)', 'Rotation (°)')}><Num value={rot} min={-360} max={360} onChange={setRot} /></Row>
      <div className="mute mb-1">{t('Crop รูป (%)', 'Crop image (%)')}</div>
      {[t('ซ้าย', 'Left'), t('บน', 'Top'), t('ขวา', 'Right'), t('ล่าง', 'Bottom')].map((l, i) => <Slider key={l} label={l} value={crop[i]} max={90} onChange={(v) => setCrop(crop.map((c, j) => (j === i ? v : c)))} />)}
      <OpButtons op="update_object" disabled={crop[0] + crop[2] > 95 || crop[1] + crop[3] > 95} params={() => {
        const o = obj.crop ?? [0, 0, 0, 0], c = crop.map((v) => v / 100), b = obj.box // keep the visible part at the same scale
        const w = (b.w * (1 - c[0] - c[2])) / (1 - o[0] - o[2]), h = (b.h * (1 - c[1] - c[3])) / (1 - o[1] - o[3])
        return { page: n, id: obj.id, opacity: op / 100, crop: c, box: { x: b.x + (b.w - w) / 2, y: b.y + (b.h - h) / 2, w, h, rotation: rot } }
      }} />
      <ObjectActions obj={obj} />
    </div>
  )
}

function Watermark() {
  const [text, setText] = useState(t('สำเนา', 'COPY')), [angle, setAngle] = useState(-45), scope = useScope('all'), base = useStore((s) => s.style)
  const [st, setSt] = useState({ ...base, size: 72, color: '#888888', opacity: 0.3, bold: true, padding: 0 })
  const [open, setOpen] = useState(false)
  return (
    <details className="mt-4 border-t pt-3" style={{ borderColor: 'var(--line)' }} onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary className="font-semibold cursor-pointer">{t('ลายน้ำข้อความ', 'Text watermark')}</summary>
      {open && <div className="mt-2">
        <Row label={t('ข้อความ', 'Text')}><input className="field" value={text} onChange={(e) => setText(e.target.value)} /></Row>
        <Row label={t('มุม (°)', 'Angle (°)')}><Num value={angle} min={-180} max={180} onChange={setAngle} /></Row>
        <StyleEditor style={st} onChange={(p) => setSt({ ...st, ...p })} />{scope.el}
        <OpButtons op="watermark" disabled={!text.trim() || !scope.valid} params={() => ({ text, angle, style: st, pages: scope.pages })} />
        <button className="btn w-full mt-2" onClick={() => runOp('remove_group', { group: 'watermark' })}>{t('ลบลายน้ำทั้งหมด', 'Remove watermarks')}</button>
      </div>}
    </details>
  )
}

export function PagesPanel() {
  const scope = useScope(), page = useStore((s) => s.page), total = useStore((s) => s.doc!.pages.length), locked = useStore((s) => s.busy || !!s.job)
  const [before, setBefore] = useState(1), [size, setSize] = useState('A4'), [cw, setCw] = useState(595), [ch, setCh] = useState(842), [scale, setScale] = useState(true), [orient, setOrient] = useState('auto')
  const all = () => scope.pages ?? Array.from({ length: total }, (_, i) => i + 1)
  const B = ({ op, p, children, danger }: { op: string; p?: () => object; children: React.ReactNode; danger?: boolean }) => <button className={`btn ${danger ? 'btn-danger' : ''}`} disabled={locked || !scope.valid} onClick={() => runOp(op, { pages: scope.pages, ...p?.() })}>{children}</button>
  const custom = size === 'Custom' ? { width: cw, height: ch } : {}
  const attach = async (fn: (id: string, pages: number | null, password?: string) => Promise<unknown>) => {
    const [f] = await pickFile('application/pdf,.pdf')
    if (!f) return
    const a = await guard(() => api.upload<{ id: string; type: string; pages: number | null; encrypted?: boolean }>('/assets', f))
    if (a?.type !== 'pdf') { if (a) toast(t('กรุณาเลือกไฟล์ PDF', 'Choose a PDF file'), 'error'); return }
    const pw = a.encrypted ? await askPassword(`${f.name}\n${t('ไฟล์นี้ต้องใช้รหัสผ่าน', 'This file needs a password')}`) : undefined
    if (pw !== null) await fn(a.id, a.pages, pw)
  }
  return (
    <div>
      {scope.el}
      <div className="grid grid-cols-2 gap-2">
        <B op="rotate_pages" p={() => ({ angle: 270 })}><RotateCcw size={15} />{t('หมุนซ้าย', 'Left')}</B><B op="rotate_pages" p={() => ({ angle: 90 })}><RotateCw size={15} />{t('หมุนขวา', 'Right')}</B>
        <B op="duplicate_pages">{t('ทำสำเนา', 'Duplicate')}</B><B op="delete_pages" danger><Trash2 size={15} />{t('ลบหน้า', 'Delete')}</B>
        <button className="btn" disabled={locked || !scope.valid} onClick={() => guard(async () => { const r = await api.post<DocItem[]>(`/documents/${get().doc!.id}/split`, { mode: 'ranges', ranges: [all()] }); toast(t('แยกเป็นเอกสารใหม่: ', 'New document: ') + r[0].name) })}>{t('แยกเป็นไฟล์ใหม่', 'Extract')}</button>
        <button className="btn" disabled={locked} onClick={() => set({ dialog: 'split' })}>{t('แบ่งเอกสาร…', 'Split…')}</button>
      </div>
      <h3 className="h">{t('ย้ายหน้า', 'Move pages')}</h3>
      <div className="flex gap-2 items-center"><span className="mute whitespace-nowrap">{t('ไปไว้ก่อนหน้า', 'Before page')}</span><Num value={before} min={1} max={total + 1} onChange={setBefore} /><button className="btn" disabled={locked || !scope.valid} onClick={() => runOp('move_pages', { pages: all(), before })}>{t('ย้าย', 'Move')}</button></div>
      <h3 className="h">{t('แทรก / รวม', 'Insert / merge')}</h3>
      <div className="grid grid-cols-2 gap-2">
        <button className="btn" disabled={locked} onClick={() => runOp('insert_blank', { before: page + 1 })}><FilePlus2 size={15} />{t('หน้าว่าง', 'Blank page')}</button>
        <button className="btn" disabled={locked} onClick={() => attach((id, _, password) => runOp('insert_document', { asset_id: id, before: page + 1, password }))}>{t('แทรก PDF', 'Insert PDF')}</button>
        <button className="btn col-span-2" disabled={locked} onClick={() => set({ dialog: 'images' })}><ImagePlus size={15} />{t('แทรกรูปภาพเป็นหน้า…', 'Insert pictures as pages…')}</button>
        <button className="btn col-span-2" disabled={locked} onClick={() => attach((id, n, password) => { const s = +(prompt(t(`ใช้หน้าใดของไฟล์ใหม่ (1–${n ?? '…'})`, `Which page of the new file (1–${n ?? '…'})`), '1') ?? 0); return s ? runOp('replace_page', { page, asset_id: id, source_page: s, password }) : Promise.resolve() })}>{t('แทนที่หน้าปัจจุบันจาก PDF…', 'Replace this page from PDF…')}</button>
      </div>
      <h3 className="h">{t('ปรับขนาดหน้า', 'Resize pages')}</h3>
      <Row label={t('ขนาด', 'Size')}><select className="field" value={size} onChange={(e) => setSize(e.target.value)}>{sizes.map((s) => <option key={s}>{s}</option>)}</select></Row>
      {size === 'Custom' ? <Row label={t('กว้าง × สูง pt', 'W × H pt')}><span className="flex gap-1"><Num value={cw} min={11} max={14400} onChange={setCw} /><Num value={ch} min={11} max={14400} onChange={setCh} /></span></Row>
        : <Row label={t('แนว', 'Orientation')}><select className="field" value={orient} onChange={(e) => setOrient(e.target.value)}><option value="auto">{t('ตามเดิม', 'Keep')}</option><option value="portrait">{t('แนวตั้ง', 'Portrait')}</option><option value="landscape">{t('แนวนอน', 'Landscape')}</option></select></Row>}
      <Check label={t('ย่อ/ขยายเนื้อหาให้พอดี', 'Scale content to fit')} checked={scale} onChange={setScale} />
      <OpButtons op="resize_pages" disabled={!scope.valid} params={() => ({ pages: scope.pages, size, orientation: orient, scale_content: scale, ...custom })} />
      <button className="btn w-full mt-4" onClick={() => set({ dialog: 'header' })}>{t('เลขหน้า / Header / Footer…', 'Page numbers / header / footer…')}</button>
    </div>
  )
}

export function CropPanel() {
  const crop = useStore((s) => s.crop), page = useStore((s) => s.doc!.pages[s.page - 1]), scope = useScope(), [perm, setPerm] = useState(false)
  const [mode, setMode] = useState('both'), [pad, setPad] = useState(12), [uniform, setUniform] = useState(false), [cw, setCw] = useState(595), [ch, setCh] = useState(842)
  useEffect(() => { set({ tool: 'crop' }); return () => { if (get().tool === 'crop') set({ tool: 'select' }) } }, [])
  const put = (k: keyof typeof crop) => (v: number) => set({ crop: { ...get().crop, [k]: v } })
  const zero = { left: 0, top: 0, right: 0, bottom: 0 }
  const bySize = (w: number, h: number) => { const x = Math.max(0, (page.w - w) / 2), y = Math.max(0, (page.h - h) / 2); set({ crop: { left: x, right: x, top: y, bottom: y } }) }
  const dims: Record<string, [number, number]> = { A4: [595.28, 841.89], A3: [841.89, 1190.55], A5: [419.53, 595.28], Letter: [612, 792], Legal: [612, 1008], Custom: [cw, ch] }
  const empty = !(crop.left || crop.top || crop.right || crop.bottom)
  return (
    <div>
      <p className="mute mb-2">{t('ลากบนหน้าเพื่อกำหนดกรอบ หรือใส่ค่าที่ตัดออก (pt)', 'Drag on the page, or type the amount to trim (pt)')}</p>
      <div className="grid grid-cols-2 gap-x-3">{([['top', t('บน', 'Top')], ['bottom', t('ล่าง', 'Bottom')], ['left', t('ซ้าย', 'Left')], ['right', t('ขวา', 'Right')]] as const).map(([k, l]) => <label key={k} className="mb-2"><span className="mute">{l}</span><Num value={Math.round(crop[k] * 10) / 10} min={0} max={k === 'top' || k === 'bottom' ? page.h - 10 : page.w - 10} onChange={put(k)} label={l} /></label>)}</div>
      <Row label={t('ตามขนาด', 'To size')}><select className="field" value="" onChange={(e) => { const d = dims[e.target.value]; if (d) bySize(...d) }}><option value="">—</option>{sizes.map((s) => <option key={s}>{s}</option>)}</select></Row>
      <Row label={t('Custom กว้าง×สูง', 'Custom W×H')}><span className="flex gap-1"><Num value={cw} min={10} onChange={setCw} /><Num value={ch} min={10} onChange={setCh} /></span></Row>
      {scope.el}
      <fieldset className="mb-2"><legend className="mute">{t('วิธี Crop', 'Method')}</legend>
        <label className="flex gap-2 my-1"><input type="radio" checked={!perm} onChange={() => setPerm(false)} />{t('ปรับกรอบหน้า (คืนค่าได้)', 'Page box only (reversible)')}</label>
        <label className="flex gap-2"><input type="radio" checked={perm} onChange={() => setPerm(true)} />{t('ตัดถาวร (ลบเนื้อหานอกกรอบ)', 'Permanent (destroys content outside)')}</label></fieldset>
      <OpButtons op="crop" disabled={empty || !scope.valid} params={() => ({ ...crop, pages: scope.pages, permanent: perm })} after={() => set({ crop: zero })} />
      <div className="grid grid-cols-2 gap-2 mt-2"><button className="btn" disabled={!Object.values(crop).some(Boolean)} onClick={() => set({ crop: zero })}>{t('ล้างกรอบ', 'Clear')}</button><button className="btn" disabled={!scope.valid} onClick={() => runOp('reset_crop', { pages: scope.pages })}>{t('คืนค่า Crop เดิม', 'Reset crop')}</button></div>
      <h3 className="h">Auto Crop</h3>
      <Row label={t('ตัดออก', 'Remove')}><select className="field" value={mode} onChange={(e) => setMode(e.target.value)}><option value="both">{t('ขอบขาวและขอบดำ', 'White margins + black borders')}</option><option value="white">{t('ขอบขาว', 'White margins')}</option><option value="black">{t('ขอบดำ', 'Black borders')}</option></select></Row>
      <Row label={t('เว้นขอบ (pt)', 'Padding (pt)')}><Num value={pad} min={0} max={200} onChange={setPad} /></Row>
      <Check label={t('ทุกหน้าขนาดเท่ากัน', 'Same size for every page')} checked={uniform} onChange={setUniform} />
      <OpButtons op="auto_crop" disabled={!scope.valid} params={() => ({ mode, padding: pad, uniform, pages: scope.pages, permanent: perm })} />
    </div>
  )
}

const ENH0 = { remove_black_border: false, restore: 0, remove_shadow: 0, remove_background: 0, whiten: 0, denoise: 0, remove_noise: 0, auto_contrast: 0, brightness: 0, contrast: 0, sharpness: 0, text_sharpen: 0, color_mode: 'keep', threshold: 0, adaptive_strength: 50, upscale: 1 }

export function ScanPanel() {
  const desktop = useStore((s) => s.config!.mode === 'desktop')
  const [angle, setAngle] = useState(0), [e, setE] = useState(ENH0), [raster, setRaster] = useState(false), [presets, setPresets] = useState<Record<string, object>>({})
  const rot = useScope(), enh = useScope(), detail = useStore((s) => s.detail[s.page]), tool = useStore((s) => s.tool), corners = useStore((s) => s.corners), page = useStore((s) => s.page), [size, setSize] = useState('auto')
  useEffect(() => { void guard(async () => setPresets(await api.get('/enhance-presets')), false); return () => { if (get().tool === 'perspective') set({ tool: 'select' }) } }, [])
  const S = (k: keyof typeof ENH0, l: string, min = 0) => <Slider label={l} min={min} value={e[k] as number} onChange={(v) => setE({ ...e, [k]: v })} />
  const names: Record<string, string> = { document_cleanup: t('ทำความสะอาดเอกสาร', 'Document cleanup'), photo_of_document: t('ภาพถ่ายเอกสาร', 'Photo of document'), faded_text: t('ฟื้นฟูตัวอักษรจาง', 'Restore faded text'), black_and_white: t('ขาวดำคมชัด', 'Crisp black & white') }
  return (
    <div>
      {desktop && <button className="btn w-full" onClick={() => set({ dialog: 'scanner' })}><ScanLine size={15} />{t('สแกนหน้าเพิ่มจากเครื่องสแกน…', 'Scan more pages…')}</button>}
      <h3 className="h">{t('ปรับความเอียง', 'Deskew')}</h3>
      <Slider label={t('หมุน (องศา)', 'Rotate (degrees)')} min={-15} max={15} step={0.1} value={angle} onChange={setAngle} />
      <div className="flex gap-2 mb-2"><Num value={angle} min={-15} max={15} step={0.1} onChange={setAngle} label={t('องศา', 'Degrees')} />
        <button className="btn" onClick={() => guard(async () => { const s = await api.get<{ angle: number; confidence: number }>(`/revisions/${get().doc!.revision.id}/pages/${page}/skew`); if (s.confidence < 0.15) toast(t('ตรวจแนวข้อความไม่ได้', 'No text direction found'), 'warn'); else { setAngle(Math.round(-s.angle * 10) / 10); toast(t(`เอียง ${s.angle}° (มั่นใจ ${Math.round(s.confidence * 100)}%)`, `Skew ${s.angle}° (${Math.round(s.confidence * 100)}% sure)`)) } })}><ScanLine size={15} />{t('ตรวจมุม', 'Detect')}</button></div>
      {rot.el}
      <OpButtons op="rotate_fine" disabled={!angle || !rot.valid} params={() => ({ angle, pages: rot.pages })} after={() => setAngle(0)} />
      <button className="btn w-full mt-2" disabled={!rot.valid} onClick={() => runOp('deskew', { pages: rot.pages })}>{t('Auto Deskew แต่ละหน้า', 'Auto-deskew each page')}</button>

      <h3 className="h">{t('แก้มุมมองภาพถ่าย', 'Perspective')}</h3>
      {tool !== 'perspective' ? <button className="btn w-full" onClick={() => guard(async () => { const r = await api.get<{ corners: [number, number][] | null }>(`/revisions/${get().doc!.revision.id}/pages/${page}/corners`); if (!r.corners) toast(t('หาขอบไม่พบ ลากมุมทั้ง 4 ได้เลย', 'No edges found: drag the corners'), 'warn'); set({ corners: r.corners, tool: 'perspective' }) })}>{t('หาขอบเอกสาร', 'Find page edges')}</button>
        : <><Row label={t('ขนาดผลลัพธ์', 'Output size')}><select className="field" value={size} onChange={(x) => setSize(x.target.value)}><option value="auto">Auto</option><option>A4</option><option>Letter</option></select></Row>
          <OpButtons op="perspective" disabled={!corners} params={() => ({ page, corners, size })} after={() => set({ tool: 'select' })} /><button className="btn w-full mt-2" onClick={() => set({ tool: 'select', corners: null })}>{t('ยกเลิก', 'Cancel')}</button></>}

      <h3 className="h">{t('ปรับปรุงภาพ', 'Enhance')}</h3>
      {detail && !detail.is_scanned && <p className="text-amber-600 dark:text-amber-400 mb-2">{t('หน้านี้ไม่ใช่ภาพสแกน', 'This page is not a scan')}</p>}
      <div className="grid grid-cols-2 gap-2 mb-3">{Object.entries(presets).map(([k, v]) => <button key={k} className="btn !h-auto py-1 !whitespace-normal" onClick={() => setE({ ...ENH0, ...v })}>{names[k] ?? k}</button>)}</div>
      {S('brightness', t('ความสว่าง', 'Brightness'), -100)}{S('contrast', t('คอนทราสต์', 'Contrast'), -100)}{S('auto_contrast', t('คอนทราสต์อัตโนมัติ', 'Auto contrast'))}{S('sharpness', t('ความคม', 'Sharpness'))}{S('text_sharpen', t('เพิ่มความคมตัวอักษร', 'Sharpen text'))}
      {S('denoise', t('ลด Noise', 'Denoise'))}{S('remove_noise', t('ลบจุดรบกวน', 'Remove specks'))}{S('remove_shadow', t('ลบเงา', 'Remove shadow'))}{S('remove_background', t('ลบพื้นหลัง', 'Remove background'))}{S('whiten', t('ทำพื้นขาว', 'Whiten paper'))}{S('restore', t('ฟื้นฟูภาพ', 'Restore'))}
      <Check label={t('ลบขอบดำ', 'Remove black border')} checked={e.remove_black_border} onChange={(v) => setE({ ...e, remove_black_border: v })} />
      <Row label={t('โหมดสี', 'Colour mode')}><select className="field" value={e.color_mode} onChange={(x) => setE({ ...e, color_mode: x.target.value })}><option value="keep">{t('ตามเดิม', 'Keep')}</option><option value="grayscale">{t('ขาวเทา', 'Grayscale')}</option><option value="bw">{t('ขาวดำ', 'Black & white')}</option><option value="adaptive">{t('ขาวดำปรับตามแสง', 'Adaptive B&W')}</option></select></Row>
      {e.color_mode === 'bw' && <Slider label={t('จุดตัด (0 = อัตโนมัติ)', 'Threshold (0 = auto)')} max={255} value={e.threshold} onChange={(v) => setE({ ...e, threshold: v })} />}
      {e.color_mode === 'adaptive' && S('adaptive_strength', t('ความเข้มเส้น', 'Stroke strength'))}
      <Row label={t('เพิ่มความละเอียด', 'Upscale')}><select className="field" value={e.upscale} onChange={(x) => setE({ ...e, upscale: +x.target.value })}><option value={1}>1×</option><option value={1.5}>1.5×</option><option value={2}>2×</option><option value={3}>3×</option></select></Row>
      <Check label={t('แปลงหน้าที่ไม่ใช่สแกนเป็นภาพ', 'Convert non-scan pages to image')} checked={raster} onChange={setRaster} />
      {enh.el}
      <OpButtons op="enhance" disabled={!enh.valid} params={() => ({ ...e, rasterize: raster, pages: enh.pages })} />
      <button className="btn w-full mt-2" disabled={JSON.stringify(e) === JSON.stringify(ENH0)} onClick={() => setE(ENH0)}>{t('รีเซ็ตค่า', 'Reset')}</button>
    </div>
  )
}

export function OcrPanel() {
  const cfg = useStore((s) => s.config!), scope = useScope(), page = useStore((s) => s.page), detail = useStore((s) => s.detail[s.page]), line = useStore((s) => s.selLine), style = useStore((s) => s.style), locked = useStore((s) => s.busy || !!s.job)
  const [p, setP] = useState({ langs: 'tha+eng', dpi: 300, psm: 4, clean: true, force: false }), [auto, setAuto] = useState(false), [low, setLow] = useState(60), [draft, setDraft] = useState('')
  const ocr = detail?.ocr, sel = ocr?.lines.find((l) => l.id === line)
  useEffect(() => { set({ tool: 'ocr' }); return () => { if (get().tool === 'ocr') set({ tool: 'select', selLine: null }) } }, [])
  useEffect(() => setDraft(sel?.text ?? ''), [sel])
  const fix = () => guard(async () => { await api.put(`/revisions/${get().doc!.revision.id}/pages/${page}/ocr/${sel!.id}`, { text: draft }); await loadDetail(page, true) })
  if (!cfg.ocr.available) return <p className="text-red-600">{t('ไม่พบ Tesseract OCR ดูวิธีติดตั้งในคู่มือ', 'Tesseract OCR not found; see the installation guide')}</p>
  return (
    <div>
      <Row label={t('ภาษา', 'Language')}><select className="field" value={p.langs} onChange={(e) => setP({ ...p, langs: e.target.value })}><option value="tha+eng">{t('ไทย + อังกฤษ', 'Thai + English')}</option><option value="tha">{t('ไทย', 'Thai')}</option><option value="eng">{t('อังกฤษ', 'English')}</option></select></Row>
      <Row label="DPI"><select className="field" value={p.dpi} onChange={(e) => setP({ ...p, dpi: +e.target.value })}>{[200, 300, 400, 600].map((d) => <option key={d}>{d}</option>)}</select></Row>
      <Row label={t('รูปแบบหน้า', 'Layout')}><select className="field" value={p.psm} onChange={(e) => setP({ ...p, psm: +e.target.value })}><option value={4}>{t('คอลัมน์เดียว / ตาราง', 'Single column / tables')}</option><option value={3}>{t('หลายคอลัมน์', 'Multi-column')}</option><option value={6}>{t('ข้อความก้อนเดียว', 'One block')}</option><option value={11}>{t('ข้อความกระจาย', 'Scattered text')}</option></select></Row>
      <Check label={t('ปรับพื้นหลังก่อนอ่าน', 'Clean background first')} checked={p.clean} onChange={(clean) => setP({ ...p, clean })} />
      <Check label={t('บังคับ OCR แม้มีข้อความแล้ว', 'Force OCR on text pages')} checked={p.force} onChange={(force) => setP({ ...p, force })} />
      {scope.el}
      <OpButtons op="ocr" preview={false} disabled={!scope.valid} label={t('เริ่ม OCR', 'Run OCR')} params={() => ({ ...p, pages: scope.pages })} />
      <button className="btn w-full mt-2" disabled={!scope.valid || locked} onClick={() => runOp('make_searchable', { ...p, pages: scope.pages })}>{t('สร้าง Searchable PDF', 'Make searchable PDF')}</button>
      {ocr ? <>
        <h3 className="h">{t(`ผล OCR หน้า ${page}`, `OCR result, page ${page}`)} — <span style={{ color: ocr.confidence >= 85 ? '#16a34a' : ocr.confidence >= 70 ? '#d97706' : '#dc2626' }}>{ocr.confidence}%</span></h3>
        {sel && <div className="mb-2"><textarea className="field" rows={2} aria-label={t('แก้ข้อความ OCR', 'Correct OCR text')} value={draft} onChange={(e) => setDraft(e.target.value)} /><button className="btn btn-primary w-full mt-1" disabled={draft === sel.text} onClick={fix}>{t('บันทึกคำแก้ไข', 'Save correction')}</button></div>}
        <ul className="border rounded-md max-h-64 overflow-auto" style={{ borderColor: 'var(--line)' }} data-testid="ocr-lines">{ocr.lines.map((l) => <li key={l.id}><button className="w-full text-left px-2 py-1 flex gap-2 hover:bg-[var(--hover)]" style={l.id === line ? { background: 'var(--accent-soft)' } : undefined} onClick={() => { set({ selLine: l.id }); goto(page, l.bbox[1]) }}><span className="flex-1">{l.text}</span><span className="tabular-nums" style={{ color: l.corrected ? '#2563eb' : l.conf >= 85 ? '#16a34a' : l.conf >= 70 ? '#d97706' : '#dc2626' }}>{l.corrected ? '✓' : Math.round(l.conf)}</span></button></li>)}</ul>
        <div className="flex gap-2 mt-2"><button className="btn flex-1" onClick={() => navigator.clipboard.writeText(ocr.lines.map((l) => l.text).join('\n')).then(() => toast(t('คัดลอกแล้ว', 'Copied')))}>{t('คัดลอกข้อความ', 'Copy text')}</button><button className="btn flex-1" onClick={() => set({ dialog: 'export' })}>{t('ส่งออก Word/Excel/TXT', 'Export Word/Excel/TXT')}</button></div>
        {ocr.tables.map((tb, i) => <details key={i} className="mt-2"><summary className="cursor-pointer">{t('ตาราง', 'Table')} {i + 1} ({tb.rows.length}×{tb.rows[0]?.length})</summary><div className="overflow-auto"><table className="border-collapse mt-1">{<tbody>{tb.rows.map((r, a) => <tr key={a}>{r.map((c, b) => <td key={b} className="border px-1.5 py-0.5" style={{ borderColor: 'var(--line)' }}>{c}</td>)}</tr>)}</tbody>}</table></div></details>)}
        <h3 className="h">{t('แทนที่ข้อความในภาพสแกน', 'Replace scanned text')}</h3>
        <p className="mute mb-2">{t('ลบหมึกเดิมในภาพแล้วพิมพ์ข้อความที่ OCR ได้ด้วยฟอนต์ใหม่ ควรตรวจคำให้ถูกก่อน', 'Erases the scanned ink and prints the recognised text in a new font. Check the text first')}</p>
        <StyleEditor full={false} style={style} onChange={(x) => set({ style: { ...style, ...x } })} />
        <Check label={t('ขนาดอัตโนมัติให้เท่าของเดิม', 'Match original size')} checked={auto} onChange={setAuto} />
        <Slider label={t('ข้ามบรรทัดที่มั่นใจต่ำกว่า %', 'Skip lines below %')} value={low} onChange={setLow} />
        {sel && <><p className="mute">{t('เฉพาะบรรทัดที่เลือก', 'Selected line only')}</p><OpButtons op="ocr_replace" params={() => ({ pages: [page], line_ids: [sel.id], style, auto_size: auto, min_confidence: low })} /></>}
        <p className="mute mt-2">{t('ทั้งหน้า', 'Whole page')}</p><OpButtons op="ocr_replace" params={() => ({ pages: [page], style, auto_size: auto, min_confidence: low })} />
      </> : <p className="mute mt-3">{t('หน้านี้ยังไม่มีผล OCR', 'No OCR result for this page yet')}</p>}
    </div>
  )
}
