import Konva from 'konva'
import { useEffect, useRef, useState } from 'react'
import { Circle, Layer, Line, Rect, Stage, Transformer } from 'react-konva'
import { get, loadDetail, runOp, set, t, useStore } from '../store'
import type { BBox, Box, Obj, PageGeom } from '../types'
import { clamp } from '../util'
import { AnnotBoxes, AnnotLayer, FormLayer, RedactLayer, SignLayer } from './MarkLayers'

const ACCENT = '#0f766e'
const confColor = (c: number, fixed: boolean) => (fixed ? '#2563eb' : c >= 85 ? '#16a34a' : c >= 70 ? '#d97706' : '#dc2626')

export function Overlay({ page, k }: { page: PageGeom; k: number }) {
  const n = page.n, tool = useStore((s) => s.tool), cur = useStore((s) => s.page) === n, preview = useStore((s) => s.preview), detail = useStore((s) => s.detail[n]), rev = useStore((s) => s.doc!.revision.id)
  const hits = useStore((s) => s.hits), hit = useStore((s) => s.hit)
  useEffect(() => { void loadDetail(n) }, [n, rev, detail])
  const w = page.w * k, h = page.h * k
  if (preview?.page === n) return <Compare src={preview.image} />
  return (
    <>
      {hits.map((x, i) => x.page === n && <div key={i} className="absolute pointer-events-none" style={{ ...css(x.bbox, k), background: i === hit ? 'rgb(249 115 22 / .45)' : 'rgb(250 204 21 / .35)' }} />)}
      {tool === 'text' && <Spans n={n} k={k} />}
      {tool === 'ocr' && detail?.ocr?.lines.map((l) => <OcrBox key={l.id} n={n} id={l.id} bbox={l.bbox} color={confColor(l.conf, l.corrected)} k={k} title={`${l.text} (${l.conf}%)`} />)}
      {tool === 'annot' && <AnnotLayer page={page} k={k} />}
      {tool === 'redact' && <RedactLayer page={page} k={k} />}
      {tool === 'form' && <FormLayer n={n} k={k} />}
      {tool === 'sign' && <SignLayer page={page} k={k} />}
      {tool === 'select' && !!detail?.annots.length && <AnnotBoxes n={n} k={k} />}
      {tool === 'addText' && <DrawText n={n} k={k} w={w} h={h} />}
      {tool === 'crop' && cur && <CropBox page={page} k={k} />}
      {tool === 'perspective' && cur && <Corners page={page} k={k} />}
      {(tool === 'select' || tool === 'text') && !!detail?.objects.length && <Objects n={n} k={k} objs={detail.objects} />}
    </>
  )
}

const css = (b: BBox, k: number) => ({ left: b[0] * k, top: b[1] * k, width: (b[2] - b[0]) * k, height: (b[3] - b[1]) * k })

function Compare({ src }: { src: string }) {
  const [x, setX] = useState(0)
  const ref = useRef<HTMLDivElement>(null)
  return (
    <div ref={ref} data-testid="preview" className="absolute inset-0 z-20 select-none" onPointerDown={(e) => e.currentTarget.setPointerCapture(e.pointerId)}
      onPointerMove={(e) => { if (e.buttons) { const r = ref.current!.getBoundingClientRect(); setX(clamp(((e.clientX - r.left) / r.width) * 100, 0, 100)) } }}>
      {/* the preview may have another page shape (crop, rotate): show it whole */}
      <div className="absolute inset-0" style={{ clipPath: `inset(0 0 0 ${x}%)`, background: '#cbd5e1' }}><img src={src} alt="" draggable={false} className="w-full h-full object-contain" /></div>
      <div className="absolute inset-y-0 w-0.5 bg-orange-500 cursor-ew-resize" style={{ left: `${x}%` }}><span className="absolute top-1/2 -left-3 w-6 h-6 rounded-full bg-orange-500 text-white grid place-items-center">↔</span></div>
      <span className="absolute top-2 left-2 px-2 rounded bg-black/60 text-white" style={{ opacity: x > 15 ? 1 : 0 }}>{t('ก่อน', 'Before')}</span>
      <span className="absolute top-2 right-2 px-2 rounded bg-orange-600 text-white">{t('ตัวอย่างหลังปรับ — ลากเส้นเพื่อเทียบ', 'Preview — drag to compare')}</span>
    </div>
  )
}

