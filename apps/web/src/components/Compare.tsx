import { ArrowLeft, ArrowLeftRight, ChevronDown, ChevronUp, FolderOpen, Link2, List, Minus, Plus, ScanText } from 'lucide-react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api } from '../api'
import { get, guard, set, t, toast, track, useStore } from '../store'
import type { CompareResult, Difference, DocItem, Job } from '../types'
import { Check, Modal, Row } from '../ui'
import { clamp, fmtPages, scrollSpot, spotTop } from '../util'
import { chooseOne } from './Home'

const COLOR = { changed: '#f59e0b', added: '#16a34a', deleted: '#dc2626' }
const names = () => ({ changed: t('แก้ไข', 'Changed'), added: t('เพิ่ม', 'Added'), deleted: t('ลบออก', 'Deleted') })
type Side = 'a' | 'b'

/** Choosing the two documents. */
export function CompareDialog() {
  const doc = useStore((s) => s.doc), pick = useStore((s) => s.comparePick), busy = useStore((s) => s.busy), [docs, setDocs] = useState<DocItem[]>([]), [a, setA] = useState(pick[0] ?? ''), [b, setB] = useState(pick[1] ?? doc?.id ?? '')
  const load = useCallback(() => guard(async () => setDocs(await api.get('/documents')), false), [])
  useEffect(() => { void load() }, [load])
  const close = () => set({ dialog: null, comparePick: [] })
  const choose = async (put: (id: string) => void) => { const d = await chooseOne(); if (d) { await load(); put(d.id) } }
  const rev = (id: string) => docs.find((d) => d.id === id)?.revision_id
  const field = (label: string, v: string, put: (id: string) => void) => <Row label={label}><span className="flex gap-1"><select className="field min-w-0" aria-label={label} value={v} onChange={(e) => put(e.target.value)}><option value="">{t('เลือกเอกสาร…', 'Choose a document…')}</option>{docs.map((d) => <option key={d.id} value={d.id}>{d.name} ({d.pages} {t('หน้า', 'p.')})</option>)}</select><button className="btn" disabled={busy} aria-label={t('เปิดไฟล์สำหรับ ', 'Open a file for ') + label} title={t('เปิดไฟล์อื่น…', 'Open another file…')} onClick={() => choose(put)}><FolderOpen size={15} /></button></span></Row>
  return (
    <Modal title={t('เปรียบเทียบเอกสาร 2 ฉบับ', 'Compare two documents')} onClose={close}>
      {field(t('ฉบับเดิม', 'Older'), a, setA)}{field(t('ฉบับใหม่', 'Newer'), b, setB)}
      {a && a === b && <p className="text-amber-600 mb-2">{t('เลือกเอกสารเดียวกันทั้งสองช่อง ถ้าต้องการเทียบกับเวอร์ชันก่อน ให้เปิดเอกสารแล้วใช้ "ประวัติเวอร์ชัน"', 'Both are the same document. To compare with an earlier version, open it and use "Version history"')}</p>}
      <p className="mute mb-3">{t('เทียบเฉพาะข้อความ ไม่เทียบรูปภาพ ลายเซ็น สี หรือการจัดหน้า เอกสารสแกนต้องทำ OCR ก่อน (กดทำได้ในหน้าถัดไป)', 'Compares text only, not pictures, signatures, colours or layout. Scans need OCR first (offered on the next screen)')}</p>
      <button className="btn btn-primary w-full h-9" disabled={busy || !a || !b || a === b || !rev(a) || !rev(b)} onClick={() => { set({ dialog: null, comparePick: [], compare: { a: rev(a)!, b: rev(b)! } }) }}>{t('เปรียบเทียบ', 'Compare')}</button>
    </Modal>
  )
}

