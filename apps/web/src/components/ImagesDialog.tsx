import { ArrowDownAZ, ChevronLeft, ChevronRight, ImagePlus, X } from 'lucide-react'
import { useRef, useState } from 'react'
import { api } from '../api'
import { get, guard, runOp, set, setDoc, t, toast, useStore } from '../store'
import type { DocState, Picture } from '../types'
import { Check, Modal, pickFile, Row } from '../ui'
import { move } from '../util'

export const IMAGE_TYPES = 'image/jpeg,image/png,image/bmp,image/webp,image/tiff,image/gif,.jpg,.jpeg,.jfif,.png,.bmp,.webp,.tif,.tiff,.gif'
export const isImage = (f: File) => /\.(jpe?g|jfif|png|bmp|webp|tiff?|gif|hei[cf])$/i.test(f.name) || f.type.startsWith('image/')
const byName = new Intl.Collator(['th', 'en'], { numeric: true, sensitivity: 'base' })

/** Hand pictures to the server one by one and show them in the dialog, in the order of their names. */
async function collect<T>(items: T[], send: (x: T) => Promise<Picture>, name: (x: T) => string) {
  if (!items.length) return
  set({ dialog: 'images', busy: true })
  for (const x of [...items].sort((a, b) => byName.compare(name(a), name(b)))) {
    try { const p = await send(x); set((s) => ({ pics: [...s.pics, p] })) } catch (e) { toast((e as Error).message, 'error') }
  }
  set({ busy: false })
}
export const addPictures = (files: File[]) => collect(files, (f) => api.upload<Picture>('/images', f), (f) => f.name)
export const addPicturePaths = (paths: string[]) => collect(paths, (path) => api.post<Picture>('/desktop/image', { path }), (p) => p.split(/[\\/]/).pop()!)

async function choose() {
  if (get().config?.mode !== 'desktop') return addPictures(await pickFile(IMAGE_TYPES, true))
  const r = await guard(() => api.post<{ images: string[] }>('/desktop/open-dialog', { kind: 'image' }))
  if (r) await addPicturePaths(r.images)
}