function Spans({ n, k }: { n: number; k: number }) {
  const spans = useStore((s) => s.detail[n]?.spans), sel = useStore((s) => s.selSpans), doc = useStore((s) => s.doc!)
  const [edit, setEdit] = useState<string | null>(null)
  const pick = (id: string, add: boolean) => {
    const cur = sel.page === n ? sel.ids : []
    const ids = add ? (cur.includes(id) ? cur.filter((x) => x !== id) : [...cur, id]) : [id]
    set({ selSpans: { page: n, ids }, selObj: null, panel: 'text' })
  }
  const start = useRef<{ x: number; y: number } | null>(null)
  const [band, setBand] = useState<BBox | null>(null)
  return (
    <div className="absolute inset-0 touch-none" data-testid="spans"
      onPointerDown={(e) => { if (e.target !== e.currentTarget) return; const r = e.currentTarget.getBoundingClientRect(); start.current = { x: e.clientX - r.left, y: e.clientY - r.top }; e.currentTarget.setPointerCapture(e.pointerId) }}
      onPointerMove={(e) => { const s = start.current; if (!s) return; const r = e.currentTarget.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top; setBand([Math.min(s.x, x) / k, Math.min(s.y, y) / k, Math.max(s.x, x) / k, Math.max(s.y, y) / k]) }}
      onPointerUp={() => { if (start.current) { const b = band; set({ selObj: null, selSpans: { page: n, ids: b ? (spans ?? []).filter((s) => !s.hidden && s.bbox[0] < b[2] && s.bbox[2] > b[0] && s.bbox[1] < b[3] && s.bbox[3] > b[1]).map((s) => s.id) : [] } }) } start.current = null; setBand(null) }}>
      {spans?.filter((s) => !s.hidden).map((s) => {
        const on = sel.page === n && sel.ids.includes(s.id)
        if (edit === s.id) return <SpanInput key={s.id + doc.revision.id} n={n} k={k} id={s.id} done={() => setEdit(null)} />
        return <div key={s.id} role="button" tabIndex={0} aria-label={s.text} title={`${s.font} ${s.size}`} className="absolute cursor-text hover:bg-teal-500/15" style={{ ...css(s.bbox, k), outline: `1px ${on ? 'solid' : 'dashed'} ${on ? ACCENT : 'rgb(15 118 110 / .35)'}`, background: on ? 'rgb(15 118 110 / .18)' : undefined }}
          onClick={(e) => pick(s.id, e.shiftKey || e.ctrlKey)} onDoubleClick={() => setEdit(s.id)} onKeyDown={(e) => e.key === 'Enter' && setEdit(s.id)} />
      })}
      {band && <div className="absolute border border-teal-600 bg-teal-500/10 pointer-events-none" style={css(band, k)} />}
    </div>
  )
}

function SpanInput({ n, k, id, done }: { n: number; k: number; id: string; done: () => void }) {
  const s = get().detail[n].spans.find((x) => x.id === id)!
  const [v, setV] = useState(s.text)
  const finished = useRef(false)
  const commit = async (save: boolean) => {
    if (finished.current) return
    finished.current = true
    if (save && v !== s.text) await runOp('edit_text', { page: n, edits: { [id]: v } })
    done()
  }
  return <input autoFocus aria-label={t('แก้ไขข้อความ', 'Edit text')} className="absolute z-10 bg-white text-black outline-2 outline-teal-600 px-0.5" value={v} onChange={(e) => setV(e.target.value)}
    style={{ left: s.bbox[0] * k - 2, top: s.bbox[1] * k - 2, minWidth: (s.bbox[2] - s.bbox[0]) * k + 60, height: (s.bbox[3] - s.bbox[1]) * k + 4, fontSize: s.size * k * 0.92, fontFamily: `"${s.font}", "TH Sarabun New", Sarabun`, color: s.color }}
    onBlur={() => commit(true)} onKeyDown={(e) => { e.stopPropagation(); if (e.key === 'Enter' && !e.nativeEvent.isComposing) void commit(true); if (e.key === 'Escape') void commit(false) }} />
}

function OcrBox({ n, id, bbox, color, k, title }: { n: number; id: number; bbox: BBox; color: string; k: number; title: string }) {
  const on = useStore((s) => s.selLine === id && s.page === n)
  return <button title={title} aria-label={title} className="absolute cursor-pointer" style={{ ...css(bbox, k), outline: `${on ? 3 : 1.5}px solid ${color}`, background: on ? color + '33' : color + '12' }} onClick={() => set({ selLine: id, page: n, panel: 'ocr' })} />
}

