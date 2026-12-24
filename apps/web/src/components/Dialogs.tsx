import { Download, RefreshCw, Trash2, X } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { api } from '../api'
import { applyPrefs, DEFAULT_STYLE, downloadFile, get, guard, runOp, set, setDoc, t, toast, track, useStore } from '../store'
import type { DocItem, DocState, Job } from '../types'
import { StyleEditor } from '../panels/TextPanel'
import { fmtSize, parsePages } from '../util'
import { Check, Modal, Num, OpButtons, pickFile, Row, Slider, useScope } from '../ui'
import { DataDialog, PrintDialog, ScanDialog } from './DeviceDialogs'
import { CompareDialog, compareWith } from './Compare'
import { importFiles } from './Home'
import { ImagesDialog } from './ImagesDialog'

declare const __APP_VERSION__: string
const VERSION = __APP_VERSION__
const close = () => set({ dialog: null })
const when = (s: string) => new Date(s).toLocaleString(get().lang === 'th' ? 'th-TH' : 'en-GB', { dateStyle: 'medium', timeStyle: 'short' })

export function Dialogs() {
  const d = useStore((s) => s.dialog), doc = useStore((s) => s.doc)
  if (d === 'settings') return <SettingsDialog />
  if (d === 'about') return <AboutDialog />
  if (d === 'batch') return <BatchDialog />
  if (d === 'users') return <UsersDialog />
  if (d === 'data') return <DataDialog />
  if (d === 'scanner') return <ScanDialog />
  if (d === 'images') return <ImagesDialog />
  if (d === 'compare') return <CompareDialog />
  if (!doc) return null
  if (d === 'print') return <PrintDialog />
  if (d === 'export') return <ExportDialog />
  if (d === 'history') return <HistoryDialog />
  if (d === 'props') return <PropsDialog />
  if (d === 'split') return <SplitDialog />
  if (d === 'header') return <HeaderDialog />
  return null
}

const FORMATS = () => [['pdf', t('PDF มาตรฐาน', 'Standard PDF')], ['flattened', t('PDF แบบ Flatten (รวมวัตถุ แก้ไม่ได้)', 'Flattened PDF')], ['raster_pdf', t('PDF แบบภาพ', 'Image-only PDF')], ['pdfa', 'PDF/A-2b'], ['png', 'PNG'], ['jpg', 'JPG'], ['txt', 'TXT'], ['docx', 'Word (DOCX)'], ['xlsx', t('Excel (XLSX) เฉพาะตาราง', 'Excel (XLSX), tables only')]]
type Exp = { format: string; dpi: number; quality: number; compress: string; password: string; borderless: boolean }
const EXP0: Exp = { format: 'pdf', dpi: 300, quality: 85, compress: 'none', password: '', borderless: true }

