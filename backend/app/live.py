"""Voice session: browser <-> FastAPI <-> Gemini Live, with tool calls into the domain.

Browser protocol on /ws/live:
  client -> server  binary: PCM16 mono 16 kHz frames
                    text:   {"type": "text", "text": "..."} | {"type": "end"}
  server -> client  binary: PCM16 mono 24 kHz audio from Gemini
                    text:   {"type": "status"|"transcript"|"tool"|"request"|"interrupted"|"turn_complete"|"error", ...}

Replay mode (?demo=1 or no credentials) plays a scripted Tamil + English session
through the same tool functions, so the demo never depends on mic or network.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import Any, Awaitable, Callable

from fastapi import WebSocket, WebSocketDisconnect

from . import domain, enterprise
from .events import hub

log = logging.getLogger("stockbridge.live")

SYSTEM_INSTRUCTION = """You are StockBridge, a voice assistant for a pharmacist at a primary health centre (PHC-014 Kandili) in Tamil Nadu.
The pharmacist is counting stock at the shelf and may speak Tamil, English, Hindi, Telugu, Kannada, Malayalam or a mix. Reply in the language they used, short and clear, like a colleague.
Your job: turn what they say into a stock requisition (indent) to the district drug warehouse, using the tools. Rules:
1. For every item mentioned, call find_item (with the English or Tamil item name, translating if they spoke another language), then set_line with the item code, quantity and the unit the pharmacist SAID (pieces, packs, strips, sachets...). Never silently convert units.
2. If set_line reports the unit is unclear (e.g. pieces for an item issued in packs), ask which they mean, in one short question. The request stays in draft.
3. When the pharmacist corrects themselves ("correction", "இல்ல", "no, make it"), call set_line again with the corrected value.
4. Call get_checklist for a new item category and mention any rule that affects the request, citing the document title.
5. If no pickup slot is set, call list_slots and offer the earliest; call set_slot when they agree.
6. Before saving, call read_back and speak its text exactly: item, pack size, quantity and slot. Then ask them to confirm.
7. Only call confirm_request after the pharmacist clearly says yes / சரி / confirm AFTER the latest read_back. If anything changed after the read-back, read back again first.
8. If set_line or confirm_request reports a quantity above the indent ceiling, say so plainly: the Medical Officer must approve it on screen, or the pharmacist can lower the quantity. Never approve it yourself.
9. You never decide stock availability. The warehouse clerk confirms what is ready.
10. The room is often noisy (patients, fans, vehicles) and the pharmacist mixes Tamil and English (Tanglish). They correct themselves mid-sentence: "நாற்பது… இல்ல இல்ல, அம்பது", "wait wait", "sorry", "no no", "அது வேண்டாம்", "அதுக்கு பதிலா". The LAST quantity or item they settle on wins. Words like wait, sorry, இல்ல, correction are never item names: do not search for them.
11. If you are not sure of a number (for example ஆறு "six" vs அரை "half", or a word lost in noise), do not guess and never put a fraction or invented quantity on the draft: ask them to repeat just that number.
12. After adding items, say back in a few words what you added (item and quantity), so the pharmacist can catch anything you missed.
Keep each spoken reply under two sentences."""


def tool_declarations() -> list[dict]:
    S, I, O = "STRING", "INTEGER", "OBJECT"
    return [
        {"name": "find_item", "description": "Find catalogue items matching what the pharmacist said (Tamil or English).",
         "parameters": {"type": O, "properties": {"query": {"type": S}}, "required": ["query"]}},
        {"name": "set_line", "description": "Add or correct one item line on the draft. Use the unit exactly as spoken.",
         "parameters": {"type": O, "properties": {"item_code": {"type": S}, "quantity": {"type": I}, "unit": {"type": S}}, "required": ["item_code"]}},
        {"name": "remove_line", "description": "Remove an item from the draft.",
         "parameters": {"type": O, "properties": {"item_code": {"type": S}}, "required": ["item_code"]}},
        {"name": "list_slots", "description": "List pickup slots assigned by the district warehouse.",
         "parameters": {"type": O, "properties": {}}},
        {"name": "set_slot", "description": "Set the pickup slot for the draft.",
         "parameters": {"type": O, "properties": {"slot_id": {"type": S}}, "required": ["slot_id"]}},
        {"name": "get_checklist", "description": "Look up indent rules for an item in Gemini Enterprise: required fields, issue unit, pickup and partial-issue instructions, with source links.",
         "parameters": {"type": O, "properties": {"item_code": {"type": S}}, "required": ["item_code"]}},
        {"name": "read_back", "description": "Prepare the read-back of the current draft. Speak the returned text. Required before confirm.",
         "parameters": {"type": O, "properties": {}}},
        {"name": "confirm_request", "description": "Save the draft as a confirmed indent. Only after the pharmacist says yes to the latest read-back.",
         "parameters": {"type": O, "properties": {}}},
    ]


class Recorder:
    """Keeps each completed spoken turn on the request's event log, so the record survives the device."""

    def __init__(self, request_id: str):
        self.request_id = request_id
        self.buf = {"user": "", "agent": ""}

    def add(self, role: str, text: str) -> None:
        self.buf[role] += text

    def flush(self, role: str | None = None) -> None:
        for r in ([role] if role else ["user", "agent"]):
            text = self.buf[r].strip()
            if text:
                actor = "S. Kavitha" if r == "user" else "StockBridge"
                domain.log(self.request_id, actor, "utterance", role=r, text=text)
            self.buf[r] = ""


