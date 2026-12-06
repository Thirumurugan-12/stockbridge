import { useCallback, useEffect, useRef, useState } from 'react'
import { AlertTriangle, Check, ChevronDown, ShieldCheck, Loader2, Mic, MessageSquareText, Minus, Play, Plus, Printer, Search, Send, Square, Truck, Volume2, X } from 'lucide-react'
import type { Health, Line, Request, Slot } from './api'
import { api, fmtTime, unitLabel, useLiveUpdates } from './api'
import { Mic as MicCapture, Player, speak } from './audio'
import { ChecklistCard, NextStep, RequestList, ShareButtons, Trail, navigate } from './shared'

type Turn = { role: 'user' | 'agent'; text: string; done: boolean }
type VoiceState = 'idle' | 'connecting' | 'listening' | 'playing' | 'done' | 'error'

const PHC_ID = 'PHC-014'
const KEY = 'stockbridge.current'

export function PhcPage({ health, demo }: { health: Health | null; demo: boolean }) {
  const [mine, setMine] = useState<Request[]>([])
  const [req, setReq] = useState<Request | null>(null)
  const [slots, setSlots] = useState<Slot[]>([])
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(async () => {
    const all = (await api.list()).filter((r) => r.phc_id === PHC_ID)
    setMine(all)
    const saved = localStorage.getItem(KEY)
    const keep = all.find((r) => r.id === saved) ?? all.find((r) => r.status === 'draft') ?? all[0]
    setReq(keep ?? null)
  }, [])

  useEffect(() => { load(); api.slots().then(setSlots) }, [load])
  useEffect(() => { if (req) localStorage.setItem(KEY, req.id) }, [req?.id])

  useLiveUpdates((r) => {
    if (r.phc_id !== PHC_ID) return
    setMine((xs) => (xs.some((x) => x.id === r.id) ? xs.map((x) => (x.id === r.id ? r : x)) : [r, ...xs]))
    setReq((cur) => (cur?.id === r.id ? r : cur))
  }, load)

  const run = async (p: Promise<Request>) => {
    setError(null)
    try {
      const r = await p
      setReq(r)
      setMine((xs) => (xs.some((x) => x.id === r.id) ? xs.map((x) => (x.id === r.id ? r : x)) : [r, ...xs]))
    } catch (e: any) {
      setError(e.message)
    }
  }

  const newDraft = () => run(api.create())
  const open = mine.filter((r) => r.status !== 'picked_up')
  const done = mine.filter((r) => r.status === 'picked_up')

  return (
    <main className="layout layout-3" id="work">
      <RequestList
        title="My requests"
        role="phc"
        groups={[{ items: open }, { heading: 'Collected', items: done }]}
        selected={req?.id}
        onSelect={(id) => setReq(mine.find((m) => m.id === id) ?? null)}
        empty="Nothing yet. Your requests to DDW Tirupattur will show here."
        action={<button className="btn primary sm" type="button" onClick={newDraft}><Plus size={16} />New</button>}
      />
      <section className="main-col" aria-labelledby="req-h">
        <NextStep req={req} role="phc" />
        {!req && (
          <div className="empty card">
            <span className="empty-icon" aria-hidden="true"><Mic size={28} /></span>
            <h2>Ask for stock by voice</h2>
            <p>Say the item, quantity and unit in Tamil, English, Hindi, Telugu, Kannada or Malayalam, for example “dressing pack, 12 packs”. StockBridge writes the list, reads it back to you, and only sends it when you say so.</p>
            <button className="btn primary lg" type="button" onClick={newDraft}><Plus size={18} />Start a new request</button>
          </div>
        )}
        {req && <RequestView key={req.id} req={req} slots={slots} error={error} run={run} health={health} demo={demo} onRequest={setReq} />}
      </section>
      <aside className="side-col">
        {req?.status === 'draft' && <ChecklistCard itemCode={req.lines[0]?.item_code ?? null} />}
        <Trail req={req} />
      </aside>
    </main>
  )
}