function Pane({ r, side, name, zoom, sel, onPick, refEl, onScroll }: { r: CompareResult; side: Side; name: string; zoom: number; sel: number; onPick: (i: number) => void; refEl: React.RefObject<HTMLDivElement | null>; onScroll: () => void }) {
  const marks = useMemo(() => {
    const m = new Map<number, { i: number; d: Difference; box: number[] }[]>()
    r.differences.forEach((d, i) => d[side].rects.forEach((q) => { if (!m.has(q.page)) m.set(q.page, []); m.get(q.page)!.push({ i, d, box: q.bbox }) }))
    return m
  }, [r, side])
  const cur = r.differences[sel]
  return (
    <section className="flex-1 min-w-0 flex flex-col border-r" style={{ borderColor: 'var(--line)' }} aria-label={name}>
      <h2 className="panel border-b px-3 h-8 flex items-center gap-2 shrink-0"><b className="shrink-0">{name}</b><span className="truncate" title={r[side].name}>{r[side].name}</span>{!r[side].current && <span className="mute shrink-0">#{r[side].number}</span>}</h2>
      <div ref={refEl} onScroll={onScroll} className="flex-1 overflow-auto p-3 relative" data-testid={`pane-${side}`}>
        {r.pages[side].map(([w, h], k) => (
          <div key={k} data-p={k + 1} className="relative mx-auto mb-3 bg-white shadow [content-visibility:auto]" style={{ width: `${zoom * 100}%`, aspectRatio: `${w} / ${h}` }}>
            <img loading="lazy" alt={t(`หน้า ${k + 1}`, `Page ${k + 1}`)} className="w-full h-full" src={`/api/revisions/${r[side].revision_id}/pages/${k + 1}/render?dpi=${zoom > 1.3 ? 180 : 110}`} />
            {marks.get(k + 1)?.map(({ i, d, box }, n) => <button key={n} tabIndex={-1} data-mark={i} title={names()[d.kind]} aria-label={`${names()[d.kind]} ${i + 1}`} className="absolute cursor-pointer rounded-[2px]" onClick={() => onPick(i)}
              style={{ left: `${(box[0] / w) * 100}%`, top: `${(box[1] / h) * 100}%`, width: `${((box[2] - box[0]) / w) * 100}%`, height: `${((box[3] - box[1]) / h) * 100}%`, background: COLOR[d.kind] + (i === sel ? '66' : '38'), outline: i === sel ? `2px solid ${COLOR[d.kind]}` : undefined }} />)}
            {cur && !cur[side].rects.length && cur[side].at[0] === k + 1 && <span className="absolute left-0 w-1.5 h-6 rounded-r" title={t('ตำแหน่งที่ต่างกัน', 'Where the other side differs')} style={{ top: `${(cur[side].at[1] / h) * 100}%`, background: COLOR[cur.kind] }} />}
          </div>))}
      </div>
    </section>
  )
}

export function Compare() {
  const ids = useStore((s) => s.compare!), job = useStore((s) => s.job), busy = useStore((s) => s.busy || !!s.job)
  const [r, setR] = useState<CompareResult | null>(null), [failed, setFailed] = useState(false), [sel, setSel] = useState(-1), [kind, setKind] = useState<'' | Difference['kind']>(''), [noCase, setNoCase] = useState(false), [sync, setSync] = useState(true), [zoom, setZoom] = useState(1), [list, setList] = useState(innerWidth > 900)
  const a = useRef<HTMLDivElement>(null), b = useRef<HTMLDivElement>(null), quiet = useRef(0), seq = useRef(0), panes = { a, b }
  const load = useCallback(() => guard(async () => {
    const n = ++seq.current; setFailed(false)
    try { const x = await api.post<CompareResult>('/compare', { ...ids, ignore_case: noCase }); if (n === seq.current) { setR(x); setSel(-1) } } catch (e) { if (n === seq.current) setFailed(true); throw e }
  }), [ids, noCase])
  useEffect(() => { void load() }, [load])
  const close = useCallback(() => set({ compare: null }), [])
  const shown = useMemo(() => (r?.differences ?? []).map((d, i) => ({ d, i })).filter(({ d }) => !kind || d.kind === kind), [r, kind])
  const go = useCallback((i: number) => {
    if (!r) return
    setSel(i); quiet.current = Date.now() + 700
    for (const s of ['a', 'b'] as const) {
      const box = (s === 'a' ? a : b).current, [page, y] = r.differences[i][s].at, el = box?.querySelector<HTMLElement>(`[data-p="${page}"]`)
      if (box && el) box.scrollTo({ top: spotTop(el.offsetTop, el.offsetHeight, y / r.pages[s][page - 1][1]) - box.clientHeight / 3 })
    }
    requestAnimationFrame(() => document.querySelector(`[data-diff="${i}"]`)?.scrollIntoView({ block: 'nearest' }))
  }, [r])
  const step = useCallback((d: number) => { if (shown.length) { const at = shown.findIndex((x) => x.i === sel); go(shown[at < 0 ? (d > 0 ? 0 : shown.length - 1) : (at + d + shown.length) % shown.length].i) } }, [shown, sel, go])
  useEffect(() => {
    const f = (e: KeyboardEvent) => { if (get().dialog || /^(INPUT|SELECT)$/.test((e.target as HTMLElement).tagName)) return; if (e.key === 'Escape') close(); if (e.key === 'F3' || e.key.toLowerCase() === 'n') { e.preventDefault(); step(1) } if (e.key.toLowerCase() === 'p') { e.preventDefault(); step(-1) } }
    addEventListener('keydown', f); return () => removeEventListener('keydown', f)
  }, [step, close])
  const follow = (from: Side) => {
    if (!sync || Date.now() < quiet.current) return
    const x = panes[from].current, y = panes[from === 'a' ? 'b' : 'a'].current
    if (!x || !y) return
    const els = (q: HTMLElement) => [...q.querySelectorAll<HTMLElement>('[data-p]')].map((e) => [e.offsetTop, e.offsetHeight] as [number, number])
    const { index, part } = scrollSpot(els(x), x.scrollTop), to = els(y)
    if (!to.length) return
    quiet.current = Date.now() + 60
    y.scrollTop = index < to.length ? spotTop(to[index][0], to[index][1], part) : y.scrollHeight
  }
  const unread = r ? (['a', 'b'] as const).filter((s) => r.unread[s].length) : [], side = { a: t('ฉบับเดิม', 'Older'), b: t('ฉบับใหม่', 'Newer') }
  const canOcr = unread.length > 0 && unread.every((s) => r![s].current)
  const ocr = () => guard(async () => {
    for (const s of unread) {
      const x = await api.post<{ job: Job }>(`/documents/${r![s].document_id}/operations`, { op: 'ocr', params: { pages: r!.unread[s], force: true } })
      if ((await track(x.job.id)).status !== 'succeeded') return
    }
    await load()
  })
  return (
    <div className="h-full flex flex-col">
      <header className="panel border-b flex items-center gap-1 px-2 h-12 shrink-0 overflow-x-auto">
        <button className="btn border-0" onClick={close}><ArrowLeft size={16} />{t('กลับ', 'Back')}</button><h1 className="font-semibold mx-1 whitespace-nowrap max-md:hidden">{t('เปรียบเทียบเอกสาร', 'Compare documents')}</h1>
        <button className="btn" disabled={busy} onClick={() => set({ compare: { a: ids.b, b: ids.a } })}><ArrowLeftRight size={15} />{t('สลับฝั่ง', 'Swap')}</button>
        <span className="flex-1" />
        <span className="whitespace-nowrap tabular-nums px-1" role="status">{r && !busy ? (r.total ? `${shown.findIndex((x) => x.i === sel) + 1 || '–'} / ${shown.length}` : t('ไม่พบความต่าง', 'No differences')) : job ? `${job.title} ${job.progress}%` : busy ? t('กำลังเปรียบเทียบ…', 'Comparing…') : ''}</span>
        <button className="icon-btn" disabled={!shown.length} aria-label={t('จุดก่อนหน้า', 'Previous difference')} title={t('จุดก่อนหน้า (P)', 'Previous (P)')} onClick={() => step(-1)}><ChevronUp size={18} /></button><button className="icon-btn" disabled={!shown.length} aria-label={t('จุดถัดไป', 'Next difference')} title={t('จุดถัดไป (N)', 'Next (N)')} onClick={() => step(1)}><ChevronDown size={18} /></button>
        <button className="icon-btn" aria-label={t('ซูมออก', 'Zoom out')} onClick={() => setZoom(clamp(zoom / 1.25, 0.4, 4))}><Minus size={16} /></button><span className="w-11 text-center tabular-nums">{Math.round(zoom * 100)}%</span><button className="icon-btn" aria-label={t('ซูมเข้า', 'Zoom in')} onClick={() => setZoom(clamp(zoom * 1.25, 0.4, 4))}><Plus size={16} /></button>
        <button className={`icon-btn ${sync ? 'on' : ''}`} aria-pressed={sync} aria-label={t('เลื่อนพร้อมกัน', 'Scroll together')} title={t('เลื่อนพร้อมกัน', 'Scroll together')} onClick={() => setSync(!sync)}><Link2 size={17} /></button><button className={`icon-btn ${list ? 'on' : ''}`} aria-pressed={list} aria-label={t('รายการความต่าง', 'List of differences')} title={t('รายการความต่าง', 'List of differences')} onClick={() => setList(!list)}><List size={17} /></button>
      </header>
      {unread.length > 0 && <div role="alert" className="bg-amber-100 text-amber-950 px-3 py-1.5 flex flex-wrap items-center gap-2"><span>{t('มีหน้าที่เป็นภาพและยังอ่านข้อความไม่ได้ ผลเทียบจึงยังไม่ครบ: ', 'Some pages are pictures that have not been read, so the result is incomplete: ')}{unread.map((s) => `${side[s]} ${t('หน้า', 'p.')} ${fmtPages(r!.unread[s])}`).join(' · ')}</span>
        {canOcr ? <button className="btn" disabled={busy} onClick={ocr}><ScanText size={15} />{t('ทำ OCR แล้วเทียบใหม่', 'Run OCR and compare again')}</button> : <span>{t('(เวอร์ชันเก่าทำ OCR ที่นี่ไม่ได้ ให้กู้คืนเวอร์ชันนั้นก่อน)', '(restore the older version first to run OCR on it)')}</span>}</div>}
      <div className="flex-1 flex min-h-0 relative">
        {r ? <><Pane r={r} side="a" name={side.a} zoom={zoom} sel={sel} onPick={go} refEl={a} onScroll={() => follow('a')} /><Pane r={r} side="b" name={side.b} zoom={zoom} sel={sel} onPick={go} refEl={b} onScroll={() => follow('b')} /></> : <div className="flex-1 grid place-items-center">{failed ? <button className="btn" onClick={load}>{t('เปรียบเทียบไม่สำเร็จ ลองอีกครั้ง', 'Comparing failed. Try again')}</button> : <span className="mute">{t('กำลังเปรียบเทียบ…', 'Comparing…')}</span>}</div>}
        {list && r && <aside className="panel w-72 max-w-[80vw] shrink-0 flex flex-col max-lg:absolute max-lg:inset-y-0 max-lg:right-0 max-lg:z-20 max-lg:shadow-xl">
          <div className="p-3 border-b" style={{ borderColor: 'var(--line)' }}>
            <p className="font-semibold mb-1">{r.total ? t(`ต่างกัน ${r.total} จุด`, `${r.total} differences`) : t('ข้อความตรงกันทุกคำ', 'Every word is the same')} <span className="mute font-normal">· {t('คำที่ตรงกัน', 'same words')} {r.same}%</span></p>
            <div className="flex flex-wrap gap-1 mb-2">{(['changed', 'added', 'deleted'] as const).map((k) => <button key={k} className="btn !h-7 !px-2" aria-pressed={kind === k} style={kind === k ? { borderColor: COLOR[k], boxShadow: `inset 0 0 0 1px ${COLOR[k]}` } : undefined} onClick={() => setKind(kind === k ? '' : k)}><span className="w-2.5 h-2.5 rounded-sm" style={{ background: COLOR[k] }} />{names()[k]} {r.counts[k]}</button>)}</div>
            <Check label={t('ไม่สนใจตัวพิมพ์เล็ก/ใหญ่', 'Ignore upper/lower case')} checked={noCase} onChange={setNoCase} />
            <p className="mute">{t('เทียบเฉพาะข้อความ ไม่รวมรูปภาพและการจัดหน้า ข้อความที่ย้ายที่จะแสดงเป็นลบและเพิ่ม', 'Text only, not pictures or layout. Moved text shows as deleted and added')}</p>
            {r.total > r.differences.length && <p className="text-amber-600">{t(`แสดง ${r.differences.length} จุดแรก`, `Showing the first ${r.differences.length}`)}</p>}
          </div>
          <ol className="flex-1 overflow-auto" data-testid="diffs">{shown.map(({ d, i }) => <li key={i} className="border-b [content-visibility:auto]" style={{ borderColor: 'var(--line)', containIntrinsicHeight: 64 }}><button data-diff={i} className="w-full text-left px-3 py-2 cursor-pointer hover:bg-[var(--hover)]" style={{ borderLeft: `3px solid ${COLOR[d.kind]}`, background: i === sel ? 'var(--accent-soft)' : undefined }} onClick={() => { go(i); if (innerWidth <= 900) setList(false) }}>
            <span className="mute">{i + 1}. {names()[d.kind]} · {t('หน้า', 'p.')} {d.kind === 'added' ? d.b.at[0] : d.a.at[0]}</span>
            {d.a.text && <span className="block line-clamp-3 break-words"><del className="decoration-red-500">{d.a.text}</del></span>}{d.b.text && <span className="block line-clamp-3 break-words" style={{ color: 'var(--added)' }}>{d.b.text}</span>}</button></li>)}</ol>
        </aside>}
      </div>
    </div>
  )
}
export const compareWith = (a: string, b: string) => { if (a === b) toast(t('เป็นเวอร์ชันเดียวกัน', 'It is the same version')); else set({ dialog: null, compare: { a, b } }) }
