"""Request state machine.

Rules (from PRODUCT.md principles):
- Every field edit bumps `version`. Confirm requires read_back_version == version
  and no unclear field. Otherwise the request stays in draft.
- A spoken unit that is not the item's issue unit makes the line unclear.
- The clerk records ready quantities; outstanding = requested - ready, kept on the
  same request.
- Confirm is idempotent by request id.
"""
from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
from datetime import datetime, timedelta, timezone
from typing import Any

from . import db

IST = timezone(timedelta(hours=5, minutes=30))
PHC = {"id": "PHC-014", "name": "Kandili", "warehouse": "DDW Tirupattur"}
MEDICAL_OFFICER = "Dr. N. Selvi"

# Per-indent ceiling in issue units (synthetic district values). A line above its
# ceiling needs the PHC Medical Officer's approval on the current version before it can be sent.
INDENT_CEILING = {"DRS-1010": 20, "PCM-500": 100, "ORS-218": 300, "AMX-250": 50, "IFA-100": 100,
                  "CTN-500": 10, "BND-075": 10, "POV-500": 6, "SYR-05": 15, "GLV-M": 10}

UNIT_SYNONYMS = {
    "pack": {"pack", "packs", "packet", "packets", "box", "boxes", "பேக்", "பாக்கெட்", "பெட்டி"},
    "strip": {"strip", "strips", "ஸ்ட்ரிப்", "அட்டை"},
    "sachet": {"sachet", "sachets", "சாஷே", "பாக்கெட்"},
    "bottle": {"bottle", "bottles", "பாட்டில்"},
    "piece": {"piece", "pieces", "pcs", "nos", "number", "numbers", "tablet", "tablets", "எண்ணம்", "பீஸ்"},
}


class RuleError(Exception):
    """A business rule refused the action. The message is safe to show and speak."""


def now() -> str:
    return datetime.now(IST).isoformat(timespec="seconds")


def _norm(s: str) -> str:
    return unicodedata.normalize("NFC", s).strip().lower()


def canonical_unit(spoken: str | None) -> str | None:
    if not spoken:
        return None
    s = _norm(spoken)
    for unit, words in UNIT_SYNONYMS.items():
        if s in words:
            return unit
    return s


def log(request_id: str, actor: str, kind: str, **detail: Any) -> None:
    db.connect().execute(
        "INSERT INTO events (request_id, at, actor, kind, detail) VALUES (?,?,?,?,?)",
        (request_id, now(), actor, kind, json.dumps(detail, ensure_ascii=False)),
    )


# ---------- reads ----------

def lookup_item(query: str, limit: int = 3) -> list[dict]:
    q = _norm(query)
    tokens = [t for t in re.split(r"[\s,]+", q) if t]
    scored = []
    for row in db.connect().execute("SELECT * FROM items"):
        hay = _norm(" ".join([row["code"], row["name"], row["name_ta"], row["aliases"]]))
        score = sum(1 for t in tokens if t in hay) + (3 if q and q in hay else 0)
        if score:
            scored.append((score, dict(row)))
    scored.sort(key=lambda x: -x[0])
    return [item for _, item in scored[:limit]]


def item(code: str) -> dict:
    row = db.connect().execute("SELECT * FROM items WHERE code=?", (code,)).fetchone()
    if not row:
        raise RuleError(f"Unknown item code {code}.")
    return dict(row)


def slots() -> list[dict]:
    conn = db.connect()
    out = []
    for s in conn.execute("SELECT * FROM slots ORDER BY starts_at"):
        load = conn.execute(
            "SELECT COALESCE(SUM(COALESCE(l.qty_ready, l.qty_requested)),0) FROM lines l JOIN requests r ON r.id=l.request_id"
            " WHERE r.slot_id=? AND r.status!='draft'", (s["id"],)).fetchone()[0]
        out.append({**dict(s), "load_units": load})
    return out


def line_state(line: dict, it: dict) -> dict:
    """Resolution of each field: resolved | unclear | missing."""
    unit = canonical_unit(line.get("spoken_unit"))
    unit_ok = unit == it["issue_unit"]
    problems = []
    if line.get("qty_requested") in (None, 0):
        problems.append("quantity")
    if not unit_ok:
        problems.append("unit")
    return {
        "item": "resolved",
        "quantity": "missing" if line.get("qty_requested") in (None, 0) else "resolved",
        "unit": "resolved" if unit_ok else ("missing" if not unit else "unclear"),
        "problems": problems,
        "unit_hint": None if unit_ok else f"{it['name']} is issued per {it['issue_unit']} ({it['pack_desc']}).",
    }


