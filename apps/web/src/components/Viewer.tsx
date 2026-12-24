import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { api } from '../api'
import { loadPdf, pdfjs, type Pdf } from '../pdf'
import { get, guard, runOp, set, useStore } from '../store'
import { clamp, visibleRange } from '../util'
import { Overlay } from './Overlay'

const GAP = 16, PAD = 24
export const PX = 96 / 72 // CSS pixels per PDF point at 100 %

export function Viewer() {
  const doc = useStore((s) => s.doc)!, zoom = useStore((s) => s.zoom), fit = useStore((s) => s.fit), scrollTo = useStore((s) => s.scrollTo), tool = useStore((s) => s.tool)
  const box = useRef<HTMLDivElement>(null)
  const [view, setView] = useState({ top: 0, h: 800, w: 800 })
  const [pdf, setPdf] = useState<{ rev: string; pdf: Pdf } | null>(null)
  const rev = doc.revision.id

  useEffect(() => {
    let dead = false
    const task = loadPdf(rev)
    task.promise.then((p) => { if (!dead) setPdf({ rev, pdf: p }) }, (e) => { if (!dead) void guard(async () => { throw e }) })
    return () => { dead = true; setTimeout(() => void task.destroy(), 1500) } // old canvases stay until redrawn
  }, [rev])

  const k = zoom * PX
  const { tops, heights, total } = useMemo(() => {
    let y = PAD
    const tops: number[] = [], heights: number[] = []
    for (const p of doc.pages) { tops.push(y); heights.push(p.h * k); y += p.h * k + GAP }
    return { tops, heights, total: y + PAD }
  }, [doc.pages, k])

  const measure = useCallback(() => {
    const b = box.current
    if (b) setView({ top: b.scrollTop, h: b.clientHeight, w: b.clientWidth })
  }, [])
  useLayoutEffect(() => {
    measure()
    const o = new ResizeObserver(measure)
    o.observe(box.current!)
    return () => o.disconnect()
  }, [measure])

  const page = useStore((s) => s.page)
  const geom = doc.pages[page - 1]
  useEffect(() => { // keep fit modes up to date
    if (!fit || !geom || !view.w) return
    const zw = (view.w - 2 * PAD) / (geom.w * PX), z = fit === 'width' ? zw : Math.min(zw, (view.h - 2 * PAD) / (geom.h * PX))
    if (Math.abs(z - zoom) > 0.005) set({ zoom: clamp(z, 0.1, 5) })
  }, [fit, view.w, view.h, geom?.w, geom?.h]) // eslint-disable-line

  const lastK = useRef(k)
  useLayoutEffect(() => { // zoom around the current position
    const b = box.current
    if (b && lastK.current !== k) { b.scrollTop = (b.scrollTop - PAD) * (k / lastK.current) + PAD; lastK.current = k; measure() }
  }, [k, measure])

  const jumping = useRef(0)
  useEffect(() => {
    if (!scrollTo || !box.current) return
    const top = tops[scrollTo.page - 1]
    if (top === undefined) return
    const y = top + (scrollTo.y !== undefined ? scrollTo.y * k - view.h / 3 : -8)
    const visible = scrollTo.y === undefined && box.current.scrollTop <= top && top + heights[scrollTo.page - 1] <= box.current.scrollTop + view.h
    if (!visible) { jumping.current = scrollTo.page; box.current.scrollTop = Math.max(0, y) }
    measure()
  }, [scrollTo]) // eslint-disable-line

  const [a, b] = visibleRange(tops, heights, view.top, view.h)
  const onScroll = () => {
    measure()
    const el = box.current!
    if (jumping.current) { jumping.current = 0; return }
    const mid = el.scrollTop + el.clientHeight / 2
    const n = visibleRange(tops, heights, mid, 1)[0] + 1
    if (n !== get().page) set({ page: n })
  }
  const onWheel = (e: React.WheelEvent) => { if (e.ctrlKey) set((s) => ({ fit: null, zoom: clamp(s.zoom * (e.deltaY < 0 ? 1.1 : 1 / 1.1), 0.1, 5) })) }
  useEffect(() => { // React registers wheel as passive; browser zoom must be blocked explicitly
    const el = box.current!, f = (e: WheelEvent) => e.ctrlKey && e.preventDefault()
    el.addEventListener('wheel', f, { passive: false })
    return () => el.removeEventListener('wheel', f)
  }, [])

  const drag = useRef<{ x: number; y: number; l: number; t: number } | null>(null)
  const width = Math.max(view.w, Math.max(...doc.pages.slice(a, b + 1).map((p) => p.w)) * k + 2 * PAD)
  return (
    <div ref={box} data-testid="viewer" className="relative flex-1 overflow-auto outline-none" tabIndex={0} onScroll={onScroll} onWheel={onWheel} style={{ cursor: tool === 'hand' ? 'grab' : undefined }}
      onPointerDown={(e) => { if (tool === 'hand') { const el = box.current!; drag.current = { x: e.clientX, y: e.clientY, l: el.scrollLeft, t: el.scrollTop }; el.setPointerCapture(e.pointerId) } }}
      onPointerMove={(e) => { const d = drag.current; if (d) { box.current!.scrollLeft = d.l - e.clientX + d.x; box.current!.scrollTop = d.t - e.clientY + d.y } }}
      onPointerUp={() => { drag.current = null }}
      onDragOver={(e) => e.preventDefault()} onDrop={onDropFiles}>
      <div style={{ height: total, width }} className="relative">
        {doc.pages.slice(Math.max(0, a - 1), b + 2).map((p) => (
          <div key={p.n} data-page={p.n} className="absolute bg-white shadow-md" style={{ top: tops[p.n - 1], left: (width - p.w * k) / 2, width: p.w * k, height: p.h * k }}>
            <PageCanvas pdf={pdf?.pdf ?? null} rev={pdf?.rev ?? ''} n={p.n} k={k} />
            <Overlay page={p} k={k} />
          </div>
        ))}
      </div>
    </div>
  )

  async function onDropFiles(e: React.DragEvent) {
    e.preventDefault()
    const f = e.dataTransfer.files[0]
    const el = (e.target as HTMLElement).closest('[data-page]') as HTMLElement | null
    if (!f || !el) return
    const r = el.getBoundingClientRect(), n = +el.dataset.page!, x = (e.clientX - r.left) / k, y = (e.clientY - r.top) / k
    await insertAsset(f, n, x, y)
  }
}

