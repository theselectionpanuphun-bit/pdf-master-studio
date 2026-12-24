export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string) { super(message) }
}

async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  const form = body instanceof FormData
  let r: Response
  try {
    r = await fetch('/api' + path, {
      method, credentials: 'same-origin',
      headers: { 'x-pms-client': 'web', ...(body !== undefined && !form ? { 'content-type': 'application/json' } : {}) },
      body: body === undefined ? undefined : form ? body : JSON.stringify(body),
    })
  } catch {
    throw new ApiError(0, 'network', 'เชื่อมต่อระบบไม่ได้')
  }
  if (!r.ok) {
    const e = await r.json().catch(() => null)
    throw new ApiError(r.status, e?.error?.code ?? 'error', e?.error?.message ?? `HTTP ${r.status}`)
  }
  return r.json()
}

export const api = {
  get: <T,>(p: string) => call<T>('GET', p),
  post: <T,>(p: string, b: unknown = {}) => call<T>('POST', p, b),
  put: <T,>(p: string, b: unknown) => call<T>('PUT', p, b),
  patch: <T,>(p: string, b: unknown) => call<T>('PATCH', p, b),
  del: <T,>(p: string) => call<T>('DELETE', p),
  upload: <T,>(p: string, file: File, extra: Record<string, string> = {}) => {
    const f = new FormData()
    f.append('file', file)
    for (const [k, v] of Object.entries(extra)) f.append(k, v)
    return call<T>('POST', p, f)
  },
}