def get_request(request_id: str) -> dict:
    conn = db.connect()
    r = conn.execute("SELECT * FROM requests WHERE id=?", (request_id,)).fetchone()
    if not r:
        raise RuleError(f"No request {request_id}.")
    req = dict(r)
    req["lines"] = []
    for l in conn.execute(
        "SELECT l.*, i.name, i.name_ta, i.short, i.issue_unit, i.pack_desc, i.rack, i.category, s.on_hand"
        " FROM lines l JOIN items i ON i.code=l.item_code JOIN stock s ON s.item_code=l.item_code"
        " WHERE request_id=? ORDER BY position", (request_id,)):
        line = dict(l)
        line["state"] = line_state(line, line)
        line["qty_outstanding"] = None if line["qty_ready"] is None else max(0, (line["qty_requested"] or 0) - line["qty_ready"])
        req["lines"].append(line)
    req["slot"] = dict(conn.execute("SELECT * FROM slots WHERE id=?", (req["slot_id"],)).fetchone()) if req["slot_id"] else None
    req["events"] = [
        {**dict(e), "detail": json.loads(e["detail"])}
        for e in conn.execute("SELECT * FROM events WHERE request_id=? ORDER BY id", (request_id,))
    ]
    req["unclear"] = unclear_fields(req)
    req["read_back_current"] = req["read_back_version"] is not None and req["read_back_version"] == req["version"]
    req["over_limit"] = over_limit(req["lines"])
    approved = [e for e in req["events"] if e["kind"] == "approved"]
    last = approved[-1] if approved else None
    req["approval"] = {"by": last["actor"], "at": last["at"], "current": last["detail"].get("version") == req["version"]} if last else None
    req["needs_approval"] = bool(req["over_limit"]) and not (req["approval"] and req["approval"]["current"])
    req["can_confirm"] = req["status"] == "draft" and not req["unclear"] and req["read_back_current"] and not req["needs_approval"]
    req["totals"] = {
        "requested": sum(l["qty_requested"] or 0 for l in req["lines"]),
        "ready": None if any(l["qty_ready"] is None for l in req["lines"]) or not req["lines"] else sum(l["qty_ready"] for l in req["lines"]),
    }
    if req["totals"]["ready"] is not None:
        req["totals"]["outstanding"] = req["totals"]["requested"] - req["totals"]["ready"]
    else:
        req["totals"]["outstanding"] = None
    # Units differ per line (packs, strips, sachets): board counts lines, not summed units.
    acked = all(l["qty_ready"] is not None for l in req["lines"]) and bool(req["lines"])
    req["line_counts"] = {
        "total": len(req["lines"]),
        "in_full": sum(1 for l in req["lines"] if l["qty_outstanding"] == 0) if acked else None,
        "short": sum(1 for l in req["lines"] if (l["qty_outstanding"] or 0) > 0) if acked else None,
    }
    return req


def over_limit(lines: list[dict]) -> list[dict]:
    out = []
    for l in lines:
        cap = INDENT_CEILING.get(l["item_code"])
        if cap is not None and (l["qty_requested"] or 0) > cap:
            out.append({"item_code": l["item_code"], "item": l["name"], "quantity": l["qty_requested"], "ceiling": cap, "unit": l["issue_unit"]})
    return out


def unclear_fields(req: dict) -> list[str]:
    out = []
    if not req["lines"]:
        out.append("no items")
    for l in req["lines"]:
        for p in l["state"]["problems"]:
            out.append(f"{l['item_code']}:{p}")
    if not req["slot_id"]:
        out.append("slot")
    return out


def list_requests(status: str | None = None) -> list[dict]:
    conn = db.connect()
    q = "SELECT id FROM requests"
    args: tuple = ()
    if status:
        statuses = status.split(",")
        q += f" WHERE status IN ({','.join('?' * len(statuses))})"
        args = tuple(statuses)
    q += " ORDER BY created_at DESC, id DESC"
    return [get_request(r["id"]) for r in conn.execute(q, args)]


# ---------- writes ----------

def _next_id() -> str:
    conn = db.connect()
    n = conn.execute("SELECT COUNT(*) FROM requests").fetchone()[0]
    while True:
        rid = f"REQ-{407 + n:04d}"
        if not conn.execute("SELECT 1 FROM requests WHERE id=?", (rid,)).fetchone():
            return rid
        n += 1


def new_draft(actor: str = "S. Kavitha") -> dict:
    # Two devices can start a draft at the same moment: retry on a taken id instead of failing.
    for _ in range(20):
        rid = _next_id()
        try:
            db.connect().execute(
                "INSERT INTO requests (id, phc_id, phc_name, warehouse, status, version, created_at) VALUES (?,?,?,?, 'draft', 0, ?)",
                (rid, PHC["id"], PHC["name"], PHC["warehouse"], now()),
            )
            break
        except sqlite3.IntegrityError:
            continue
    else:
        raise RuleError("Could not create a new request; try again.")
    log(rid, actor, "drafted")
    return get_request(rid)


