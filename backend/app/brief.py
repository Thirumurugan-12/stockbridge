"""Daily brief and shortfall alerts for the district warehouse.

Facts are computed from the database; Gemini only turns them into a short spoken-style
brief in English and Tamil. Without credentials, or if the call fails, a plain template
brief is returned, so the numbers on screen never depend on the model.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import time

from . import domain

log = logging.getLogger("stockbridge.brief")
_cache: dict[str, tuple[float, dict]] = {}


def facts() -> dict:
    reqs = domain.list_requests("confirmed,acknowledged,picked_up")
    to_prepare = [r for r in reqs if r["status"] == "confirmed"]
    waiting = [r for r in reqs if r["status"] == "acknowledged"]
    owed, short_stock = [], []
    for r in reqs:
        for l in r["lines"]:
            if (l["qty_outstanding"] or 0) > 0:
                owed.append({"request_id": r["id"], "phc": f"{r['phc_id']} {r['phc_name']}", "item": l["name"],
                             "owed": l["qty_outstanding"], "unit": l["issue_unit"], "status": r["status"]})
    need: dict[str, dict] = {}
    for r in to_prepare:
        for l in r["lines"]:
            n = need.setdefault(l["item_code"], {"item": l["name"], "unit": l["issue_unit"], "on_hand": l["on_hand"], "asked": 0, "requests": []})
            n["asked"] += l["qty_requested"] or 0
            n["requests"].append(r["id"])
    for code, n in need.items():
        if n["asked"] > n["on_hand"]:
            short_stock.append({"item_code": code, **n, "gap": n["asked"] - n["on_hand"]})
    slots = [{"label": s["label"], "pickups": sum(1 for r in reqs if r["slot_id"] == s["id"] and r["status"] in ("confirmed", "acknowledged"))}
             for s in domain.slots()]
    return {
        "warehouse": domain.PHC["warehouse"],
        "to_prepare": [{"id": r["id"], "phc": r["phc_name"], "slot": r["slot"]["label"] if r["slot"] else None} for r in to_prepare],
        "ready_waiting": [{"id": r["id"], "phc": r["phc_name"]} for r in waiting],
        "owed": owed,
        "stock_short": short_stock,
        "slots": [s for s in slots if s["pickups"]],
    }


def _template(f: dict) -> dict:
    en = [f"{len(f['to_prepare'])} request{'s' if len(f['to_prepare']) != 1 else ''} to prepare and {len(f['ready_waiting'])} ready, waiting for pickup."]
    if f["stock_short"]:
        s = f["stock_short"][0]
        en.append(f"Not enough {s['item']}: {s['asked']} {s['unit']}s asked, {s['on_hand']} on hand.")
    if f["owed"]:
        en.append(f"{len(f['owed'])} balance{'s' if len(f['owed']) != 1 else ''} still owed to PHCs; issue them on the same requests when stock arrives.")
    ta = f"இன்று {len(f['to_prepare'])} கோரிக்கைகள் தயார் செய்ய வேண்டும்."
    return {"en": " ".join(en), "ta": ta}


def _gemini(f: dict) -> dict | None:
    vertex = os.environ.get("GOOGLE_GENAI_USE_VERTEXAI", "").lower() in ("1", "true")
    if not (vertex or os.environ.get("GOOGLE_API_KEY") or os.environ.get("GEMINI_API_KEY")):
        return None
    from google import genai
    from google.genai import types

    from .gcp import credentials
    client = (genai.Client(vertexai=True, credentials=credentials(), location=os.environ.get("BRIEF_LOCATION", "global"))
              if vertex else genai.Client())
    prompt = (
        "You write the morning brief for a district drug warehouse clerk in Tamil Nadu. Use ONLY the facts in the JSON; "
        "never invent numbers, names or items. Give at most 3 short sentences in plain English: what to prepare first "
        "(earliest slot), any item where stock on hand is less than what was asked, and balances still owed to PHCs. "
        "Then one Tamil sentence with the single most important action.\n\nFACTS:\n" + json.dumps(f, ensure_ascii=False))
    r = client.models.generate_content(
        model=os.environ.get("BRIEF_MODEL", "gemini-3.8-flash"), contents=prompt,
        config=types.GenerateContentConfig(
            temperature=0.2, response_mime_type="application/json",
            response_schema={"type": "OBJECT", "properties": {"en": {"type": "STRING"}, "ta": {"type": "STRING"}}, "required": ["en", "ta"]}))
    out = json.loads(r.text)
    return {"en": out["en"].strip(), "ta": out["ta"].strip()}


def brief() -> dict:
    f = facts()
    key = hashlib.sha1(json.dumps(f, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < 600:
        return hit[1]
    text, source = None, "template"
    try:
        text = _gemini(f)
        if text:
            source = "gemini"
    except Exception as e:
        log.warning("brief: Gemini failed, using template: %s", e)
    out = {"facts": f, "text": text or _template(f), "source": source,
           "model": os.environ.get("BRIEF_MODEL", "gemini-3.8-flash") if source == "gemini" else None,
           "at": domain.now()}
    _cache.clear()
    _cache[key] = (time.time(), out)
    return out
