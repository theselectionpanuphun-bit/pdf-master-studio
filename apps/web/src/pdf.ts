import * as pdfjs from 'pdfjs-dist/legacy/build/pdf.mjs'
import workerUrl from 'pdfjs-dist/legacy/build/pdf.worker.min.mjs?url'

pdfjs.GlobalWorkerOptions.workerSrc = workerUrl
export { pdfjs }
export type Pdf = pdfjs.PDFDocumentProxy

/** Streams the file with range requests, so large documents open without a full download. */
export const loadPdf = (rev: string) => pdfjs.getDocument({
  url: `/api/revisions/${rev}/file`, disableAutoFetch: true, rangeChunkSize: 262144,
  cMapUrl: '/pdfjs/cmaps/', cMapPacked: true, standardFontDataUrl: '/pdfjs/standard_fonts/', wasmUrl: '/pdfjs/wasm/', iccUrl: '/pdfjs/iccs/',
})