def _require_draft(request_id: str) -> dict:
    req = db.connect().execute("SELECT * FROM requests WHERE id=?", (request_id,)).fetchone()
    if not req:
        raise RuleError(f"No request {request_id}.")
    if req["status"] != "draft":
        raise RuleError(f"{request_id} is already {req['status']}; it can no longer be edited.")
    return dict(req)


def _bump(request_id: str) -> None:
    db.connect().execute("UPDATE requests SET version=version+1 WHERE id=?", (request_id,))


def set_line(request_id: str, item_code: str, quantity: int | None, unit: str | None, actor: str = "S. Kavitha", via: str = "voice") -> dict:
    _require_draft(request_id)
    it = item(item_code)
    conn = db.connect()
    prev = conn.execute("SELECT * FROM lines WHERE request_id=? AND item_code=?", (request_id, item_code)).fetchone()
    unit_c = canonical_unit(unit) if unit else (prev["spoken_unit"] if prev else None)
    qty = quantity if quantity is not None else (prev["qty_requested"] if prev else None)
    if qty is not None and qty < 0:
        raise RuleError("Quantity cannot be negative.")
    if prev:
        changes = {}
        if prev["qty_requested"] != qty:
            changes["quantity"] = [prev["qty_requested"], qty]
        if prev["spoken_unit"] != unit_c:
            changes["unit"] = [prev["spoken_unit"], unit_c]
        if not changes:
            return get_request(request_id)
        conn.execute("UPDATE lines SET qty_requested=?, spoken_unit=? WHERE request_id=? AND item_code=?",
                     (qty, unit_c, request_id, item_code))
        log(request_id, actor, "corrected", item_code=item_code, item=it["name"], changes=changes, via=via)
    else:
        pos = conn.execute("SELECT COUNT(*) FROM lines WHERE request_id=?", (request_id,)).fetchone()[0]
        conn.execute("INSERT INTO lines (request_id, item_code, qty_requested, spoken_unit, qty_ready, position) VALUES (?,?,?,?,NULL,?)",
                     (request_id, item_code, qty, unit_c, pos))
        log(request_id, actor, "line_added", item_code=item_code, item=it["name"], quantity=qty, unit=unit_c, via=via)
    _bump(request_id)
    return get_request(request_id)


def remove_line(request_id: str, item_code: str, actor: str = "S. Kavitha") -> dict:
    _require_draft(request_id)
    conn = db.connect()
    if conn.execute("DELETE FROM lines WHERE request_id=? AND item_code=?", (request_id, item_code)).rowcount:
        log(request_id, actor, "line_removed", item_code=item_code)
        _bump(request_id)
    return get_request(request_id)


def set_slot(request_id: str, slot_id: str, actor: str = "S. Kavitha") -> dict:
    _require_draft(request_id)
    conn = db.connect()
    if not conn.execute("SELECT 1 FROM slots WHERE id=?", (slot_id,)).fetchone():
        raise RuleError(f"Unknown pickup slot {slot_id}.")
    prev = conn.execute("SELECT slot_id FROM requests WHERE id=?", (request_id,)).fetchone()[0]
    if prev == slot_id:
        return get_request(request_id)
    conn.execute("UPDATE requests SET slot_id=? WHERE id=?", (slot_id, request_id))
    log(request_id, actor, "slot_set" if prev is None else "corrected", changes={"slot": [prev, slot_id]})
    _bump(request_id)
    return get_request(request_id)


def read_back(request_id: str, actor: str = "StockBridge") -> dict:
    """Mark the current version as read back. Returns the text to speak."""
    req = get_request(request_id)
    if req["status"] != "draft":
        raise RuleError(f"{request_id} is already {req['status']}.")
    if req["unclear"]:
        return {"ok": False, "unclear": req["unclear"], "request": req,
                "say": "Some fields are still unclear: " + ", ".join(req["unclear"]) + ". The request stays in draft."}
    db.connect().execute("UPDATE requests SET read_back_version=version WHERE id=?", (request_id,))
    parts_en, parts_ta = [], []
    for l in req["lines"]:
        parts_en.append(f"{l['name']}, {l['pack_desc']}, {l['qty_requested']} {l['issue_unit']}{'s' if l['qty_requested'] != 1 else ''}")
        parts_ta.append(f"{l['name_ta']} {l['qty_requested']}")
    say = "; ".join(parts_en) + f". Pickup {req['slot']['label']}."
    log(request_id, actor, "read_back", version=req["version"], text=say)
    return {"ok": True, "say": say, "say_ta": ", ".join(parts_ta) + f". {req['slot']['label_ta']}.", "request": get_request(request_id)}