export function ImagesDialog() {
  const pics = useStore((s) => s.pics), doc = useStore((s) => s.doc), page = useStore((s) => s.page), busy = useStore((s) => s.busy || !!s.job), ocr = useStore((s) => s.config!.ocr.available)
  const [v, setV] = useState({ size: 'fit', margin: 0, name: '', into: doc ? 'here' : 'new', deskew: false, ocr: false, langs: 'tha+eng' }), [over, setOver] = useState<number | null>(null), drag = useRef(-1)
  const put = (p: Partial<typeof v>) => setV({ ...v, ...p }), total = pics.reduce((n, p) => n + p.frames, 0)
  const shift = (from: number, to: number) => set({ pics: move(pics, from, to) })
  const drop = (id: string) => { set({ pics: pics.filter((p) => p.id !== id) }); void api.del(`/images/${id}`).catch(() => {}) }
  const close = () => { if (busy) return; pics.forEach((p) => void api.del(`/images/${p.id}`).catch(() => {})); set({ dialog: null, pics: [] }) }
  const go = async () => {
    const here = v.into === 'here' && doc, before = here ? page + 1 : 1, had = here ? doc.pages.length : 0
    const d = await guard(() => api.post<DocState>('/documents/from-images', { image_ids: pics.map((p) => p.id), name: v.name, pages: { size: v.size, margin: v.size === 'fit' ? 0 : v.margin }, ...(here ? { document_id: doc.id, before } : {}) }))
    if (!d) return
    set({ pics: [], dialog: null }); setDoc(d); set({ panel: 'scan', ...(here ? { page: before, scrollTo: { page: before, t: Date.now() } } : {}) })
    if (!here) history.replaceState(null, '', `/?doc=${d.id}`)
    const pages = here ? Array.from({ length: d.pages.length - had }, (_, i) => before + i) : null
    if (v.deskew) await runOp('deskew', { pages })
    if (v.ocr) await runOp('make_searchable', { pages, langs: v.langs })
  }
  return (
    <Modal title={t('รูปภาพเป็น PDF', 'Pictures to PDF')} onClose={close} wide>
      <div onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); const f = [...e.dataTransfer.files].filter(isImage); if (f.length) void addPictures(f) }}>
        <div className="flex flex-wrap gap-2 mb-2 items-center">
          <button className="btn" disabled={busy} onClick={choose}><ImagePlus size={15} />{t('เพิ่มรูป…', 'Add pictures…')}</button>
          <button className="btn" disabled={busy || pics.length < 2} onClick={() => set({ pics: [...pics].sort((a, b) => byName.compare(a.name, b.name)) })}><ArrowDownAZ size={15} />{t('เรียงตามชื่อ', 'Sort by name')}</button>
          <span className="mute">{t('ลากรูปเพื่อสลับลำดับ', 'Drag pictures to reorder')}</span>
        </div>
        <ol className="border rounded-md p-2 min-h-44 max-h-[42vh] overflow-auto grid gap-2 grid-cols-[repeat(auto-fill,minmax(8.5rem,1fr))] content-start" style={{ borderColor: 'var(--line)' }} data-testid="pics">
          {!pics.length && <li className="mute col-span-full text-center py-14">{busy ? t('กำลังอ่านรูป…', 'Reading pictures…') : t('ยังไม่มีรูป กด "เพิ่มรูป" หรือลากไฟล์มาวาง (JPG, PNG, TIFF, BMP, WEBP, GIF)', 'No pictures yet. Press "Add pictures" or drop files here (JPG, PNG, TIFF, BMP, WEBP, GIF)')}</li>}
          {pics.map((p, i) => (
            <li key={p.id} draggable={!busy} className="border rounded-md p-1.5 text-center cursor-grab relative" style={{ borderColor: over === i ? 'var(--accent)' : 'var(--line)', background: 'var(--bg)' }}
              onDragStart={(e) => { drag.current = i; e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', p.name) }} onDragEnd={() => { drag.current = -1; setOver(null) }}
              onDragOver={(e) => { if (drag.current >= 0) { e.preventDefault(); setOver(i) } }} onDrop={(e) => { if (drag.current < 0) return; e.preventDefault(); e.stopPropagation(); shift(drag.current, i); drag.current = -1; setOver(null) }}>
              <span className="grid place-items-center h-28"><img draggable={false} className="max-h-28 max-w-full shadow bg-white" alt="" src={`/api/images/${p.id}/thumbnail`} /></span>
              <span className="block truncate mt-1" title={`${p.name} (${p.width}×${p.height})`}>{p.name}</span>
              <span className="flex items-center justify-center"><button className="icon-btn" disabled={busy || !i} aria-label={t(`เลื่อน ${p.name} มาก่อน`, `Move ${p.name} earlier`)} onClick={() => shift(i, i - 1)}><ChevronLeft size={16} /></button><b className="w-10 tabular-nums">{i + 1}{p.frames > 1 && <span className="mute font-normal"> ×{p.frames}</span>}</b><button className="icon-btn" disabled={busy || i === pics.length - 1} aria-label={t(`เลื่อน ${p.name} ไปหลัง`, `Move ${p.name} later`)} onClick={() => shift(i, i + 1)}><ChevronRight size={16} /></button></span>
              <button className="icon-btn absolute top-1 right-1 !w-6 !h-6 border panel" disabled={busy} aria-label={t(`เอา ${p.name} ออก`, `Remove ${p.name}`)} onClick={() => drop(p.id)}><X size={13} /></button>
            </li>))}
        </ol>
        <div className="grid md:grid-cols-2 gap-x-6 mt-3">
          <div>
            {doc && <Row label={t('ใส่ที่', 'Put in')}><select className="field" value={v.into} onChange={(e) => put({ into: e.target.value })}><option value="here">{t(`เอกสารนี้ ต่อจากหน้า ${page}`, `This document, after page ${page}`)}</option><option value="new">{t('เอกสารใหม่', 'A new document')}</option></select></Row>}
            {v.into === 'new' && <Row label={t('ชื่อเอกสาร', 'Document name')}><input className="field" maxLength={180} placeholder={pics.length === 1 ? pics[0].name.replace(/\.[^.]+$/, '') : t('ตั้งให้อัตโนมัติ', 'Automatic')} value={v.name} onChange={(e) => put({ name: e.target.value })} /></Row>}
            <Row label={t('ขนาดหน้า', 'Page size')}><select className="field" value={v.size} onChange={(e) => put({ size: e.target.value })}><option value="fit">{t('ตามรูป (ไม่มีขอบขาว)', 'Same shape as the picture')}</option>{['A4', 'A5', 'Letter'].map((s) => <option key={s}>{s}</option>)}</select></Row>
            {v.size !== 'fit' && <Row label={t('เว้นขอบ', 'Margin')}><select className="field" value={v.margin} onChange={(e) => put({ margin: +e.target.value })}><option value={0}>{t('ไม่เว้น', 'None')}</option><option value={14}>5 mm</option><option value={28}>10 mm</option></select></Row>}
          </div>
          <div>
            <p className="mute mb-1">{t('ทำต่อให้ทันที (ย้อนกลับได้)', 'Then do at once (can be undone)')}</p>
            <Check label={t('ปรับหน้าเอียงให้ตรง', 'Straighten pages')} checked={v.deskew} onChange={(deskew) => put({ deskew })} />
            <Check label={t('ทำ OCR ให้ค้นหาและคัดลอกข้อความได้', 'OCR: make the text searchable')} checked={v.ocr && ocr} onChange={(x) => ocr ? put({ ocr: x }) : toast(t('OCR ไม่พร้อมใช้งาน', 'OCR is not available'), 'warn')} />
            {v.ocr && <Row label={t('ภาษา', 'Language')}><select className="field" value={v.langs} onChange={(e) => put({ langs: e.target.value })}><option value="tha+eng">{t('ไทย + อังกฤษ', 'Thai + English')}</option><option value="tha">{t('ไทย', 'Thai')}</option><option value="eng">{t('อังกฤษ', 'English')}</option></select></Row>}
          </div>
        </div>
        <button className="btn btn-primary w-full h-9 mt-2" disabled={busy || !pics.length} onClick={go}>{busy ? t('กำลังทำงาน…', 'Working…') : v.into === 'here' ? t(`แทรก ${total} หน้า`, `Insert ${total} pages`) : t(`สร้าง PDF ${total} หน้า`, `Create a PDF of ${total} pages`)}</button>
      </div>
    </Modal>
  )
}