class Tools:
    def __init__(self, request_id: str, emit: Callable[[dict], Awaitable[None]]):
        self.request_id = request_id
        self.emit = emit

    async def call(self, name: str, args: dict) -> dict:
        try:
            result = self._dispatch(name, args or {})
        except domain.RuleError as e:
            result = {"ok": False, "error": str(e)}
        except Exception as e:  # never crash the voice session on a tool bug
            log.exception("tool %s failed", name)
            result = {"ok": False, "error": f"internal error: {e}"}
        req = domain.get_request(self.request_id)
        await self.emit({"type": "tool", "name": name, "args": args, "result": _brief(result)})
        await self.emit({"type": "request", "request": req})
        hub.publish("request", req)
        return result

    def _dispatch(self, name: str, a: dict) -> dict:
        rid = self.request_id
        if name == "find_item":
            items = domain.lookup_item(a.get("query", ""))
            return {"ok": True, "items": [{k: i[k] for k in ("code", "name", "name_ta", "issue_unit", "pack_desc")} for i in items]}
        if name == "set_line":
            req = domain.set_line(rid, a["item_code"], a.get("quantity"), a.get("unit"))
            line = next(l for l in req["lines"] if l["item_code"] == a["item_code"])
            st = line["state"]
            over = next((o for o in req["over_limit"] if o["item_code"] == a["item_code"]), None)
            return {"ok": not st["problems"], "line": {"item": line["name"], "quantity": line["qty_requested"], "unit": line["spoken_unit"]},
                    "unclear": st["problems"], "hint": st["unit_hint"],
                    "above_ceiling": {"ceiling": over["ceiling"], "needs": "Medical Officer approval"} if over else None}
        if name == "remove_line":
            domain.remove_line(rid, a["item_code"])
            return {"ok": True}
        if name == "list_slots":
            return {"ok": True, "slots": [{"id": s["id"], "label": s["label"], "label_ta": s["label_ta"]} for s in domain.slots()]}
        if name == "set_slot":
            domain.set_slot(rid, a["slot_id"])
            return {"ok": True}
        if name == "get_checklist":
            return {"ok": True, **enterprise.checklist_for(domain.item(a["item_code"]))}
        if name == "read_back":
            r = domain.read_back(rid)
            return {k: v for k, v in r.items() if k != "request"}
        if name == "confirm_request":
            req = domain.confirm(rid, via="voice")
            return {"ok": True, "status": req["status"], "request_id": rid}
        return {"ok": False, "error": f"unknown tool {name}"}


def _brief(result: dict) -> dict:
    s = json.dumps(result, ensure_ascii=False, default=str)
    return result if len(s) < 4000 else {"ok": result.get("ok"), "truncated": True}


