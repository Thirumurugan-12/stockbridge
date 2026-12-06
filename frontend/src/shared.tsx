import { useEffect, useState } from 'react'
import { AlertTriangle, BookOpen, Check, ChevronRight, Download, ExternalLink, MessageCircle, RotateCcw, UserRound } from 'lucide-react'
import type { Checklist, Request, ReqEvent } from './api'
import { api, fmtTime, friendlyStatus, unitLabel } from './api'

export type Route = { page: 'phc' } | { page: 'warehouse' } | { page: 'receipt'; id: string | null }

export function parseRoute(path: string): Route {
  const m = path.match(/^\/receipt\/?([\w-]*)/)
  if (m) return { page: 'receipt', id: m[1] || null }
  if (path.startsWith('/warehouse')) return { page: 'warehouse' }
  return { page: 'phc' }
}

export function navigate(to: string) {
  const url = new URL(to, location.href)
  url.search = location.search // keep ?demo=1
  history.pushState(null, '', url)
  window.dispatchEvent(new PopStateEvent('popstate'))
}

export function TopBar({ route, who, onReset }: { route: Route; who: string; onReset: () => void }) {
  const tabs: Array<[string, string, string | null, boolean]> = [
    ['/phc', 'Pharmacy', 'மருந்தகம்', route.page === 'phc'],
    ['/warehouse', 'Warehouse', 'கிடங்கு', route.page === 'warehouse'],
    ['/receipt', 'Pickup slip', null, route.page === 'receipt'],
  ]
  return (
    <header className="topbar">
      <a className="brand" href="/phc" onClick={(e) => { e.preventDefault(); navigate('/phc') }}>
        <i className="brand-mark" aria-hidden="true">SB</i>StockBridge
      </a>
      <nav className="tabs" aria-label="Who is using StockBridge">
        {tabs.map(([href, label, sub, on]) => (
          <a key={href} href={href} aria-current={on ? 'page' : undefined}
             onClick={(e) => { e.preventDefault(); navigate(href) }}>
            {label}{sub && <span lang="ta"> · {sub}</span>}
          </a>
        ))}
      </nav>
      <div className="who">
        <span className="who-name"><UserRound size={15} aria-hidden="true" />{who}</span>
        <span className="tag" title="All inventory, PHCs and staff in this prototype are synthetic">Demo data</span>
        <button className="icon-btn" type="button" onClick={onReset} title="Start the demo over" aria-label="Start the demo over">
          <RotateCcw size={16} />
        </button>
      </div>
    </header>
  )
}

export function StatusChip({ req, role = 'phc' }: { req: Request; role?: 'phc' | 'wh' }) {
  const s = friendlyStatus(req, role)
  return <span className={`chip chip-${s.tone}`}>{s.label}</span>
}

/** Left-hand list of requests, grouped by heading. */
export function RequestList({ title, groups, selected, onSelect, role, empty, action }: {
  title: string
  groups: Array<{ heading?: string; items: Request[] }>
  selected: string | null | undefined
  onSelect: (id: string) => void
  role: 'phc' | 'wh'
  empty: string
  action?: React.ReactNode
}) {
  const total = groups.reduce((n, g) => n + g.items.length, 0)
  return (
    <nav className="rlist" aria-label={title}>
      <div className="rlist-head"><h2>{title}</h2>{action}</div>
      {total === 0 && <p className="muted rlist-empty">{empty}</p>}
      {groups.filter((g) => g.items.length).map((g, gi) => (
        <div key={g.heading ?? gi} className="rlist-group">
          {g.heading && <h3>{g.heading}</h3>}
          <ul>
            {g.items.map((r) => (
              <li key={r.id}>
                <button type="button" className="rcard" aria-current={r.id === selected ? 'true' : undefined} onClick={() => onSelect(r.id)}>
                  <strong>{role === 'wh' ? r.phc_name : r.id}</strong>
                  <span className="rcard-items">
                    {r.lines.length ? r.lines.slice(0, 3).map((l) => l.name.split(' ').slice(0, 2).join(' ').replace(/,$/, '')).join(', ') + (r.lines.length > 3 ? ` +${r.lines.length - 3}` : '') : 'No items yet'}
                    {' · '}{role === 'wh' ? r.id : r.slot ? r.slot.label : 'no slot yet'}
                  </span>
                  <StatusChip req={r} role={role} />
                </button>
              </li>
            ))}
          </ul>
        </div>
      ))}
    </nav>
  )
}