function RequestView({ req, slots, error, run, health, demo, onRequest }: {
  req: Request
  slots: Slot[]
  error: string | null
  run: (p: Promise<Request>) => Promise<void>
  health: Health | null
  demo: boolean
  onRequest: (r: Request) => void
}) {
  const editable = req.status === 'draft'
  const [readBack, setReadBack] = useState<string | null>(null)

  const doReadBack = async () => {
    try {
      const r = await api.readBack(req.id)
      setReadBack(r.say)
      await run(Promise.resolve(r.request))
    } catch (e: any) {
      await run(Promise.reject(e))
    }
  }

  const sendReason = !editable ? null
    : req.lines.length === 0 ? 'Add at least one item first'
    : req.unclear.length ? 'Fix the highlighted item first'
    : !req.slot_id ? 'Choose a pickup slot first'
    : req.needs_approval ? 'The Medical Officer must approve the quantity above the ceiling'
    : !req.read_back_current ? 'Hear it read back first, so you can check it'
    : null

  return (
    <>

      {editable && <VoicePanel req={req} health={health} demo={demo} onRequest={onRequest} />}

      <section className="card" aria-labelledby="items-h">
        <div className="card-head">
          <h2 id="items-h">{editable ? 'Your list' : 'Items'}</h2>
          <span className="muted">{req.lines.length} {req.lines.length === 1 ? 'item' : 'items'}</span>
        </div>
        {req.lines.length === 0 && <p className="muted pad-y">No items yet. Tap the mic and speak, or search below.</p>}
        <ul className="items">
          {req.lines.map((l) => <ItemRow key={l.item_code} l={l} req={req} run={run} />)}
        </ul>
        {editable && <AddItem req={req} run={run} />}
      </section>

      {editable ? (
        <section className="card" aria-labelledby="slot-h">
          <div className="card-head"><h2 id="slot-h">When will you collect?</h2></div>
          <div className="slots" role="radiogroup" aria-labelledby="slot-h">
            {slots.map((s) => (
              <button key={s.id} type="button" role="radio" aria-checked={req.slot_id === s.id}
                      className="slot" onClick={() => run(api.setSlot(req.id, s.id))}>
                <strong>{s.label}</strong><span lang="ta">{s.label_ta}</span>
              </button>
            ))}
          </div>
        </section>
      ) : null}

      {readBack && editable && req.read_back_current && (
        <blockquote className="readback"><Volume2 size={18} aria-hidden="true" /><p>{readBack}</p></blockquote>
      )}
      {editable && req.over_limit.length > 0 && <ApprovalCard req={req} run={run} />}

      {error && <p className="err" role="alert"><AlertTriangle size={15} />{error}</p>}

      {editable ? (
        <div className="actionbar">
          <button className="btn secondary lg" type="button" onClick={doReadBack} disabled={req.lines.length === 0}>
            <Volume2 size={18} />Read it back to me
          </button>
          <button className="btn primary lg" type="button" disabled={!req.can_confirm} onClick={() => run(api.confirm(req.id))} aria-describedby="send-why">
            <Send size={18} />Send to warehouse
          </button>
          {sendReason && <span id="send-why" className="note">{sendReason}</span>}
        </div>
      ) : (
        <div className="actionbar">
          {req.status === 'acknowledged' && <button className="btn primary lg" type="button" onClick={() => run(api.pickedUp(req.id))}><Truck size={18} />I've collected this</button>}
          <a className="btn secondary lg" href={`/receipt/${req.id}`} onClick={(e) => { e.preventDefault(); navigate(`/receipt/${req.id}`) }}>
            <Printer size={18} />Pickup slip
          </a>
          <ShareButtons req={req} audience="driver" actor="S. Kavitha" />
        </div>
      )}

      {!editable && (
        <details className="card disclosure">
          <summary><MessageSquareText size={16} aria-hidden="true" />What was said <ChevronDown size={16} className="chev" aria-hidden="true" /></summary>
          <VoicePanel req={req} health={health} demo={demo} onRequest={onRequest} />
        </details>
      )}
    </>
  )
}

/** Medical Officer sign-off for quantities above the indent ceiling. Bound to the current version. */
function ApprovalCard({ req, run }: { req: Request; run: (p: Promise<Request>) => Promise<void> }) {
  const [note, setNote] = useState('')
  const ok = req.approval?.current
  return (
    <section className={`card approval${ok ? ' ok' : ''}`} aria-labelledby="mo-h">
      <div className="card-head">
        <h2 id="mo-h"><ShieldCheck size={18} aria-hidden="true" />{ok ? 'Approved by the Medical Officer' : 'Medical Officer approval'}</h2>
        <span className="muted" lang="ta">மருத்துவ அலுவலர் ஒப்புதல்</span>
      </div>
      <ul className="approval-lines">
        {req.over_limit.map((o) => (
          <li key={o.item_code}><strong>{o.item}</strong><span>{o.quantity} asked · ceiling {o.ceiling} {unitLabel(o.unit, o.ceiling)}</span></li>
        ))}
      </ul>
      {ok ? (
        <p className="done-note"><Check size={16} aria-hidden="true" />{req.approval!.by} approved at {fmtTime(req.approval!.at)}. Any change to the list needs a fresh approval.</p>
      ) : (
        <div className="approval-act">
          {req.approval && !req.approval.current && <p className="muted small">The list changed after {req.approval.by}'s approval, so it is needed again.</p>}
          <label className="approval-note">Reason (optional)
            <input type="text" value={note} maxLength={120} placeholder="e.g. dengue cases this week" onChange={(e) => setNote(e.target.value)} />
          </label>
          <button className="btn primary" type="button" disabled={req.unclear.length > 0} onClick={() => run(api.approve(req.id, note))}>
            <ShieldCheck size={16} />Approve as Dr. N. Selvi
          </button>
        </div>
      )}
    </section>
  )
}

function ItemRow({ l, req, run }: { l: Line; req: Request; run: (p: Promise<Request>) => Promise<void> }) {
  const editable = req.status === 'draft'
  const unitBad = l.state.unit !== 'resolved'
  const showReady = req.status === 'acknowledged' || req.status === 'picked_up'
  const asked = l.qty_requested ?? 0
  const ready = l.qty_ready ?? 0
  const owed = l.qty_outstanding ?? 0
  const over = req.over_limit.find((o) => o.item_code === l.item_code)
  const setQty = (v: number) => { if (v >= 0 && v !== l.qty_requested) run(api.setLine(req.id, l.item_code, v, null)) }
  return (
    <li className={`item${unitBad && editable ? ' warn' : ''}`}>
      <div className="item-name">
        <strong>{l.name}</strong>
        <span lang="ta">{l.name_ta}</span>
        <small>{l.pack_desc}</small>
      </div>
      {editable ? (
        <div className="item-edit">
          <div className="stepper">
            <button type="button" aria-label={`One less ${l.name}`} onClick={() => setQty(Math.max(0, asked - 1))}><Minus size={15} /></button>
            <input type="number" min={0} inputMode="numeric" aria-label={`Quantity, ${l.name}`}
                   defaultValue={l.qty_requested ?? ''} key={`${l.item_code}-${l.qty_requested}`}
                   onBlur={(e) => { const v = e.target.valueAsNumber; if (!Number.isNaN(v)) setQty(v) }} />
            <button type="button" aria-label={`One more ${l.name}`} onClick={() => setQty(asked + 1)}><Plus size={15} /></button>
          </div>
          <select aria-label={`Unit, ${l.name}`} value={l.spoken_unit ?? ''} onChange={(e) => run(api.setLine(req.id, l.item_code, null, e.target.value))}>
            {!l.spoken_unit && <option value="">Unit…</option>}
            {[...new Set([l.issue_unit, 'piece', l.spoken_unit ?? l.issue_unit])].map((u) => (
              <option key={u} value={u}>{unitLabel(u, l.qty_requested)}</option>
            ))}
          </select>
          <button className="icon-btn ghost" type="button" aria-label={`Remove ${l.name}`} onClick={() => run(api.removeLine(req.id, l.item_code))}><X size={18} /></button>
        </div>
      ) : (
        <div className="item-qty">
          {showReady ? (
            <>
              <span className="q">Asked {asked} {unitLabel(l.spoken_unit ?? l.issue_unit, asked)}</span>
              <span className="bar" aria-hidden="true"><span style={{ width: `${asked ? (ready / asked) * 100 : 0}%` }} className={owed ? 'part' : 'full'} /></span>
              <span className={owed ? 'owe-text' : 'ok-text'}>{owed ? <>{ready} ready · <b>{owed} still owed</b></> : <>All {ready} ready</>}</span>
            </>
          ) : <span className="qty-big">{asked} <small>{unitLabel(l.spoken_unit ?? l.issue_unit, asked)} asked</small></span>}
        </div>
      )}
      {editable && over && !unitBad && (
        <p className="item-warn"><ShieldCheck size={15} aria-hidden="true" />
          {asked} is above this item's ceiling of {over.ceiling} {unitLabel(l.issue_unit, over.ceiling)} per request. It needs the Medical Officer's approval, or lower it to {over.ceiling}.
        </p>
      )}
      {unitBad && editable && (
        <p className="item-warn"><AlertTriangle size={15} aria-hidden="true" />
          {l.spoken_unit && l.qty_requested != null
            ? <>You said {l.qty_requested} {unitLabel(l.spoken_unit, l.qty_requested)}. This item comes in {unitLabel(l.issue_unit, 2)} ({l.pack_desc}). Change the unit, or say “{l.qty_requested} {unitLabel(l.issue_unit, l.qty_requested)}”.</>
            : l.state.unit_hint ?? 'Choose a unit.'}
        </p>
      )}
    </li>
  )
}

function AddItem({ req, run }: { req: Request; run: (p: Promise<Request>) => Promise<void> }) {
  const [q, setQ] = useState('')
  const [matches, setMatches] = useState<Awaited<ReturnType<typeof api.items>>>([])
  useEffect(() => {
    if (q.trim().length < 2) { setMatches([]); return }
    const t = setTimeout(() => api.items(q).then(setMatches), 150)
    return () => clearTimeout(t)
  }, [q])
  const pick = (m: (typeof matches)[number]) => { run(api.setLine(req.id, m.code, null, m.issue_unit)); setQ(''); setMatches([]) }
  return (
    <div className="add">
      <label htmlFor="add" className="sr-only">Add an item by typing</label>
      <div className="search">
        <Search size={16} aria-hidden="true" />
        <input id="add" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Or type an item name, in Tamil or English" autoComplete="off" />
      </div>
      {matches.length > 0 && (
        <ul className="combo-list" role="listbox">
          {matches.map((m) => (
            <li key={m.code} role="option" aria-selected="false" tabIndex={0}
                onClick={() => pick(m)} onKeyDown={(e) => { if (e.key === 'Enter') pick(m) }}>
              <span>{m.name}</span><small lang="ta">{m.name_ta} · {m.pack_desc}</small>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

function VoicePanel({ req, health, demo, onRequest }: {
  req: Request
  health: Health | null
  demo: boolean
  onRequest: (r: Request) => void
}) {
  const [state, setState] = useState<VoiceState>('idle')
  const tkey = req ? `stockbridge.transcript.${req.id}` : null
  const [turns, setTurnsRaw] = useState<Turn[]>(() => {
    const saved: Turn[] = (req?.events ?? []).filter((e) => e.kind === 'utterance')
      .map((e) => ({ role: e.detail.role, text: e.detail.text, done: true }))
    if (saved.length) return saved
    try { return tkey ? JSON.parse(localStorage.getItem(tkey) ?? '[]') : [] } catch { return [] }
  })
  const setTurns = (f: Turn[] | ((t: Turn[]) => Turn[])) =>
    setTurnsRaw((cur) => {
      const next = typeof f === 'function' ? f(cur) : f
      if (tkey) localStorage.setItem(tkey, JSON.stringify(next))
      return next
    })
  const [level, setLevel] = useState(0)
  const [mode, setMode] = useState<{ mode: string; model?: string; reason?: string } | null>(null)
  const [typed, setTyped] = useState('')
  const [err, setErr] = useState<string | null>(null)
  const ws = useRef<WebSocket | null>(null)
  const mic = useRef<MicCapture | null>(null)
  const player = useRef<Player | null>(null)
  const replayMode = demo || (health !== null && !health.live.available)
  const editable = req?.status === 'draft'

  const pushText = (role: Turn['role'], text: string) =>
    setTurns((ts) => {
      const last = ts[ts.length - 1]
      if (last && last.role === role && !last.done) return [...ts.slice(0, -1), { ...last, text: last.text + text }]
      return [...ts, { role, text, done: false }]
    })

  const closeTurn = () =>
    setTurns((ts) => {
      const last = ts[ts.length - 1]
      if (!last || last.done) return ts
      if (replayMode && last.role === 'agent') speak(last.text)
      return [...ts.slice(0, -1), { ...last, done: true }]
    })

  const open = (): Promise<WebSocket> =>
    new Promise((resolve, reject) => {
      if (!req) return reject(new Error('No draft'))
      if (ws.current && ws.current.readyState === WebSocket.OPEN) return resolve(ws.current)
      const proto = location.protocol === 'https:' ? 'wss' : 'ws'
      const sock = new WebSocket(`${proto}://${location.host}/ws/live?request_id=${req.id}${replayMode ? '&demo=1' : ''}`)
      sock.binaryType = 'arraybuffer'
      sock.onmessage = (e) => {
        if (typeof e.data !== 'string') {
          player.current ??= new Player()
          player.current.play(e.data)
          return
        }
        const m = JSON.parse(e.data)
        if (m.type === 'status') setMode(m)
        else if (m.type === 'transcript') pushText(m.role, m.text)
        else if (m.type === 'turn_complete') { closeTurn(); if (m.replay_done) setState('done') }
        else if (m.type === 'interrupted') { player.current?.flush(); closeTurn() }
        else if (m.type === 'request') onRequest(m.request)
        else if (m.type === 'error') { setErr(m.message); setState('error') }
      }
      sock.onopen = () => resolve(sock)
      sock.onerror = () => reject(new Error('Could not reach the voice service'))
      sock.onclose = () => { if (ws.current === sock) ws.current = null }
      ws.current = sock
    })

  useEffect(() => () => {
    mic.current?.stop()
    ws.current?.close()
    player.current?.close()
    if ('speechSynthesis' in window) speechSynthesis.cancel()
  }, [])

  const startLive = async () => {
    setErr(null)
    setState('connecting')
    try {
      const sock = await open()
      mic.current = new MicCapture()
      await mic.current.start((pcm, peak) => {
        setLevel(peak)
        if (sock.readyState === WebSocket.OPEN) sock.send(pcm)
      })
      setState('listening')
    } catch (e: any) {
      setErr(e.name === 'NotAllowedError' ? 'Microphone permission was refused. Allow the mic, or type below.' : e.message)
      setState('error')
    }
  }

  const stopLive = () => {
    mic.current?.stop()
    mic.current = null
    setLevel(0)
    ws.current?.send(JSON.stringify({ type: 'end' }))
    setState('idle')
  }

  const playReplay = async () => {
    setErr(null)
    setTurns([])
    setState('connecting')
    try {
      const sock = await open()
      sock.send(JSON.stringify({ type: 'play' }))
      setState('playing')
    } catch (e: any) {
      setErr(e.message)
      setState('error')
    }
  }

  const sendTyped = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!typed.trim()) return
    try {
      const sock = await open()
      pushText('user', typed.trim())
      closeTurn()
      sock.send(JSON.stringify({ type: 'text', text: typed.trim() }))
      setTyped('')
    } catch (e: any) {
      setErr(e.message)
    }
  }

  const listening = state === 'listening'
  const busy = state === 'connecting' || state === 'playing'

  return (
    <section className={`voice${editable ? ' card voice-live' : ''}`} aria-label="Conversation with StockBridge">
      {editable && (
        <div className="mic-row">
          {replayMode ? (
            <button className={`mic-btn${busy ? ' on' : ''}`} type="button" onClick={playReplay} disabled={busy}
                    aria-label="Play the recorded session">
              {busy ? <Loader2 className="spin" size={32} /> : <Play size={32} />}
            </button>
          ) : (
            <button className={`mic-btn${listening ? ' on' : ''}`} type="button" onClick={listening ? stopLive : startLive}
                    disabled={state === 'connecting'} aria-pressed={listening}
                    aria-label={listening ? 'Stop listening' : 'Start speaking'}
                    style={{ ['--lvl' as any]: Math.min(1, level * 3) }}>
              {state === 'connecting' ? <Loader2 className="spin" size={32} /> : listening ? <Square size={26} fill="currentColor" /> : <Mic size={34} />}
            </button>
          )}
          <div className="mic-copy">
            <h2>
              {replayMode ? (state === 'playing' ? 'Playing a recorded conversation…' : state === 'done' ? 'Recorded conversation finished' : 'Play a recorded conversation')
                : state === 'connecting' ? 'Connecting…' : listening ? 'Listening. Speak now, tap to stop' : 'Tap the mic and say what you need'}
            </h2>
            <p className="muted">
              {replayMode
                ? <><Volume2 size={13} aria-hidden="true" /> Demo replay (Tamil + English){mode?.reason === 'no credentials' ? ', no Gemini key on this server' : ''}</>
                : <>Tamil, English, Hindi, Telugu… · for example <span lang="ta">“டிரஸ்ஸிங் பேக் 12 packs”</span></>}
            </p>
          </div>
        </div>
      )}
      {err && <p className="err" role="alert"><AlertTriangle size={14} />{err}</p>}
      {(turns.length > 0 || !editable) && (
        <ol className="chat" aria-live="polite">
          {turns.length === 0 && <li className="muted">This request was made by hand, so there is no voice conversation.</li>}
          {turns.map((t, i) => (
            <li key={i} className={`bubble ${t.role}${t.done ? '' : ' live'}`}>
              <span className="who">{t.role === 'user' ? 'You' : 'StockBridge'}</span>
              <p lang="ta">{t.text}</p>
            </li>
          ))}
        </ol>
      )}
      {!replayMode && editable && (
        <form className="type-row" onSubmit={sendTyped}>
          <label className="sr-only" htmlFor="typed">Type instead of speaking</label>
          <input id="typed" value={typed} onChange={(e) => setTyped(e.target.value)} placeholder="Or type your message…" autoComplete="off" />
          <button className="btn secondary" type="submit" aria-label="Send message"><Send size={16} /></button>
        </form>
      )}
    </section>
  )
}