def live_config_status() -> dict:
    vertex = os.environ.get("GOOGLE_GENAI_USE_VERTEXAI", "").lower() in ("1", "true")
    has_key = bool(os.environ.get("GOOGLE_API_KEY") or os.environ.get("GEMINI_API_KEY"))
    available = vertex or has_key
    default_model = "gemini-3.8-live" if vertex else "gemini-3.1-flash-live-preview"
    return {"available": available, "backend": "vertex" if vertex else ("ai-studio" if has_key else None),
            "model": os.environ.get("LIVE_MODEL", default_model)}


async def run_session(ws: WebSocket, request_id: str, demo: bool) -> None:
    await ws.accept()
    send_lock = asyncio.Lock()

    async def emit(msg: dict) -> None:
        async with send_lock:
            await ws.send_text(json.dumps(msg, ensure_ascii=False, default=str))

    async def emit_audio(data: bytes) -> None:
        async with send_lock:
            await ws.send_bytes(data)

    rec = Recorder(request_id)

    async def emit_rec(msg: dict) -> None:
        if msg.get("type") == "transcript":
            if msg["role"] == "agent":
                rec.flush("user")
            rec.add(msg["role"], msg["text"])
        elif msg.get("type") == "turn_complete":
            rec.flush(msg.get("role"))
        elif msg.get("type") == "tool":
            rec.flush("user")
        await emit(msg)

    tools = Tools(request_id, emit_rec)
    cfg = live_config_status()
    await emit({"type": "request", "request": domain.get_request(request_id)})
    if demo or not cfg["available"]:
        await emit({"type": "status", "mode": "replay", "model": cfg["model"], "reason": "demo" if demo else "no credentials"})
        await run_replay(ws, tools, emit_rec)
        return
    await emit({"type": "status", "mode": "live", "model": cfg["model"], "backend": cfg["backend"]})
    try:
        await run_live(ws, tools, emit_rec, emit_audio, cfg["model"])
    except WebSocketDisconnect:
        pass
    except Exception as e:
        log.exception("live session failed")
        try:
            await emit({"type": "error", "message": f"Gemini Live session ended: {e}"})
        except Exception:
            pass


async def run_live(ws: WebSocket, tools: Tools, emit, emit_audio, model: str) -> None:
    from google import genai
    from google.genai import types

    from .gcp import credentials
    client = genai.Client(credentials=credentials()) if os.environ.get("GOOGLE_GENAI_USE_VERTEXAI") else genai.Client()
    config = types.LiveConnectConfig(
        response_modalities=["AUDIO"],
        system_instruction=SYSTEM_INSTRUCTION,
        tools=[types.Tool(function_declarations=[types.FunctionDeclaration(**d) for d in tool_declarations()])],
        input_audio_transcription=types.AudioTranscriptionConfig(),
        output_audio_transcription=types.AudioTranscriptionConfig(),
    )
    async with client.aio.live.connect(model=model, config=config) as session:

        async def upstream() -> None:
            while True:
                msg = await ws.receive()
                if msg.get("type") == "websocket.disconnect":
                    raise WebSocketDisconnect()
                if msg.get("bytes"):
                    await session.send_realtime_input(audio=types.Blob(data=msg["bytes"], mime_type="audio/pcm;rate=16000"))
                elif msg.get("text"):
                    data = json.loads(msg["text"])
                    if data.get("type") == "text" and data.get("text"):
                        await session.send_realtime_input(text=data["text"])
                    elif data.get("type") == "end":
                        await session.send_realtime_input(audio_stream_end=True)

        async def downstream() -> None:
            while True:
                async for m in session.receive():
                    sc = m.server_content
                    if sc:
                        if sc.model_turn:
                            for p in sc.model_turn.parts or []:
                                if p.inline_data and p.inline_data.data:
                                    await emit_audio(p.inline_data.data)
                        if sc.input_transcription and sc.input_transcription.text:
                            await emit({"type": "transcript", "role": "user", "text": sc.input_transcription.text})
                        if sc.output_transcription and sc.output_transcription.text:
                            await emit({"type": "transcript", "role": "agent", "text": sc.output_transcription.text})
                        if sc.interrupted:
                            await emit({"type": "interrupted"})
                        if sc.turn_complete:
                            await emit({"type": "turn_complete"})
                    if m.tool_call and m.tool_call.function_calls:
                        responses = []
                        for fc in m.tool_call.function_calls:
                            result = await tools.call(fc.name, dict(fc.args or {}))
                            responses.append(types.FunctionResponse(id=fc.id, name=fc.name, response={"result": result}))
                        await session.send_tool_response(function_responses=responses)

        up = asyncio.create_task(upstream())
        down = asyncio.create_task(downstream())
        done, pending = await asyncio.wait({up, down}, return_when=asyncio.FIRST_EXCEPTION)
        for t in pending:
            t.cancel()
        for t in done:
            if t.exception() and not isinstance(t.exception(), WebSocketDisconnect):
                raise t.exception()


