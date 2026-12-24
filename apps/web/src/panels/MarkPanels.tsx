import { BadgeCheck, Eraser, Highlighter, MessageSquare, Minus, MousePointer2, MoveUpRight, PenLine, Search, ShieldAlert, Square, Strikethrough, Trash2, Underline, Circle } from 'lucide-react'
import { useEffect, useState } from 'react'
import { api } from '../api'
import { downloadFile, get, goto, guard, runOp, set, setDoc, t, toast, useStore } from '../store'
import type { Annot, Cert, DocState, Field, Mark, Redaction, Signature } from '../types'
import { Check, Num, OpButtons, pickFile, Row, Slider, useScope } from '../ui'
import { fmtSize } from '../util'

const useTool = (tool: 'annot' | 'redact' | 'form' | 'sign') => useEffect(() => { set({ tool }); return () => { if (get().tool === tool) set({ tool: 'select' }) } }, [tool])
/** Data about the current revision, fetched again after every edit. */
function useRev<T>(path: string) {
  const rev = useStore((s) => s.doc!.revision.id), [v, setV] = useState<{ rev: string; data: T } | null>(null)
  useEffect(() => { let live = true; void guard(async () => { const data = await api.get<T>(`/revisions/${rev}/${path}`); if (live) setV({ rev, data }) }, false); return () => { live = false } }, [rev, path])
  return v?.rev === rev ? v.data : null
}
const line = { borderColor: 'var(--line)' }

// --- highlights, drawing, comments --------------------------------------------------------------------
export const annotNames = (): Record<string, string> => ({ highlight: t('ไฮไลต์', 'Highlight'), underline: t('ขีดเส้นใต้', 'Underline'), strikeout: t('ขีดฆ่า', 'Strike out'), squiggly: t('เส้นหยัก', 'Squiggly'), ink: t('ปากกา', 'Pen'), rect: t('สี่เหลี่ยม', 'Rectangle'), ellipse: t('วงกลม', 'Ellipse'), line: t('เส้นตรง', 'Line'), arrow: t('ลูกศร', 'Arrow'), note: t('ความเห็น', 'Comment'), text: t('ข้อความ', 'Text'), stamp: t('ตราประทับ', 'Stamp'), polygon: t('รูปหลายเหลี่ยม', 'Polygon'), polyline: t('เส้นต่อเนื่อง', 'Polyline'), caret: t('จุดแทรก', 'Caret'), file: t('ไฟล์แนบ', 'Attachment'), redact: t('เครื่องหมายปิดทับ', 'Redaction mark') })
const COLORS = ['#ffd400', '#7ddc5a', '#5ac8fa', '#ff8ac4', '#e53935', '#1e5bd6', '#000000']

