import { X } from 'lucide-react'
import { useEffect, useId, useState, type ReactNode } from 'react'
import { previewOp, runOp, set, t, useStore } from './store'
import { clamp, fmtPages, parsePages } from './util'

export function Modal({ title, onClose, children, wide }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  useEffect(() => {
    const k = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    addEventListener('keydown', k)
    return () => removeEventListener('keydown', k)
  }, [onClose])
  return (
    <div className="fixed inset-0 z-40 bg-black/40 grid place-items-center p-4" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div role="dialog" aria-modal aria-label={title} className={`panel rounded-lg shadow-xl w-full ${wide ? 'max-w-4xl' : 'max-w-lg'} max-h-[90vh] flex flex-col`}>
        <div className="flex items-center justify-between px-4 h-12 border-b" style={{ borderColor: 'var(--line)' }}>
          <h2 className="font-semibold text-[15px]">{title}</h2>
          <button className="icon-btn" onClick={onClose} aria-label={t('ปิด', 'Close')}><X size={18} /></button>
        </div>
        <div className="p-4 overflow-auto">{children}</div>
      </div>
    </div>
  )
}

export function Row({ label, children }: { label: string; children: ReactNode }) {
  return <label className="grid grid-cols-[6.5rem_1fr] items-center gap-2 mb-2"><span className="mute">{label}</span>{children}</label>
}

/** Number box that only commits complete, in-range values. */
export function Num({ value, onChange, min = -1e6, max = 1e6, step = 1, label }: { value: number; onChange: (v: number) => void; min?: number; max?: number; step?: number; label?: string }) {
  const [s, setS] = useState(String(value))
  useEffect(() => { if (parseFloat(s) !== value) setS(String(value)) }, [value]) // eslint-disable-line
  return <input className="field" type="number" aria-label={label} value={s} min={min} max={max} step={step}
    onChange={(e) => { setS(e.target.value); const v = parseFloat(e.target.value); if (Number.isFinite(v) && v >= min && v <= max) onChange(v) }}
    onBlur={() => { const v = parseFloat(s); const c = Number.isFinite(v) ? clamp(v, min, max) : value; setS(String(c)); if (c !== value) onChange(c) }} />
}

export function Slider({ label, value, onChange, min = 0, max = 100, step = 1 }: { label: string; value: number; onChange: (v: number) => void; min?: number; max?: number; step?: number }) {
  return (
    <div className="mb-2">
      <div className="flex justify-between"><span className="mute">{label}</span><span className="tabular-nums">{value}</span></div>
      <input type="range" aria-label={label} className="w-full" {...{ min, max, step, value }} onChange={(e) => onChange(+e.target.value)} onDoubleClick={() => onChange(clamp(0, min, max))} />
    </div>
  )
}

export function Check({ label, checked, onChange }: { label: string; checked: boolean; onChange: (v: boolean) => void }) {
  return <label className="flex items-center gap-2 mb-2 cursor-pointer"><input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />{label}</label>
}

export type Scope = { kind: 'page' | 'all' | 'range'; range: string }
export function useScope(initial: Scope['kind'] = 'page') {
  const [scope, setScope] = useState<Scope>({ kind: initial, range: '' })
  const page = useStore((s) => s.page), total = useStore((s) => s.doc?.pages.length ?? 1), sel = useStore((s) => s.selPages)
  /** null = every page; undefined = invalid range */
  const pages = scope.kind === 'all' ? null : scope.kind === 'page' ? [page] : parsePages(scope.range, total) ?? undefined
  const id = useId()
  const el = (
    <fieldset className="mb-3">
      <legend className="mute mb-1">{t('ใช้กับ', 'Apply to')}</legend>
      <div className="flex flex-wrap gap-x-3 gap-y-1">
        {([['page', t('หน้านี้', 'This page')], ['all', t('ทุกหน้า', 'All pages')], ['range', t('เลือกหน้า', 'Pages')]] as const).map(([k, l]) => (
          <label key={k} className="flex items-center gap-1 cursor-pointer"><input type="radio" name={id} checked={scope.kind === k} onChange={() => setScope({ kind: k, range: scope.range || fmtPages(sel) })} />{l}</label>
        ))}
      </div>
      {scope.kind === 'range' && <input className="field mt-1" aria-label={t('ช่วงหน้า', 'Page range')} placeholder="1-3, 5" value={scope.range} aria-invalid={pages === undefined} onChange={(e) => setScope({ kind: 'range', range: e.target.value })} />}
    </fieldset>
  )
  return { pages, el, valid: pages !== undefined }
}

export function OpButtons({ op, params, disabled, preview = true, label, after }: { op: string; params: () => Record<string, unknown>; disabled?: boolean; preview?: boolean; label?: string; after?: (r: Record<string, any>) => void }) {
  const locked = useStore((s) => s.busy || !!s.job)
  return (
    <div className="flex gap-2 mt-2">
      {preview && <button className="btn flex-1" disabled={disabled || locked} onClick={() => previewOp(op, params())}>{t('ดูตัวอย่าง', 'Preview')}</button>}
      <button className="btn btn-primary flex-1" disabled={disabled || locked} onClick={async () => { const r = await runOp(op, params()); if (r) { set({ preview: null }); after?.(r) } }}>{label ?? t('นำไปใช้', 'Apply')}</button>
    </div>
  )
}

export const pickFile = (accept: string, multiple = false) => new Promise<File[]>((res) => {
  const i = document.createElement('input')
  i.type = 'file'; i.accept = accept; i.multiple = multiple
  i.onchange = () => res([...(i.files ?? [])])
  i.oncancel = () => res([])
  i.click()
})
