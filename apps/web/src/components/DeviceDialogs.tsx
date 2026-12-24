import { Printer, RefreshCw, ScanLine, Trash2 } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { api } from '../api'
import { closeDoc, get, guard, set, setDoc, t, toast, useStore } from '../store'
import type { DocState } from '../types'
import { Check, Modal, Row, useScope } from '../ui'
import { fmtSize } from '../util'

const close = () => set({ dialog: null })
const MAX_WEB = 300 // pages held as pictures by the browser while printing

/** Browser printing: every page becomes a full-size picture, so what prints is what was shown. */
async function printInBrowser(rev: string, pages: number[], fit: boolean, annots: boolean) {
  const doc = get().doc!, dpi = pages.length > 60 ? 110 : 170, host = document.createElement('div'), st = document.createElement('style')
  host.id = 'print-pages'
  const first = doc.pages[pages[0] - 1]
  st.textContent = `#print-pages{display:none}@media print{@page{size:${first.w}pt ${first.h}pt;margin:0}body>*{display:none!important}body>#print-pages{display:block!important}#print-pages div{break-after:page;display:grid;place-items:center;overflow:hidden;width:100vw;height:100vh}#print-pages div:last-child{break-after:auto}#print-pages img{${fit ? 'max-width:100vw;max-height:100vh;width:100%;height:100%;object-fit:contain' : ''}}}`
  const done = () => { host.remove(); st.remove(); removeEventListener('afterprint', done) }
  document.head.append(st); document.body.append(host)
  try {
    await Promise.all(pages.map(async (n) => {
      const d = document.createElement('div'), i = new Image(), g = doc.pages[n - 1]
      if (!fit) { i.style.width = `${g.w}pt`; i.style.height = `${g.h}pt` }
      i.src = `/api/revisions/${rev}/pages/${n}/render?dpi=${dpi}&annots=${annots}`
      d.append(i); host.append(d); await i.decode()
    }))
  } catch { done(); throw new Error(t('เตรียมหน้าสำหรับพิมพ์ไม่สำเร็จ', 'Could not prepare the pages')) }
  addEventListener('afterprint', done)
  window.print()
}

export function PrintDialog() {
  const doc = useStore((s) => s.doc!), desktop = useStore((s) => s.config!.mode === 'desktop'), busy = useStore((s) => s.busy || !!s.job), scope = useScope('all'), [fit, setFit] = useState(true), [annots, setAnnots] = useState(true)
  const pages = scope.pages ?? doc.pages.map((p) => p.n), hasMarks = useStore((s) => Object.values(s.detail).some((d) => d.annots.length))
  const go = () => guard(async () => {
    if (!desktop) {
      if (pages.length > MAX_WEB) throw new Error(t(`พิมพ์ผ่านเบราว์เซอร์ได้ครั้งละไม่เกิน ${MAX_WEB} หน้า ให้แบ่งช่วงหน้า หรือดาวน์โหลด PDF ไปพิมพ์`, `The browser prints at most ${MAX_WEB} pages at once`))
      await printInBrowser(doc.revision.id, pages, fit, annots); close(); return
    }
    const r = await api.post<{ sheets?: number; cancelled?: boolean }>(`/desktop/documents/${doc.id}/print`, { pages: scope.pages, fit, annots })
    if (r.sheets) { toast(t(`ส่งไปเครื่องพิมพ์แล้ว ${r.sheets} หน้า`, `Sent ${r.sheets} pages to the printer`)); close() }
  })
  return (
    <Modal title={t('พิมพ์เอกสาร', 'Print')} onClose={close}>
      {scope.el}
      <fieldset className="mb-3"><legend className="mute mb-1">{t('ขนาด', 'Size')}</legend><label className="flex gap-2 mb-1"><input type="radio" checked={fit} onChange={() => setFit(true)} />{t('พอดีกระดาษ (แนะนำ)', 'Fit to paper (recommended)')}</label><label className="flex gap-2"><input type="radio" checked={!fit} onChange={() => setFit(false)} />{t('ขนาดจริง 100%', 'Actual size, 100%')}</label></fieldset>
      <Check label={t('พิมพ์ไฮไลต์และความเห็นด้วย', 'Include highlights and drawings')} checked={annots} onChange={setAnnots} />
      {hasMarks && !annots && <p className="mute mb-2">{t('ค่าที่กรอกในแบบฟอร์มจะไม่ถูกพิมพ์ด้วย ถ้าต้องการให้รวมแบบฟอร์มเข้ากับหน้าก่อน', 'Form answers are left out too unless the form is flattened first')}</p>}
      <button className="btn btn-primary w-full h-9" disabled={busy || !scope.valid} onClick={go}><Printer size={16} />{busy ? t('กำลังพิมพ์…', 'Printing…') : desktop ? t('เลือกเครื่องพิมพ์…', 'Choose printer…') : t(`พิมพ์ ${pages.length} หน้า`, `Print ${pages.length} pages`)}</button>
    </Modal>
  )
}