function DrawText({ n, k, w, h }: { n: number; k: number; w: number; h: number }) {
  const st = useStore((s) => s.style)
  const [r, setR] = useState<{ x: number; y: number; w: number; h: number } | null>(null)
  const [drawing, setDrawing] = useState(false)
  const [v, setV] = useState('')
  const origin = useRef({ x: 0, y: 0 }), sent = useRef(false)
  const at = (e: React.PointerEvent) => { const b = e.currentTarget.getBoundingClientRect(); return { x: clamp(e.clientX - b.left, 0, w), y: clamp(e.clientY - b.top, 0, h) } }
  const commit = async () => {
    if (!r || sent.current) return
    if (!v.trim()) { setR(null); return }
    sent.current = true
    const res = await runOp('add_text', { page: n, text: v, box: { x: r.x / k, y: r.y / k, w: r.w / k, h: r.h / k }, style: st })
    sent.current = false
    if (res) { setR(null); setV(''); set({ tool: 'select', selObj: { page: n, id: res.object_id }, panel: 'text' }) }
  }
  return (
    <div className="absolute inset-0 cursor-crosshair touch-none" data-testid="draw-text"
      onPointerDown={(e) => { if (e.target !== e.currentTarget || r) return; e.preventDefault(); origin.current = at(e); e.currentTarget.setPointerCapture(e.pointerId); setDrawing(true); setR({ ...origin.current, w: 0, h: 0 }) }}
      onPointerMove={(e) => { if (!drawing) return; const p = at(e), o = origin.current; setR({ x: Math.min(o.x, p.x), y: Math.min(o.y, p.y), w: Math.abs(p.x - o.x), h: Math.abs(p.y - o.y) }) }}
      onPointerUp={() => { if (!drawing) return; setDrawing(false); setR((x) => x && (x.w < 20 ? { ...x, w: Math.min(260 * k, w - x.x), h: Math.max(x.h, st.size * k * 1.6) } : { ...x, h: Math.max(x.h, st.size * k * 1.6) })) }}>
      {r && (drawing ? <div className="absolute border border-teal-600 bg-teal-500/10" style={{ left: r.x, top: r.y, width: r.w, height: r.h }} />
        : <textarea autoFocus aria-label={t('พิมพ์ข้อความ', 'Type text')} placeholder={t('พิมพ์ข้อความ… (Ctrl+Enter เพื่อวาง)', 'Type… (Ctrl+Enter to place)')} value={v} onChange={(e) => setV(e.target.value)} onBlur={commit}
          onKeyDown={(e) => { e.stopPropagation(); if (e.key === 'Enter' && e.ctrlKey) void commit(); if (e.key === 'Escape') { setV(''); setR(null) } }}
          className="absolute outline-2 outline-teal-600 bg-white/90 resize" style={{ left: r.x, top: r.y, width: r.w, height: r.h, padding: st.padding * k, fontSize: st.size * k, lineHeight: 1.3 * st.line_spacing, fontFamily: `"${st.family}", Sarabun`, color: st.color, fontWeight: st.bold ? 700 : 400, fontStyle: st.italic ? 'italic' : 'normal', textAlign: st.align }} />)}
    </div>
  )
}

/** Konva draws rotation about the node origin; our boxes rotate about their centre. */
function toNode(b: Box, k: number) {
  const a = (b.rotation * Math.PI) / 180, w = b.w * k, h = b.h * k, cx = (b.x + b.w / 2) * k, cy = (b.y + b.h / 2) * k
  return { x: cx - (Math.cos(a) * w - Math.sin(a) * h) / 2, y: cy - (Math.sin(a) * w + Math.cos(a) * h) / 2, width: w, height: h, rotation: b.rotation }
}
function fromNode(n: Konva.Node, k: number): Box {
  const w = n.width() * n.scaleX(), h = n.height() * n.scaleY(), r = n.rotation(), a = (r * Math.PI) / 180
  const cx = n.x() + (Math.cos(a) * w - Math.sin(a) * h) / 2, cy = n.y() + (Math.sin(a) * w + Math.cos(a) * h) / 2
  return { x: (cx - w / 2) / k, y: (cy - h / 2) / k, w: w / k, h: h / k, rotation: ((r % 360) + 360) % 360 }
}

