import { useEffect, useRef, useState } from 'react'
import { FieldInput } from '../panels/MarkPanels'
import { get, runOp, set, t, useStore } from '../store'
import type { BBox, PageGeom } from '../types'
import { clamp, markRects } from '../util'

const css = (b: BBox, k: number) => ({ left: b[0] * k, top: b[1] * k, width: (b[2] - b[0]) * k, height: (b[3] - b[1]) * k })
type P = [number, number]
const box = (a: P, b: P): BBox => [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[0], b[0]), Math.max(a[1], b[1])]

/** Pointer dragging over a page, reported in page points. */
function Drag({ page, k, onEnd, children, draw, testid }: { page: PageGeom; k: number; onEnd: (a: P, b: P) => void; draw?: (a: P, b: P) => React.ReactNode; children?: React.ReactNode; testid: string }) {
  const [d, setD] = useState<{ a: P; b: P } | null>(null)
  const at = (e: React.PointerEvent): P => { const r = e.currentTarget.getBoundingClientRect(); return [clamp((e.clientX - r.left) / k, 0, page.w), clamp((e.clientY - r.top) / k, 0, page.h)] }
  return (
    <div className="absolute inset-0 cursor-crosshair touch-none" data-testid={testid}
      onPointerDown={(e) => { if (e.target !== e.currentTarget || e.button) return; e.currentTarget.setPointerCapture(e.pointerId); const p = at(e); setD({ a: p, b: p }) }}
      onPointerMove={(e) => { if (d) setD({ ...d, b: at(e) }) }} onPointerCancel={() => setD(null)}
      onPointerUp={(e) => { if (d) { setD(null); onEnd(d.a, at(e)) } }}>
      {children}{d && (draw ? draw(d.a, d.b) : <div className="absolute border-2 border-red-600 bg-red-500/20 pointer-events-none" style={css(box(d.a, d.b), k)} />)}
    </div>
  )
}

const Svg = ({ children }: { children: React.ReactNode }) => <svg className="absolute inset-0 w-full h-full pointer-events-none overflow-visible">{children}</svg>

export function AnnotLayer({ page, k }: { page: PageGeom; k: number }) {
  const m = useStore((s) => s.mark), n = page.n
  if (m.kind === 'select') return <AnnotBoxes n={n} k={k} all />
  if (m.kind === 'ink') return <Ink page={page} k={k} />
  if (m.kind === 'note') return <Note page={page} k={k} />
  const style = { color: m.color, opacity: m.opacity / 100 }
  if (['highlight', 'underline', 'strikeout'].includes(m.kind)) {
    const rects = (a: P, b: P) => { const d = get().detail[n]; return d ? markRects(d, a, b) : [] }
    return <Drag page={page} k={k} testid="annot-layer" draw={(a, b) => { const r = rects(a, b); return <>{(r.length ? r : [box(a, b)]).map((q, i) => <div key={i} className="absolute pointer-events-none" style={{ ...css(q, k), background: m.color, opacity: r.length ? 0.4 : 0.15 }} />)}</> }}
      onEnd={(a, b) => { const r = rects(a, b), q = box(a, b); if (r.length) void runOp('annotate', { page: n, kind: m.kind, rects: r, ...style }); else if (q[2] - q[0] > 4 && q[3] - q[1] > 4) void runOp('annotate', { page: n, kind: m.kind, rects: [q], ...style }) }} />
  }
  const shape = (a: P, b: P) => {
    const q = box(a, b), s = { stroke: m.color, strokeWidth: m.width * k, fill: m.fill && ['rect', 'ellipse'].includes(m.kind) ? m.color : 'none', opacity: m.opacity / 100 }
    return <Svg>{m.kind === 'rect' ? <rect x={q[0] * k} y={q[1] * k} width={(q[2] - q[0]) * k} height={(q[3] - q[1]) * k} {...s} /> : m.kind === 'ellipse' ? <ellipse cx={((q[0] + q[2]) / 2) * k} cy={((q[1] + q[3]) / 2) * k} rx={((q[2] - q[0]) / 2) * k} ry={((q[3] - q[1]) / 2) * k} {...s} /> : <line x1={a[0] * k} y1={a[1] * k} x2={b[0] * k} y2={b[1] * k} {...s} />}</Svg>
  }
  return <Drag page={page} k={k} testid="annot-layer" draw={shape} onEnd={(a, b) => { if (Math.hypot(a[0] - b[0], a[1] - b[1]) > 4) void runOp('annotate', { page: n, kind: m.kind, start: a, end: b, width: m.width, fill: m.fill && ['rect', 'ellipse'].includes(m.kind) ? m.color : null, ...style }) }} />
}

