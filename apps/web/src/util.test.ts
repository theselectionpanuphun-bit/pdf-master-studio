import { describe, expect, it, test } from 'vitest'
import { fmtPages, parsePages, visibleRange, markRects, move, scrollSpot, spotTop } from './util'

test('parsePages', () => {
  expect(parsePages('1-3, 5,5', 9)).toEqual([1, 2, 3, 5])
  for (const bad of ['', '0', '3-1', '1-99', 'a', '1,,x']) expect(parsePages(bad, 9)).toBeNull()
})
test('fmtPages round-trips', () => {
  expect(fmtPages([5, 1, 2, 3])).toBe('1-3, 5')
  expect(parsePages(fmtPages([1, 2, 4, 7, 8]), 9)).toEqual([1, 2, 4, 7, 8])
})
test('move', () => { expect(move([1, 2, 3, 4], 0, 2)).toEqual([2, 3, 1, 4]); expect(move([1, 2, 3], 2, 0)).toEqual([3, 1, 2]); expect(move([1], 0, 0)).toEqual([1]) })
test('scrollSpot', () => {
  const p: [number, number][] = [[10, 100], [120, 200]]
  expect(scrollSpot(p, 60)).toEqual({ index: 0, part: 0.5 }); expect(scrollSpot(p, 220)).toEqual({ index: 1, part: 0.5 }); expect(spotTop(120, 200, 0.5)).toBe(220)
  expect(scrollSpot(p, 999).index).toBe(1); expect(scrollSpot([], 5)).toEqual({ index: 0, part: 0 })
})
test('visibleRange', () => {
  const h = Array(1000).fill(100), t = h.map((_, i) => i * 110)
  expect(visibleRange(t, h, 0, 300)).toEqual([0, 2])
  expect(visibleRange(t, h, 55000, 200)).toEqual([500, 501])
  expect(visibleRange(t, h, 1e9, 200)[0]).toBe(999)
})

describe('markRects', () => {
  const sp = (line: string, x0: number, y: number, x1: number) => ({ line, hidden: false, bbox: [x0, y, x1, y + 20] as [number, number, number, number], dir: [1, 0] as [number, number], origin: [x0, y + 15] as [number, number], size: 12 })
  const d = { ocr: null, spans: [sp('a', 10, 100, 60), sp('a', 60, 100, 200), sp('b', 10, 130, 200), sp('c', 10, 160, 200)] }
  it('clips one line to the drag', () => { const r = markRects(d, [30, 112], [90, 113]); expect(r).toHaveLength(1); expect([r[0][0], r[0][2]]).toEqual([30, 90]) })
  it('works backwards', () => { expect(markRects(d, [90, 113], [30, 112])[0][0]).toBe(30) })
  it('takes whole lines in between', () => { const r = markRects(d, [50, 112], [70, 172]); expect(r.map((x) => [x[0], x[2]])).toEqual([[50, 200], [10, 200], [10, 70]]) })
  it('finds nothing in the margin', () => { expect(markRects(d, [10, 300], [90, 320])).toEqual([]) })
  it('uses OCR lines on scans', () => { expect(markRects({ spans: [], ocr: { lines: [{ bbox: [10, 50, 100, 70] }] } }, [20, 60], [80, 61])).toEqual([[20, 50, 80, 70]]) })
})
