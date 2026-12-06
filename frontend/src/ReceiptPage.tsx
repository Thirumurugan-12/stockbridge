import { useCallback, useEffect, useState } from 'react'
import { Printer, Truck } from 'lucide-react'
import type { Request } from './api'
import { api, fmtTime, unitLabel, useLiveUpdates } from './api'
import { ShareButtons, StatusChip, Trail, navigate } from './shared'

export function ReceiptPage({ id }: { id: string | null }) {
  const [req, setReq] = useState<Request | null>(null)
  const [all, setAll] = useState<Request[]>([])
  const [missing, setMissing] = useState(false)

  const load = useCallback(async () => {
    const list = await api.list('confirmed,acknowledged,picked_up')
    setAll(list)
    const target = id ?? list.find((r) => r.phc_id === 'PHC-014')?.id ?? list[0]?.id
    if (!target) { setReq(null); return }
    try {
      setReq(await api.get(target))
      setMissing(false)
    } catch {
      setMissing(true)
    }
  }, [id])

  useEffect(() => { load() }, [load])
  useLiveUpdates((r) => setReq((cur) => (cur?.id === r.id ? r : cur)), load)

  if (missing) return <main className="layout-narrow" id="work"><div className="empty card"><h1>No pickup slip for {id}</h1><p>The demo may have been reset. Pick another below.</p></div></main>
  if (!req) return <main className="layout-narrow" id="work"><div className="empty card"><h1>No pickup slips yet</h1><p>A slip appears once a pharmacist sends a request.</p></div></main>

  const short = req.line_counts.short ?? 0
  const verdict = req.status === 'confirmed' ? 'Not prepared yet. Please don\'t travel until the warehouse marks it ready.'
    : req.status === 'picked_up' ? `Collected${short ? `. ${short} item${short > 1 ? 's' : ''} still owed on this request.` : '.'}`
    : short ? 'Collect what is ready. The balance stays on this request.' : 'Everything is ready. Collect it all.'

  return (
    <main className="layout layout-2" id="work">
      <section className="main-col">
        <article className="card slip" aria-labelledby="slip-h">
          <header className="slip-head">
            <h1 id="slip-h"><span className="route">{req.id.replace(/^\D+-?/, '')}</span>Pickup slip <span className="muted">{req.id}</span></h1>
            <StatusChip req={req} />
          </header>
          <dl className="slip-facts">
            <div><dt>From</dt><dd>{req.warehouse}</dd></div>
            <div><dt>For</dt><dd>{req.phc_id} {req.phc_name}</dd></div>
            <div><dt>Pickup</dt><dd>{req.slot?.label ?? 'Not set'}</dd></div>
          </dl>
          <p className={`slip-verdict${short ? ' warn' : ''}`}>{verdict}</p>
          <table className="slip-table">
            <thead><tr><th>Item</th><th>Rack</th><th className="num">Collect now</th><th className="num">Still owed</th></tr></thead>
            <tbody>
              {req.lines.map((l) => (
                <tr key={l.item_code}>
                  <td><strong>{l.name}</strong><small>{l.pack_desc} · {l.item_code}</small></td>
                  <td>{l.rack}</td>
                  <td className="num"><strong>{l.qty_ready ?? '–'}</strong> {l.qty_ready != null && <small>{unitLabel(l.issue_unit, l.qty_ready)}</small>}</td>
                  <td className={`num${l.qty_outstanding ? ' owe-text' : ''}`}>
                    {l.qty_outstanding ? <b>{l.qty_outstanding} {unitLabel(l.issue_unit, l.qty_outstanding)}</b> : l.qty_outstanding === 0 ? 'None' : 'Waiting'}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="slip-sign">
            <div><span className="muted">Sent by pharmacist</span><b>{req.confirmed_by ?? '—'}</b><small>{fmtTime(req.confirmed_at)}</small></div>
            <div><span className="muted">Prepared by warehouse</span><b>{req.ack_by ?? 'Not yet'}</b><small>{req.ack_at ? fmtTime(req.ack_at) : ''}</small></div>
            <div><span className="muted">Collected</span><b>{req.status === 'picked_up' ? 'Yes' : '—'}</b><small /></div>
          </div>
          <div className="slip-actions">
            <button className="btn secondary" type="button" onClick={() => window.print()}><Printer size={16} />Print slip</button>
            <ShareButtons req={req} audience="driver" actor="S. Kavitha" size="md" />
          </div>
        </article>
        {all.length > 1 && (
          <nav className="other" aria-label="Other pickup slips">
            <h2>Other slips</h2>
            <div>
              {all.filter((r) => r.id !== req.id).slice(0, 6).map((r) => (
                <a key={r.id} href={`/receipt/${r.id}`} onClick={(e) => { e.preventDefault(); navigate(`/receipt/${r.id}`) }}>
                  <Truck size={14} aria-hidden="true" />{r.id} · {r.phc_name}
                </a>
              ))}
            </div>
          </nav>
        )}
      </section>
      <aside className="side-col"><Trail req={req} /></aside>
    </main>
  )
}
