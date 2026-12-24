import { StrictMode, useEffect } from 'react'
import { createRoot } from 'react-dom/client'
import { api } from './api'
import { Compare } from './components/Compare'
import { Dialogs, PasswordPrompt } from './components/Dialogs'
import { Editor } from './components/Editor'
import { Home, Login } from './components/Home'
import { loadPrefs, openDoc, set, useStore } from './store'
import './styles.css'
import type { Config, Me } from './types'

function App() {
  const { config, me, doc, lang, toasts, compare } = useStore()
  useEffect(() => {
    void (async () => {
      const config = await api.get<Config>('/config')
      const me = config.signed_in ? await api.get<Me>('/auth/me') : null
      set({ config, me })
    })().catch((e) => { document.body.textContent = String(e.message) })
  }, [])
  const uid = me?.id
  useEffect(() => {
    if (!uid) return
    loadPrefs()
    void Promise.all([api.get<any>('/fonts'), api.get<any>('/presets')]).then(([fonts, presets]) => set({ fonts, presets })).catch(() => {})
    const id = new URLSearchParams(location.search).get('doc')
    if (id) void openDoc(id)
  }, [uid])
  if (!config) return null
  return (
    <div key={lang} className="h-full">
      {!me ? <Login /> : compare ? <Compare key={compare.a + compare.b} /> : doc ? <Editor key={doc.id} /> : <Home />}
      {me && <Dialogs />}
      <PasswordPrompt />
      <div className="fixed top-14 left-1/2 -translate-x-1/2 z-50 flex flex-col gap-2 w-max max-w-[min(28rem,90vw)]" aria-live="polite">{toasts.map((x) => <button key={x.id} onClick={() => set((s) => ({ toasts: s.toasts.filter((y) => y.id !== x.id) }))} className={`text-left rounded-md shadow-lg px-3 py-2 text-white ${x.kind === 'error' ? 'bg-red-700' : x.kind === 'warn' ? 'bg-amber-700' : 'bg-slate-800'}`}>{x.text}</button>)}</div>
    </div>
  )
}
createRoot(document.getElementById('root')!).render(<StrictMode><App /></StrictMode>)