/** Indent rules from Gemini Enterprise with their source links. */
export function ChecklistCard({ itemCode, focus }: { itemCode: string | null; focus?: 'partial' }) {
  const [data, setData] = useState<Checklist | null>(null)
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => {
    if (!itemCode) { setData(null); return }
    let live = true
    setErr(null)
    api.checklist(itemCode).then((d) => live && setData(d)).catch((e) => live && setErr(e.message))
    return () => { live = false }
  }, [itemCode])

  const sources = data?.sources ?? []
  const ordered = focus === 'partial'
    ? [...sources].sort((a, b) => Number(/partial/i.test(b.title + b.text)) - Number(/partial/i.test(a.title + a.text)))
    : sources
  const fromEnterprise = sources.some((s) => s.source === 'gemini-enterprise')

  return (
    <section className="card" aria-labelledby="chk-h">
      <h3 id="chk-h">
        Rules for {data?.pack_desc ? 'this item' : 'items'}
        <small className={fromEnterprise ? 'src-badge ge' : 'src-badge'}>
          {fromEnterprise ? 'Gemini Enterprise' : data?.mode === 'enterprise' ? 'Enterprise unreachable · local SOP' : 'Local SOP corpus'}
        </small>
      </h3>
      {!itemCode && <p className="muted">Once you add an item, its issue unit and the SOP rules behind it appear here.</p>}
      {err && <p className="err" role="alert"><AlertTriangle size={14} /> Could not load rules: {err}</p>}
      {itemCode && !data && !err && <div className="skeleton" aria-label="Loading rules" />}
      {data && (
        <>
          <ul className="checks">
            {data.required.map((r) => (
              <li key={r}><span className="tick" aria-hidden="true"><Check size={12} strokeWidth={3} /></span>{r}</li>
            ))}
          </ul>
          <ol className="sources">
            {ordered.slice(0, 2).map((s) => (
              <li key={s.link + s.title}>
                <details>
                  <summary><ChevronRight size={14} aria-hidden="true" />{s.title}</summary>
                  <p>{s.text}</p>
                  <a href={s.link} target="_blank" rel="noreferrer"><BookOpen size={13} aria-hidden="true" />Open the source<ExternalLink size={12} aria-hidden="true" /></a>
                </details>
              </li>
            ))}
          </ol>
        </>
      )}
    </section>
  )
}

function describe(e: ReqEvent): React.ReactNode {
  const d = e.detail
  switch (e.kind) {
    case 'drafted': return 'Request started'
    case 'line_added': return <>Added {d.item}{d.quantity != null && <>, {d.quantity} {d.unit ? unitLabel(d.unit, d.quantity) : ''}</>} <Via v={d.via} /></>
    case 'corrected': {
      const ch = d.changes ?? {}
      const parts = Object.entries(ch).map(([k, [a, b]]: any) => (
        <span key={k}>{k} <s>{String(a ?? '—')}</s> {String(b)}</span>
      ))
      return <>Changed {d.item ?? ''} {parts} <Via v={d.via} /></>
    }
    case 'line_removed': return <>Removed {d.item_code}</>
    case 'slot_set': return 'Pickup slot chosen'
    case 'read_back': return 'Read back to the pharmacist'
    case 'confirmed': return <>Sent to warehouse by {e.actor} <Via v={d.via} /></>
    case 'acknowledged': return d.lines_total != null
      ? <>{e.actor} marked {d.lines_in_full} of {d.lines_total} items ready in full{d.lines_short ? <>, <b className="owe">{d.lines_short} short</b></> : null}</>
      : <>{e.actor} marked it ready</>
    case 'picked_up': return 'Collected by the PHC'
    case 'approved': return <>{e.actor}, Medical Officer, approved quantities above the ceiling</>
    case 'shared': return <>{d.channel === 'whatsapp' ? 'Shared on WhatsApp' : 'Record downloaded'}{d.audience ? <> with {d.audience}</> : null} by {e.actor}</>
    default: return e.kind
  }
}

