import { create } from 'zustand'
import { api, ApiError } from './api'
import type { Box, Config, DocState, FontInfo, Job, Mark, Me, PageDetail, Panel, Picture, Preset, Redaction, Style, Tool } from './types'
import { clamp } from './util'

export type Toast = { id: number; kind: 'info' | 'error' | 'warn'; text: string }
export type Preview = { page: number; image: string; op: string; params: Record<string, unknown> }
export const DEFAULT_STYLE: Style = {
  family: 'TH Sarabun New', size: 16, color: '#000000', bold: false, italic: false, underline: false, align: 'left', line_spacing: 1,
  letter_spacing: 0, background: null, border_color: null, border_width: 1, padding: 2, opacity: 1,
}

type S = {
  config: Config | null; me: Me | null; lang: 'th' | 'en'; theme: 'light' | 'dark'
  doc: DocState | null; page: number; zoom: number; fit: 'width' | 'page' | null; tool: Tool; panel: Panel
  detail: Record<number, PageDetail>; selSpans: { page: number; ids: string[] }; selObj: { page: number; id: string } | null; selLine: number | null
  clipboard: { page: number; id: string } | null; selPages: number[]
  style: Style; fonts: FontInfo[]; presets: Preset[]
  crop: { left: number; top: number; right: number; bottom: number }; corners: [number, number][] | null
  preview: Preview | null; job: Job | null; busy: boolean; toasts: Toast[]; dialog: string | null; ask: { text: string; done: (v: string | null) => void } | null
  hits: { page: number; bbox: [number, number, number, number]; context: string }[]; hit: number
  scrollTo: { page: number; y?: number; t: number } | null
  mark: Mark; selAnnot: { page: number; id: number } | null; redact: Redaction[]; formValues: Record<string, string | boolean>; pics: Picture[]; compare: { a: string; b: string } | null; comparePick: string[]; signBox: { page: number; box: Box } | null
}

export const useStore = create<S>(() => ({
  config: null, me: null, lang: 'th', theme: 'light', doc: null, page: 1, zoom: 1, fit: 'width', tool: 'select', panel: 'text', detail: {},
  selSpans: { page: 0, ids: [] }, selObj: null, selLine: null, clipboard: null, selPages: [], style: DEFAULT_STYLE, fonts: [], presets: [],
  crop: { left: 0, top: 0, right: 0, bottom: 0 }, corners: null, preview: null, job: null, busy: false, toasts: [], dialog: null, ask: null, hits: [], hit: -1, scrollTo: null,
  mark: { kind: 'highlight', color: '#ffd400', width: 2, opacity: 100, fill: false }, selAnnot: null, redact: [], formValues: {}, pics: [], compare: null, comparePick: [], signBox: null,
}))
export const set = useStore.setState
export const get = useStore.getState

/** Bilingual label. Components re-render on language change because App is keyed by language. */
export const t = (th: string, en: string) => (get().lang === 'th' ? th : en)

let tid = 0
export function toast(text: string, kind: Toast['kind'] = 'info') {
  const id = ++tid
  set((s) => ({ toasts: [...s.toasts.slice(-4), { id, kind, text }] }))
  setTimeout(() => set((s) => ({ toasts: s.toasts.filter((x) => x.id !== id) })), kind === 'info' ? 3500 : 9000)
}

/** Run an async action with error reporting; resolves to undefined on failure. */
export async function guard<T>(fn: () => Promise<T>, busy = true): Promise<T | undefined> {
  if (busy) set({ busy: true })
  try {
    return await fn()
  } catch (e) {
    if (e instanceof ApiError && e.status === 401) set({ me: null, doc: null, compare: null })
    toast(e instanceof Error ? e.message : String(e), 'error')
    if (e instanceof ApiError && e.status === 409 && get().doc) await reloadDoc().catch(() => {})
  } finally {
    if (busy) set({ busy: false })
  }
}

export function setDoc(d: DocState) {
  const old = get().doc
  const same = old?.id === d.id
  const pages = d.pages.length
  set((s) => ({
    doc: d, preview: null, corners: null, page: same ? clamp(s.page, 1, pages) : 1, selPages: same ? s.selPages.filter((p) => p <= pages) : [],
    ...(old?.revision.id !== d.revision.id ? { detail: {}, selSpans: { page: 0, ids: [] }, selLine: null, hits: [], hit: -1, selAnnot: null, redact: [], signBox: null } : {}),
    ...(same ? {} : { selObj: null, crop: { left: 0, top: 0, right: 0, bottom: 0 }, tool: 'select' as Tool, panel: 'text' as Panel, formValues: {} }),
  }))
  if (d.job_id && get().job?.id !== d.job_id) void track(d.job_id)
}
export const reloadDoc = async () => setDoc(await api.get<DocState>(`/documents/${get().doc!.id}`))

export async function openDoc(id: string) {
  await guard(async () => {
    setDoc(await api.get<DocState>(`/documents/${id}`))
    history.replaceState(null, '', `/?doc=${id}`)
  })
}
export function closeDoc() {
  set({ doc: null, preview: null, job: null })
  history.replaceState(null, '', '/')
}