type Use = { count: number; bytes: number }
export function DataDialog() {
  const [u, setU] = useState<(Record<string, Use> & { folder?: string }) | null>(null), [sel, setSel] = useState<string[]>([]), busy = useStore((s) => s.busy), desktop = useStore((s) => s.config!.mode === 'desktop')
  const load = useCallback(() => guard(async () => setU(await api.get('/storage')), false), [])
  useEffect(() => { void load() }, [load])
  const rows: [string, string, string][] = [
    ['history', t('เวอร์ชันเก่าของทุกเอกสาร', 'Older versions of every document'), t('เก็บเฉพาะเวอร์ชันล่าสุด จะย้อนกลับ (Undo) ไม่ได้', 'Keeps the latest version; undo is lost')],
    ['exports', t('ไฟล์ส่งออกและไฟล์แนบชั่วคราว', 'Stored exports and attachments'), t('รวมประวัติงาน ไฟล์ที่คุณบันทึกไว้เองไม่หาย', 'And job history. Files you saved are not affected')],
    ...(desktop ? [['backups', t('ไฟล์สำรองก่อนบันทึกทับ', 'Backups made before overwriting'), t('สำเนาของไฟล์เดิมก่อนที่คุณกดบันทึกทับ', 'Copies of files as they were before you saved over them')], ['logs', t('บันทึกการทำงานของโปรแกรม', 'Program logs'), t('ใช้หาสาเหตุเมื่อโปรแกรมมีปัญหา', 'Used to investigate problems')]] as [string, string, string][] : []),
    ['documents', t('เอกสารทั้งหมดในโปรแกรม', 'Every document in the program'), t('ลบทุกเอกสาร ประวัติ ผล OCR และโปรเจกต์', 'All documents, history, OCR results and projects')],
  ]
  const go = () => {
    const all = sel.includes('documents')
    if (!confirm(all ? t('ลบเอกสารทั้งหมดในโปรแกรม? กู้คืนไม่ได้\n\nงานที่ยังไม่ได้บันทึกเป็นไฟล์จะหายไป ไฟล์ PDF ในโฟลเดอร์ของคุณจะไม่ถูกลบ', 'Delete every document in the program? This cannot be undone.\n\nWork not saved to a file is lost. PDF files in your own folders are not deleted.') : t('ลบข้อมูลที่เลือก? กู้คืนไม่ได้ ไฟล์ PDF ในโฟลเดอร์ของคุณจะไม่ถูกลบ', 'Delete the selected data? This cannot be undone. PDF files in your own folders are not deleted.'))) return
    void guard(async () => {
      const r = await api.post<{ freed: number; problems: number; compacted: boolean; usage: any }>('/storage/clear', { targets: sel })
      setU(r.usage); setSel([])
      toast(t(`ลบแล้ว ได้พื้นที่คืน ${fmtSize(r.freed)}`, `Deleted, ${fmtSize(r.freed)} freed`))
      if (r.problems || !r.compacted) toast(t('บางรายการกำลังถูกใช้งาน จึงลบไม่หมด ปิดแล้วเปิดโปรแกรมใหม่ จากนั้นลองอีกครั้ง', 'Some items were in use. Restart the program and try again'), 'warn')
      if (get().doc) { if (all) closeDoc(); else setDoc(await api.get<DocState>(`/documents/${get().doc!.id}`)) }
    })
  }
  return (
    <Modal title={t('ข้อมูลที่โปรแกรมเก็บไว้', 'Data kept by the program')} onClose={close}>
      <p className="mb-3">{desktop ? t('ทุกอย่างอยู่ในเครื่องนี้เท่านั้น ไม่ถูกส่งออกอินเทอร์เน็ต เลือกสิ่งที่ต้องการลบ', 'Everything stays on this computer and is never sent out. Choose what to delete') : t('ข้อมูลของคุณบนเซิร์ฟเวอร์นี้ เลือกสิ่งที่ต้องการลบ', 'Your data on this server. Choose what to delete')}</p>
      {u && rows.map(([k, l, d]) => <label key={k} className="flex gap-3 items-start border rounded-md p-2 mb-2 cursor-pointer" style={{ borderColor: sel.includes(k) ? '#dc2626' : 'var(--line)' }}><input type="checkbox" className="mt-1" aria-label={l} checked={sel.includes(k)} onChange={(e) => setSel(e.target.checked ? [...sel, k] : sel.filter((x) => x !== k))} /><span className="flex-1"><b>{l}</b><br /><span className="mute">{d}</span></span><span className="text-right whitespace-nowrap">{fmtSize(u[k]?.bytes ?? 0)}<br /><span className="mute">{u[k]?.count ?? 0} {t('ไฟล์', 'files')}</span></span></label>)}
      {u?.folder && <p className="mute mb-3 break-all">{t('ที่เก็บ', 'Folder')}: {u.folder}</p>}
      <button className="btn btn-danger w-full h-9" disabled={!sel.length || busy} onClick={go}><Trash2 size={15} />{t('ลบสิ่งที่เลือก', 'Delete selected')}</button>
      {desktop && <p className="mute mt-3">{t('เป็นการลบไฟล์แบบปกติ เครื่องมือกู้ข้อมูลอาจกู้ได้บางส่วน ถ้าเป็นข้อมูลสำคัญมากควรเปิด BitLocker เข้ารหัสไดรฟ์ไว้ด้วย', 'This is ordinary deletion; recovery tools may restore parts. For very sensitive data also turn on BitLocker')}</p>}
    </Modal>
  )
}