export function AnnotPanel() {
  useTool('annot')
  const m = useStore((s) => s.mark), sel = useStore((s) => s.selAnnot), all = useRev<(Annot & { page: number })[]>('annotations'), scope = useScope('all'), locked = useStore((s) => s.busy || !!s.job)
  const cur = all?.find((a) => a.page === sel?.page && a.id === sel?.id), [draft, setDraft] = useState(''), N = annotNames()
  useEffect(() => setDraft(cur?.text ?? ''), [cur])
  const put = (p: Partial<Mark>) => set({ mark: { ...get().mark, ...p } })
  const kinds: [Mark['kind'], typeof Square][] = [['select', MousePointer2], ['highlight', Highlighter], ['underline', Underline], ['strikeout', Strikethrough], ['ink', PenLine], ['note', MessageSquare], ['rect', Square], ['ellipse', Circle], ['line', Minus], ['arrow', MoveUpRight]]
  const pick = (kind: Mark['kind']) => put({ kind, ...(kind === 'highlight' || kind === 'note' ? { color: '#ffd400' } : m.color === '#ffd400' && kind !== 'select' ? { color: '#e53935' } : {}) })
  const help: Record<string, string> = { select: t('คลิกรายการบนหน้าเพื่ออ่าน แก้ หรือลบ', 'Click a mark on the page to read, edit or delete it'), highlight: t('ลากผ่านข้อความบนหน้า', 'Drag across text on the page'), underline: t('ลากผ่านข้อความบนหน้า', 'Drag across text on the page'), strikeout: t('ลากผ่านข้อความบนหน้า', 'Drag across text on the page'), ink: t('กดค้างแล้วลากเพื่อเขียน หยุดเขียนครู่หนึ่งระบบจะบันทึกให้', 'Hold and drag to draw. It is saved when you pause'), note: t('คลิกตำแหน่งที่ต้องการวางความเห็น', 'Click where the comment should go') }
  return (
    <div>
      <div className="grid grid-cols-5 gap-1 mb-2">{kinds.map(([k, I]) => <button key={k} className={`icon-btn !w-auto !h-12 flex flex-col items-center justify-center text-[10px] ${m.kind === k ? 'on' : ''}`} aria-pressed={m.kind === k} onClick={() => pick(k)}><I size={17} />{k === 'select' ? t('เลือก', 'Select') : N[k]}</button>)}</div>
      <p className="mute mb-3">{help[m.kind] ?? t('ลากบนหน้าเพื่อวาด', 'Drag on the page to draw')}</p>
      {m.kind !== 'select' && <>
        <Row label={t('สี', 'Colour')}><span className="flex flex-wrap gap-1 items-center">{COLORS.map((c) => <button key={c} aria-label={t('สี ', 'Colour ') + c} aria-pressed={m.color === c} className="w-6 h-6 rounded-full border cursor-pointer" style={{ background: c, ...line, outline: m.color === c ? '2px solid var(--accent)' : undefined }} onClick={() => put({ color: c })} />)}<input type="color" aria-label={t('เลือกสีเอง', 'Custom colour')} className="w-7 h-7" value={m.color} onChange={(e) => put({ color: e.target.value })} /></span></Row>
        {['ink', 'rect', 'ellipse', 'line', 'arrow'].includes(m.kind) && <Row label={t('ความหนา (pt)', 'Width (pt)')}><Num value={m.width} min={0.5} max={60} step={0.5} onChange={(width) => put({ width })} /></Row>}
        {['rect', 'ellipse'].includes(m.kind) && <Check label={t('ระบายสีด้านใน', 'Fill')} checked={m.fill} onChange={(fill) => put({ fill })} />}
        {m.kind !== 'note' && <Slider label={t('ความทึบ %', 'Opacity %')} min={5} value={m.opacity} onChange={(opacity) => put({ opacity })} />}
      </>}
      {cur && <div className="border rounded-md p-2 mb-3" style={{ borderColor: 'var(--accent)' }}>
        <div className="flex items-center mb-1"><b className="flex-1">{N[cur.type]} · {t('หน้า', 'p.')} {cur.page}</b><input type="color" aria-label={t('สีของรายการ', 'Mark colour')} className="w-7 h-7" value={cur.color} onChange={(e) => setTimeout(() => void runOp('update_annotation', { page: cur.page, id: cur.id, color: e.target.value }), 0)} /></div>
        {cur.author && <p className="mute">{cur.author}</p>}
        <textarea className="field" rows={3} aria-label={t('ข้อความความเห็น', 'Comment text')} placeholder={t('เขียนความเห็น…', 'Write a comment…')} value={draft} onChange={(e) => setDraft(e.target.value)} />
        <div className="flex gap-2 mt-1"><button className="btn btn-danger" disabled={locked} onClick={async () => { if (await runOp('delete_annotation', { page: cur.page, id: cur.id })) set({ selAnnot: null }) }}><Trash2 size={14} />{t('ลบ', 'Delete')}</button><button className="btn btn-primary flex-1" disabled={locked || draft === cur.text} onClick={async () => { const at = get().selAnnot; if (await runOp('update_annotation', { page: cur.page, id: cur.id, text: draft })) set({ selAnnot: at }) }}>{t('บันทึกความเห็น', 'Save comment')}</button></div>
      </div>}
      <h3 className="h">{t('รายการทั้งหมด', 'All marks')} ({all?.length ?? '…'})</h3>
      {all?.length ? <><ul className="border rounded-md max-h-64 overflow-auto" style={line} data-testid="annots">{all.map((a) => <li key={`${a.page}-${a.id}`}><button className="w-full text-left px-2 py-1 flex gap-2 items-center hover:bg-[var(--hover)] cursor-pointer" style={cur === a ? { background: 'var(--accent-soft)' } : undefined} onClick={() => { put({ kind: 'select' }); set({ selAnnot: { page: a.page, id: a.id } }); goto(a.page, a.bbox[1]) }}><span className="w-3 h-3 rounded-full border shrink-0" style={{ background: a.color, ...line }} /><span className="flex-1 truncate">{a.text || N[a.type]}</span><span className="mute">{t('หน้า', 'p.')} {a.page}</span></button></li>)}</ul>
        <div className="mt-3">{scope.el}<button className="btn btn-danger w-full" disabled={locked || !scope.valid} onClick={() => { if (confirm(t('ลบไฮไลต์ รอยเขียน และความเห็นในหน้าที่เลือกทั้งหมด? (กดย้อนกลับได้)', 'Delete every mark on these pages? (You can undo)'))) void runOp('clear_annotations', { pages: scope.pages }) }}><Eraser size={15} />{t('ลบทั้งหมดในหน้าที่เลือก', 'Delete all on these pages')}</button></div></>
        : all && <p className="mute">{t('ยังไม่มีไฮไลต์หรือความเห็น', 'No highlights or comments yet')}</p>}
    </div>
  )
}

