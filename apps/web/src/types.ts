export type PageGeom = { n: number; w: number; h: number; rotation: number }
export type DocState = {
  id: string; name: string; project_id: string | null; was_encrypted: boolean
  revision: { id: string; number: number; title: string }
  can_undo: boolean; can_redo: boolean; file_size: number; job_id: string | null; save_path: string | null; updated_at: string; pages: PageGeom[]
}
export type DocItem = { id: string; name: string; size: number; pages: number; project_id: string | null; revision_id: string; updated_at: string }
export type BBox = [number, number, number, number]
export type Span = { id: string; text: string; bbox: BBox; origin: [number, number]; dir: [number, number]; font: string; size: number; color: string; bold: boolean; italic: boolean; hidden: boolean; line: string }
export type Style = {
  family: string; size: number; color: string; bold: boolean; italic: boolean; underline: boolean; align: 'left' | 'center' | 'right'
  line_spacing: number; letter_spacing: number; background: string | null; border_color: string | null; border_width: number; padding: number; opacity: number
}
export type Box = { x: number; y: number; w: number; h: number; rotation: number }
export type Obj = { id: string; type: 'text' | 'image'; group: string; box: Box; z: number; text?: string; style?: Style; opacity?: number; crop?: number[] }
export type OcrLine = { id: number; block: number; text: string; bbox: BBox; conf: number; corrected: boolean }
export type Ocr = { confidence: number; langs: string; lines: OcrLine[]; tables: { bbox: BBox; rows: string[][] }[] }
export type PageDetail = { number: number; width: number; height: number; size_name: string; has_text: boolean; is_scanned: boolean; spans: Span[]; objects: Obj[]; ocr: Ocr | null; annots: Annot[]; fields: Field[] }
export type Annot = { id: number; type: string; bbox: BBox; text: string; author: string; color: string }
export type Field = { name: string; label: string; type: 'text' | 'check' | 'radio' | 'combo' | 'list' | 'signature'; bbox: BBox; readonly: boolean; required: boolean; value?: string; multiline?: boolean; max_len?: number; secret?: boolean; options?: { value: string; label: string }[]; editable?: boolean; on?: string; checked?: boolean }
export type Mark = { kind: 'select' | 'highlight' | 'underline' | 'strikeout' | 'ink' | 'note' | 'rect' | 'ellipse' | 'line' | 'arrow'; color: string; width: number; opacity: number; fill: boolean }
export type Redaction = { page: number; x: number; y: number; w: number; h: number; kind?: string; text?: string; sure?: boolean }
export type Cert = { name: string; issuer: string; self_signed: boolean; valid_from: string; valid_to: string }
export type Signature = { field: string; name: string; issuer: string; self_signed: boolean; time: string | null; intact: boolean; whole_file: boolean; changed_after?: boolean; trusted: boolean; reason: string; location: string; valid_to: string | null }
export type Job = {
  id: string; kind: string; title: string; status: 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled'; progress: number; error: string
  warnings: string[]; result: Record<string, any>; document_id: string | null; batch_id: string | null; created_at: string
}
export type Picture = { id: string; name: string; size: number; width: number; height: number; frames: number }
export type DiffSide = { text: string; rects: { page: number; bbox: BBox }[]; at: [number, number] }
export type Difference = { kind: 'changed' | 'added' | 'deleted'; a: DiffSide; b: DiffSide }
export type CompareSide = { document_id: string; revision_id: string; name: string; number: number; title: string; current: boolean }
export type CompareResult = { differences: Difference[]; total: number; counts: Record<Difference['kind'], number>; same: number; words: [number, number]; unread: { a: number[]; b: number[] }; pages: { a: [number, number][]; b: [number, number][] }; a: CompareSide; b: CompareSide }
export type Me = { id: string; email: string; name: string; role: string; used_bytes: number; quota_bytes: number | null }
export type Config = { signed_in: boolean; mode: 'web' | 'desktop'; allow_registration: boolean; max_upload_mb: number; ocr: { available: boolean; languages: string[] } }
export type FontInfo = { family: string; thai: boolean; embeddable: boolean; bold: boolean; italic: boolean }
export type Preset = { id: string; name: string; builtin: boolean; style: Style }
export type Tool = 'select' | 'text' | 'addText' | 'crop' | 'perspective' | 'ocr' | 'hand' | 'annot' | 'redact' | 'form' | 'sign'
export type Panel = 'text' | 'image' | 'pages' | 'crop' | 'scan' | 'ocr' | 'annot' | 'redact' | 'form' | 'sign'