export async function insertAsset(f: File, n: number, x?: number, y?: number) {
  const a = await guard(() => api.upload<{ id: string; type: string; width: number; height: number }>('/assets', f))
  if (!a) return
  if (a.type === 'pdf') { await runOp('insert_document', { asset_id: a.id, before: n + 1 }); return }
  const p = get().doc!.pages[n - 1], s = Math.min((p.w * 0.4) / a.width, (p.h * 0.4) / a.height, 0.75), w = a.width * s, h = a.height * s
  const r = await runOp('add_image', { pages: [n], asset_id: a.id, box: { x: (x ?? p.w / 2) - w / 2, y: (y ?? p.h / 2) - h / 2, w, h } })
  if (r?.object_id) set({ selObj: { page: n, id: r.object_id }, tool: 'select', panel: 'image' })
}

function PageCanvas({ pdf, rev, n, k }: { pdf: Pdf | null; rev: string; n: number; k: number }) {
  const host = useRef<HTMLDivElement>(null), text = useRef<HTMLDivElement>(null)
  const tool = useStore((s) => s.tool)
  useEffect(() => {
    if (!pdf || n > pdf.numPages) return
    let dead = false, task: { cancel(): void; promise: Promise<unknown> } | undefined
    const timer = setTimeout(async () => {
      try {
        const page = await pdf.getPage(n)
        if (dead) return
        const dpr = Math.min(devicePixelRatio || 1, 2), full = page.getViewport({ scale: k * dpr })
        const cap = Math.min(1, Math.sqrt(32e6 / (full.width * full.height))) // canvas size limit at high zoom
        const vp = page.getViewport({ scale: k * dpr * cap }), c = document.createElement('canvas')
        c.width = Math.floor(vp.width); c.height = Math.floor(vp.height); c.style.cssText = 'width:100%;height:100%;display:block'
        c.dataset.rev = rev
        task = page.render({ canvas: c, viewport: vp })
        await task.promise
        if (dead || !host.current) return
        host.current.replaceChildren(c)
        const el = text.current!
        el.replaceChildren()
        el.style.setProperty('--total-scale-factor', String(k))
        await new pdfjs.TextLayer({ textContentSource: page.streamTextContent(), container: el, viewport: page.getViewport({ scale: k }) }).render()
        el.style.width = el.style.height = '100%'
      } catch (e) {
        if (!dead && (e as Error).name !== 'RenderingCancelledException') console.error(e)
      }
    }, 40)
    return () => { dead = true; clearTimeout(timer); task?.cancel() }
  }, [pdf, rev, n, k])
  return <><div ref={host} className="absolute inset-0" /><div ref={text} className="textLayer" style={{ pointerEvents: tool === 'select' ? 'auto' : 'none' }} /></>
}