function Via({ v }: { v?: string }) {
  return v ? <span className="via">{v === 'voice' ? 'by voice' : v === 'tap' ? 'by tap' : 'by hand'}</span> : null
}

export function Trail({ req }: { req: Request | null }) {
  return (
    <section className="card" aria-labelledby="trail-h">
      <h3 id="trail-h">History{req && <small>{req.id}</small>}</h3>
      {!req && <p className="muted">Every change, read-back and pickup is recorded here with who did it and when.</p>}
      {req && (
        <ol className="trail">
          {[...req.events].reverse().filter((e) => e.kind !== 'utterance').map((e) => (
            <li key={e.id} className={`ev ev-${e.kind}`}>
              <time dateTime={e.at}>{fmtTime(e.at)}</time>
              <span className="ev-dot" aria-hidden="true" />
              <span>{describe(e)}</span>
            </li>
          ))}
        </ol>
      )}
    </section>
  )
}

const STOPS: Array<{ name: string; kinds: string[]; idle: string }> = [
  { name: 'Spoke', kinds: ['drafted'], idle: 'say the items' },
  { name: 'Checked', kinds: ['read_back'], idle: 'hear it read back' },
  { name: 'Sent', kinds: ['confirmed'], idle: 'to the warehouse' },
  { name: 'Prepared', kinds: ['acknowledged'], idle: 'by the warehouse' },
  { name: 'Collect', kinds: ['picked_up'], idle: 'at pickup' },
]

function stepOf(req: Request | null): number {
  if (!req || req.status === 'draft') {
    if (!req || req.lines.length === 0) return 0
    return req.can_confirm || (req.read_back_current && req.needs_approval) ? 2 : 1
  }
  return req.status === 'confirmed' ? 3 : req.status === 'acknowledged' ? 4 : 5
}

const owedPhrase = (req: Request) =>
  req.lines.filter((l) => (l.qty_outstanding ?? 0) > 0)
    .map((l) => `${l.qty_outstanding} ${unitLabel(l.issue_unit, l.qty_outstanding)} of ${l.short.toLowerCase()}`)
    .join(', ')

type Next = { title: string; detail: React.ReactNode; tone: 'plain' | 'attn'; ta: string }

