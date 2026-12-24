import { FileDiff, FileText, FolderPlus, Images, Layers, LogOut, Moon, ScanLine, Search, Settings, Sun, Trash2, Upload, Users } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { api, ApiError } from '../api'
import { applyPrefs, askPassword, get, guard, openDoc, set, setDoc, t, toast, useStore } from '../store'
import type { DocItem, DocState, Me } from '../types'
import { fmtSize } from '../util'
import { pickFile } from '../ui'
import { addPicturePaths, addPictures, IMAGE_TYPES, isImage } from './ImagesDialog'

export function Login() {
  const cfg = useStore((s) => s.config!), [mode, setMode] = useState<'login' | 'register'>('login'), [f, setF] = useState({ email: '', password: '', name: '' }), [err, setErr] = useState(''), [busy, setBusy] = useState(false)
  const submit = async (e: React.FormEvent) => {
    e.preventDefault(); setErr(''); setBusy(true)
    try { set({ me: await api.post<Me>(`/auth/${mode}`, f) }) } catch (x) { setErr((x as Error).message) } finally { setBusy(false) }
  }
  return (
    <main className="h-full grid place-items-center p-4">
      <form onSubmit={submit} className="panel w-full max-w-sm rounded-xl shadow-lg p-6">
        <div className="flex items-center gap-3 mb-6"><img src="/icon.svg" className="w-10" alt="" /><div><h1 className="text-lg font-semibold leading-tight">PDF MASTER STUDIO</h1><p className="mute">{mode === 'login' ? t('เข้าสู่ระบบ', 'Sign in') : t('สมัครสมาชิก', 'Create account')}</p></div></div>
        {mode === 'register' && <label className="block mb-3">{t('ชื่อ', 'Name')}<input className="field mt-1" autoComplete="name" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></label>}
        <label className="block mb-3">{t('อีเมล', 'Email')}<input className="field mt-1" type="email" required autoComplete="username" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} /></label>
        <label className="block mb-3">{t('รหัสผ่าน', 'Password')}<input className="field mt-1" type="password" required minLength={mode === 'register' ? 10 : 1} autoComplete={mode === 'login' ? 'current-password' : 'new-password'} value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} />{mode === 'register' && <span className="mute">{t('อย่างน้อย 10 ตัวอักษร', 'At least 10 characters')}</span>}</label>
        {err && <p role="alert" className="text-red-600 mb-3">{err}</p>}
        <button className="btn btn-primary w-full h-10" disabled={busy}>{mode === 'login' ? t('เข้าสู่ระบบ', 'Sign in') : t('สมัครสมาชิก', 'Create account')}</button>
        {cfg.allow_registration && <button type="button" className="mt-3 w-full text-center underline cursor-pointer" onClick={() => { setErr(''); setMode(mode === 'login' ? 'register' : 'login') }}>{mode === 'login' ? t('ยังไม่มีบัญชี? สมัครสมาชิก', 'No account? Create one') : t('มีบัญชีแล้ว เข้าสู่ระบบ', 'Have an account? Sign in')}</button>}
      </form>
    </main>
  )
}

/** Import PDF files, asking for a password when one is needed. Opens the document when there is only one.
 *  Pictures go to the dialog that turns them into a PDF. */
export async function importFiles(all: File[], open = true) {
  let last: DocState | undefined, count = 0
  const pics = open ? all.filter(isImage) : [], files = all.filter((f) => !pics.includes(f))
  for (const f of files) {
    let password: string | undefined
    for (;;) {
      try { last = await api.upload<DocState>('/documents', f, password ? { password } : {}); count++; break } catch (e) {
        if (e instanceof ApiError && e.code === 'password_required') { const p = await askPassword(`${f.name}\n${e.message}`); if (p) { password = p; continue } }
        else toast(`${f.name}: ${(e as Error).message}`, 'error')
        break
      }
    }
  }
  if (last && count === 1 && open && !pics.length) { setDoc(last); history.replaceState(null, '', `/?doc=${last.id}`) }
  if (pics.length) await addPictures(pics)
  return count
}

/** One PDF chosen by the user, without leaving the current screen. */
export async function chooseOne(): Promise<DocState | undefined> {
  if (get().config?.mode === 'desktop') return (await openPaths((await guard(() => api.post<{ paths: string[] }>('/desktop/open-dialog', { kind: 'pdf' })))?.paths.slice(0, 1) ?? []))[0]
  const [f] = await pickFile('application/pdf,.pdf')
  let password: string | null | undefined
  while (f) {
    try { return await api.upload<DocState>('/documents', f, password ? { password } : {}) } catch (e) {
      if (e instanceof ApiError && e.code === 'password_required') { password = await askPassword(`${f.name}\n${e.message}`); if (password) continue } else toast(`${f.name}: ${(e as Error).message}`, 'error')
      return undefined
    }
  }
}