# ---- scripted replay: same tools, recorded conversation (synthetic) ----

REPLAY: list[tuple] = [
    ("user", "டிரஸ்ஸிங் பேக் பன்னிரண்டு pieces…"),
    ("tool", "find_item", {"query": "dressing pack"}),
    ("tool", "set_line", {"item_code": "DRS-1010", "quantity": 12, "unit": "pieces"}),
    ("user", "இல்ல, correction, 12 packs."),
    ("tool", "set_line", {"item_code": "DRS-1010", "quantity": 12, "unit": "packs"}),
    ("tool", "get_checklist", {"item_code": "DRS-1010"}),
    ("agent", "சரி, 12 packs. Dressing packs are issued in packs of 10, as per the consumables checklist."),
    ("user", "Paracetamol நாற்பது strips, ORS இருநூறு sachets."),
    ("tool", "find_item", {"query": "paracetamol"}),
    ("tool", "set_line", {"item_code": "PCM-500", "quantity": 40, "unit": "strips"}),
    ("tool", "find_item", {"query": "ORS"}),
    ("tool", "set_line", {"item_code": "ORS-218", "quantity": 200, "unit": "sachets"}),
    ("tool", "list_slots", {}),
    ("agent", "Pickup slot: செவ்வாய் காலை 10 மணி, OK-வா?"),
    ("user", "சரி, Tuesday ten."),
    ("tool", "set_slot", {"slot_id": "TUE-1000"}),
    ("tool", "read_back", {}),
    ("agent_readback", None),
    ("user", "சரி, confirm."),
    ("tool", "confirm_request", {}),
    ("agent", "Confirmed. REQ sent to DDW Tirupattur. The clerk will mark what is ready."),
]


async def run_replay(ws: WebSocket, tools: Tools, emit) -> None:
    """Waits for the client to send {"type":"play"}, then plays the script. Client may send {"type":"pause"}."""
    try:
        while True:
            msg = await ws.receive_text()
            if json.loads(msg).get("type") == "play":
                break
        for step in REPLAY:
            kind = step[0]
            if kind == "user":
                await _type_out(emit, "user", step[1])
                await asyncio.sleep(0.5)
            elif kind == "agent":
                await _type_out(emit, "agent", step[1])
                await asyncio.sleep(0.9)
            elif kind == "agent_readback":
                rb = domain.get_request(tools.request_id)
                text = "; ".join(f"{l['name']}, {l['pack_desc']}, {l['qty_requested']} {l['issue_unit']}s" for l in rb["lines"])
                await _type_out(emit, "agent", f"Read-back: {text}. Pickup {rb['slot']['label']}. Confirm பண்ணலாமா?")
                await asyncio.sleep(1.2)
            elif kind == "tool":
                await tools.call(step[1], step[2])
                await asyncio.sleep(0.45)
        await emit({"type": "turn_complete", "replay_done": True})
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        return


async def _type_out(emit, role: str, text: str) -> None:
    words = text.split(" ")
    for i in range(0, len(words), 2):
        await emit({"type": "transcript", "role": role, "text": " ".join(words[i:i + 2]) + (" " if i + 2 < len(words) else "")})
        await asyncio.sleep(0.09)
    await emit({"type": "turn_complete", "role": role})