export function nextFor(req: Request | null, role: 'phc' | 'wh'): Next {
  if (!req) return role === 'phc'
    ? { title: 'Start a request', detail: 'Tap New, then say what you need in Tamil, English or another Indian language.', tone: 'plain', ta: 'புதிய கோரிக்கை' }
    : { title: 'Pick a request', detail: 'Choose one on the left to record what is ready for its pickup.', tone: 'plain', ta: 'கோரிக்கையைத் தேர்ந்தெடுக்கவும்' }
  const slot = req.slot?.label ?? 'the agreed slot'
  const short = req.line_counts.short ?? 0
  const total = req.lines.length
  const owed = <>Still owed: <b>{owedPhrase(req)}</b>.</>
  switch (req.status) {
    case 'draft': {
      if (role === 'wh') return { title: 'Not sent yet', detail: 'The pharmacist is still drafting this request.', tone: 'plain', ta: 'இன்னும் அனுப்பவில்லை' }
      if (total === 0) return { title: 'Say what you need', detail: <>Tap the mic and speak the item, quantity and unit, for example <b>“dressing pack, 12 packs”</b>.</>, tone: 'plain', ta: 'பேசவும்' }
      const bad = req.lines.find((l) => l.state.unit !== 'resolved' || l.state.quantity !== 'resolved')
      if (bad) {
        const name = bad.name.split(' ').slice(0, 3).join(' ')
        const unitWrong = bad.state.unit !== 'resolved' && bad.spoken_unit && bad.qty_requested != null
        return {
          title: `Check ${name}`,
          detail: unitWrong
            ? <>You said {bad.qty_requested} {unitLabel(bad.spoken_unit!, bad.qty_requested)}, but it is issued in <b>{unitLabel(bad.issue_unit, 2)}</b> ({bad.pack_desc}). Change the unit below, or say “{bad.qty_requested} {unitLabel(bad.issue_unit, bad.qty_requested)}”.</>
            : bad.state.unit_hint ?? bad.state.problems[0] ?? 'Say the quantity and unit again.',
          tone: 'attn', ta: 'சரிபார்க்கவும்',
        }
      }
      if (!req.slot_id) return { title: 'Choose a pickup slot', detail: 'Say a day and time, or pick one below.', tone: 'attn', ta: 'நேரத்தைத் தேர்ந்தெடுக்கவும்' }
      if (req.needs_approval) {
        const o = req.over_limit[0]
        return { title: 'Medical Officer approval needed', detail: <>{o.quantity} {unitLabel(o.unit, o.quantity)} of {o.item.split(' ').slice(0, 3).join(' ')} is above the ceiling of <b>{o.ceiling}</b>{req.over_limit.length > 1 ? ` (and ${req.over_limit.length - 1} more)` : ''}. Ask the Medical Officer to approve below, or lower it.</>, tone: 'attn', ta: 'மருத்துவ அலுவலர் ஒப்புதல்' }
      }
      if (!req.read_back_current) return { title: 'Hear it read back', detail: 'Ask StockBridge to read the request back, or tap Read it back, so you can check it before it goes.', tone: 'plain', ta: 'கேட்டு சரிபார்க்கவும்' }
      return { title: 'Ready to send', detail: <>Everything checks out. Send it to <b>{req.warehouse}</b>.</>, tone: 'plain', ta: 'அனுப்பத் தயார்' }
    }
    case 'confirmed':
      return role === 'phc'
        ? { title: 'Waiting for the warehouse', detail: <>They will mark what is ready for <b>{slot}</b>. Don't send the vehicle yet.</>, tone: 'plain', ta: 'காத்திருக்கவும்' }
        : { title: 'Mark what is ready', detail: <>{req.phc_name} collects <b>{slot}</b>. Enter what you can issue now; anything short stays on this request.</>, tone: 'plain', ta: 'தயார் செய்யவும்' }
    case 'acknowledged':
      if (short === 0) return role === 'phc'
        ? { title: 'Everything is ready', detail: <>Collect all {total} items from <b>{req.warehouse}</b>, {slot}.</>, tone: 'plain', ta: 'சேகரிக்கவும்' }
        : { title: 'Ready in full', detail: <>{req.phc_name} collects all {total} items, {slot}.</>, tone: 'plain', ta: 'முழுமையாகத் தயார்' }
      return role === 'phc'
        ? { title: `Collect ${total - short} of ${total} items in full`, detail: <>{owed} It stays on this request, so you don't need to ask again.</>, tone: 'attn', ta: 'சேகரிக்கவும்' }
        : { title: `${total - short} of ${total} items in full`, detail: <>{owed} Issue it on this request when stock arrives.</>, tone: 'attn', ta: 'பகுதி தயார்' }
    default:
      return { title: 'Collected', detail: short ? owed : `Closed at ${fmtTime(req.picked_up_at ?? null)}.`, tone: short ? 'attn' : 'plain', ta: 'சேகரிக்கப்பட்டது' }
  }
}

function stopNote(req: Request | null, i: number, at: number): string {
  if (i === at) return 'next stop'
  if (!req || i > at) return STOPS[i].idle
  const ev = [...req.events].reverse().find((e) => STOPS[i].kinds.includes(e.kind))
  if (!ev) return ''
  const who = i === 3 ? ` ${ev.actor}` : i === 0 && ev.detail?.via === 'voice' ? ' by voice' : ''
  return `${fmtTime(ev.at)}${who}`
}

/** The route board: where this request is on its trip, where it goes next, and what is still owed. */
export function NextStep({ req, role }: { req: Request | null; role: 'phc' | 'wh' }) {
  const at = stepOf(req)
  const n = nextFor(req, role)
  const sub = req ? (role === 'wh' ? `${req.phc_id} ${req.phc_name}` : req.warehouse) : 'StockBridge'
  const slotAt = req?.slot ? new Date(req.slot.starts_at) : null
  const day = slotAt ? slotAt.toLocaleDateString('en-IN', { weekday: 'short', timeZone: 'Asia/Kolkata' }) : null
  const date = slotAt ? slotAt.toLocaleDateString('en-IN', { day: '2-digit', month: 'short', timeZone: 'Asia/Kolkata' }) : null
  return (
    <section className={`board tone-${n.tone}`} aria-label="Where this request stands">
      <div className="brow">
        <span className="route" aria-label={req ? `Request ${req.id}` : undefined}>{req ? req.id.replace(/^\D+-?/, '') : 'SB'}</span>
        <div className="dest" aria-live="polite">
          <h1 id="req-h">{n.title}</h1>
          <span>{sub} · <span lang="ta">{n.ta}</span></span>
        </div>
        <div className="dep">
          <small>Pickup</small>
          {slotAt ? <><b>{day} {fmtTime(req!.slot!.starts_at)}</b><span>{date}</span></> : <><b className="dep-none">—</b><span>not chosen</span></>}
        </div>
      </div>
      <ol className="line" style={{ '--at': at } as React.CSSProperties}>
        {STOPS.map((s, i) => (
          <li key={s.name} className={`stop ${i < at ? 'done' : i === at ? 'next' : 'todo'}`} aria-current={i === at ? 'step' : undefined}>
            {s.name}<span>{stopNote(req, i, at)}</span>
          </li>
        ))}
        {at < STOPS.length && <li className="rider" aria-hidden="true"><i /></li>}
      </ol>
      <p className="say">{n.detail}</p>
    </section>
  )
}


/** Plain message for WhatsApp: what to collect, what is still owed, and the slip link. */
export function shareText(req: Request): string {
  const ready = req.lines.filter((l) => (l.qty_ready ?? 0) > 0).map((l) => `${l.short.toLowerCase()} ${l.qty_ready} ${unitLabel(l.issue_unit, l.qty_ready)}`)
  const owed = req.lines.filter((l) => (l.qty_outstanding ?? 0) > 0).map((l) => `${l.short.toLowerCase()} ${l.qty_outstanding} ${unitLabel(l.issue_unit, l.qty_outstanding)}`)
  const asked = req.lines.map((l) => `${l.short.toLowerCase()} ${l.qty_requested} ${unitLabel(l.issue_unit, l.qty_requested)}`)
  const out = [`StockBridge ${req.id} · ${req.phc_id} ${req.phc_name} ← ${req.warehouse}`, `Pickup: ${req.slot?.label ?? 'not set'}`]
  if (req.status === 'confirmed') out.push('Status: waiting for the warehouse. Please don\'t travel yet.', `Asked: ${asked.join('; ')}`)
  else if (req.status === 'picked_up') out.push('Status: collected.')
  else {
    out.push(`Collect now: ${ready.join('; ') || 'nothing yet'}`)
    if (owed.length) out.push(`Still owed (stays on this request): ${owed.join('; ')}`)
  }
  out.push(`Slip: ${location.origin}/receipt/${req.id}`)
  return out.join('\n')
}

export function ShareButtons({ req, audience, actor, size = 'lg' }: { req: Request; audience: string; actor: string; size?: 'lg' | 'md' }) {
  const wa = `https://wa.me/?text=${encodeURIComponent(shareText(req))}`
  return (
    <>
      <a className={`btn secondary${size === 'lg' ? ' lg' : ''}`} href={wa} target="_blank" rel="noreferrer"
         onClick={() => { api.shared(req.id, 'whatsapp', audience, actor).catch(() => {}) }}>
        <MessageCircle size={size === 'lg' ? 18 : 16} aria-hidden="true" />Send on WhatsApp
      </a>
      <a className={`btn ghost${size === 'lg' ? ' lg' : ''}`} href={`/api/requests/${req.id}/record.json`} download
         onClick={() => { api.shared(req.id, 'download', '', actor).catch(() => {}) }}>
        <Download size={size === 'lg' ? 18 : 16} aria-hidden="true" />Download record
      </a>
    </>
  )
}
