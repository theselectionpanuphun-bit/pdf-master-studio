import { ClipboardPen, Crop, Download, EyeOff, FileDiff, FilePen, Highlighter, Printer, Signature, FileText, FolderOpen, Hand, History, Image, Info, Maximize, Minus, MousePointer2, PanelLeft, PanelRight, Plus, Redo2, Save, SaveAll, ScanLine, ScanText, Search, Settings, Type, Undo2, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { api } from '../api'
import { AnnotPanel, FormPanel, RedactPanel, SignPanel } from '../panels/MarkPanels'
import { CropPanel, ImagePanel, OcrPanel, PagesPanel, ScanPanel } from '../panels/Panels'
import { paste, removeSelected, TextPanel } from '../panels/TextPanel'
import { closeDoc, get, goto, guard, redo, runOp, saveDoc, set, t, toast, undo, useStore } from '../store'
import type { Panel, Tool } from '../types'
import { clamp, fmtSize } from '../util'
import { Num } from '../ui'
import { openFiles, PrefButtons } from './Home'
import { Viewer } from './Viewer'

const zoomBy = (f: number) => set((s) => ({ fit: null, zoom: clamp(s.zoom * f, 0.1, 5) }))

export function Editor() {
  const [left, setLeft] = useState(innerWidth > 900), [right, setRight] = useState(innerWidth > 700)
  useKeys()
  return (
    <div className="h-full flex flex-col">
      <Toolbar left={left} right={right} setLeft={setLeft} setRight={setRight} />
      <div className="flex-1 flex min-h-0 relative">
        {left && <LeftBar />}
        <Viewer />
        {right && <RightBar />}
        <PreviewBar />
      </div>
      <StatusBar />
    </div>
  )
}

function useKeys() {
  useEffect(() => {
    const f = (e: KeyboardEvent) => {
      const typing = /^(INPUT|TEXTAREA|SELECT)$/.test((e.target as HTMLElement).tagName), c = e.ctrlKey || e.metaKey, k = e.key.toLowerCase(), s = get()
      if (s.dialog) return
      const go = (fn: () => void) => { e.preventDefault(); fn() }
      if (c && k === 's') return go(() => void saveDoc(e.shiftKey))
      if (c && k === 'p') return go(() => set({ dialog: 'print' }))
      if (c && k === 'o') return go(() => void openFiles())
      if (c && k === 'f') return go(() => document.querySelector<HTMLInputElement>('#search')?.focus())
      if (c && (k === '=' || k === '+')) return go(() => zoomBy(1.2))
      if (c && k === '-') return go(() => zoomBy(1 / 1.2))
      if (c && k === '0') return go(() => set({ fit: 'page' }))
      if (typing) return
      const idle = !s.busy && !s.job
      if (c && k === 'z' && !e.shiftKey) return go(() => { if (idle && s.doc!.can_undo) void undo() })
      if (c && (k === 'y' || (k === 'z' && e.shiftKey))) return go(() => { if (idle && s.doc!.can_redo) void redo() })
      if (c && k === 'c' && s.selObj) return go(() => { set({ clipboard: { ...s.selObj! } }); toast(t('คัดลอกแล้ว', 'Copied')) })
      if (c && k === 'v' && s.clipboard) return go(() => void paste())
      if ((k === 'delete' || k === 'backspace') && idle && (s.selObj || s.selSpans.ids.length)) return go(() => void removeSelected())
      if (k === 'escape') set({ preview: null, selObj: null, selAnnot: null, selSpans: { page: 0, ids: [] }, tool: ['crop', 'ocr', 'annot', 'redact', 'form', 'sign'].includes(s.tool) ? s.tool : 'select' })
      if (k === 'pagedown') go(() => goto(s.page + 1))
      if (k === 'pageup') go(() => goto(s.page - 1))
      if (k === 'home' && c) go(() => goto(1))
      if (k === 'end' && c) go(() => goto(s.doc!.pages.length))
    }
    addEventListener('keydown', f)
    return () => removeEventListener('keydown', f)
  }, [])
}

function Toolbar({ left, right, setLeft, setRight }: { left: boolean; right: boolean; setLeft: (v: boolean) => void; setRight: (v: boolean) => void }) {
  const doc = useStore((s) => s.doc!), tool = useStore((s) => s.tool), locked = useStore((s) => s.busy || !!s.job), desktop = useStore((s) => s.config!.mode === 'desktop')
  const B = ({ i: I, l, f, d, on }: { i: typeof Save; l: string; f: () => void; d?: boolean; on?: boolean }) => <button className={`icon-btn ${on ? 'on' : ''}`} title={l} aria-label={l} aria-pressed={on} disabled={d} onClick={f}><I size={17} /></button>
  const Sep = () => <span className="w-px h-5 mx-1 shrink-0" style={{ background: 'var(--line)' }} />
  return (
    <header className="panel border-b flex items-center gap-0.5 px-2 h-12 overflow-x-auto shrink-0">
      <B i={PanelLeft} l={t('แถบซ้าย', 'Left panel')} f={() => setLeft(!left)} on={left} />
      <button className="btn border-0" onClick={closeDoc}><FileText size={16} />{t('ไฟล์', 'Files')}</button>
      <B i={FolderOpen} l={t('เปิด (Ctrl+O)', 'Open (Ctrl+O)')} f={() => void openFiles()} />
      <B i={Save} l={desktop ? t('บันทึก (Ctrl+S)', 'Save (Ctrl+S)') : t('บันทึกเวอร์ชัน (Ctrl+S)', 'Save version (Ctrl+S)')} d={locked} f={() => saveDoc()} />
      <B i={SaveAll} l={desktop ? t('บันทึกเป็น…', 'Save as…') : t('ดาวน์โหลด PDF', 'Download PDF')} d={locked} f={() => saveDoc(true)} />
      <B i={Printer} l={t('พิมพ์ (Ctrl+P)', 'Print (Ctrl+P)')} d={locked} f={() => set({ dialog: 'print' })} />
      <Sep /><B i={Undo2} l={t('ย้อนกลับ (Ctrl+Z)', 'Undo (Ctrl+Z)')} d={!doc.can_undo || locked} f={undo} /><B i={Redo2} l={t('ทำซ้ำ (Ctrl+Y)', 'Redo (Ctrl+Y)')} d={!doc.can_redo || locked} f={redo} />
      <B i={History} l={t('ประวัติเวอร์ชัน', 'Version history')} f={() => set({ dialog: 'history' })} /><B i={FileDiff} l={t('เปรียบเทียบกับเอกสารอื่น', 'Compare with another document')} f={() => set({ dialog: 'compare' })} /><Sep />
      <B i={MousePointer2} l={t('เลือก', 'Select')} on={tool === 'select'} f={() => set({ tool: 'select' })} /><B i={Hand} l={t('เลื่อนหน้า', 'Pan')} on={tool === 'hand'} f={() => set({ tool: 'hand' })} />
      <B i={FilePen} l={t('แก้ข้อความเดิม', 'Edit text')} on={tool === 'text'} f={() => set({ tool: 'text', panel: 'text' })} /><B i={Type} l={t('เพิ่มข้อความ', 'Add text')} on={tool === 'addText'} f={() => set({ tool: 'addText', panel: 'text', selObj: null })} />
      <span className="flex-1 min-w-4 text-center truncate font-medium max-lg:hidden" title={doc.name}>{doc.name}</span><span className="lg:hidden flex-1" />
      <button className="btn btn-primary" onClick={() => set({ dialog: 'export' })}><Download size={15} />{t('ส่งออก', 'Export')}</button>
      <B i={Info} l={t('คุณสมบัติเอกสาร', 'Properties')} f={() => set({ dialog: 'props' })} /><B i={Maximize} l={t('เต็มจอ', 'Full screen')} f={() => (document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen())} />
      <PrefButtons /><B i={Settings} l={t('ตั้งค่า', 'Settings')} f={() => set({ dialog: 'settings' })} /><B i={PanelRight} l={t('แถบขวา', 'Right panel')} f={() => setRight(!right)} on={right} />
    </header>
  )
}

function LeftBar() {
  const [tab, setTab] = useState<'pages' | 'outline' | 'search'>('pages')
  return (
    <aside className="panel border-r w-52 shrink-0 flex flex-col max-md:absolute max-md:inset-y-0 max-md:left-0 max-md:z-30 max-md:shadow-xl">
      <div className="p-2 border-b" style={{ borderColor: 'var(--line)' }}><SearchBox onFocus={() => setTab('search')} /></div>
      <div role="tablist" className="flex border-b" style={{ borderColor: 'var(--line)' }}>{([['pages', t('หน้า', 'Pages')], ['outline', t('สารบัญ', 'Outline')], ['search', t('ผลค้นหา', 'Results')]] as const).map(([k, l]) => <button key={k} role="tab" aria-selected={tab === k} className="flex-1 py-1.5 cursor-pointer" style={tab === k ? { boxShadow: 'inset 0 -2px var(--accent)', color: 'var(--accent)' } : undefined} onClick={() => setTab(k)}>{l}</button>)}</div>
      {tab === 'pages' ? <Thumbs /> : tab === 'outline' ? <Outline /> : <Results />}
    </aside>
  )
}

function SearchBox({ onFocus }: { onFocus: () => void }) {
  const [q, setQ] = useState(''), rev = useStore((s) => s.doc!.revision.id), hits = useStore((s) => s.hits), hit = useStore((s) => s.hit), last = useRef('')
  const step = (d: number) => { const i = (hit + d + hits.length) % hits.length; set({ hit: i }); goto(hits[i].page, hits[i].bbox[1]) }
  const run = () => {
    if (!q.trim()) { set({ hits: [], hit: -1 }); return }
    if (last.current === rev + q && hits.length) return step(1)
    last.current = rev + q
    void guard(async () => { const h = await api.get<any[]>(`/revisions/${rev}/search?q=${encodeURIComponent(q)}`); set({ hits: h, hit: h.length ? 0 : -1 }); if (h.length) goto(h[0].page, h[0].bbox[1]); else toast(t('ไม่พบข้อความ (หน้าสแกนต้องทำ Searchable PDF ก่อน)', 'Not found (scans need "Make searchable" first)')) })
  }
  return <div className="relative"><Search size={14} className="absolute left-2 top-2 mute" /><input id="search" className="field !pl-7" placeholder={t('ค้นหาข้อความ', 'Find text')} aria-label={t('ค้นหาข้อความ', 'Find text')} value={q} onFocus={onFocus} onChange={(e) => setQ(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') { if (e.shiftKey && hits.length) step(-1); else run() } }} /></div>
}

function Results() {
  const hits = useStore((s) => s.hits), hit = useStore((s) => s.hit)
  return <div className="flex-1 overflow-auto"><p className="mute p-2">{hits.length} {t('รายการ', 'results')}{hits.length >= 500 ? '+' : ''}</p>{hits.map((h, i) => <button key={i} className="block w-full text-left px-2 py-1.5 hover:bg-[var(--hover)] cursor-pointer" style={i === hit ? { background: 'var(--accent-soft)' } : undefined} onClick={() => { set({ hit: i }); goto(h.page, h.bbox[1]) }}><span className="mute">{t('หน้า', 'p.')} {h.page}</span><br />{h.context}</button>)}</div>
}

function Outline() {
  const rev = useStore((s) => s.doc!.revision.id), [o, setO] = useState<{ level: number; title: string; page: number }[] | null>(null)
  useEffect(() => { void guard(async () => setO((await api.get<any>(`/revisions/${rev}/properties`)).outline), false) }, [rev])
  if (!o) return null
  return <div className="flex-1 overflow-auto py-1">{o.length ? o.map((x, i) => <button key={i} className="block w-full text-left truncate py-1 pr-2 hover:bg-[var(--hover)] cursor-pointer" style={{ paddingLeft: x.level * 10 }} onClick={() => goto(x.page)}>{x.title}</button>) : <p className="mute p-3">{t('เอกสารนี้ไม่มีสารบัญ', 'No outline in this document')}</p>}</div>
}

function Thumbs() {
  const doc = useStore((s) => s.doc!), page = useStore((s) => s.page), sel = useStore((s) => s.selPages), ref = useRef<HTMLDivElement>(null), [drop, setDrop] = useState<number | null>(null), drag = useRef<number[]>([])
  useEffect(() => { ref.current?.querySelector(`[data-thumb="${page}"]`)?.scrollIntoView({ block: 'nearest' }) }, [page])
  const click = (n: number, e: React.MouseEvent) => {
    if (e.shiftKey) { const a = Math.min(page, n), b = Math.max(page, n); set({ selPages: Array.from({ length: b - a + 1 }, (_, i) => a + i) }) }
    else if (e.ctrlKey) set({ selPages: sel.includes(n) ? sel.filter((x) => x !== n) : [...sel, n] })
    else { set({ selPages: [n] }); goto(n) }
  }
  return (
    <div ref={ref} className="flex-1 overflow-auto p-2" data-testid="thumbs" onDragLeave={() => setDrop(null)}>
      {doc.pages.map((p) => {
        const w = Math.min(130, (150 * p.w) / p.h), on = sel.includes(p.n)
        return (
          <div key={p.n} data-thumb={p.n} role="button" tabIndex={0} aria-label={t(`หน้า ${p.n}`, `Page ${p.n}`)} aria-current={page === p.n} draggable className="py-1.5 rounded-md cursor-pointer text-center [content-visibility:auto]" style={{ containIntrinsicHeight: 180, background: on ? 'var(--accent-soft)' : undefined, borderTop: `2px solid ${drop === p.n ? 'var(--accent)' : 'transparent'}`, borderBottom: `2px solid ${drop === p.n + 1 && p.n === doc.pages.length ? 'var(--accent)' : 'transparent'}` }}
            onClick={(e) => click(p.n, e)} onKeyDown={(e) => e.key === 'Enter' && goto(p.n)}
            onDragStart={(e) => { drag.current = on ? sel : [p.n]; e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', String(p.n)) }}
            onDragOver={(e) => { if (!drag.current.length) return; e.preventDefault(); const r = e.currentTarget.getBoundingClientRect(); setDrop(e.clientY > r.top + r.height / 2 ? p.n + 1 : p.n) }}
            onDrop={(e) => { e.preventDefault(); if (drop && drag.current.length) void runOp('move_pages', { pages: drag.current, before: drop }); drag.current = []; setDrop(null) }} onDragEnd={() => { drag.current = []; setDrop(null) }}>
            <img loading="lazy" draggable={false} alt="" src={`/api/revisions/${doc.revision.id}/pages/${p.n}/render?dpi=24`} className="mx-auto bg-white shadow" style={{ width: w, height: (w * p.h) / p.w, outline: page === p.n ? '2px solid var(--accent)' : undefined }} />
            <span className={page === p.n ? 'font-semibold' : 'mute'}>{p.n}</span>
          </div>)
      })}
    </div>
  )
}

function RightBar() {
  const panel = useStore((s) => s.panel)
  const tabs: [Panel, string, typeof Type][] = [['text', t('ข้อความ', 'Text'), Type], ['image', t('รูปภาพ', 'Image'), Image], ['pages', t('หน้า', 'Pages'), FileText], ['crop', 'Crop', Crop], ['scan', t('สแกน', 'Scan'), ScanLine], ['ocr', 'OCR', ScanText],
    ['annot', t('ขีดเขียน', 'Annotate'), Highlighter], ['redact', t('ปิดทับ', 'Redact'), EyeOff], ['form', t('ฟอร์ม', 'Form'), ClipboardPen], ['sign', t('ลงนาม', 'Sign'), Signature]]
  const P = { text: TextPanel, image: ImagePanel, pages: PagesPanel, crop: CropPanel, scan: ScanPanel, ocr: OcrPanel, annot: AnnotPanel, redact: RedactPanel, form: FormPanel, sign: SignPanel }[panel]
  return (
    <aside className="panel border-l w-80 max-w-[85vw] shrink-0 flex flex-col max-lg:absolute max-lg:inset-y-0 max-lg:right-0 max-lg:z-30 max-lg:shadow-xl">
      <div role="tablist" className="grid grid-cols-5 border-b" style={{ borderColor: 'var(--line)' }}>{tabs.map(([k, l, I]) => <button key={k} role="tab" aria-selected={panel === k} className="flex flex-col items-center py-1.5 cursor-pointer text-[11px] gap-0.5" style={panel === k ? { boxShadow: 'inset 0 -2px var(--accent)', color: 'var(--accent)' } : undefined} onClick={() => set({ panel: k, preview: null, ...(['crop', 'ocr', 'annot', 'redact', 'form', 'sign'].includes(k) ? { tool: k as Tool } : ['text', 'addText'].includes(get().tool) && k !== 'text' ? { tool: 'select' as const } : {}) })}><I size={17} />{l}</button>)}</div>
      <div role="tabpanel" className="flex-1 overflow-auto p-3"><P key={panel} /></div>
    </aside>
  )
}

function PreviewBar() {
  const p = useStore((s) => s.preview)
  if (!p) return null
  return <div className="absolute bottom-4 left-1/2 -translate-x-1/2 z-30 panel border rounded-lg shadow-xl p-2 flex gap-2 items-center"><span className="px-1">{t('กำลังดูตัวอย่าง (ยังไม่บันทึก)', 'Previewing (not applied)')}</span><button className="btn" onClick={() => set({ preview: null })}><X size={15} />{t('ปิดตัวอย่าง', 'Close')}</button><button className="btn btn-primary" onClick={() => { set({ preview: null }); void runOp(p.op, p.params) }}>{t('นำไปใช้', 'Apply')}</button></div>
}

function StatusBar() {
  const doc = useStore((s) => s.doc!), page = useStore((s) => s.page), zoom = useStore((s) => s.zoom), fit = useStore((s) => s.fit), job = useStore((s) => s.job), busy = useStore((s) => s.busy), g = doc.pages[page - 1], d = useStore((s) => s.detail[page])
  return (
    <footer className="panel border-t h-9 flex items-center gap-2 px-3 shrink-0 overflow-x-auto whitespace-nowrap" data-testid="status">
      <span>{t('หน้า', 'Page')}</span><span className="w-16 shrink-0"><Num value={page} min={1} max={doc.pages.length} onChange={(v) => goto(Math.round(v))} label={t('หน้าปัจจุบัน', 'Current page')} /></span><span>/ {doc.pages.length}</span>
      <span className="mute max-md:hidden">· {g && `${Math.round((g.w * 25.4) / 72)} × ${Math.round((g.h * 25.4) / 72)} mm`} {d && `(${d.size_name})`} · {fmtSize(doc.file_size)} · {d ? (d.is_scanned ? (d.has_text ? t('สแกน + ชั้นข้อความ', 'Scan + text layer') : t('สแกน ไม่มีข้อความ', 'Scan, no text')) : d.has_text ? t('ข้อความ', 'Text') : t('ไม่มีข้อความ', 'No text')) : '…'}</span>
      <span className="flex-1 text-center" role="status">
        {job ? <span className="inline-flex items-center gap-2"><span className="max-w-60 truncate">{job.title}</span><progress className="w-32" max={100} value={job.status === 'queued' ? undefined : job.progress} /><span className="tabular-nums">{job.status === 'queued' ? t('รอคิว', 'Queued') : `${job.progress}%`}</span><button className="underline cursor-pointer" onClick={() => guard(() => api.post(`/jobs/${job.id}/cancel`), false)}>{t('ยกเลิก', 'Cancel')}</button></span> : busy ? t('กำลังประมวลผล…', 'Working…') : <span className="mute">{doc.revision.title} (#{doc.revision.number})</span>}
      </span>
      <button className={`icon-btn !w-auto px-2 ${fit === 'page' ? 'on' : ''}`} onClick={() => set({ fit: 'page' })}>{t('พอดีหน้า', 'Fit page')}</button><button className={`icon-btn !w-auto px-2 ${fit === 'width' ? 'on' : ''}`} onClick={() => set({ fit: 'width' })}>{t('พอดีกว้าง', 'Fit width')}</button>
      <button className="icon-btn" aria-label={t('ซูมออก', 'Zoom out')} onClick={() => zoomBy(1 / 1.2)}><Minus size={15} /></button><button className="w-12 text-center tabular-nums cursor-pointer" title="100%" onClick={() => set({ fit: null, zoom: 1 })}>{Math.round(zoom * 100)}%</button><button className="icon-btn" aria-label={t('ซูมเข้า', 'Zoom in')} onClick={() => zoomBy(1.2)}><Plus size={15} /></button>
    </footer>
  )
}