function ExportFields({ v, onChange, password }: { v: Exp; onChange: (p: Partial<Exp>) => void; password: boolean }) {
  const raster = ['png', 'jpg', 'raster_pdf'].includes(v.format), pdf = ['pdf', 'flattened', 'pdfa'].includes(v.format)
  return <>
    <Row label={t('รูปแบบ', 'Format')}><select className="field" value={v.format} onChange={(e) => onChange({ format: e.target.value })}>{FORMATS().map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Row>
    {raster && <Row label="DPI"><select className="field" value={v.dpi} onChange={(e) => onChange({ dpi: +e.target.value })}>{[150, 300, 600].map((d) => <option key={d}>{d}</option>)}</select></Row>}
    {['jpg', 'raster_pdf'].includes(v.format) && <Slider label={t('คุณภาพ', 'Quality')} min={10} value={v.quality} onChange={(quality) => onChange({ quality })} />}
    {v.format === 'xlsx' && <><Check label={t('รวมตารางที่ไม่มีเส้น (แบ่งช่องจากแนวข้อความ)', 'Include tables without lines (columns found from the text)')} checked={v.borderless} onChange={(borderless) => onChange({ borderless })} /><p className="mute mb-2">{t('หนึ่งแผ่นงานต่อหนึ่งตาราง ตัวเลขเก็บเป็นตัวเลข หน้าสแกนต้องทำ OCR ก่อน และต้องตรวจตัวเลขเทียบต้นฉบับ', 'One sheet per table, numbers stored as numbers. Scans need OCR first; check their figures against the original')}</p></>}
    {pdf && <Row label={t('บีบอัด', 'Compression')}><select className="field" value={v.compress} onChange={(e) => onChange({ compress: e.target.value })}><option value="none">{t('ไม่ลดคุณภาพภาพ', 'Keep image quality')}</option><option value="light">{t('เล็กน้อย (300 DPI)', 'Light (300 DPI)')}</option><option value="medium">{t('ปานกลาง (150 DPI)', 'Medium (150 DPI)')}</option><option value="strong">{t('มาก (110 DPI)', 'Strong (110 DPI)')}</option></select></Row>}
    {password && ['pdf', 'flattened', 'raster_pdf'].includes(v.format) && <Row label={t('ตั้งรหัสผ่าน', 'Password')}><input className="field" type="password" autoComplete="new-password" placeholder={t('ไม่บังคับ (AES-256)', 'Optional (AES-256)')} value={v.password} onChange={(e) => onChange({ password: e.target.value })} /></Row>}
  </>
}

function ExportDialog() {
  const doc = useStore((s) => s.doc!), busy = useStore((s) => s.busy || !!s.job), scope = useScope('all'), [v, setV] = useState(EXP0)
  const secure = ['pdf', 'flattened', 'raster_pdf'].includes(v.format)
  const go = () => guard(async () => {
    const r = await api.post<{ job?: Job; file?: { id: string }; warnings?: string[] }>(`/documents/${doc.id}/export`, { ...v, password: (secure && v.password) || null, pages: scope.pages })
    let id = r.file?.id
    r.warnings?.forEach((w) => toast(w, 'warn'))
    if (r.job) { const j = await track(r.job.id); if (j.status !== 'succeeded') return; id = j.result.file_id }
    if (id) await downloadFile(id)
    close()
  })
  return <Modal title={t('ส่งออกเอกสาร', 'Export')} onClose={close}><ExportFields v={v} onChange={(p) => setV({ ...v, ...p })} password />{scope.el}<button className="btn btn-primary w-full h-9" disabled={busy || !scope.valid} onClick={go}>{busy ? t('กำลังส่งออก…', 'Exporting…') : t('ส่งออก', 'Export')}</button></Modal>
}

function HistoryDialog() {
  const doc = useStore((s) => s.doc!), [rows, setRows] = useState<any[]>([]), [view, setView] = useState<string | null>(null)
  const load = useCallback(() => guard(async () => setRows(await api.get(`/documents/${doc.id}/revisions`)), false), [doc.id])
  useEffect(() => { void load() }, [load, doc.revision.id])
  return (
    <Modal title={t('ประวัติเวอร์ชัน', 'Version history')} onClose={close} wide>
      <div className="grid sm:grid-cols-[1fr_16rem] gap-4">
        <ul className="border rounded-md max-h-[60vh] overflow-auto" style={{ borderColor: 'var(--line)' }}>{rows.map((r) => (
          <li key={r.id} className="flex items-center gap-2 px-3 py-1.5 border-b last:border-0" style={{ borderColor: 'var(--line)', background: r.current ? 'var(--accent-soft)' : undefined, opacity: r.available ? 1 : 0.5 }}>
            <button className="flex-1 text-left cursor-pointer" disabled={!r.available} onClick={() => setView(r.id)}><b>#{r.number}</b> {r.title} {r.label && <span className="px-1.5 rounded text-white" style={{ background: 'var(--accent)' }}>{r.label}</span>}{r.discarded && <span className="mute"> · {t('กิ่งที่ถูก Undo', 'undone branch')}</span>}<br /><span className="mute">{when(r.created_at)}{r.size ? ` · ${fmtSize(r.size)}` : ` · ${t('ไฟล์ถูกลบตามนโยบาย', 'file pruned')}`}</span></button>
            {!r.current && r.available && <button className="btn" onClick={() => compareWith(r.id, doc.revision.id)}>{t('เทียบกับปัจจุบัน', 'Compare')}</button>}{r.current ? <span>{t('ปัจจุบัน', 'Current')}</span> : r.available && <button className="btn" onClick={() => guard(async () => { setDoc(await api.post<DocState>(`/documents/${doc.id}/revisions/${r.id}/restore`)); toast(t(`กู้คืนเวอร์ชัน #${r.number} แล้ว`, `Restored #${r.number}`)) })}>{t('กู้คืน', 'Restore')}</button>}
          </li>))}</ul>
        <div className="border rounded-md grid place-items-center p-2 min-h-60" style={{ borderColor: 'var(--line)' }}>{view ? <img className="max-w-full" alt={t('ตัวอย่างหน้าแรก', 'First page')} src={`/api/revisions/${view}/pages/1/render?dpi=50`} /> : <span className="mute">{t('คลิกเพื่อดูหน้าแรก', 'Click a version to view it')}</span>}</div>
      </div>
    </Modal>
  )
}

function PropsDialog() {
  const doc = useStore((s) => s.doc!), [p, setP] = useState<any>(null), [m, setM] = useState<Record<string, string>>({})
  useEffect(() => { void guard(async () => { const x = await api.get<any>(`/revisions/${doc.revision.id}/properties`); setP(x); setM(x.metadata) }) }, [doc.revision.id])
  const names: [string, string][] = [['title', t('ชื่อเรื่อง', 'Title')], ['author', t('ผู้เขียน', 'Author')], ['subject', t('หัวเรื่อง', 'Subject')], ['keywords', t('คำสำคัญ', 'Keywords')]]
  return (
    <Modal title={t('คุณสมบัติเอกสาร', 'Document properties')} onClose={close} wide>{p && <>
      <div className="grid sm:grid-cols-2 gap-x-6"><div>{names.map(([k, l]) => <Row key={k} label={l}><input className="field" value={m[k] ?? ''} onChange={(e) => setM({ ...m, [k]: e.target.value })} /></Row>)}<OpButtons op="set_metadata" preview={false} label={t('บันทึก Metadata', 'Save metadata')} params={() => Object.fromEntries(names.map(([k]) => [k, m[k] ?? '']))} /></div>
        <dl className="grid grid-cols-[8rem_1fr] gap-y-1 content-start"><dt className="mute">{t('รุ่น PDF', 'PDF version')}</dt><dd>{p.version}</dd><dt className="mute">{t('จำนวนหน้า', 'Pages')}</dt><dd>{p.page_count}</dd><dt className="mute">{t('ขนาดไฟล์', 'File size')}</dt><dd>{fmtSize(p.file_size)}</dd><dt className="mute">Creator</dt><dd>{p.metadata.creator || '—'}</dd><dt className="mute">Producer</dt><dd>{p.metadata.producer || '—'}</dd><dt className="mute">{t('มีรหัสผ่านเดิม', 'Was encrypted')}</dt><dd>{doc.was_encrypted ? t('ใช่', 'Yes') : t('ไม่', 'No')}</dd></dl></div>
      {p.is_signed && <p className="text-amber-600 my-2">{t('เอกสารนี้มีลายเซ็นดิจิทัล การแก้ไขจะทำให้ลายเซ็นใช้ไม่ได้', 'This document is digitally signed; editing invalidates the signature')}</p>}
      <h3 className="h">{t('ฟอนต์', 'Fonts')} ({p.fonts.length})</h3><Table head={[t('ชื่อ', 'Name'), t('ชนิด', 'Type'), 'Encoding', t('ฝังในไฟล์', 'Embedded'), 'Unicode', t('หน้า', 'Pages')]} rows={p.fonts.map((f: any) => [f.name, f.type, f.encoding, f.embedded ? (f.subset ? t('บางส่วน', 'Subset') : t('ใช่', 'Yes')) : t('ไม่', 'No'), f.has_unicode ? '✓' : '—', f.pages.length])} />
      <h3 className="h">{t('รูปภาพ', 'Images')} ({p.images.length})</h3><Table head={[t('หน้า', 'Page'), t('ขนาด px', 'Pixels'), 'DPI', t('สี', 'Colour'), 'Filter']} rows={p.images.slice(0, 200).map((i: any) => [i.page, `${i.width}×${i.height}`, i.dpi ?? '—', `${i.colorspace} ${i.bpc}bit`, i.filter])} />
    </>}</Modal>
  )
}
const Table = ({ head, rows }: { head: string[]; rows: (string | number)[][] }) => <div className="overflow-auto max-h-56 border rounded-md" style={{ borderColor: 'var(--line)' }}><table className="w-full text-left"><thead><tr>{head.map((h) => <th key={h} className="px-2 py-1 mute font-normal">{h}</th>)}</tr></thead><tbody>{rows.map((r, i) => <tr key={i} className="border-t" style={{ borderColor: 'var(--line)' }}>{r.map((c, j) => <td key={j} className="px-2 py-1">{c}</td>)}</tr>)}</tbody></table></div>

function SplitDialog() {
  const doc = useStore((s) => s.doc!), [mode, setMode] = useState<'every' | 'ranges'>('every'), [every, setEvery] = useState(1), [txt, setTxt] = useState('')
  const parts = txt.split(/[\n;]/).filter((x) => x.trim()).map((x) => parsePages(x, doc.pages.length)), ok = mode === 'every' || (parts.length > 0 && parts.every(Boolean))
  return <Modal title={t('แบ่งเอกสาร', 'Split document')} onClose={close}>
    <label className="flex gap-2 items-center mb-2"><input type="radio" checked={mode === 'every'} onChange={() => setMode('every')} />{t('ทุก ๆ', 'Every')}<span className="w-20"><Num value={every} min={1} max={doc.pages.length} onChange={setEvery} /></span>{t('หน้า', 'pages')}</label>
    <label className="flex gap-2 items-center mb-2"><input type="radio" checked={mode === 'ranges'} onChange={() => setMode('ranges')} />{t('ตามช่วงหน้า (1 บรรทัด = 1 ไฟล์)', 'By range (one file per line)')}</label>
    {mode === 'ranges' && <textarea className="field mb-2" rows={4} placeholder={'1-3\n4, 6-8'} aria-label={t('ช่วงหน้า', 'Ranges')} value={txt} onChange={(e) => setTxt(e.target.value)} />}
    <button className="btn btn-primary w-full" disabled={!ok} onClick={() => guard(async () => { const r = await api.post<DocItem[]>(`/documents/${doc.id}/split`, { mode, every, ranges: mode === 'ranges' ? parts : [] }); toast(t(`แยกเป็น ${r.length} เอกสารใหม่ในคลังแล้ว`, `Created ${r.length} documents in your library`)); close() })}>{t('แบ่ง', 'Split')}</button>
  </Modal>
}

function HeaderDialog() {
  const scope = useScope('all'), [tab, setTab] = useState<'num' | 'hf'>('num'), [st, setSt] = useState({ ...DEFAULT_STYLE, size: 14, padding: 0 }), [fmt, setFmt] = useState('{n} / {total}'), [pos, setPos] = useState('bottom-center'), [start, setStart] = useState(1), [margin, setMargin] = useState(24)
  const [h, setH] = useState<Record<string, string>>({})
  return <Modal title={t('เลขหน้า / Header / Footer', 'Page numbers / header / footer')} onClose={close}>
    <div className="flex gap-2 mb-3"><button className={`btn flex-1 ${tab === 'num' ? 'btn-primary' : ''}`} onClick={() => setTab('num')}>{t('เลขหน้า', 'Page numbers')}</button><button className={`btn flex-1 ${tab === 'hf' ? 'btn-primary' : ''}`} onClick={() => setTab('hf')}>Header / Footer</button></div>
    {tab === 'num' ? <><Row label={t('รูปแบบ', 'Format')}><input className="field" value={fmt} onChange={(e) => setFmt(e.target.value)} /></Row><Row label={t('ตำแหน่ง', 'Position')}><select className="field" value={pos} onChange={(e) => setPos(e.target.value)}>{['top-left', 'top-center', 'top-right', 'bottom-left', 'bottom-center', 'bottom-right'].map((p) => <option key={p}>{p}</option>)}</select></Row><Row label={t('เริ่มที่', 'Start at')}><Num value={start} min={0} onChange={setStart} /></Row></>
      : ['header', 'footer'].map((v) => <fieldset key={v} className="mb-2"><legend className="mute capitalize">{v}</legend><div className="grid grid-cols-3 gap-1">{['left', 'center', 'right'].map((p) => <input key={p} className="field" aria-label={`${v} ${p}`} placeholder={p} value={h[`${v}_${p}`] ?? ''} onChange={(e) => setH({ ...h, [`${v}_${p}`]: e.target.value })} />)}</div></fieldset>)}
    <p className="mute mb-2">{t('ใช้ตัวแปร', 'Variables')}: {'{n} {total} {title} {date} {date_th}'}</p>
    <Row label={t('ระยะขอบ (pt)', 'Margin (pt)')}><Num value={margin} min={0} max={300} onChange={setMargin} /></Row>
    <StyleEditor full={false} style={st} onChange={(p) => setSt({ ...st, ...p })} />{scope.el}
    {tab === 'num' ? <OpButtons op="page_numbers" preview={false} disabled={!scope.valid || !fmt} params={() => ({ format: fmt, position: pos, start, margin, style: st, pages: scope.pages })} after={close} /> : <OpButtons op="header_footer" preview={false} disabled={!scope.valid || !Object.values(h).some(Boolean)} params={() => ({ ...h, margin, style: st, pages: scope.pages })} after={close} />}
    <button className="btn w-full mt-2" onClick={async () => { await runOp('remove_group', { group: tab === 'num' ? 'page-number' : 'header-footer' }) }}>{t('ลบที่เคยใส่ไว้', 'Remove existing')}</button>
  </Modal>
}

const stepNames = () => ({ deskew: 'Auto Deskew', auto_crop: 'Auto Crop', enhance: t('ปรับปรุงภาพสแกน', 'Enhance scans'), make_searchable: t('OCR → Searchable PDF', 'OCR → searchable PDF'), restyle_text: t('ปรับฟอนต์ให้เหมือนกัน', 'Standardise fonts') })

function BatchDialog() {
  const cfg = useStore((s) => s.config!), current = useStore((s) => s.doc?.id), [docs, setDocs] = useState<DocItem[]>([]), [sel, setSel] = useState<string[]>(current ? [current] : []), [on, setOn] = useState<Record<string, boolean>>({}), [v, setV] = useState(EXP0), [style, setStyle] = useState(useStore.getState().style), [preset, setPreset] = useState('document_cleanup'), [presets, setPresets] = useState<Record<string, object>>({}), [pad, setPad] = useState(12), [langs, setLangs] = useState('tha+eng'), [folder, setFolder] = useState(''), [batch, setBatch] = useState(''), [jobs, setJobs] = useState<Job[]>([]), [tab, setTab] = useState<'new' | 'jobs'>('new')
  const loadDocs = () => guard(async () => setDocs(await api.get('/documents')), false), loadJobs = useCallback(() => guard(async () => setJobs(await api.get('/jobs')), false), [])
  useEffect(() => { void loadDocs(); void loadJobs(); void guard(async () => setPresets(await api.get('/enhance-presets')), false) }, [loadJobs])
  const active = jobs.some((j) => ['queued', 'running'].includes(j.status))
  useEffect(() => { if (!active) return; const i = setInterval(loadJobs, 800); return () => clearInterval(i) }, [active, loadJobs])
  const start = () => guard(async () => {
    const params: Record<string, object> = { deskew: {}, auto_crop: { padding: pad }, enhance: presets[preset] ?? {}, make_searchable: { langs }, restyle_text: { style: { family: style.family, size: style.size, color: style.color, bold: style.bold, italic: style.italic } } }
    const steps = Object.keys(stepNames()).filter((k) => on[k]).map((op) => ({ op, params: params[op] }))
    const r = await api.post<{ batch_id: string }>('/batches', { document_ids: sel, steps, export: { ...v, password: null }, output_dir: folder || null })
    setBatch(r.batch_id); setTab('jobs'); await loadJobs()
  })
  const st: Record<string, string> = { queued: t('รอคิว', 'Queued'), running: t('กำลังทำ', 'Running'), succeeded: t('สำเร็จ', 'Done'), failed: t('ล้มเหลว', 'Failed'), cancelled: t('ยกเลิก', 'Cancelled') }
  const inBatch = jobs.filter((j) => j.batch_id === batch), done = inBatch.filter((j) => !['queued', 'running'].includes(j.status)).length
  return (
    <Modal title={t('ประมวลผลหลายไฟล์ (Batch)', 'Batch processing')} onClose={close} wide>
      <div className="flex gap-2 mb-3"><button className={`btn ${tab === 'new' ? 'btn-primary' : ''}`} onClick={() => setTab('new')}>{t('งานใหม่', 'New batch')}</button><button className={`btn ${tab === 'jobs' ? 'btn-primary' : ''}`} onClick={() => setTab('jobs')}>{t('คิวและประวัติ', 'Queue & history')} ({jobs.length})</button></div>
      {tab === 'new' ? <div className="grid md:grid-cols-2 gap-5">
        <div><div className="flex gap-2 mb-2"><button className="btn" onClick={async () => { await importFiles(await pickFile('application/pdf,.pdf', true), false); const before = docs.map((d) => d.id), now = await api.get<DocItem[]>('/documents'); setDocs(now); setSel([...sel, ...now.map((d) => d.id).filter((x) => !before.includes(x))]) }}>{t('เพิ่มไฟล์…', 'Add files…')}</button><button className="btn" onClick={() => setSel(sel.length === docs.length ? [] : docs.map((d) => d.id))}>{t('เลือกทั้งหมด', 'Select all')}</button><span className="self-center mute">{sel.length} {t('ไฟล์', 'files')}</span></div>
          <ul className="border rounded-md h-80 overflow-auto" style={{ borderColor: 'var(--line)' }}>{docs.map((d) => <li key={d.id}><label className="flex gap-2 px-2 py-1 cursor-pointer hover:bg-[var(--hover)]"><input type="checkbox" checked={sel.includes(d.id)} onChange={(e) => setSel(e.target.checked ? [...sel, d.id] : sel.filter((x) => x !== d.id))} /><span className="truncate flex-1">{d.name}</span><span className="mute">{d.pages} {t('หน้า', 'p.')}</span></label></li>)}</ul></div>
        <div><h3 className="h">{t('ขั้นตอน (ทำตามลำดับ)', 'Steps (in order)')}</h3>
          {Object.entries(stepNames()).map(([k, l]) => <div key={k}><Check label={l} checked={!!on[k]} onChange={(x) => setOn({ ...on, [k]: x })} />{on[k] && <div className="ml-6 mb-2">{k === 'enhance' && <select className="field" aria-label={l} value={preset} onChange={(e) => setPreset(e.target.value)}>{Object.keys(presets).map((p) => <option key={p} value={p}>{p.replaceAll('_', ' ')}</option>)}</select>}{k === 'auto_crop' && <Row label={t('เว้นขอบ (pt)', 'Padding (pt)')}><Num value={pad} min={0} max={200} onChange={setPad} /></Row>}{k === 'make_searchable' && <select className="field" aria-label={l} value={langs} onChange={(e) => setLangs(e.target.value)}><option value="tha+eng">{t('ไทย + อังกฤษ', 'Thai + English')}</option><option value="tha">{t('ไทย', 'Thai')}</option><option value="eng">{t('อังกฤษ', 'English')}</option></select>}{k === 'restyle_text' && <StyleEditor full={false} style={style} onChange={(p) => setStyle({ ...style, ...p })} />}</div>}</div>)}
          <h3 className="h">{t('ผลลัพธ์', 'Output')}</h3><ExportFields v={v} onChange={(p) => setV({ ...v, ...p })} password={false} />
          {cfg.mode === 'desktop' && <Row label={t('โฟลเดอร์', 'Folder')}><span className="flex gap-1"><input className="field" readOnly value={folder} placeholder={t('ไม่ระบุ: ดาวน์โหลดภายหลัง', 'None: download later')} /><button className="btn" onClick={() => guard(async () => { const r = await api.post<{ path: string }>('/desktop/folder-dialog'); if (r.path) setFolder(r.path) })}>…</button></span></Row>}
          <button className="btn btn-primary w-full h-9 mt-2" disabled={!sel.length} onClick={start}>{t(`เริ่มประมวลผล ${sel.length} ไฟล์`, `Process ${sel.length} files`)}</button></div>
      </div> : <div>
        {batch && inBatch.length > 0 && <div className="flex gap-2 items-center mb-3"><progress className="flex-1" max={inBatch.length} value={inBatch.reduce((a, j) => a + (['queued', 'running'].includes(j.status) ? j.progress / 100 : 1), 0)} /><span>{done}/{inBatch.length}</span>{done < inBatch.length ? <button className="btn" onClick={() => guard(async () => { await api.post(`/batches/${batch}/cancel`); await loadJobs() })}><X size={14} />{t('ยกเลิกทั้งหมด', 'Cancel all')}</button> : inBatch.some((j) => j.status === 'succeeded') && cfg.mode === 'web' && <a className="btn btn-primary" href={`/api/batches/${batch}/download`} download><Download size={14} />{t('ดาวน์โหลดทั้งหมด (ZIP)', 'Download all (ZIP)')}</a>}</div>}
        <ul className="border rounded-md max-h-[55vh] overflow-auto" style={{ borderColor: 'var(--line)' }} data-testid="jobs">{jobs.map((j) => <li key={j.id} className="px-3 py-2 border-b last:border-0" style={{ borderColor: 'var(--line)' }}><div className="flex items-center gap-2"><span className="flex-1 min-w-0 truncate">{j.title} <span className="mute">{when(j.created_at)}</span></span>
          {j.status === 'running' && <progress className="w-24" max={100} value={j.progress} />}<span style={{ color: j.status === 'failed' ? '#dc2626' : j.status === 'succeeded' ? '#16a34a' : undefined }}>{st[j.status]}</span>
          {['queued', 'running'].includes(j.status) && <button className="icon-btn" aria-label={t('ยกเลิก', 'Cancel')} onClick={() => guard(async () => { await api.post(`/jobs/${j.id}/cancel`); await loadJobs() })}><X size={15} /></button>}
          {['failed', 'cancelled'].includes(j.status) && <button className="icon-btn" aria-label={t('ลองใหม่', 'Retry')} title={t('ลองใหม่', 'Retry')} onClick={() => guard(async () => { await api.post(`/jobs/${j.id}/retry`); await loadJobs() })}><RefreshCw size={15} /></button>}
          {j.status === 'succeeded' && j.result.file_id && <button className="icon-btn" aria-label={t('ดาวน์โหลด', 'Download')} title={j.result.file_name} onClick={() => guard(() => downloadFile(j.result.file_id))}><Download size={15} /></button>}</div>
          {j.error && <p className="text-red-600">{j.error}</p>}{j.warnings.map((w) => <p key={w} className="text-amber-600">{w}</p>)}{j.result.output_path && <p className="mute">{j.result.output_path}</p>}</li>)}</ul>
        {jobs.length > 0 && <button className="btn mt-2" onClick={() => guard(async () => { await api.del('/jobs'); await loadJobs() })}><Trash2 size={14} />{t('ล้างประวัติงานที่จบแล้ว', 'Clear finished')}</button>}
      </div>}
    </Modal>
  )
}

function AboutDialog() {
  const mode = useStore((s) => s.config!.mode), [a, setA] = useState<{ version: string; copyright: string; source_url: string }>(), [which, setWhich] = useState('program'), [text, setText] = useState('')
  useEffect(() => { void guard(async () => setA(await api.get('/about')), false) }, [])
  useEffect(() => { let on = true; setText(''); void guard(async () => { const r = await fetch(`/api/licenses/${which}`); const s = r.ok ? await r.text() : ''; if (on) setText(s || t('เปิดไฟล์สัญญาอนุญาตไม่ได้', 'The licence file could not be opened')) }, false); return () => { on = false } }, [which])
  return <Modal title={t('เกี่ยวกับโปรแกรม', 'About')} wide onClose={close}>
    <p className="font-semibold">PDF MASTER STUDIO {a?.version}</p><p>{a?.copyright}</p>
    <p className="my-2">{t('ซอฟต์แวร์เสรี ใช้ แก้ไข และแจกจ่ายต่อได้ตามสัญญาอนุญาต GNU AGPL เวอร์ชัน 3 ไม่มีการรับประกันใด ๆ สร้างด้วย Claude Opus 5.6', 'Free software: use, change and share it under the GNU AGPL, version 3. It comes with no warranty. Built with Claude Opus 5.6.')}</p>
    {a && <Row label={t('ซอร์สโค้ด', 'Source code')}>{mode === 'desktop' ? <button className="btn select-text" title={t('เปิดในเบราว์เซอร์ (ใช้อินเทอร์เน็ต)', 'Open in the browser (uses the internet)')} onClick={() => guard(() => api.post('/desktop/source'), false)}>{a.source_url.replace('https://', '')}</button> : <a className="underline" href={a.source_url} target="_blank" rel="noreferrer">{a.source_url.replace('https://', '')}</a>}</Row>}
    <Row label={t('สัญญาอนุญาต', 'Licences')}><select className="field" value={which} onChange={(e) => setWhich(e.target.value)}><option value="program">{t('ของโปรแกรม (AGPL-3.0)', 'This program (AGPL-3.0)')}</option><option value="libraries">{t('ของไลบรารีที่ใช้', 'Libraries used')}</option></select></Row>
    <pre tabIndex={0} aria-label={t('ข้อความสัญญาอนุญาต', 'Licence text')} className="border rounded-md p-3 h-72 overflow-auto text-xs whitespace-pre-wrap" style={{ borderColor: 'var(--line)' }}>{text}</pre>
  </Modal>
}

function SettingsDialog() {
  const cfg = useStore((s) => s.config!), me = useStore((s) => s.me!), theme = useStore((s) => s.theme), lang = useStore((s) => s.lang), presets = useStore((s) => s.presets), [pw, setPw] = useState({ old: '', new: '' })
  return <Modal title={t('ตั้งค่า', 'Settings')} onClose={close}>
    <Row label={t('ธีม', 'Theme')}><select className="field" value={theme} onChange={(e) => applyPrefs({ theme: e.target.value as 'light' })}><option value="light">{t('สว่าง', 'Light')}</option><option value="dark">{t('มืด', 'Dark')}</option></select></Row>
    <Row label={t('ภาษา', 'Language')}><select className="field" value={lang} onChange={(e) => applyPrefs({ lang: e.target.value as 'th' })}><option value="th">ไทย</option><option value="en">English</option></select></Row>
    {me.quota_bytes && <Row label={t('พื้นที่ใช้ไป', 'Storage')}><span><progress max={me.quota_bytes} value={me.used_bytes} /> {fmtSize(me.used_bytes)} / {fmtSize(me.quota_bytes)}</span></Row>}
    <Row label="OCR"><span>{cfg.ocr.available ? cfg.ocr.languages.join(', ') : t('ไม่พร้อมใช้งาน', 'Unavailable')}</span></Row>
    <button className="btn w-full mb-2" onClick={() => set({ dialog: 'data' })}>{t('ข้อมูลที่โปรแกรมเก็บไว้ / ล้างข้อมูล…', 'Stored data / clear data…')}</button>
    <h3 className="h">Preset {t('ฟอนต์', 'fonts')}</h3>{presets.filter((p) => !p.builtin).map((p) => <div key={p.id} className="flex items-center"><span className="flex-1">{p.name}</span><button className="icon-btn btn-danger" aria-label={t('ลบ ', 'Delete ') + p.name} onClick={() => guard(async () => { await api.del(`/presets/${p.id}`); set({ presets: await api.get('/presets') }) })}><Trash2 size={15} /></button></div>)}
    {me.role === 'admin' && <button className="btn mt-1" onClick={async () => { const [f] = await pickFile('.ttf,.otf'); if (f) await guard(async () => { const r = await api.upload<{ family: string }>('/fonts', f); set({ fonts: await api.get('/fonts') }); toast(t('เพิ่มฟอนต์ ', 'Added ') + r.family) }) }}>{t('เพิ่มฟอนต์ TTF/OTF…', 'Add TTF/OTF font…')}</button>}
    {cfg.mode === 'web' && <form onSubmit={(e) => { e.preventDefault(); void guard(async () => { await api.post('/auth/password', pw); setPw({ old: '', new: '' }); toast(t('เปลี่ยนรหัสผ่านแล้ว', 'Password changed')) }) }}><h3 className="h">{t('เปลี่ยนรหัสผ่าน', 'Change password')}</h3><input className="field mb-2" type="password" required autoComplete="current-password" placeholder={t('รหัสผ่านเดิม', 'Current password')} value={pw.old} onChange={(e) => setPw({ ...pw, old: e.target.value })} /><input className="field mb-2" type="password" required minLength={10} autoComplete="new-password" placeholder={t('รหัสผ่านใหม่ (10 ตัวขึ้นไป)', 'New password (10+)')} value={pw.new} onChange={(e) => setPw({ ...pw, new: e.target.value })} /><button className="btn">{t('เปลี่ยน', 'Change')}</button></form>}
    <div className="flex items-center gap-2 mt-4"><button className="btn" onClick={() => set({ dialog: 'about' })}>{t('เกี่ยวกับโปรแกรม', 'About')}</button><span className="mute">PDF MASTER STUDIO {VERSION}</span>{cfg.mode === 'web' && <a className="underline mute" href="/api/docs" target="_blank" rel="noreferrer">API</a>}</div>
  </Modal>
}

function UsersDialog() {
  const me = useStore((s) => s.me!), [us, setUs] = useState<any[]>([]), [f, setF] = useState({ email: '', password: '', name: '', role: 'user' })
  const load = () => guard(async () => setUs(await api.get('/admin/users')), false)
  useEffect(() => { void load() }, [])
  const patch = (id: string, b: object) => guard(async () => { await api.patch(`/admin/users/${id}`, b); await load() })
  return <Modal title={t('จัดการผู้ใช้', 'Users')} onClose={close} wide>
    <div className="overflow-auto"><table className="w-full"><tbody>{us.map((u) => <tr key={u.id} className="border-b" style={{ borderColor: 'var(--line)' }}><td className="py-1.5">{u.email}<br /><span className="mute">{u.name} · {fmtSize(u.used_bytes)}</span></td><td><select className="field" aria-label="Role" disabled={u.id === me.id} value={u.role} onChange={(e) => patch(u.id, { role: e.target.value })}><option value="user">user</option><option value="admin">admin</option></select></td><td className="text-right"><button className="btn" onClick={() => { const p = prompt(t('รหัสผ่านใหม่', 'New password')); if (p) void patch(u.id, { password: p }) }}>{t('ตั้งรหัสใหม่', 'Reset password')}</button> <button className="btn" disabled={u.id === me.id} onClick={() => patch(u.id, { active: !u.active })}>{u.active ? t('ระงับ', 'Disable') : t('เปิดใช้', 'Enable')}</button></td></tr>)}</tbody></table></div>
    <h3 className="h">{t('เพิ่มผู้ใช้', 'Add user')}</h3><form className="grid sm:grid-cols-4 gap-2" onSubmit={(e) => { e.preventDefault(); void guard(async () => { await api.post('/admin/users', f); setF({ email: '', password: '', name: '', role: 'user' }); await load() }) }}><input className="field" type="email" required placeholder={t('อีเมล', 'Email')} value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} /><input className="field" placeholder={t('ชื่อ', 'Name')} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /><input className="field" type="password" autoComplete="new-password" required minLength={10} placeholder={t('รหัสผ่าน', 'Password')} value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} /><button className="btn btn-primary">{t('เพิ่ม', 'Add')}</button></form>
  </Modal>
}

export function PasswordPrompt() {
  const ask = useStore((s) => s.ask), [v, setV] = useState('')
  useEffect(() => setV(''), [ask])
  if (!ask) return null
  return <Modal title={t('ไฟล์มีรหัสผ่าน', 'Password required')} onClose={() => ask.done(null)}>
    <form onSubmit={(e) => { e.preventDefault(); if (v) ask.done(v) }}>
      <p className="whitespace-pre-line mb-2 break-words">{ask.text}</p>
      <input className="field" type="password" autoFocus autoComplete="off" aria-label={t('รหัสผ่านของไฟล์ PDF', 'PDF password')} value={v} onChange={(e) => setV(e.target.value)} />
      <div className="flex justify-end gap-2 mt-3"><button type="button" className="btn" onClick={() => ask.done(null)}>{t('ยกเลิก', 'Cancel')}</button><button className="btn btn-primary" disabled={!v}>{t('เปิดไฟล์', 'Open')}</button></div>
    </form>
  </Modal>
}