async function openPaths(paths: string[]): Promise<DocState[]> {
  const out: DocState[] = []
  for (const path of paths) {
    let password: string | null = null
    for (;;) {
      try { out.push(await api.post<DocState>('/desktop/open', { path, password })); break } catch (e) {
        if (e instanceof ApiError && e.code === 'password_required' && (password = await askPassword(`${path}\n${e.message}`))) continue
        if (!(e instanceof ApiError && e.code === 'password_required')) toast((e as Error).message, 'error')
        break
      }
    }
  }
  return out
}

export async function openFiles() {
  if (get().config?.mode !== 'desktop') return importFiles(await pickFile('application/pdf,.pdf,' + IMAGE_TYPES, true))
  const r = await guard(() => api.post<{ paths: string[]; images: string[] }>('/desktop/open-dialog'))
  const docs = await openPaths(r?.paths ?? [])
  if (r?.images.length) await addPicturePaths(r.images)
  else if (docs.length === 1) setDoc(docs[0])
  return docs.length
}

export function PrefButtons() {
  const theme = useStore((s) => s.theme), lang = useStore((s) => s.lang)
  return <>
    <button className="icon-btn" aria-label={t('สลับธีม', 'Toggle theme')} title={t('สลับธีม', 'Toggle theme')} onClick={() => applyPrefs({ theme: theme === 'dark' ? 'light' : 'dark' })}>{theme === 'dark' ? <Sun size={17} /> : <Moon size={17} />}</button>
    <button className="icon-btn font-semibold text-xs" aria-label="Language" onClick={() => applyPrefs({ lang: lang === 'th' ? 'en' : 'th' })}>{lang === 'th' ? 'EN' : 'ไทย'}</button>
  </>
}

