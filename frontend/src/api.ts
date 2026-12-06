import { useEffect, useRef } from 'react'

export type FieldState = 'resolved' | 'unclear' | 'missing'

export interface Line {
  request_id: string
  item_code: string
  name: string
  name_ta: string
  short: string
  issue_unit: string
  pack_desc: string
  rack: string
  category: string
  on_hand: number
  qty_requested: number | null
  spoken_unit: string | null
  qty_ready: number | null
  qty_outstanding: number | null
  state: { item: FieldState; quantity: FieldState; unit: FieldState; problems: string[]; unit_hint: string | null }
}

export interface ReqEvent {
  id: number
  at: string
  actor: string
  kind: string
  detail: Record<string, any>
}

export interface Slot {
  id: string
  label: string
  label_ta: string
  starts_at: string
  capacity_units: number
  load_units?: number
}

export type Status = 'draft' | 'confirmed' | 'acknowledged' | 'picked_up'

export interface Request {
  id: string
  phc_id: string
  phc_name: string
  warehouse: string
  status: Status
  version: number
  read_back_version: number | null
  slot_id: string | null
  slot: Slot | null
  created_at: string
  confirmed_by: string | null
  confirmed_at: string | null
  ack_by: string | null
  ack_at: string | null
  picked_up_at?: string | null
  lines: Line[]
  events: ReqEvent[]
  unclear: string[]
  read_back_current: boolean
  can_confirm: boolean
  over_limit: Array<{ item_code: string; item: string; quantity: number; ceiling: number; unit: string }>
  needs_approval: boolean
  approval: { by: string; at: string; current: boolean } | null
  totals: { requested: number; ready: number | null; outstanding: number | null }
  line_counts: { total: number; in_full: number | null; short: number | null }
}

export interface Source {
  title: string
  text: string
  link: string
  source: 'gemini-enterprise' | 'local' | 'local-fallback'
}

export interface Checklist {
  item_code: string
  required: string[]
  issue_unit: string
  pack_desc: string
  sources: Source[]
  mode: 'enterprise' | 'local'
}

export interface Health {
  live: { available: boolean; backend: string | null; model: string }
  enterprise: { mode: 'enterprise' | 'local'; engine: string | null }
}

export interface Brief {
  facts: {
    to_prepare: Array<{ id: string; phc: string; slot: string | null }>
    ready_waiting: Array<{ id: string; phc: string }>
    owed: Array<{ request_id: string; phc: string; item: string; owed: number; unit: string; status: Status }>
    stock_short: Array<{ item_code: string; item: string; unit: string; on_hand: number; asked: number; gap: number; requests: string[] }>
  }
  text: { en: string; ta: string }
  source: 'gemini' | 'template'
  model: string | null
  at: string
}

export class ApiError extends Error {}

async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(path, {
    method,
    headers: body ? { 'Content-Type': 'application/json' } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  })
  if (!res.ok) {
    let msg = `${res.status} ${res.statusText}`
    try {
      msg = (await res.json()).detail ?? msg
    } catch {
      /* not json */
    }
    throw new ApiError(msg)
  }
  return res.json()
}

