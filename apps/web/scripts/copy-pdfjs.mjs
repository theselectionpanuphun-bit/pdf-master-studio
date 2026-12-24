// PDF.js needs its CMaps, standard fonts and decoders served as plain files (fully offline).
import { cpSync, mkdirSync } from 'node:fs'
mkdirSync('public/pdfjs', { recursive: true })
for (const d of ['cmaps', 'standard_fonts', 'wasm', 'iccs']) cpSync(`node_modules/pdfjs-dist/${d}`, `public/pdfjs/${d}`, { recursive: true })