type Dev = { id: string; name: string; sources: string[]; ready: boolean; problem?: string }
export function ScanDialog() {
  const doc = useStore((s) => s.doc), page = useStore((s) => s.page), [devs, setDevs] = useState<Dev[] | null>(null), [scanning, setScanning] = useState(false), [into, setInto] = useState<'new' | 'here'>(doc ? 'here' : 'new')
  const [v, setV] = useState({ device: '', source: 'flatbed', color: 'color', dpi: 300, paper: 'A4' }), dev = devs?.find((d) => d.id === v.device)
  const load = useCallback(() => guard(async () => { setDevs(null); const d = await api.get<Dev[]>('/desktop/scanners').catch((e) => { setDevs([]); throw e }); setDevs(d); if (d[0]) setV((x) => ({ ...x, device: d[0].id, source: d[0].sources[0] ?? 'flatbed' })) }), [])
  useEffect(() => { void load() }, [load])
  const go = async () => {
    setScanning(true)
    await guard(async () => {
      const r = await api.post<{ document: DocState; pages: number; problem: string }>('/desktop/scan', { scan: v, ...(into === 'here' && doc ? { document_id: doc.id, before: page + 1 } : {}) })
      setDoc(r.document); if (into === 'new') history.replaceState(null, '', `/?doc=${r.document.id}`)
      toast(t(`สแกนแล้ว ${r.pages} หน้า`, `Scanned ${r.pages} pages`)); if (r.problem) toast(r.problem, 'warn')
      set({ dialog: null, panel: 'scan' })
    })
    setScanning(false)
  }
  const names: Record<string, string> = { flatbed: t('แผ่นกระจก (ทีละแผ่น)', 'Glass (one sheet)'), feeder: t('ถาดป้อน (หลายแผ่น)', 'Feeder (many sheets)'), duplex: t('ถาดป้อน สองหน้า', 'Feeder, both sides') }
  return (
    <Modal title={t('สแกนจากเครื่องสแกน', 'Scan from a scanner')} onClose={() => { if (!scanning) close() }}>
      {!devs ? <p>{t('กำลังค้นหาเครื่องสแกน…', 'Looking for scanners…')}</p> : !devs.length ? <div><p className="font-semibold mb-1">{t('ไม่พบเครื่องสแกน', 'No scanner found')}</p><ul className="list-disc pl-5 mute mb-3"><li>{t('ตรวจว่าเครื่องเปิดอยู่ ต่อสาย USB หรืออยู่ในเครือข่ายเดียวกัน', 'Check that it is on and connected by USB or on the same network')}</li><li>{t('ติดตั้งไดรเวอร์สแกนของผู้ผลิต (แบบ WIA) แล้วเครื่องต้องขึ้นใน ตั้งค่า Windows > เครื่องพิมพ์และสแกนเนอร์', 'Install the maker’s WIA scan driver; it must appear in Windows Settings > Printers & scanners')}</li><li>{t('เครื่องถ่ายเอกสารสำนักงานหลายรุ่นใช้วิธี "สแกนไปโฟลเดอร์" แทน ให้สแกนเป็น PDF แล้วเปิดไฟล์ในโปรแกรมนี้', 'Many office copiers scan to a folder instead: scan to PDF and open the file here')}</li></ul><button className="btn w-full" onClick={load}><RefreshCw size={15} />{t('ค้นหาอีกครั้ง', 'Search again')}</button></div> : <>
        <Row label={t('เครื่องสแกน', 'Scanner')}><span className="flex gap-1"><select className="field" value={v.device} onChange={(e) => { const d = devs.find((x) => x.id === e.target.value)!; setV({ ...v, device: d.id, source: d.sources[0] }) }}>{devs.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}</select><button className="icon-btn" aria-label={t('ค้นหาอีกครั้ง', 'Search again')} onClick={load}><RefreshCw size={15} /></button></span></Row>
        {dev?.problem && <p className="text-amber-600 mb-2">{dev.problem}</p>}
        <Row label={t('แหล่งกระดาษ', 'Source')}><select className="field" value={v.source} onChange={(e) => setV({ ...v, source: e.target.value })}>{dev?.sources.map((s) => <option key={s} value={s}>{names[s]}</option>)}</select></Row>
        <Row label={t('สี', 'Colour')}><select className="field" value={v.color} onChange={(e) => setV({ ...v, color: e.target.value })}><option value="color">{t('สี', 'Colour')}</option><option value="gray">{t('ขาวเทา', 'Grayscale')}</option><option value="bw">{t('ขาวดำ', 'Black & white')}</option></select></Row>
        <Row label={t('ความละเอียด', 'Resolution')}><select className="field" value={v.dpi} onChange={(e) => setV({ ...v, dpi: +e.target.value })}>{[150, 200, 300, 400, 600].map((d) => <option key={d} value={d}>{d} DPI{d === 300 ? t(' (เหมาะกับ OCR)', ' (good for OCR)') : ''}</option>)}</select></Row>
        <Row label={t('กระดาษ', 'Paper')}><select className="field" value={v.paper} onChange={(e) => setV({ ...v, paper: e.target.value })}>{['A4', 'A5', 'Letter', 'Legal'].map((p) => <option key={p}>{p}</option>)}<option value="max">{t('เต็มพื้นที่เครื่อง', 'Whole scan area')}</option></select></Row>
        {doc && <Row label={t('ใส่ที่', 'Put in')}><select className="field" value={into} onChange={(e) => setInto(e.target.value as 'new')}><option value="here">{t(`เอกสารนี้ ต่อจากหน้า ${page}`, `This document, after page ${page}`)}</option><option value="new">{t('เอกสารใหม่', 'A new document')}</option></select></Row>}
        {scanning ? <button className="btn w-full h-9" onClick={() => guard(() => api.post('/desktop/scan/cancel'), false)}>{t('กำลังสแกน… กดเพื่อหยุดหลังแผ่นนี้', 'Scanning… press to stop after this sheet')}</button> : <button className="btn btn-primary w-full h-9" disabled={!dev} onClick={go}><ScanLine size={16} />{t('เริ่มสแกน', 'Scan')}</button>}
      </>}
    </Modal>
  )
}