export const api = {
  health: () => call<Health>('GET', '/api/health'),
  slots: () => call<Slot[]>('GET', '/api/slots'),
  items: (q: string) => call<Array<{ code: string; name: string; name_ta: string; issue_unit: string; pack_desc: string }>>('GET', `/api/items?q=${encodeURIComponent(q)}`),
  list: (status?: string) => call<Request[]>('GET', `/api/requests${status ? `?status=${status}` : ''}`),
  get: (id: string) => call<Request>('GET', `/api/requests/${id}`),
  create: () => call<Request>('POST', '/api/requests'),
  setLine: (id: string, code: string, quantity: number | null, unit: string | null) =>
    call<Request>('PUT', `/api/requests/${id}/lines/${code}`, { quantity, unit }),
  removeLine: (id: string, code: string) => call<Request>('DELETE', `/api/requests/${id}/lines/${code}`),
  setSlot: (id: string, slot_id: string) => call<Request>('PUT', `/api/requests/${id}/slot`, { slot_id }),
  readBack: (id: string) => call<{ ok: boolean; say: string; request: Request }>('POST', `/api/requests/${id}/read-back`),
  confirm: (id: string) => call<Request>('POST', `/api/requests/${id}/confirm`),
  ack: (id: string, ready: Record<string, number>) => call<Request>('POST', `/api/requests/${id}/ack`, { ready }),
  pickedUp: (id: string) => call<Request>('POST', `/api/requests/${id}/picked-up`),
  approve: (id: string, note = '') => call<Request>('POST', `/api/requests/${id}/approve`, { note }),
  shared: (id: string, channel: 'whatsapp' | 'download', audience: string, actor: string) =>
    call<Request>('POST', `/api/requests/${id}/shared`, { channel, audience, actor }),
  brief: () => call<Brief>('GET', '/api/brief'),
  checklist: (code: string) => call<Checklist>('GET', `/api/checklist/${code}`),
  reset: () => call<{ ok: boolean }>('POST', '/api/reset'),
}

/** Subscribe to live request updates from either role. */
export function useLiveUpdates(onRequest: (r: Request) => void, onReset?: () => void) {
  const cb = useRef(onRequest)
  const rb = useRef(onReset)
  cb.current = onRequest
  rb.current = onReset
  useEffect(() => {
    const es = new EventSource('/api/events')
    es.addEventListener('update', (e) => {
      const msg = JSON.parse((e as MessageEvent).data)
      if (msg.kind === 'request') cb.current(msg.payload)
      if (msg.kind === 'reset') rb.current?.()
    })
    return () => es.close()
  }, [])
}

export const fmtTime = (iso: string | null) =>
  iso ? new Date(iso).toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit', hour12: false, timeZone: 'Asia/Kolkata' }) : '—'

export const unitLabel = (unit: string, n: number | null) => (n === 1 ? unit : `${unit}s`)

/** Board-facing state of a request. */
export function boardStatus(r: Request): { label: string; tone: 'steel' | 'white' | 'amber' | 'red' } {
  if (r.status === 'draft') return r.unclear.length ? { label: 'UNCLEAR', tone: 'amber' } : { label: 'DRAFT', tone: 'steel' }
  if (r.status === 'confirmed') return { label: 'NEW', tone: 'steel' }
  if (r.status === 'picked_up') return { label: 'CLOSED', tone: 'steel' }
  return (r.line_counts.short ?? 0) > 0 ? { label: 'PARTIAL', tone: 'amber' } : { label: 'READY', tone: 'white' }
}

export function slotCode(r: Request) {
  if (!r.slot) return ''
  const d = new Date(r.slot.starts_at)
  const day = d.toLocaleDateString('en-IN', { weekday: 'short', timeZone: 'Asia/Kolkata' }).toUpperCase()
  return `${day} ${fmtTime(r.slot.starts_at)}`
}

export type Tone = 'grey' | 'amber' | 'blue' | 'green'

/** Plain-language status for people, used on chips and lists. */
export function friendlyStatus(r: Request, role: 'phc' | 'wh' = 'phc'): { label: string; tone: Tone } {
  if (r.status === 'draft') return r.unclear.length ? { label: 'Needs a fix', tone: 'amber' } : { label: 'Draft · not sent', tone: 'grey' }
  if (r.status === 'confirmed') return role === 'phc' ? { label: 'Waiting for warehouse', tone: 'blue' } : { label: 'New · to prepare', tone: 'blue' }
  if (r.status === 'picked_up') return { label: 'Collected', tone: 'grey' }
  return (r.line_counts.short ?? 0) > 0 ? { label: 'Ready · some items short', tone: 'amber' } : { label: 'Ready to collect', tone: 'green' }
}

export function slotDay(r: Request) {
  if (!r.slot) return 'No pickup slot yet'
  return r.slot.label
}
