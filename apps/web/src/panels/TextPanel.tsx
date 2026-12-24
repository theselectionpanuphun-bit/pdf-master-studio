import { AlignCenter, AlignLeft, AlignRight, ArrowDownToLine, ArrowUpToLine, Bold, ClipboardPaste, Copy, Italic, Plus, Save, Trash2, Underline } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { api } from '../api'
import { get, guard, runOp, set, t, toast, useStore } from '../store'
import type { Obj, Style } from '../types'
import { Check, Num, OpButtons, Row, Slider, useScope } from '../ui'

export function StyleEditor({ style, onChange, full = true }: { style: Style; onChange: (p: Partial<Style>) => void; full?: boolean }) {
  const fonts = useStore((s) => s.fonts), presets = useStore((s) => s.presets)
  const known = useMemo(() => fonts.some((f) => f.family === style.family), [fonts, style.family])
  const cur = fonts.find((f) => f.family === style.family)
  const Toggle = ({ k, icon: I, label }: { k: 'bold' | 'italic' | 'underline'; icon: typeof Bold; label: string }) => <button className={`icon-btn ${style[k] ? 'on' : ''}`} aria-pressed={style[k]} aria-label={label} title={label} onClick={() => onChange({ [k]: !style[k] })}><I size={16} /></button>
  const refresh = async () => set({ presets: await api.get('/presets') })
  return (
    <div>
      <div className="flex gap-1 mb-2">
        <select className="field" aria-label="Preset" value="" onChange={(e) => { const p = presets.find((x) => x.id === e.target.value); if (p) onChange(p.style) }}>
          <option value="">{t('เลือก Preset ฟอนต์…', 'Font preset…')}</option>
          {presets.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>
        <button className="icon-btn" title={t('บันทึกเป็น Preset', 'Save preset')} aria-label={t('บันทึกเป็น Preset', 'Save preset')} onClick={() => { const name = prompt(t('ชื่อ Preset', 'Preset name'), `${style.family} ${style.size} pt`); if (name) void guard(async () => { await api.post('/presets', { name, style }); await refresh(); toast(t('บันทึก Preset แล้ว', 'Preset saved')) }) }}><Save size={16} /></button>
      </div>
      <Row label={t('ฟอนต์', 'Font')}>
        <select className="field" aria-label={t('ฟอนต์', 'Font')} value={style.family} onChange={(e) => onChange({ family: e.target.value })}>
          {!known && <option value={style.family}>{style.family} {t('(ไม่มีในเครื่อง ใช้ฟอนต์ใกล้เคียง)', '(not installed; closest match used)')}</option>}
          <optgroup label={t('รองรับภาษาไทย', 'Thai')}>{fonts.filter((f) => f.thai).map((f) => <option key={f.family} disabled={!f.embeddable}>{f.family}</option>)}</optgroup>
          <optgroup label={t('อื่น ๆ', 'Other')}>{fonts.filter((f) => !f.thai).map((f) => <option key={f.family} disabled={!f.embeddable}>{f.family}</option>)}</optgroup>
        </select>
      </Row>
      {cur && !cur.thai && <p className="text-amber-600 dark:text-amber-400 mb-2">{t('ฟอนต์นี้ไม่มีอักษรไทย ตัวไทยจะใช้ Sarabun แทน', 'No Thai glyphs: Thai text will use Sarabun')}</p>}
      <Row label={t('ขนาด (pt)', 'Size (pt)')}><Num value={style.size} min={1} max={1000} step={0.5} onChange={(size) => onChange({ size })} label={t('ขนาด', 'Size')} /></Row>
      <Row label={t('สี', 'Colour')}><input type="color" className="field p-0.5" value={style.color} onChange={(e) => onChange({ color: e.target.value })} /></Row>
      <div className="flex gap-1 mb-2">
        <Toggle k="bold" icon={Bold} label="Bold" /><Toggle k="italic" icon={Italic} label="Italic" /><Toggle k="underline" icon={Underline} label="Underline" />
        {full && <><span className="w-2" />{([['left', AlignLeft], ['center', AlignCenter], ['right', AlignRight]] as const).map(([a, I]) => <button key={a} className={`icon-btn ${style.align === a ? 'on' : ''}`} aria-label={`Align ${a}`} aria-pressed={style.align === a} onClick={() => onChange({ align: a })}><I size={16} /></button>)}</>}
      </div>
      <Row label={t('ระยะตัวอักษร', 'Letter spacing')}><Num value={style.letter_spacing} min={-5} max={50} step={0.1} onChange={(letter_spacing) => onChange({ letter_spacing })} /></Row>
      {full && <>
        <Row label={t('ระยะบรรทัด', 'Line spacing')}><Num value={style.line_spacing} min={0.5} max={5} step={0.1} onChange={(line_spacing) => onChange({ line_spacing })} /></Row>
        <OptColor label={t('พื้นหลัง', 'Background')} value={style.background} onChange={(background) => onChange({ background })} init="#fff59d" />
        <OptColor label={t('เส้นขอบ', 'Border')} value={style.border_color} onChange={(border_color) => onChange({ border_color })} init="#000000" />
        <Slider label={t('ความทึบ %', 'Opacity %')} value={Math.round(style.opacity * 100)} onChange={(v) => onChange({ opacity: v / 100 })} />
      </>}
    </div>
  )
}

function OptColor({ label, value, onChange, init }: { label: string; value: string | null; onChange: (v: string | null) => void; init: string }) {
  return <div className="grid grid-cols-[6.5rem_1fr] items-center gap-2 mb-2"><label className="mute flex gap-1.5"><input type="checkbox" checked={!!value} onChange={(e) => onChange(e.target.checked ? init : null)} />{label}</label>{value && <input type="color" aria-label={label} className="field p-0.5" value={value} onChange={(e) => onChange(e.target.value)} />}</div>
}

export function useSelectedObject(): Obj | undefined {
  const sel = useStore((s) => s.selObj), d = useStore((s) => (s.selObj ? s.detail[s.selObj.page] : undefined))
  return d?.objects.find((o) => o.id === sel?.id)
}

export function ObjectActions({ obj }: { obj: Obj }) {
  const n = useStore((s) => s.selObj!.page)
  return (
    <div className="flex gap-1 mt-3">
      <button className="icon-btn" title={t('คัดลอก (Ctrl+C)', 'Copy (Ctrl+C)')} aria-label="Copy" onClick={() => { set({ clipboard: { page: n, id: obj.id } }); toast(t('คัดลอกแล้ว', 'Copied')) }}><Copy size={16} /></button>
      <button className="icon-btn" title={t('วาง (Ctrl+V)', 'Paste (Ctrl+V)')} aria-label="Paste" onClick={paste}><ClipboardPaste size={16} /></button>
      <button className="icon-btn" title={t('นำไปไว้หน้าสุด', 'Bring to front')} aria-label="Front" onClick={() => runOp('reorder_object', { page: n, id: obj.id, to: 'front' })}><ArrowUpToLine size={16} /></button>
      <button className="icon-btn" title={t('นำไปไว้หลังสุด', 'Send to back')} aria-label="Back" onClick={() => runOp('reorder_object', { page: n, id: obj.id, to: 'back' })}><ArrowDownToLine size={16} /></button>
      <button className="icon-btn btn-danger ml-auto" title={t('ลบ (Delete)', 'Delete')} aria-label="Delete" onClick={removeSelected}><Trash2 size={16} /></button>
    </div>
  )
}

export async function paste() {
  const c = get().clipboard
  if (!c) return
  const to = get().page, r = await runOp('paste_object', { page: c.page, id: c.id, to_page: to, ...(to === c.page ? {} : { dx: 0, dy: 0 }) })
  if (r?.object_id) set({ selObj: { page: to, id: r.object_id }, tool: 'select' })
}
export async function removeSelected() {
  const { selObj, selSpans, tool } = get()
  if (selObj) { set({ selObj: null }); await runOp('delete_object', selObj) }
  else if (tool === 'text' && selSpans.ids.length) await runOp('edit_text', { page: selSpans.page, edits: Object.fromEntries(selSpans.ids.map((i) => [i, ''])) })
}

export function TextPanel() {
  const obj = useSelectedObject(), sel = useStore((s) => s.selSpans), style = useStore((s) => s.style), tool = useStore((s) => s.tool)
  if (obj?.type === 'text') return <ObjectText key={obj.id} obj={obj} />
  return (
    <div>
      <div className="grid grid-cols-2 gap-2 mb-3">
        <button className={`btn ${tool === 'text' ? 'btn-primary' : ''}`} onClick={() => set({ tool: 'text' })}>{t('แก้ข้อความเดิม', 'Edit existing')}</button>
        <button className={`btn ${tool === 'addText' ? 'btn-primary' : ''}`} onClick={() => set({ tool: 'addText', selObj: null })}><Plus size={15} />{t('เพิ่มข้อความ', 'Add text')}</button>
      </div>
      {tool === 'addText' ? <><p className="mute mb-3">{t('ลากหรือคลิกบนหน้าเพื่อวางกล่องข้อความ', 'Drag or click on the page to place a text box')}</p><StyleEditor style={style} onChange={(p) => set({ style: { ...style, ...p } })} /></>
        : sel.ids.length ? <SpanEditor key={sel.page + sel.ids.join()} /> : <Normalize />}
    </div>
  )
}

function ObjectText({ obj }: { obj: Obj }) {
  const [text, setText] = useState(obj.text!), [style, setStyle] = useState(obj.style!), n = useStore((s) => s.selObj!.page)
  useEffect(() => { setText(obj.text!); setStyle(obj.style!) }, [obj])
  return (
    <div>
      <h3 className="h">{t('กล่องข้อความ', 'Text box')}</h3>
      <textarea id="object-text" className="field mb-2" rows={4} aria-label={t('ข้อความ', 'Text')} value={text} onChange={(e) => setText(e.target.value)} />
      <StyleEditor style={style} onChange={(p) => setStyle({ ...style, ...p })} />
      <OpButtons op="update_object" params={() => ({ page: n, id: obj.id, text, style })} disabled={!text.trim()} />
      <ObjectActions obj={obj} />
    </div>
  )
}

function SpanEditor() {
  const sel = useStore((s) => s.selSpans), detail = useStore((s) => s.detail[s.selSpans.page]), base = useStore((s) => s.style)
  const spans = detail?.spans.filter((s) => sel.ids.includes(s.id)) ?? [], one = spans.length === 1 ? spans[0] : null, f = spans[0]
  const [patch, setPatch] = useState<Partial<Style>>({}), [text, setText] = useState(one?.text ?? ''), [d, setD] = useState({ dx: 0, dy: 0 })
  if (!f) return null
  const shown: Style = { ...base, family: f.font, size: f.size, color: f.color, bold: f.bold, italic: f.italic, underline: false, letter_spacing: 0, ...patch }
  const changed = (['family', 'size', 'color', 'bold', 'italic', 'underline', 'letter_spacing'] as const).filter((k) => patch[k] !== undefined)
  const style = { ...Object.fromEntries(changed.map((k) => [k, patch[k]])), ...d }
  return (
    <div>
      <h3 className="h">{one ? t('ข้อความที่เลือก', 'Selected text') : t(`เลือก ${spans.length} ข้อความ`, `${spans.length} selected`)}</h3>
      <p className="mute mb-2">{t('ฟอนต์เดิม', 'Original font')}: {f.font} · {f.size} pt</p>
      {one && <textarea className="field mb-2" rows={2} aria-label={t('ข้อความ', 'Text')} value={text} onChange={(e) => setText(e.target.value.replace(/\n/g, ' '))} />}
      <StyleEditor full={false} style={shown} onChange={(p) => setPatch({ ...patch, ...p })} />
      <Row label={t('เลื่อน X / Y (pt)', 'Move X / Y (pt)')}><span className="flex gap-1"><Num value={d.dx} step={0.5} onChange={(dx) => setD({ ...d, dx })} label="X" /><Num value={d.dy} step={0.5} onChange={(dy) => setD({ ...d, dy })} label="Y" /></span></Row>
      <OpButtons {...(one ? { op: 'edit_text', params: () => ({ page: sel.page, edits: { [one.id]: text }, style }) } : { op: 'restyle_text', params: () => ({ page: sel.page, span_ids: sel.ids, style }) })}
        disabled={!changed.length && !d.dx && !d.dy && (!one || text === one.text)} />
      <button className="btn btn-danger w-full mt-2" onClick={removeSelected}><Trash2 size={15} />{t('ลบข้อความ', 'Delete text')}</button>
    </div>
  )
}

function Normalize() {
  const style = useStore((s) => s.style), tool = useStore((s) => s.tool), scope = useScope()
  const [use, setUse] = useState({ size: true, color: true, face: true })
  return (
    <div>
      {tool === 'text' && <p className="mute mb-3">{t('คลิกข้อความเพื่อเลือก (Shift = หลายอัน) ดับเบิลคลิกเพื่อแก้ทันที หรือลากคลุม', 'Click text to select (Shift for more), double-click to edit in place, or drag around it')}</p>}
      <h3 className="h">{t('ปรับฟอนต์ให้เป็นมาตรฐานเดียวกัน', 'Standardise fonts')}</h3>
      <StyleEditor full={false} style={style} onChange={(p) => set({ style: { ...style, ...p } })} />
      <Check label={t('เปลี่ยนขนาดด้วย', 'Change size too')} checked={use.size} onChange={(size) => setUse({ ...use, size })} />
      <Check label={t('เปลี่ยนสีด้วย', 'Change colour too')} checked={use.color} onChange={(color) => setUse({ ...use, color })} />
      <Check label={t('เปลี่ยนตัวหนา/เอียงด้วย', 'Change bold/italic too')} checked={use.face} onChange={(face) => setUse({ ...use, face })} />
      {scope.el}
      <OpButtons op="restyle_text" disabled={!scope.valid} params={() => ({ pages: scope.pages, style: { family: style.family, letter_spacing: style.letter_spacing, underline: style.underline, ...(use.size ? { size: style.size } : {}), ...(use.color ? { color: style.color } : {}), ...(use.face ? { bold: style.bold, italic: style.italic } : {}) } })} />
    </div>
  )
}
