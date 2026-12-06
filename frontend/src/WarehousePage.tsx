import { useCallback, useEffect, useState } from 'react'
import { AlertTriangle, Check, Download, MapPin, Minus, Plus, Printer, Sparkles, Volume2 } from 'lucide-react'
import type { Brief, Line, Request } from './api'
import { api, fmtTime, unitLabel, useLiveUpdates } from './api'
import { ChecklistCard, NextStep, RequestList, ShareButtons, Trail, navigate } from './shared'

const QUEUE = 'confirmed,acknowledged'

export function WarehousePage() {
  const [queue, setQueue] = useState<Request[]>([])
  const [sel, setSel] = useState<string | null>(null)
  const [loaded, setLoaded] = useState(false)

  const load = useCallback(async () => {
    const q = await api.list(QUEUE)
    q.sort((a, b) => (a.slot?.starts_at ?? '').localeCompare(b.slot?.starts_at ?? '') || a.id.localeCompare(b.id))
    setQueue(q)
    setLoaded(true)
    setSel((cur) => (cur && q.some((r) => r.id === cur) ? cur : (q.find((r) => r.status === 'confirmed') ?? q[0])?.id ?? null))
  }, [])

  useEffect(() => { load() }, [load])

  useLiveUpdates((r) => {
    if (!QUEUE.split(',').includes(r.status)) {
      setQueue((xs) => xs.filter((x) => x.id !== r.id))
      return
    }
    setQueue((xs) => {
      const next = xs.some((x) => x.id === r.id) ? xs.map((x) => (x.id === r.id ? r : x)) : [...xs, r]
      return next.sort((a, b) => (a.slot?.starts_at ?? '').localeCompare(b.slot?.starts_at ?? '') || a.id.localeCompare(b.id))
    })
    setSel((cur) => cur ?? r.id)
  }, load)

  const req = queue.find((r) => r.id === sel) ?? null
  const todo = queue.filter((r) => r.status === 'confirmed')
  const ready = queue.filter((r) => r.status === 'acknowledged')

  return (
    <main className="layout layout-3" id="work">
      <RequestList
        title="Pickups"
        role="wh"
        groups={[{ heading: `To prepare (${todo.length})`, items: todo }, { heading: `Ready, waiting for pickup (${ready.length})`, items: ready }]}
        selected={sel}
        onSelect={setSel}
        empty={loaded ? 'Nothing to prepare. New requests appear here the moment a pharmacist sends one.' : 'Loading…'}
      />
      <section className="main-col" aria-labelledby="req-h">
        <NextStep req={req} role="wh" />
        {req ? <PrepareForm key={`${req.id}-${req.status}`} req={req} /> : (
          <div className="empty card">
            <h2>No pickup selected</h2>
            <p>Choose a request on the left to mark what is ready.</p>
          </div>
        )}
      </section>
      <aside className="side-col">
        <BriefCard queue={queue} onOpen={setSel} />
        <ReadBackCard req={req} />
        {req && <ChecklistCard itemCode={req.lines[0]?.item_code ?? null} focus="partial" />}
        <Trail req={req} />
      </aside>
    </main>
  )
}