export function Home() {
  const me = useStore((s) => s.me!), cfg = useStore((s) => s.config!), dialog = useStore((s) => s.dialog)
  const [docs, setDocs] = useState<DocItem[] | null>(null), [projects, setProjects] = useState<{ id: string; name: string }[]>([]), [project, setProject] = useState(''), [q, setQ] = useState(''), [sel, setSel] = useState<string[]>([]), [over, setOver] = useState(false)
  const load = useCallback(() => guard(async () => {
    const p = new URLSearchParams({ q, ...(project ? { project_id: project } : {}) })
    setDocs(await api.get(`/documents?${p}`)); setProjects(await api.get('/projects'))
  }, false), [q, project])
  useEffect(() => { const x = setTimeout(load, q ? 250 : 0); return () => clearTimeout(x) }, [load, dialog]) // eslint-disable-line
  const add = async (files: File[]) => { const ok = files.filter((f) => /\.pdf$/i.test(f.name) || f.type === 'application/pdf' || isImage(f)); if (ok.length < files.length) toast(t('รองรับเฉพาะ PDF และรูปภาพ', 'Only PDF files and pictures are supported'), 'warn'); await importFiles(ok); void load() }
  return (
    <div className="h-full flex flex-col" onDragOver={(e) => { e.preventDefault(); setOver(true) }} onDragLeave={(e) => e.currentTarget === e.target && setOver(false)} onDrop={(e) => { e.preventDefault(); setOver(false); void add([...e.dataTransfer.files]) }}>
      <header className="panel border-b flex items-center gap-2 px-4 h-14">
        <img src="/icon.svg" className="w-7" alt="" /><h1 className="font-semibold text-[15px] mr-auto max-sm:sr-only">PDF MASTER STUDIO</h1>
        {me.role === 'admin' && cfg.mode === 'web' && <button className="icon-btn" title={t('จัดการผู้ใช้', 'Users')} aria-label={t('จัดการผู้ใช้', 'Users')} onClick={() => set({ dialog: 'users' })}><Users size={17} /></button>}
        <PrefButtons /><button className="icon-btn" title={t('ตั้งค่า', 'Settings')} aria-label={t('ตั้งค่า', 'Settings')} onClick={() => set({ dialog: 'settings' })}><Settings size={17} /></button>
        {cfg.mode === 'web' && <><span className="mute max-sm:hidden">{me.name || me.email}</span><button className="icon-btn" title={t('ออกจากระบบ', 'Sign out')} aria-label={t('ออกจากระบบ', 'Sign out')} onClick={() => guard(async () => { await api.post('/auth/logout'); set({ me: null }) })}><LogOut size={17} /></button></>}
      </header>
      <main className="flex-1 overflow-auto p-4 sm:p-6 max-w-6xl w-full mx-auto">
        <div className="flex flex-wrap gap-2 mb-4">
          <button className="btn btn-primary h-9" onClick={async () => { await openFiles(); void load() }}><Upload size={16} />{t('เปิด PDF', 'Open PDF')}</button>
          <button className="btn h-9" onClick={() => set({ dialog: 'images' })}><Images size={16} />{t('รูปเป็น PDF', 'Pictures to PDF')}</button>
          {cfg.mode === 'desktop' && <button className="btn h-9" onClick={() => set({ dialog: 'scanner' })}><ScanLine size={16} />{t('สแกนจากเครื่อง', 'Scan')}</button>}
          <button className="btn h-9" onClick={() => set({ dialog: 'compare', comparePick: sel.length === 2 ? [...sel].sort((x, y) => (docs?.findIndex((d) => d.id === y) ?? 0) - (docs?.findIndex((d) => d.id === x) ?? 0)) : [] })}><FileDiff size={16} />{t('เปรียบเทียบ', 'Compare')}</button>
          <button className="btn h-9" onClick={() => set({ dialog: 'batch' })}><Layers size={16} />{t('งาน Batch', 'Batch')}</button>
          <label className="relative flex-1 min-w-44"><Search size={15} className="absolute left-2.5 top-2.5 mute" /><input className="field h-9 !pl-8" placeholder={t('ค้นหาเอกสาร', 'Search documents')} aria-label={t('ค้นหาเอกสาร', 'Search documents')} value={q} onChange={(e) => setQ(e.target.value)} /></label>
          <span className="flex gap-2"><select className="field h-9 !w-44" aria-label={t('โปรเจกต์', 'Project')} value={project} onChange={(e) => setProject(e.target.value)}><option value="">{t('ทุกโปรเจกต์', 'All projects')}</option>{projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select>
          <button className="btn h-9" aria-label={t('สร้างโปรเจกต์', 'New project')} title={t('สร้างโปรเจกต์', 'New project')} onClick={() => { const name = prompt(t('ชื่อโปรเจกต์', 'Project name')); if (name) void guard(async () => { await api.post('/projects', { name }); await load() }) }}><FolderPlus size={16} /></button></span>
        </div>
        {sel.length > 0 && <div className="panel border rounded-md p-2 mb-3 flex flex-wrap gap-2 items-center"><span>{t(`เลือก ${sel.length} ไฟล์`, `${sel.length} selected`)}</span>
          <select className="field !w-44" value="" aria-label={t('ย้ายไปโปรเจกต์', 'Move to project')} onChange={(e) => { const v = e.target.value; void guard(async () => { for (const id of sel) await api.patch(`/documents/${id}`, { project_id: v === '-' ? '' : v }); setSel([]); await load() }) }}><option value="">{t('ย้ายไปโปรเจกต์…', 'Move to project…')}</option><option value="-">{t('ไม่มีโปรเจกต์', 'No project')}</option>{projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select>
          <button className="btn btn-danger ml-auto" onClick={() => { if (confirm(t(`ลบ ${sel.length} เอกสารพร้อมประวัติทั้งหมดในโปรแกรม?`, `Delete ${sel.length} documents and their history?`))) void guard(async () => { for (const id of sel) await api.del(`/documents/${id}`); setSel([]); await load() }) }}><Trash2 size={15} />{t('ลบ', 'Delete')}</button></div>}
        {docs?.length === 0 ? <div className="border-2 border-dashed rounded-xl p-12 text-center mute" style={{ borderColor: over ? 'var(--accent)' : 'var(--line)' }}>{q ? t('ไม่พบเอกสาร', 'No matches') : t('ลากไฟล์ PDF หรือรูปภาพมาวางที่นี่ หรือกด "เปิด PDF"', 'Drop PDF files or pictures here, or press "Open PDF"')}</div>
          : <ul className="panel border rounded-lg" style={over ? { outline: '2px solid var(--accent)' } : undefined}>{docs?.map((d) => (
            <li key={d.id} className="flex items-center gap-3 px-3 border-b last:border-0" style={{ borderColor: 'var(--line)' }}>
              <input type="checkbox" aria-label={t('เลือก ', 'Select ') + d.name} checked={sel.includes(d.id)} onChange={(e) => setSel(e.target.checked ? [...sel, d.id] : sel.filter((x) => x !== d.id))} />
              <button className="flex-1 min-w-0 flex items-center gap-3 py-2 text-left cursor-pointer" onClick={() => openDoc(d.id)}>
                <span className="w-9 h-12 border bg-white grid place-items-center overflow-hidden shrink-0" style={{ borderColor: 'var(--line)' }}>{d.pages ? <img loading="lazy" src={`/api/revisions/${d.revision_id}/pages/1/render?dpi=14`} alt="" className="max-h-full" /> : <FileText size={16} />}</span>
                <span className="min-w-0"><span className="block truncate font-medium">{d.name}</span><span className="mute">{d.pages} {t('หน้า', 'pages')} · {fmtSize(d.size)} · {new Date(d.updated_at).toLocaleString(get().lang === 'th' ? 'th-TH' : 'en-GB', { dateStyle: 'medium', timeStyle: 'short' })}</span></span>
              </button>
            </li>))}</ul>}
      </main>
    </div>
  )
}