/** Clickable areas over existing marks. Outside the drawing panel only comments react, so text stays selectable. */
export function AnnotBoxes({ n, k, all }: { n: number; k: number; all?: boolean }) {
  const annots = useStore((s) => s.detail[n]?.annots), sel = useStore((s) => s.selAnnot)
  return <>{annots?.filter((a) => all || a.type === 'note').map((a) => <button key={a.id} data-annot={a.type} aria-label={a.text || a.type} title={a.text} className="absolute cursor-pointer hover:outline-2 hover:outline-teal-600" style={{ ...css(a.bbox, k), minWidth: 10, minHeight: 10, outline: sel?.page === n && sel.id === a.id ? '2px solid #0f766e' : undefined }} onClick={() => { set((s) => ({ selAnnot: { page: n, id: a.id }, page: n, panel: 'annot', mark: { ...s.mark, kind: 'select' } })) }} />)}</>
}

function Ink({ page, k }: { page: PageGeom; k: number }) {
  const m = useStore((s) => s.mark), [strokes, setStrokes] = useState<P[][]>([]), cur = useRef<P[] | null>(null), all = useRef<P[][]>([]), timer = useRef(0)
  const at = (e: { clientX: number; clientY: number }, r: DOMRect): P => [clamp((e.clientX - r.left) / k, 0, page.w), clamp((e.clientY - r.top) / k, 0, page.h)]
  const flush = async () => {
    if (!all.current.length) return
    if (get().busy || get().job || cur.current) { timer.current = window.setTimeout(flush, 300); return }
    const s = get().mark, sent = all.current
    all.current = []
    const ok = await runOp('annotate', { page: page.n, kind: 'ink', strokes: sent, color: s.color, width: s.width, opacity: s.opacity / 100 })
    if (!ok) all.current = [...sent, ...all.current]
    setStrokes([...all.current])
  }
  useEffect(() => () => { clearTimeout(timer.current); cur.current = null; void flush() }, []) // eslint-disable-line
  return (
    <div className="absolute inset-0 touch-none" style={{ cursor: 'crosshair' }} data-testid="annot-layer"
      onPointerDown={(e) => { if (e.button) return; clearTimeout(timer.current); e.currentTarget.setPointerCapture(e.pointerId); cur.current = [at(e, e.currentTarget.getBoundingClientRect())]; all.current = [...all.current, cur.current]; setStrokes([...all.current]) }}
      onPointerMove={(e) => { const c = cur.current; if (!c) return; const r = e.currentTarget.getBoundingClientRect(); for (const x of e.nativeEvent.getCoalescedEvents?.() ?? [e.nativeEvent]) { const p = at(x, r), l = c[c.length - 1]; if (Math.hypot(p[0] - l[0], p[1] - l[1]) > 0.7) c.push(p) } setStrokes([...all.current]) }}
      onPointerUp={() => { cur.current = null; timer.current = window.setTimeout(flush, 900) }} onPointerCancel={() => { cur.current = null; timer.current = window.setTimeout(flush, 900) }}>
      <Svg>{strokes.map((s, i) => <polyline key={i} points={(s.length > 1 ? s : [s[0], [s[0][0] + 0.1, s[0][1]] as P]).map((p) => `${p[0] * k},${p[1] * k}`).join(' ')} fill="none" stroke={m.color} strokeWidth={m.width * k} strokeLinecap="round" strokeLinejoin="round" opacity={m.opacity / 100} />)}</Svg>
    </div>
  )
}