function PrepareForm({ req }: { req: Request }) {
  const acked = req.status === 'acknowledged'
  const [ready, setReady] = useState<Record<string, number>>(() =>
    Object.fromEntries(req.lines.map((l) => [l.item_code, l.qty_ready ?? Math.min(l.qty_requested ?? 0, l.on_hand)])))
  const [error, setError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)

  const max = (l: Line) => Math.min(l.qty_requested ?? 0, l.on_hand)
  const invalid = req.lines.find((l) => {
    const v = ready[l.item_code]
    return !Number.isFinite(v) || v < 0 || v > max(l)
  })
  const shortLines = req.lines.filter((l) => (l.qty_requested ?? 0) - (ready[l.item_code] ?? 0) > 0)
  const full = req.lines.length - shortLines.length

  const submit = async () => {
    setSaving(true)
    setError(null)
    try {
      await api.ack(req.id, ready)
    } catch (e: any) {
      setError(e.message)
    } finally {
      setSaving(false)
    }
  }

  return (
    <>

      <section className="card" aria-labelledby="prep-h">
        <div className="card-head">
          <h2 id="prep-h">{acked ? 'What you marked ready' : 'How many can you give now?'}</h2>
          <span className="muted">Sent by {req.confirmed_by} at {fmtTime(req.confirmed_at)}</span>
        </div>
        <ul className="items">
          {req.lines.map((l) => {
            const asked = l.qty_requested ?? 0
            const v = acked ? (l.qty_ready ?? 0) : ready[l.item_code]
            const owed = asked - (Number.isFinite(v) ? v : 0)
            const bad = !acked && (!Number.isFinite(v) || v < 0 || v > max(l))
            const low = l.on_hand < asked
            return (
              <li key={l.item_code} className="item item-wh">
                <div className="item-name">
                  <strong>{l.name}</strong>
                  <small>{l.pack_desc} · {l.item_code}</small>
                  <span className="facts">
                    <span className="fact"><MapPin size={13} aria-hidden="true" />Rack {l.rack}</span>
                    <span className={`fact${low ? ' fact-warn' : ''}`}>{l.on_hand} in stock{low ? ' · not enough' : ''}</span>
                  </span>
                </div>
                <div className="item-ask">
                  <span className="muted">Asked</span>
                  <span className="qty-big">{asked} <small>{unitLabel(l.issue_unit, asked)}</small></span>
                </div>
                <div className="item-ready">
                  <span className="muted">{acked ? 'Ready' : 'Ready now'}</span>
                  {acked ? <span className="qty-big">{v}</span> : (
                    <div className="ready-ctl">
                      <div className={`stepper${bad ? ' bad' : owed > 0 ? ' short' : ''}`}>
                        <button type="button" aria-label={`One less ${l.name}`} onClick={() => setReady((r) => ({ ...r, [l.item_code]: Math.max(0, (r[l.item_code] || 0) - 1) }))}><Minus size={15} /></button>
                        <input type="number" min={0} max={max(l)} inputMode="numeric" aria-invalid={bad}
                               aria-label={`Ready now, ${l.name}`} value={Number.isFinite(v) ? v : ''}
                               onChange={(e) => setReady((r) => ({ ...r, [l.item_code]: e.target.valueAsNumber }))} />
                        <button type="button" aria-label={`One more ${l.name}`} onClick={() => setReady((r) => ({ ...r, [l.item_code]: Math.min(max(l), (r[l.item_code] || 0) + 1) }))}><Plus size={15} /></button>
                      </div>
                      {v !== max(l) && <button type="button" className="link-btn" onClick={() => setReady((r) => ({ ...r, [l.item_code]: max(l) }))}>Max {max(l)}</button>}
                    </div>
                  )}
                </div>
                <p className={`item-owed ${owed > 0 ? 'owe-text' : 'ok-text'}`}>
                  {owed > 0 ? <><b>{owed} {unitLabel(l.issue_unit, owed)} still owed</b>. They stay on this request.</> : <><Check size={14} aria-hidden="true" /> In full</>}
                </p>
              </li>
            )
          })}
        </ul>
      </section>

      {error && <p className="err" role="alert"><AlertTriangle size={15} />{error}</p>}

      {!acked ? (
        <div className="actionbar">
          <button className="btn primary lg" type="button" disabled={!!invalid || saving} onClick={submit}>
            <Check size={18} />{shortLines.length ? `Mark ready: ${full} of ${req.lines.length} in full` : 'Mark everything ready'}
          </button>
          <span className="note">
            {invalid ? `Check ${invalid.name}: enter 0 to ${max(invalid)}.`
              : shortLines.length ? `${req.phc_name} will see what's short straight away.`
              : `${req.phc_name} will see it's ready straight away.`}
          </span>
        </div>
      ) : (
        <div className="actionbar"><p className="done-note"><Check size={16} aria-hidden="true" />Marked ready by {req.ack_by} at {fmtTime(req.ack_at)}. {req.phc_name} can see this now.</p>
          <a className="btn secondary lg" href={`/receipt/${req.id}`} onClick={(e) => { e.preventDefault(); navigate(`/receipt/${req.id}`) }}><Printer size={18} />Pickup slip</a>
          <ShareButtons req={req} audience={`${req.phc_name} PHC`} actor="R. Murugan" />
        </div>
      )}
    </>
  )
}