def confirm(request_id: str, actor: str = "S. Kavitha", via: str = "voice") -> dict:
    conn = db.connect()
    r = conn.execute("SELECT * FROM requests WHERE id=?", (request_id,)).fetchone()
    if not r:
        raise RuleError(f"No request {request_id}.")
    if r["status"] != "draft":
        # idempotent retry: same id confirmed again returns the saved request
        return get_request(request_id)
    req = get_request(request_id)
    if req["unclear"]:
        raise RuleError("Cannot confirm: " + ", ".join(req["unclear"]) + " still unclear. The request stays in draft.")
    if not req["read_back_current"]:
        raise RuleError("The request changed after the last read-back. Read it back again before confirming.")
    if req["needs_approval"]:
        over = "; ".join(f"{o['item']} {o['quantity']} (ceiling {o['ceiling']})" for o in req["over_limit"])
        raise RuleError(f"Above the indent ceiling: {over}. The Medical Officer must approve this version before it is sent.")
    t = now()
    cur = conn.execute(
        "UPDATE requests SET status='confirmed', confirmed_by=?, confirmed_at=? WHERE id=? AND status='draft' AND read_back_version=version",
        (actor, t, request_id))
    if cur.rowcount == 1:
        log(request_id, actor, "confirmed", version=req["version"], via=via)
    return get_request(request_id)


def approve(request_id: str, actor: str = MEDICAL_OFFICER, note: str = "") -> dict:
    """Medical Officer signs off on quantities above the indent ceiling. Binds to the current version."""
    _require_draft(request_id)
    req = get_request(request_id)
    if not req["over_limit"]:
        raise RuleError("Nothing on this request is above the indent ceiling; no approval is needed.")
    if req["unclear"]:
        raise RuleError("Fix " + ", ".join(req["unclear"]) + " before asking for approval.")
    if req["approval"] and req["approval"]["current"]:
        return req
    log(request_id, actor, "approved", version=req["version"], note=note,
        lines=[{"item_code": o["item_code"], "quantity": o["quantity"], "ceiling": o["ceiling"]} for o in req["over_limit"]])
    return get_request(request_id)


def record_share(request_id: str, channel: str, audience: str, actor: str) -> dict:
    get_request(request_id)
    log(request_id, actor, "shared", channel=channel, audience=audience)
    return get_request(request_id)


def acknowledge(request_id: str, ready: dict[str, int], actor: str = "R. Murugan") -> dict:
    conn = db.connect()
    r = conn.execute("SELECT status FROM requests WHERE id=?", (request_id,)).fetchone()
    if not r:
        raise RuleError(f"No request {request_id}.")
    if r["status"] not in ("confirmed", "acknowledged"):
        raise RuleError(f"{request_id} is {r['status']}; only confirmed requests can be acknowledged.")
    req = get_request(request_id)
    codes = {l["item_code"]: l for l in req["lines"]}
    for code, qty in ready.items():
        if code not in codes:
            raise RuleError(f"{code} is not on {request_id}.")
        if qty < 0 or qty > (codes[code]["qty_requested"] or 0):
            raise RuleError(f"Ready quantity for {code} must be between 0 and {codes[code]['qty_requested']}.")
        if qty > codes[code]["on_hand"]:
            raise RuleError(f"Only {codes[code]['on_hand']} {codes[code]['issue_unit']}s of {code} on hand.")
    for code in codes:
        if code not in ready:
            raise RuleError(f"Enter a ready quantity for {code}.")
    for code, qty in ready.items():
        conn.execute("UPDATE lines SET qty_ready=? WHERE request_id=? AND item_code=?", (qty, request_id, code))
    t = now()
    conn.execute("UPDATE requests SET status='acknowledged', ack_by=?, ack_at=? WHERE id=?", (actor, t, request_id))
    total_req = sum(l["qty_requested"] or 0 for l in req["lines"])
    total_ready = sum(ready.values())
    short = sum(1 for code, q in ready.items() if q < (codes[code]["qty_requested"] or 0))
    log(request_id, actor, "acknowledged", ready=total_ready, requested=total_req,
        partial=total_ready < total_req, lines=ready, lines_total=len(codes),
        lines_in_full=len(codes) - short, lines_short=short)
    return get_request(request_id)


def mark_picked_up(request_id: str, actor: str = "S. Kavitha") -> dict:
    conn = db.connect()
    r = conn.execute("SELECT status FROM requests WHERE id=?", (request_id,)).fetchone()
    if not r or r["status"] != "acknowledged":
        raise RuleError("Only acknowledged requests can be picked up.")
    conn.execute("UPDATE requests SET status='picked_up', picked_up_at=? WHERE id=?", (now(), request_id))
    log(request_id, actor, "picked_up")
    return get_request(request_id)