function Note({ page, k }: { page: PageGeom; k: number }) {
  const [at, setAt] = useState<P | null>(null), [v, setV] = useState(''), color = useStore((s) => s.mark.color)
  const save = async () => { if (at && v.trim() && (await runOp('annotate', { page: page.n, kind: 'note', start: at, text: v.trim(), color }))) { setAt(null); setV('') } }
  return (
    <Drag page={page} k={k} testid="annot-layer" draw={() => null} onEnd={(_, b) => setAt([Math.min(b[0], page.w - 20), Math.min(b[1], page.h - 20)])}>
      {at && <div className="absolute z-20 w-64 rounded-md shadow-xl p-2 bg-amber-50 text-black cursor-default" style={{ left: clamp(at[0] * k, 0, Math.max(0, page.w * k - 256)), top: at[1] * k }}>
        <textarea autoFocus rows={4} className="w-full bg-white border border-amber-300 rounded p-1 outline-none" aria-label={t('ความเห็นใหม่', 'New comment')} placeholder={t('เขียนความเห็น… (Ctrl+Enter เพื่อบันทึก)', 'Write a comment… (Ctrl+Enter to save)')} value={v} onChange={(e) => setV(e.target.value)} onKeyDown={(e) => { e.stopPropagation(); if (e.key === 'Enter' && e.ctrlKey) void save(); if (e.key === 'Escape') setAt(null) }} />
        <div className="flex gap-2 justify-end"><button className="px-2 py-0.5 cursor-pointer" onClick={() => setAt(null)}>{t('ยกเลิก', 'Cancel')}</button><button className="px-3 py-0.5 rounded bg-teal-700 text-white cursor-pointer disabled:opacity-40" disabled={!v.trim()} onClick={save}>{t('วางความเห็น', 'Add comment')}</button></div></div>}
    </Drag>
  )
}

export function RedactLayer({ page, k }: { page: PageGeom; k: number }) {
  const all = useStore((s) => s.redact)
  return (
    <Drag page={page} k={k} testid="redact-layer" onEnd={(a, b) => { const q = box(a, b); if (q[2] - q[0] >= 3 && q[3] - q[1] >= 3) set((s) => ({ redact: [...s.redact, { page: page.n, x: q[0], y: q[1], w: q[2] - q[0], h: q[3] - q[1] }] })) }}>
      {all.map((a, i) => a.page === page.n && <div key={i} data-redact className="absolute border-2 border-red-600 pointer-events-none" style={{ ...css([a.x, a.y, a.x + a.w, a.y + a.h], k), background: 'rgb(0 0 0 / .45)' }}><button aria-label={t('เอากรอบนี้ออก', 'Remove this box')} title={t('เอากรอบนี้ออก', 'Remove this box')} className="absolute -top-3 -right-3 w-5 h-5 rounded-full bg-red-600 text-white leading-none cursor-pointer pointer-events-auto" onClick={() => set((s) => ({ redact: s.redact.filter((_, j) => j !== i) }))}>×</button></div>)}
    </Drag>
  )
}

export function FormLayer({ n, k }: { n: number; k: number }) {
  const fields = useStore((s) => s.detail[n]?.fields)
  return <div className="absolute inset-0" style={{ pointerEvents: 'none' }} data-testid="form-layer">{fields?.filter((f) => f.type !== 'signature').map((f, i) => {
    const h = (f.bbox[3] - f.bbox[1]) * k, tick = f.type === 'check' || f.type === 'radio'
    return <FieldInput key={i} f={f} className="absolute text-black px-0.5 outline-none focus:ring-2 ring-teal-600 resize-none" style={{ ...css(f.bbox, k), position: 'absolute', margin: 0, pointerEvents: 'auto', background: f.readonly ? 'rgb(226 232 240)' : tick ? undefined : 'rgb(219 234 254)', fontSize: clamp(f.multiline ? 14 * k : h * 0.6, 7, 14 * k), lineHeight: 1.2 }} />
  })}</div>
}

export function SignLayer({ page, k }: { page: PageGeom; k: number }) {
  const at = useStore((s) => s.signBox)
  return (
    <Drag page={page} k={k} testid="sign-layer" onEnd={(a, b) => { let q = box(a, b); if (q[2] - q[0] < 20 || q[3] - q[1] < 10) { const x = clamp(a[0], 0, Math.max(0, page.w - 200)), y = clamp(a[1], 0, Math.max(0, page.h - 60)); q = [x, y, Math.min(page.w, x + 200), Math.min(page.h, y + 60)] } set({ signBox: { page: page.n, box: { x: q[0], y: q[1], w: q[2] - q[0], h: q[3] - q[1], rotation: 0 } } }) }}>
      {at?.page === page.n && <div className="absolute border-2 border-dashed border-teal-700 bg-teal-500/15 grid place-items-center text-teal-900 text-xs pointer-events-none" data-testid="sign-box" style={css([at.box.x, at.box.y, at.box.x + at.box.w, at.box.y + at.box.h], k)}>{t('ลายเซ็นจะอยู่ตรงนี้', 'Signature goes here')}</div>}
    </Drag>
  )
}