function ReadBackCard({ req }: { req: Request | null }) {
  const rb = req ? [...req.events].reverse().find((e) => e.kind === 'read_back') : undefined
  const corrections = req?.events.filter((e) => e.kind === 'corrected') ?? []
  if (!req) return null
  return (
    <section className="card" aria-labelledby="rb-h">
      <h3 id="rb-h">What the pharmacist confirmed</h3>
      {rb ? (
        <blockquote className="quote"><Volume2 size={15} aria-hidden="true" /><p>{rb.detail.text}</p></blockquote>
      ) : <p className="muted">Sent without a voice read-back.</p>}
      <p className="muted small">
        Sent at {fmtTime(req.confirmed_at)} by {req.confirmed_by}
        {corrections.length > 0 && <>, after {corrections.length} correction{corrections.length > 1 ? 's' : ''}</>}
      </p>
    </section>
  )
}

/** Gemini's morning brief over the live queue, with the shortfall alerts it is built from. */
function BriefCard({ queue, onOpen }: { queue: Request[]; onOpen: (id: string) => void }) {
  const [b, setB] = useState<Brief | null>(null)
  const [err, setErr] = useState(false)
  const sig = queue.map((r) => `${r.id}:${r.status}`).join(',')
  useEffect(() => {
    let live = true
    const t = setTimeout(() => api.brief().then((x) => { if (live) { setB(x); setErr(false) } }).catch(() => live && setErr(true)), 400)
    return () => { live = false; clearTimeout(t) }
  }, [sig])
  const alerts = b ? [
    ...b.facts.stock_short.map((s) => ({ key: `s-${s.item_code}`, id: s.requests[0], text: <><b>{s.item.split(' ').slice(0, 3).join(' ')}</b>: {s.asked} asked, {s.on_hand} in stock</> })),
    ...b.facts.owed.slice(0, 3).map((o) => ({ key: `o-${o.request_id}-${o.item}`, id: o.request_id, text: <><b>{o.owed} {unitLabel(o.unit, o.owed)}</b> {o.item.split(' ').slice(0, 3).join(' ')} owed to {o.phc}</> })),
  ] : []
  return (
    <section className="card brief" aria-labelledby="brief-h">
      <h3 id="brief-h">Today's brief
        <small className={b?.source === 'gemini' ? 'src-badge ge' : 'src-badge'}>{b?.source === 'gemini' ? <><Sparkles size={11} aria-hidden="true" />Gemini</> : 'From the queue'}</small>
      </h3>
      {!b && !err && <div className="skeleton" aria-label="Loading the brief" />}
      {err && !b && <p className="muted">The brief could not load. The queue on the left is up to date.</p>}
      {b && (
        <>
          <p className="brief-en">{b.text.en}</p>
          <p className="brief-ta" lang="ta">{b.text.ta}</p>
          {alerts.length > 0 && (
            <ul className="alerts" aria-label="Shortfall alerts">
              {alerts.map((a) => (
                <li key={a.key}><AlertTriangle size={14} aria-hidden="true" /><button type="button" className="link-btn" onClick={() => onOpen(a.id)}>{a.text}</button></li>
              ))}
            </ul>
          )}
          <a className="brief-dl" href="/api/audit.csv" download><Download size={13} aria-hidden="true" />Audit log (CSV)</a>
        </>
      )}
    </section>
  )
}