function Objects({ n, k, objs }: { n: number; k: number; objs: Obj[] }) {
  const sel = useStore((s) => s.selObj), rev = useStore((s) => s.doc!.revision.id)
  const hostRef = useRef<HTMLDivElement>(null), tr = useRef<Konva.Transformer>(null), nodes = useRef<Record<string, Konva.Rect | null>>({})
  const [ghost, setGhost] = useState<{ img: HTMLCanvasElement; id: string } | null>(null)
  const id = sel?.page === n ? sel.id : null, selected = objs.find((o) => o.id === id)
  useEffect(() => { tr.current?.nodes(id && nodes.current[id] ? [nodes.current[id]!] : []) }, [id, objs, k])
  useEffect(() => setGhost(null), [rev])
  const b = objs.map((o) => { // the interactive area: just the union of objects, so text elsewhere stays selectable
    const nd = toNode(o.box, k), a = (o.box.rotation * Math.PI) / 180, c = Math.cos(a), s = Math.sin(a)
    const xs = [0, c * nd.width, c * nd.width - s * nd.height, -s * nd.height].map((v) => v + nd.x), ys = [0, s * nd.width, s * nd.width + c * nd.height, c * nd.height].map((v) => v + nd.y)
    return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)]
  })
  const full = !!selected
  const commit = async (o: Obj, node: Konva.Node) => {
    const box = fromNode(node, k)
    node.scale({ x: 1, y: 1 })
    node.setAttrs(toNode(box, k))
    if (!(await runOp('update_object', { page: n, id: o.id, box }))) node.setAttrs(toNode(o.box, k))
    setGhost(null)
  }
  const grab = (o: Obj) => { // lift a copy of the rendered pixels so the object visibly follows the pointer
    const c = hostRef.current?.closest('[data-page]')?.querySelector('canvas')
    if (!c || o.box.rotation % 360) return
    const s = c.width / c.clientWidth, g = document.createElement('canvas'), q = toNode(o.box, k)
    g.width = Math.max(1, q.width * s); g.height = Math.max(1, q.height * s)
    g.getContext('2d')!.drawImage(c, q.x * s, q.y * s, g.width, g.height, 0, 0, g.width, g.height)
    setGhost({ img: g, id: o.id })
  }
  return (
    <div ref={hostRef} className="absolute inset-0" style={{ pointerEvents: 'none' }}>
      {!full && b.map((q, i) => <button key={objs[i].id} aria-label={objs[i].text ?? t('รูปภาพ', 'Image')} data-obj={objs[i].type} className="absolute cursor-move hover:outline-1 hover:outline-teal-600" style={{ left: q[0], top: q[1], width: q[2] - q[0], height: q[3] - q[1], pointerEvents: 'auto' }}
        onClick={() => set({ selObj: { page: n, id: objs[i].id }, page: n, selSpans: { page: 0, ids: [] }, panel: objs[i].type === 'text' ? 'text' : 'image' })} />)}
      {full && (
        <div style={{ pointerEvents: 'auto' }} className="absolute inset-0" data-testid="object-stage">
          <Stage width={hostRef.current?.clientWidth ?? 0} height={hostRef.current?.clientHeight ?? 0} onPointerDown={(e) => { if (e.target === e.target.getStage()) set({ selObj: null }) }}>
            <Layer>
              {objs.map((o) => {
                const q = toNode(o.box, k)
                return <Rect key={o.id} ref={(r) => { nodes.current[o.id] = r }} {...q} fill={ghost?.id === o.id ? undefined : 'rgba(0,0,0,0.001)'} fillPatternImage={ghost?.id === o.id ? (ghost.img as any) : undefined}
                  fillPatternScale={ghost?.id === o.id ? { x: q.width / ghost.img.width, y: q.height / ghost.img.height } : undefined} opacity={ghost?.id === o.id ? 0.75 : 1}
                  draggable={o.id === id} onPointerDown={() => set({ selObj: { page: n, id: o.id }, panel: o.type === 'text' ? 'text' : 'image' })}
                  onDragStart={() => grab(o)} onDragEnd={(e) => commit(o, e.target)} onTransformEnd={(e) => commit(o, e.target)}
                  onDblClick={() => document.querySelector<HTMLTextAreaElement>('#object-text')?.focus()} />
              })}
              <Transformer ref={tr} rotateEnabled anchorSize={9} borderStroke={ACCENT} anchorStroke={ACCENT} keepRatio={selected?.type === 'image'} rotationSnaps={[0, 45, 90, 135, 180, 225, 270, 315]} rotationSnapTolerance={4}
                enabledAnchors={selected?.type === 'text' ? ['middle-left', 'middle-right', 'top-left', 'top-right', 'bottom-left', 'bottom-right'] : undefined} boundBoxFunc={(a, c) => (c.width < 8 || c.height < 8 ? a : c)} />
            </Layer>
          </Stage>
        </div>
      )}
    </div>
  )
}

