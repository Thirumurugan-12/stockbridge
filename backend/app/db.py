"""SQLite storage for StockBridge. All inventory, PHC and staff data is synthetic."""
from __future__ import annotations

import json
import os
import sqlite3
import threading
from pathlib import Path

DB_PATH = Path(os.environ.get("STOCKBRIDGE_DB", Path(__file__).resolve().parent.parent / "stockbridge.db"))

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS items (
  code TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  name_ta TEXT NOT NULL,
  short TEXT NOT NULL,
  aliases TEXT NOT NULL DEFAULT '',
  issue_unit TEXT NOT NULL,          -- pack | strip | sachet | bottle | vial
  pack_desc TEXT NOT NULL,           -- e.g. "10 pcs / pack"
  category TEXT NOT NULL,
  rack TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS stock (
  item_code TEXT PRIMARY KEY REFERENCES items(code),
  on_hand INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS slots (
  id TEXT PRIMARY KEY,
  label TEXT NOT NULL,
  label_ta TEXT NOT NULL,
  starts_at TEXT NOT NULL,
  capacity_units INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS staff (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  role TEXT NOT NULL,                -- pharmacist | clerk
  site TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS requests (
  id TEXT PRIMARY KEY,
  phc_id TEXT NOT NULL,
  phc_name TEXT NOT NULL,
  warehouse TEXT NOT NULL,
  status TEXT NOT NULL,              -- draft | confirmed | acknowledged | picked_up
  version INTEGER NOT NULL DEFAULT 0,
  read_back_version INTEGER,
  slot_id TEXT REFERENCES slots(id),
  created_at TEXT NOT NULL,
  confirmed_by TEXT, confirmed_at TEXT,
  ack_by TEXT, ack_at TEXT,
  picked_up_at TEXT
);
CREATE TABLE IF NOT EXISTS lines (
  request_id TEXT NOT NULL REFERENCES requests(id),
  item_code TEXT NOT NULL REFERENCES items(code),
  qty_requested INTEGER,
  spoken_unit TEXT,
  qty_ready INTEGER,
  position INTEGER NOT NULL,
  PRIMARY KEY (request_id, item_code)
);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  request_id TEXT NOT NULL,
  at TEXT NOT NULL,
  actor TEXT NOT NULL,
  kind TEXT NOT NULL,
  detail TEXT NOT NULL DEFAULT '{}'
);
"""

ITEMS = [
    ("DRS-1010", "Sterile gauze dressing pack 10×10 cm", "ஸ்டெரைல் காஸ் டிரஸ்ஸிங் பேக்", "GAUZE DRESSING", "dressing,dressing pack,gauze,டிரஸ்ஸிங்,காஸ்", "pack", "10 pcs / pack", "consumable", "B-3"),
    ("PCM-500", "Paracetamol 500 mg tablets", "பாராசிட்டமால் 500 மி.கி மாத்திரை", "PARACETAMOL 500", "paracetamol,pcm,dolo,பாராசிட்டமால்,காய்ச்சல் மாத்திரை", "strip", "strip of 10", "drug", "A-1"),
    ("ORS-218", "ORS sachets 21.8 g", "ஓ.ஆர்.எஸ் பாக்கெட்", "ORS SACHET", "ors,oral rehydration,ஓஆர்எஸ்,உப்புக் கரைசல்", "sachet", "1 sachet", "drug", "A-4"),
    ("AMX-250", "Amoxicillin 250 mg capsules", "அமாக்ஸிசிலின் 250 மி.கி", "AMOXICILLIN 250", "amoxicillin,amox,அமாக்ஸி", "strip", "strip of 10", "drug", "A-2"),
    ("IFA-100", "Iron and folic acid tablets", "இரும்புச்சத்து மாத்திரை", "IRON FOLIC ACID", "ifa,iron,folic,இரும்பு", "strip", "strip of 10", "drug", "A-3"),
    ("CTN-500", "Absorbent cotton roll 500 g", "பஞ்சு ரோல்", "COTTON ROLL", "cotton,cotton roll,பஞ்சு", "pack", "1 roll / pack", "consumable", "B-1"),
    ("BND-075", "Roller bandage 7.5 cm", "பேண்டேஜ் 7.5 செ.மீ", "ROLLER BANDAGE", "bandage,roller bandage,பேண்டேஜ்,கட்டு", "pack", "12 rolls / pack", "consumable", "B-2"),
    ("POV-500", "Povidone-iodine solution 5%, 500 ml", "போவிடோன் அயோடின்", "POVIDONE IODINE", "povidone,betadine,iodine,அயோடின்", "bottle", "500 ml bottle", "consumable", "C-1"),
    ("SYR-05", "Disposable syringe 5 ml", "சிரிஞ்ச் 5 மி.லி", "SYRINGE 5 ML", "syringe,ஊசி,சிரிஞ்ச்", "pack", "100 pcs / pack", "consumable", "C-2"),
    ("GLV-M", "Examination gloves, medium", "கையுறை மீடியம்", "GLOVES MEDIUM", "gloves,glove,கையுறை", "pack", "100 pcs / box", "consumable", "C-3"),
]
STOCK = {"DRS-1010": 8, "PCM-500": 640, "ORS-218": 1200, "AMX-250": 300, "IFA-100": 900,
         "CTN-500": 40, "BND-075": 25, "POV-500": 14, "SYR-05": 30, "GLV-M": 22}
SLOTS = [
    ("TUE-1000", "Tue 08 Dec, 10:00", "செவ்வாய் 08 டிச, காலை 10:00", "2026-12-08T10:00:00+05:30", 400),
    ("TUE-1400", "Tue 08 Dec, 14:00", "செவ்வாய் 08 டிச, மதியம் 2:00", "2026-12-08T14:00:00+05:30", 400),
    ("THU-1000", "Thu 10 Dec, 10:00", "வியாழன் 10 டிச, காலை 10:00", "2026-12-10T10:00:00+05:30", 400),
]
STAFF = [
    ("kavitha", "S. Kavitha", "pharmacist", "PHC-014"),
    ("murugan", "R. Murugan", "clerk", "DDW Tirupattur"),
]

_local = threading.local()


def connect() -> sqlite3.Connection:
    conn = getattr(_local, "conn", None)
    if conn is None:
        conn = sqlite3.connect(DB_PATH, check_same_thread=False, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        _local.conn = conn
    return conn


def init(reset: bool = False) -> None:
    conn = connect()
    if reset:
        for t in ("events", "lines", "requests", "staff", "slots", "stock", "items"):
            conn.execute(f"DROP TABLE IF EXISTS {t}")
    conn.executescript(SCHEMA)
    if conn.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 0:
        conn.executemany("INSERT INTO items VALUES (?,?,?,?,?,?,?,?,?)", ITEMS)
        conn.executemany("INSERT INTO stock VALUES (?,?)", STOCK.items())
        conn.executemany("INSERT INTO slots VALUES (?,?,?,?,?)", SLOTS)
        conn.executemany("INSERT INTO staff VALUES (?,?,?,?)", STAFF)
        _seed_queue(conn)


def _say(conn: sqlite3.Connection, lines, slot: str) -> str:
    parts = []
    for code, q, _ in lines:
        name, desc, unit = conn.execute("SELECT name, pack_desc, issue_unit FROM items WHERE code=?", (code,)).fetchone()
        parts.append(f"{name}, {desc}, {q} {unit}{'s' if q != 1 else ''}")
    label = conn.execute("SELECT label FROM slots WHERE id=?", (slot,)).fetchone()[0]
    return "; ".join(parts) + f". Pickup {label}."


def _seed_queue(conn: sqlite3.Connection) -> None:
    """Other PHCs' requests so the warehouse queue is not empty. Synthetic."""
    seeds = [
        ("REQ-0398", "PHC-014", "Kandili", "TUE-1000", "picked_up", [("GLV-M", 6, 6), ("SYR-05", 10, 10)]),
        ("REQ-0406", "PHC-014", "Kandili", "THU-1000", "confirmed", [("ORS-218", 80, None), ("IFA-100", 30, None)]),
        ("REQ-0409", "PHC-022", "Jolarpet", "TUE-1000", "acknowledged", [("PCM-500", 30, 30), ("ORS-218", 100, 100), ("IFA-100", 40, 40)]),
        ("REQ-0410", "PHC-031", "Ambur", "TUE-1400", "confirmed", [("AMX-250", 20, None), ("GLV-M", 4, None)]),
        ("REQ-0411", "PHC-008", "Vaniyambadi", "THU-1000", "confirmed", [("CTN-500", 6, None), ("BND-075", 5, None), ("POV-500", 3, None)]),
    ]
    now = "2026-12-04T09:30:00+05:30"
    t = lambda m: f"2026-12-04T09:{m:02d}:00+05:30"
    for rid, phc, name, slot, status, lines in seeds:
        acked = status in ("acknowledged", "picked_up")
        sender = "S. Kavitha" if phc == "PHC-014" else "PHC staff"
        conn.execute(
            "INSERT INTO requests (id, phc_id, phc_name, warehouse, status, version, read_back_version, slot_id, created_at, confirmed_by, confirmed_at, ack_by, ack_at, picked_up_at)"
            " VALUES (?,?,?,?,?,1,1,?,?,?,?,?,?,?)",
            (rid, phc, name, "DDW Tirupattur", status, slot, t(20), sender, now,
             "R. Murugan" if acked else None, t(42) if acked else None, t(55) if status == "picked_up" else None),
        )
        for i, (code, q, r) in enumerate(lines):
            unit = conn.execute("SELECT issue_unit FROM items WHERE code=?", (code,)).fetchone()[0]
            conn.execute("INSERT INTO lines VALUES (?,?,?,?,?,?)", (rid, code, q, unit, r, i))
        evs = [(t(20), sender, "drafted", '{"via": "voice"}'), (t(28), "StockBridge", "read_back", json.dumps({"text": _say(conn, lines, slot)})),
               (now, sender, "confirmed", '{"via": "voice"}')]
        if acked:
            n_full = sum(1 for _, q, r in lines if r == q)
            evs.append((t(42), "R. Murugan", "acknowledged", f'{{"lines_in_full": {n_full}, "lines_total": {len(lines)}, "lines_short": {len(lines) - n_full}}}'))
        if status == "picked_up":
            evs.append((t(55), sender, "picked_up", "{}"))
        conn.executemany("INSERT INTO events (request_id, at, actor, kind, detail) VALUES (?,?,?,?,?)",
                         [(rid, *e) for e in evs])