const inflight = new Map<string, Promise<void>>()
export function loadDetail(n: number, force = false): Promise<void> {
  const d = get().doc
  if (!d || (!force && get().detail[n])) return Promise.resolve()
  const key = `${d.revision.id}/${n}`
  if (!inflight.has(key)) {
    inflight.set(key, api.get<PageDetail>(`/revisions/${d.revision.id}/pages/${n}`).then((p) => {
      if (get().doc?.revision.id === d.revision.id) set((s) => ({ detail: { ...s.detail, [n]: p } }))
    }).catch((e) => toast(e.message, 'error')).finally(() => inflight.delete(key)))
  }
  return inflight.get(key)!
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms))
/** Follow a job to its end, then refresh the document it belongs to. */
export async function track(id: string): Promise<Job> {
  for (;;) {
    const j = await api.get<Job>(`/jobs/${id}`)
    set({ job: j })
    if (!['queued', 'running'].includes(j.status)) {
      set({ job: null })
      if (j.status === 'failed') toast(j.error, 'error')
      if (j.status === 'cancelled') toast(t('ยกเลิกงานแล้ว', 'Job cancelled'))
      j.warnings.slice(0, 4).forEach((w) => toast(w, 'warn'))
      if (j.warnings.length > 4) toast(t(`และอีก ${j.warnings.length - 4} คำเตือน`, `and ${j.warnings.length - 4} more warnings`), 'warn')
      if (get().doc?.id === j.document_id && j.kind === 'operation') { set({ detail: {} }); await reloadDoc() }
      return j
    }
    await sleep(400)
  }
}

type OpResult = { document?: DocState; warnings?: string[]; result?: Record<string, any>; job?: Job }
export async function runOp(op: string, params: Record<string, unknown>): Promise<Record<string, any> | undefined> {
  return guard(async () => {
    const d = get().doc!
    const r = await api.post<OpResult>(`/documents/${d.id}/operations`, { op, params, base_revision: d.revision.id })
    if (r.job) {
      const j = await track(r.job.id)
      return j.status === 'succeeded' ? j.result : undefined
    }
    r.warnings?.forEach((w) => toast(w, 'warn'))
    setDoc(r.document!)
    return r.result ?? {}
  })
}

export async function previewOp(op: string, params: Record<string, unknown>, page = get().page) {
  await guard(async () => {
    const d = get().doc!
    const r = await api.post<{ image: string; warnings: string[] }>(`/documents/${d.id}/preview`, { op, params, page, dpi: clamp(96 * get().zoom * 1.3, 72, 200) })
    r.warnings.forEach((w) => toast(w, 'warn'))
    set({ preview: { page, image: r.image, op, params }, scrollTo: { page, t: Date.now() } })
  })
}

export const undo = () => guard(async () => setDoc(await api.post(`/documents/${get().doc!.id}/undo`)))
export const redo = () => guard(async () => setDoc(await api.post(`/documents/${get().doc!.id}/redo`)))
export const goto = (page: number, y?: number) => set((s) => ({ page: clamp(page, 1, s.doc?.pages.length ?? 1), scrollTo: { page, y, t: Date.now() } }))

export async function downloadFile(id: string) {
  if (get().config?.mode === 'desktop') {
    const r = await api.post<{ path?: string }>(`/desktop/files/${id}/save`)
    if (r.path) toast(t('บันทึกแล้ว: ', 'Saved: ') + r.path)
    return
  }
  const a = document.createElement('a')
  a.href = `/api/files/${id}`
  a.download = ''
  a.click()
}

export async function saveDoc(as = false) {
  await guard(async () => {
    const d = get().doc!
    if (get().config?.mode === 'desktop') {
      const r = await api.post<{ path?: string; backup?: string; document?: DocState }>(`/desktop/documents/${d.id}/save`, { save_as: as })
      if (r.document) setDoc(r.document)
      if (r.path) toast(t('บันทึกแล้ว: ', 'Saved: ') + r.path + (r.backup ? t(' (สำรองไฟล์เดิมแล้ว)', ' (previous file backed up)') : ''))
    } else if (as) {
      const r = await api.post<{ job: Job }>(`/documents/${d.id}/export`, { format: 'pdf' })
      const j = await track(r.job.id)
      if (j.status === 'succeeded') await downloadFile(j.result.file_id)
    } else {
      setDoc(await api.post(`/documents/${d.id}/save`, { label: t('บันทึก', 'Saved') }))
      toast(t('บันทึกเวอร์ชันแล้ว', 'Version saved'))
    }
  })
}

/** What the user switched since signing in: saved settings that arrive late must not undo it. */
const picked = new Set<string>()
export function loadPrefs() {
  picked.clear()
  void api.get<any>('/settings').then((s) => applyPrefs(Object.fromEntries(Object.entries({ theme: s.theme ?? 'light', lang: s.lang ?? 'th' }).filter(([k]) => !picked.has(k))), false)).catch(() => {})
}
export function applyPrefs(p: { theme?: 'light' | 'dark'; lang?: 'th' | 'en' }, persist = true) {
  set(p)
  document.documentElement.classList.toggle('dark', get().theme === 'dark')
  document.documentElement.lang = get().lang
  if (persist) { Object.keys(p).forEach((k) => picked.add(k)); void api.put('/settings', p).catch(() => {}) }
}

/** Asks for a PDF password in a masked field. Resolves to null when cancelled. */
export const askPassword = (text: string) => new Promise<string | null>((done) => set({ ask: { text, done: (v) => { set({ ask: null }); done(v) } } }))
