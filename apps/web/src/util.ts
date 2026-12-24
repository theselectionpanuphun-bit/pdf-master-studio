/** "1-3, 5" -> [1,2,3,5]. Returns null when the text is not a valid range for `max` pages. */
export function parsePages(s: string, max: number): number[] | null {
  const out = new Set<number>()
  for (const part of s.split(',').map((x) => x.trim()).filter(Boolean)) {
    const m = /^(\d+)(?:\s*-\s*(\d+))?$/.exec(part)
    if (!m) return null
    const a = +m[1], b = m[2] ? +m[2] : a
    if (a < 1 || b > max || a > b) return null
    for (let i = a; i <= b; i++) out.add(i)
  }
  return out.size ? [...out].sort((a, b) => a - b) : null
}

export function fmtPages(p: number[]): string {
  const out: string[] = []
  const s = [...p].sort((a, b) => a - b)
  for (let i = 0; i < s.length; i++) {
    let j = i
    while (s[j + 1] === s[j] + 1) j++
    out.push(i === j ? `${s[i]}` : `${s[i]}-${s[j]}`)
    i = j
  }
  return out.join(', ')
}

export const fmtSize = (n: number) => (n < 1024 ? `${n} B` : n < 1048576 ? `${(n / 1024).toFixed(0)} KB` : `${(n / 1048576).toFixed(1)} MB`)

/** Index range of pages intersecting the viewport, given cumulative tops. */
export function visibleRange(tops: number[], heights: number[], top: number, height: number): [number, number] {
  let lo = 0, hi = tops.length - 1
  while (lo < hi) {
    const m = (lo + hi) >> 1
    if (tops[m] + heights[m] < top) lo = m + 1
    else hi = m
  }
  let end = lo
  while (end + 1 < tops.length && tops[end + 1] < top + height) end++
  return [lo, end]
}

type TextLine = { bbox: [number, number, number, number]; dir?: [number, number]; origin?: [number, number]; size?: number; line?: string; hidden?: boolean }
/** Boxes to mark when the pointer is dragged from `a` to `b` over text, like selecting text: whole lines in between. */
export function markRects(d: { spans: TextLine[]; ocr: { lines: TextLine[] } | null }, a: [number, number], b: [number, number]): [number, number, number, number][] {
  const lines: [number, number, number, number][] = [], by = new Map<string, number>()
  const src = d.spans.some((s) => !s.hidden) ? d.spans.filter((s) => !s.hidden) : d.ocr?.lines ?? d.spans
  for (const s of src) {
    const flat = s.dir && s.origin && s.size && s.dir[0] > 0.999 // line boxes of Thai fonts are tall: use the ink
    const r: [number, number, number, number] = flat ? [s.bbox[0], Math.max(s.bbox[1], s.origin![1] - s.size! * 0.95), s.bbox[2], Math.min(s.bbox[3], s.origin![1] + s.size! * 0.3)] : [...s.bbox]
    const i = s.line === undefined ? undefined : by.get(s.line)
    if (i === undefined) { if (s.line !== undefined) by.set(s.line, lines.length); lines.push(r) } else lines[i] = [Math.min(lines[i][0], r[0]), Math.min(lines[i][1], r[1]), Math.max(lines[i][2], r[2]), Math.max(lines[i][3], r[3])]
  }
  const [s, e] = a[1] <= b[1] ? [a, b] : [b, a]
  const mid = lines.filter((l) => l[3] > s[1] && l[1] < e[1] || (l[1] <= s[1] && l[3] >= e[1])).sort((p, q) => p[1] - q[1] || p[0] - q[0])
  if (!mid.length) return []
  const on = (l: number[], p: number[]) => p[1] >= l[1] && p[1] <= l[3], one = mid.some((l) => on(l, s) && on(l, e)), x0 = Math.min(s[0], e[0]), x1 = Math.max(s[0], e[0])
  return mid.map((l): [number, number, number, number] => one ? [Math.max(l[0], x0), l[1], Math.min(l[2], x1), l[3]] : [on(l, s) ? Math.max(l[0], s[0]) : l[0], l[1], on(l, e) ? Math.min(l[2], e[0]) : l[2], l[3]])
    .filter((l) => l[2] - l[0] > 1.5)
}

export function move<T>(list: T[], from: number, to: number): T[] {
  const out = [...list]
  out.splice(to, 0, ...out.splice(from, 1))
  return out
}

/** Which page is at the top of a scrolled view, and how far down it. `pages` are [top, height]. */
export function scrollSpot(pages: [number, number][], top: number): { index: number; part: number } {
  let i = pages.findIndex(([y, h]) => y + h > top)
  if (i < 0) i = pages.length - 1
  return { index: Math.max(i, 0), part: pages[i] ? (top - pages[i][0]) / pages[i][1] : 0 }
}
export const spotTop = (top: number, height: number, part: number) => top + height * part

export const clamp = (v: number, a: number, b: number) => Math.min(b, Math.max(a, v))
export const round = (v: number, d = 1) => Math.round(v * 10 ** d) / 10 ** d