function CropBox({ page, k }: { page: PageGeom; k: number }) {
  const c = useStore((s) => s.crop)
  const tr = useRef<Konva.Transformer>(null), rect = useRef<Konva.Rect>(null)
  const w = page.w * k, h = page.h * k
  const x = clamp(c.left, 0, page.w - 10) * k, y = clamp(c.top, 0, page.h - 10) * k, rw = Math.max(10, w - x - c.right * k), rh = Math.max(10, h - y - c.bottom * k)
  useEffect(() => { if (rect.current) tr.current?.nodes([rect.current]) }, [])
  const put = (nx: number, ny: number, nw: number, nh: number) => {
    const r1 = (v: number) => Math.round(Math.max(0, v / k) * 10) / 10
    set({ crop: { left: r1(nx), top: r1(ny), right: r1(w - nx - nw), bottom: r1(h - ny - nh) } })
  }
  const start = useRef<{ x: number; y: number } | null>(null)
  return (
    <div className="absolute inset-0" data-testid="crop-stage">
      <Stage width={w} height={h} style={{ cursor: 'crosshair' }}
        onPointerDown={(e) => { if (e.target.name() === 'shade') start.current = e.target.getStage()!.getPointerPosition()! }}
        onPointerMove={(e) => { const s = start.current, p = e.target.getStage()?.getPointerPosition(); if (s && p && Math.abs(p.x - s.x) > 10 && Math.abs(p.y - s.y) > 10) put(Math.min(s.x, p.x), Math.min(s.y, p.y), Math.abs(p.x - s.x), Math.abs(p.y - s.y)) }}
        onPointerUp={() => { start.current = null }}>
        <Layer>
          {[[0, 0, w, y], [0, y + rh, w, h - y - rh], [0, y, x, rh], [x + rw, y, w - x - rw, rh]].map((q, i) => <Rect key={i} name="shade" x={q[0]} y={q[1]} width={Math.max(0, q[2])} height={Math.max(0, q[3])} fill="rgba(15,23,42,.5)" />)}
          <Rect ref={rect} name={c.left + c.top + c.right + c.bottom === 0 ? 'shade' : 'box'} x={x} y={y} width={rw} height={rh} fill="rgba(0,0,0,0.001)" draggable={c.left + c.top + c.right + c.bottom > 0}
            dragBoundFunc={(p) => ({ x: clamp(p.x, 0, w - rw), y: clamp(p.y, 0, h - rh) })}
            onDragEnd={(e) => put(e.target.x(), e.target.y(), rw, rh)}
            onTransformEnd={(e) => { const nd = e.target, nw = nd.width() * nd.scaleX(), nh = nd.height() * nd.scaleY(); nd.scale({ x: 1, y: 1 }); const nx = clamp(nd.x(), 0, w), ny = clamp(nd.y(), 0, h); put(nx, ny, Math.min(nw, w - nx), Math.min(nh, h - ny)) }} />
          <Transformer ref={tr} rotateEnabled={false} keepRatio={false} borderStroke="#f97316" anchorStroke="#f97316" anchorSize={10} />
        </Layer>
      </Stage>
    </div>
  )
}

function Corners({ page, k }: { page: PageGeom; k: number }) {
  const c = useStore((s) => s.corners) ?? [[page.w * 0.1, page.h * 0.1], [page.w * 0.9, page.h * 0.1], [page.w * 0.9, page.h * 0.9], [page.w * 0.1, page.h * 0.9]] as [number, number][]
  useEffect(() => { if (!get().corners) set({ corners: c }) }, []) // eslint-disable-line
  return (
    <div className="absolute inset-0" data-testid="corner-stage">
      <Stage width={page.w * k} height={page.h * k}><Layer>
        <Line points={c.flat().map((v) => v * k)} closed stroke="#f97316" strokeWidth={2} fill="rgba(249,115,22,.12)" />
        {c.map((p, i) => <Circle key={i} x={p[0] * k} y={p[1] * k} radius={9} fill="#f97316" stroke="#fff" strokeWidth={2} draggable
          onDragMove={(e) => { const q = c.map((v) => [...v]) as [number, number][]; q[i] = [clamp(e.target.x() / k, 0, page.w), clamp(e.target.y() / k, 0, page.h)]; set({ corners: q }) }} />)}
      </Layer></Stage>
    </div>
  )
}