// --- redaction --------------------------------------------------------------------------------------------
export function RedactPanel() {
  useTool('redact')
  const areas = useStore((s) => s.redact), scope = useScope('all'), desktop = useStore((s) => s.config!.mode === 'desktop'), locked = useStore((s) => s.busy || !!s.job), canUndo = useStore((s) => s.doc!.can_undo)
  const [kinds, setKinds] = useState<string[]>(['thai_id']), [text, setText] = useState(''), [color, setColor] = useState('#000000'), [done, setDone] = useState(false)
  const names: Record<string, string> = { thai_id: t('เลขบัตรประชาชน 13 หลัก', 'Thai ID number'), phone: t('เบอร์โทรศัพท์', 'Phone number'), email: t('อีเมล', 'E-mail'), card: t('เลขบัตร 16 หลัก', '16-digit card number'), text: t('คำที่ค้นหา', 'Search text') }
  const find = () => guard(async () => {
    const r = await api.post<{ hits: Redaction[]; unread_pages: number[]; truncated: boolean }>(`/revisions/${get().doc!.revision.id}/sensitive`, { kinds, text, pages: scope.pages })
    const old = get().redact, near = (a: Redaction, b: Redaction) => a.page === b.page && Math.abs(a.x - b.x) < 2 && Math.abs(a.y - b.y) < 2 && Math.abs(a.w - b.w) < 2
    const fresh = r.hits.filter((h) => !old.some((o) => near(o, h)))
    set({ redact: [...old, ...fresh] })
    toast(r.hits.length ? t(`พบ ${r.hits.length} จุด ตรวจกรอบบนหน้าก่อนกดปิดทับ`, `${r.hits.length} found. Check the boxes before applying`) : t('ไม่พบข้อมูลที่ค้นหา', 'Nothing found'), r.hits.length ? 'info' : 'warn')
    if (r.unread_pages.length) toast(t(`หน้า ${r.unread_pages.slice(0, 12).join(', ')}${r.unread_pages.length > 12 ? '…' : ''} เป็นภาพที่ยังไม่ได้ทำ OCR จึงค้นไม่ได้ ให้ทำ OCR ก่อน หรือลากกรอบเอง`, `Pages ${r.unread_pages.slice(0, 12).join(', ')} are images without OCR and were not searched. Run OCR first or draw boxes`), 'warn')
    if (r.truncated) toast(t('พบมากเกินไป แสดงเฉพาะส่วนแรก', 'Too many results; only the first are shown'), 'warn')
    if (fresh[0]) goto(fresh[0].page, fresh[0].y)
  })
  const purge = () => { if (confirm(t('ลบเวอร์ชันเก่าทั้งหมดของเอกสารนี้ในโปรแกรม รวมถึงไฟล์สำรองทุกไฟล์ที่ชื่อเดียวกันและไฟล์ที่เคยส่งออกซึ่งเก็บไว้ในโปรแกรม?\n\nหลังจากนี้จะย้อนกลับไม่ได้ ไฟล์ต้นฉบับที่อยู่ในโฟลเดอร์ของคุณจะไม่ถูกลบ', 'Delete all older versions of this document in the program, with all backups of the same file name and stored exports?\n\nThis cannot be undone. Your own original file is not deleted.'))) void guard(async () => { const r = await api.post<{ versions: number; backups: number; bytes: number; document: DocState }>(`/documents/${get().doc!.id}/purge-history`, { backups: true }); setDoc(r.document); setDone(false); toast(t(`ลบเวอร์ชันเก่า ${r.versions} รายการ ไฟล์สำรอง ${r.backups} ไฟล์ (${fmtSize(r.bytes)})`, `Deleted ${r.versions} versions and ${r.backups} backups (${fmtSize(r.bytes)})`)) }) }
  return (
    <div>
      <p className="mute mb-3">{t('ลากกรอบบนหน้าทับส่วนที่เป็นความลับ ใช้ได้ทั้งข้อความและภาพสแกน ข้อมูลใต้กรอบจะถูกลบออกจากไฟล์จริง ไม่ใช่แค่บัง', 'Drag boxes over confidential parts, on text or scans. What is under a box is removed from the file, not just covered')}</p>
      <h3 className="h">{t('ค้นหาข้อมูลลับ', 'Find confidential data')}</h3>
      {(['thai_id', 'phone', 'email', 'card'] as const).map((k) => <Check key={k} label={names[k]} checked={kinds.includes(k)} onChange={(v) => setKinds(v ? [...kinds, k] : kinds.filter((x) => x !== k))} />)}
      <Row label={t('คำอื่น ๆ', 'Other text')}><input className="field" value={text} placeholder={t('เช่น ชื่อ-นามสกุล', 'e.g. a name')} onChange={(e) => setText(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && void find()} /></Row>
      {scope.el}
      <button className="btn w-full" disabled={locked || !scope.valid || (!kinds.length && !text.trim())} onClick={find}><Search size={15} />{t('ค้นหา', 'Find')}</button>
      <h3 className="h">{t('กรอบที่จะปิดทับ', 'Boxes to redact')} ({areas.length})</h3>
      {areas.length ? <ul className="border rounded-md max-h-48 overflow-auto mb-2" style={line} data-testid="redactions">{areas.map((a, i) => <li key={i} className="flex items-center"><button className="flex-1 min-w-0 text-left px-2 py-1 truncate hover:bg-[var(--hover)] cursor-pointer" onClick={() => goto(a.page, a.y)}>{a.text || t('กรอบที่วาดเอง', 'Drawn box')} {a.kind === 'thai_id' && !a.sure && <span className="text-amber-600">{t('(เลขตรวจสอบไม่ตรง)', '(checksum differs)')}</span>} <span className="mute">{t('หน้า', 'p.')} {a.page}</span></button><button className="icon-btn" aria-label={t(`เอากรอบที่ ${i + 1} ออก`, `Remove box ${i + 1}`)} onClick={() => set({ redact: areas.filter((_, j) => j !== i) })}><Trash2 size={14} /></button></li>)}</ul> : <p className="mute mb-2">{t('ยังไม่มีกรอบ', 'No boxes yet')}</p>}
      {areas.length > 0 && <button className="btn w-full mb-2" onClick={() => set({ redact: [] })}>{t('เอากรอบออกทั้งหมด', 'Remove all boxes')}</button>}
      <Row label={t('สีที่ปิดทับ', 'Fill colour')}><select className="field" value={color} onChange={(e) => setColor(e.target.value)}><option value="#000000">{t('ดำ', 'Black')}</option><option value="#ffffff">{t('ขาว', 'White')}</option><option value="#808080">{t('เทา', 'Grey')}</option></select></Row>
      <OpButtons op="redact" disabled={!areas.length} label={t('ปิดทับถาวร', 'Redact')} params={() => ({ color, areas: areas.map(({ page, x, y, w, h }) => ({ page, x, y, w, h })) })} after={() => { set({ redact: [] }); setDone(true); toast(t('ลบข้อมูลใต้กรอบแล้ว บันทึกเป็นไฟล์ใหม่ก่อนส่งต่อ', 'Removed. Save as a new file before sharing')) }} />
      <div className="border rounded-md p-2 mt-4" style={{ borderColor: done ? '#d97706' : 'var(--line)' }}><p className="flex gap-2 mb-2"><ShieldAlert size={18} className="shrink-0 text-amber-600" /><span>{t('เวอร์ชันก่อนปิดทับยังอยู่ในประวัติของโปรแกรมเครื่องนี้ ไฟล์ที่บันทึกหรือส่งออกไม่มีข้อมูลนั้นแล้ว', 'The version before redaction is still in this program’s history. Files you save or export no longer contain it')}</span></p>
        <button className="btn btn-danger w-full" disabled={locked || !canUndo} onClick={purge}><Trash2 size={15} />{t('ลบประวัติเก่าของเอกสารนี้', 'Delete this document’s history')}</button>{desktop && <button className="btn w-full mt-2" onClick={() => set({ dialog: 'data' })}>{t('ดูข้อมูลทั้งหมดที่โปรแกรมเก็บ…', 'All data kept by the program…')}</button>}</div>
    </div>
  )
}

// --- forms --------------------------------------------------------------------------------------------------
export function FormPanel() {
  useTool('form')
  const all = useRev<(Field & { page: number })[]>('fields'), vals = useStore((s) => s.formValues), locked = useStore((s) => s.busy || !!s.job), n = Object.keys(vals).length
  if (!all) return null
  if (!all.length) return <div><p>{t('เอกสารนี้ไม่มีช่องแบบฟอร์ม', 'This document has no form fields')}</p><p className="mute mt-2">{t('ถ้าเป็นแบบฟอร์มที่สแกนหรือพิมพ์ช่องไว้เฉย ๆ ให้ใช้ "เพิ่มข้อความ" วางตัวหนังสือลงในช่องแทน', 'For a scanned or printed form, use "Add text" to type over it')}</p><button className="btn w-full mt-3" onClick={() => set({ tool: 'addText', panel: 'text' })}>{t('ไปที่เพิ่มข้อความ', 'Go to Add text')}</button></div>
  const save = async () => { if (await runOp('fill_form', { values: get().formValues })) set({ formValues: {} }) }
  const label = (f: Field) => f.label || f.name, seen = new Set<string>()
  return (
    <div>
      <p className="mute mb-2">{t('พิมพ์ลงในช่องสีฟ้าบนหน้า หรือกรอกจากรายการนี้ แล้วกดบันทึก', 'Type in the blue boxes on the page or in this list, then save')}</p>
      <div className="sticky -top-3 py-2 z-10" style={{ background: 'var(--panel)' }}><button className="btn btn-primary w-full" disabled={!n || locked} onClick={save}>{n ? t(`บันทึกค่าที่กรอก (${n} ช่อง)`, `Save ${n} fields`) : t('บันทึกค่าที่กรอก', 'Save values')}</button>{n > 0 && <button className="btn w-full mt-1" onClick={() => set({ formValues: {} })}>{t('ยกเลิกค่าที่ยังไม่บันทึก', 'Discard unsaved values')}</button>}</div>
      <ul data-testid="fields">{all.map((f, i) => { const twin = f.type !== 'radio' && seen.has(f.name); seen.add(f.name); return !twin && <li key={i} className="mb-2"><button className="mute text-left cursor-pointer hover:underline" onClick={() => showField(f, label(f))}>{label(f)}{f.type === 'radio' && `: ${f.on}`}{f.required && ' *'} · {t('หน้า', 'p.')} {f.page}</button>{(f.type === 'check' || f.type === 'radio') && ' '}<FieldInput f={f} /></li> })}</ul>
      <h3 className="h">{t('ทำให้แก้ไม่ได้', 'Lock the answers')}</h3><p className="mute mb-2">{t('รวมค่าที่กรอกเข้ากับหน้าเอกสาร ผู้รับจะแก้ช่องไม่ได้อีก', 'Merges the answers into the page so they can no longer be changed')}</p>
      <button className="btn w-full" disabled={locked || n > 0} onClick={() => runOp('flatten_form', {})}>{t('รวมแบบฟอร์มเข้ากับหน้า', 'Flatten form')}</button>
    </div>
  )
}

function showField(f: { page: number; bbox: number[] }, label: string) {
  goto(f.page, f.bbox[1])
  setTimeout(() => {
    const e = [...document.querySelectorAll<HTMLElement>(`[data-page="${f.page}"] [data-testid="form-layer"] [aria-label]`)].find((x) => x.getAttribute('aria-label') === label)
    e?.focus(); e?.classList.add('flash'); setTimeout(() => e?.classList.remove('flash'), 1200)  // a locked field cannot take the focus
  }, 150)
}

export function FieldInput({ f, style, className = 'field' }: { f: Field; style?: React.CSSProperties; className?: string }) {
  const v = useStore((s) => s.formValues[f.name]), put = (x: string | boolean) => set((s) => ({ formValues: { ...s.formValues, [f.name]: x } }))
  const common = { 'aria-label': f.label || f.name, disabled: f.readonly, style, title: f.label || f.name }
  if (f.type === 'signature') return <span className="mute" style={style}>{style ? '' : t('ช่องลายเซ็น ใช้แท็บ "ลงนาม"', 'Signature field: use the Sign tab')}</span>
  if (f.type === 'check') return <input type="checkbox" {...common} checked={typeof v === 'boolean' ? v : !!f.checked} onChange={(e) => put(e.target.checked)} />
  if (f.type === 'radio') return <input type="radio" {...common} checked={v !== undefined ? v === f.on : !!f.checked} onChange={() => put(f.on!)} />
  const s = typeof v === 'string' ? v : String(f.value ?? '')
  if ((f.type === 'combo' && !f.editable) || f.type === 'list') return <select {...common} className={className} value={s} onChange={(e) => put(e.target.value)}>{!f.options!.some((o) => o.value === s) && <option value={s}>{s || '—'}</option>}{f.options!.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</select>
  if (f.multiline) return <textarea {...common} className={className} rows={3} value={s} maxLength={f.max_len || undefined} onChange={(e) => put(e.target.value)} />
  return <input {...common} className={className} type={f.secret ? 'password' : 'text'} autoComplete="off" value={s} maxLength={f.max_len || undefined} onChange={(e) => put(e.target.value)} />
}

// --- digital signature --------------------------------------------------------------------------------------
const day = (s: string | null) => (s ? new Date(s).toLocaleString(get().lang === 'th' ? 'th-TH' : 'en-GB', { dateStyle: 'medium', timeStyle: 'short' }) : '—')

export function SignPanel() {
  useTool('sign')
  const sigs = useRev<Signature[]>('signatures'), at = useStore((s) => s.signBox), locked = useStore((s) => s.busy || !!s.job)
  const [file, setFile] = useState<File | null>(null), [pw, setPw] = useState(''), [cert, setCert] = useState<Cert | null>(null), [visible, setVisible] = useState(true), [text, setText] = useState(true), [img, setImg] = useState<File | null>(null), [reason, setReason] = useState(''), [place, setPlace] = useState('')
  const body = () => { const f = new FormData(); f.append('file', file!); f.append('password', pw); return f }
  const check = () => guard(async () => { setCert(null); setCert(await api.post<Cert>('/certificates/inspect', body())) })
  const sign = () => guard(async () => {
    const f = body(), d = get().doc!
    f.append('params', JSON.stringify({ reason, location: place, show_text: text, ...(visible && at ? { page: at.page, box: at.box } : {}) }))
    if (visible && img) f.append('image', img)
    const r = await api.post<{ file: { id: string; name: string }; certificate: Cert; warnings: string[] }>(`/documents/${d.id}/sign`, f)
    r.warnings.forEach((w) => toast(w, 'warn'))
    toast(t('ลงลายเซ็นแล้ว เลือกที่บันทึกไฟล์', 'Signed. Choose where to save the file'))
    await downloadFile(r.file.id)
    setPw(''); set({ signBox: null })
  })
  return (
    <div>
      {sigs && sigs.length > 0 && <><h3 className="h !mt-0">{t('ลายเซ็นในเอกสารนี้', 'Signatures in this document')}</h3>{sigs.map((s, i) => { const ok = s.intact && !s.changed_after; return <div key={i} className="border rounded-md p-2 mb-2" style={{ borderColor: ok ? '#16a34a' : '#dc2626' }} data-testid="signature"><b>{s.name || s.field}</b><p style={{ color: ok ? '#16a34a' : '#dc2626' }}>{ok ? t('เอกสารไม่ถูกแก้ไขหลังลงนาม', 'Not changed since signing') : t('ลายเซ็นใช้ไม่ได้ เอกสารถูกแก้หลังลงนาม', 'Invalid: changed after signing')}</p><p className={s.trusted ? 'mute' : 'text-amber-600'}>{s.trusted ? t('ใบรับรองเชื่อถือได้ (ไม่ได้ตรวจการเพิกถอน เพราะโปรแกรมไม่ต่ออินเทอร์เน็ต)', 'Trusted certificate (revocation not checked: the program works offline)') : t('เครื่องนี้ยังไม่รู้จักผู้ออกใบรับรอง จึงยืนยันตัวผู้ลงนามไม่ได้', 'Unknown issuer: the signer’s identity is not confirmed')}</p><p className="mute">{t('ผู้ออก', 'Issuer')}: {s.issuer}<br />{t('เวลา', 'Time')}: {day(s.time)}{s.reason && <><br />{t('เหตุผล', 'Reason')}: {s.reason}</>}</p></div> })}</>}
      <h3 className="h !mt-0">{t('1. ใบรับรองของคุณ', '1. Your certificate')}</h3>
      <button className="btn w-full" onClick={async () => { const [f] = await pickFile('.pfx,.p12'); if (f) { setFile(f); setCert(null) } }}>{file ? file.name : t('เลือกไฟล์ .pfx หรือ .p12…', 'Choose a .pfx or .p12 file…')}</button>
      <Row label={t('รหัสผ่าน', 'Password')}><input className="field mt-2" type="password" autoComplete="off" aria-label={t('รหัสผ่านใบรับรอง', 'Certificate password')} value={pw} onChange={(e) => { setPw(e.target.value); setCert(null) }} onKeyDown={(e) => { if (e.key === 'Enter' && file) void check() }} /></Row>
      <button className="btn w-full" disabled={!file || locked} onClick={check}><BadgeCheck size={15} />{t('ตรวจใบรับรอง', 'Check certificate')}</button>
      {cert && <p className="mt-2" data-testid="cert"><b>{cert.name}</b><br /><span className="mute">{t('ผู้ออก', 'Issuer')}: {cert.self_signed ? t('สร้างเอง', 'self-signed') : cert.issuer} · {t('ถึง', 'until')} {day(cert.valid_to)}</span></p>}
      <p className="mute mt-2">{t('โปรแกรมไม่เก็บไฟล์ใบรับรองและรหัสผ่าน ต้องเลือกใหม่ทุกครั้ง', 'The certificate and password are never stored')}</p>
      <h3 className="h">{t('2. ลายเซ็นบนหน้า', '2. Mark on the page')}</h3>
      <Check label={t('แสดงลายเซ็นบนหน้าเอกสาร', 'Show the signature on the page')} checked={visible} onChange={setVisible} />
      {visible && <><p className={at ? 'mute mb-2' : 'text-amber-600 mb-2'}>{at ? t(`วางที่หน้า ${at.page} (ลากใหม่เพื่อเปลี่ยนที่)`, `On page ${at.page} (drag again to move)`) : t('ลากกรอบบนหน้าตรงที่จะวางลายเซ็น', 'Drag a box on the page where it should go')}</p><Check label={t('ใส่ชื่อและเวลา', 'Name and time')} checked={text} onChange={setText} />
        <div className="flex gap-2 mb-2"><button className="btn flex-1 min-w-0" onClick={async () => { const [f] = await pickFile('image/png,image/jpeg,image/bmp,image/webp'); if (f) setImg(f) }}><span className="truncate">{img ? img.name : t('ใส่รูปลายเซ็น…', 'Signature picture…')}</span></button>{img && <button className="icon-btn" aria-label={t('เอารูปลายเซ็นออก', 'Remove picture')} onClick={() => setImg(null)}><Trash2 size={15} /></button>}</div></>}
      <Row label={t('เหตุผล', 'Reason')}><input className="field" maxLength={200} placeholder={t('ไม่บังคับ เช่น อนุมัติ', 'Optional')} value={reason} onChange={(e) => setReason(e.target.value)} /></Row>
      <Row label={t('สถานที่', 'Location')}><input className="field" maxLength={200} placeholder={t('ไม่บังคับ', 'Optional')} value={place} onChange={(e) => setPlace(e.target.value)} /></Row>
      <button className="btn btn-primary w-full h-9" disabled={!file || locked || (visible && (!at || (!text && !img)))} onClick={sign}><PenLine size={15} />{t('ลงลายเซ็นและบันทึกไฟล์', 'Sign and save')}</button>
      <p className="mute mt-2">{t('ลงนามเป็นขั้นตอนสุดท้าย ถ้าแก้ไฟล์หลังลงนาม ลายเซ็นจะใช้ไม่ได้', 'Sign last: any later edit invalidates the signature')}</p>
      <NewCertificate />
    </div>
  )
}

function NewCertificate() {
  const [f, setF] = useState({ name: '', organization: '', password: '' }), [open, setOpen] = useState(false)
  const make = () => guard(async () => {
    const r = await fetch('/api/certificates/self-signed', { method: 'POST', credentials: 'same-origin', headers: { 'x-pms-client': 'web', 'content-type': 'application/json' }, body: JSON.stringify(f) })
    if (!r.ok) throw new Error((await r.json().catch(() => null))?.error?.message ?? `HTTP ${r.status}`)
    const url = URL.createObjectURL(await r.blob()), a = document.createElement('a')
    a.href = url; a.download = `${f.name.replace(/[\\/:*?"<>|]/g, '_')}.p12`; a.click(); setTimeout(() => URL.revokeObjectURL(url), 60_000)
    setF({ ...f, password: '' })
  })
  return (
    <details className="mt-4 border-t pt-3" style={line} onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary className="font-semibold cursor-pointer">{t('ยังไม่มีใบรับรอง?', 'No certificate yet?')}</summary>
      {open && <form className="mt-2" onSubmit={(e) => { e.preventDefault(); void make() }}><p className="mute mb-2">{t('สร้างใบรับรองใช้ภายในหรือทดลองได้ที่นี่ ถ้าต้องให้บุคคลภายนอกหรือหน่วยงานราชการเชื่อถือ ต้องขอจากผู้ให้บริการออกใบรับรอง (CA)', 'Make one for internal use or trials. For outside parties, get one from a certificate authority (CA)')}</p>
        <Row label={t('ชื่อ-นามสกุล', 'Name')}><input className="field" required minLength={2} maxLength={64} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></Row><Row label={t('หน่วยงาน', 'Organisation')}><input className="field" maxLength={64} value={f.organization} onChange={(e) => setF({ ...f, organization: e.target.value })} /></Row>
        <Row label={t('ตั้งรหัสผ่าน', 'Password')}><input className="field" type="password" autoComplete="new-password" required minLength={8} placeholder={t('8 ตัวขึ้นไป', '8 or more')} value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} /></Row>
        <button className="btn w-full">{t('สร้างและบันทึกไฟล์ใบรับรอง', 'Create and save certificate')}</button></form>}
    </details>
  )
}
