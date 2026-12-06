"""StockBridge API: REST for both roles, SSE for live updates, WebSocket for voice."""
from __future__ import annotations

import asyncio
import html
import logging
import re
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[2] / ".env")

from fastapi import FastAPI, HTTPException, Query, WebSocket
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse

from . import brief, db, domain, enterprise, live
from .events import hub

logging.basicConfig(level=logging.INFO)
ROOT = Path(__file__).resolve().parents[2]
DIST = ROOT / "frontend" / "dist"

@asynccontextmanager
async def lifespan(_app):
    db.init()
    yield


app = FastAPI(title="StockBridge", docs_url="/api/docs", openapi_url="/api/openapi.json", lifespan=lifespan)


@app.exception_handler(domain.RuleError)
async def _rule_error(_, exc: domain.RuleError):
    from fastapi.responses import JSONResponse
    return JSONResponse(status_code=409, content={"detail": str(exc)})


def _publish(req: dict) -> dict:
    hub.publish("request", req)
    return req


class LineIn(BaseModel):
    quantity: int | None = Field(default=None, ge=0)
    unit: str | None = None


class SlotIn(BaseModel):
    slot_id: str


class ApproveIn(BaseModel):
    actor: str = domain.MEDICAL_OFFICER
    note: str = ""


class ShareIn(BaseModel):
    channel: str = Field(default="whatsapp", pattern="^(whatsapp|print|download)$")
    audience: str = Field(default="", max_length=60)
    actor: str = Field(default="S. Kavitha", max_length=60)


class AckIn(BaseModel):
    ready: dict[str, int]
    actor: str = "R. Murugan"


@app.get("/api/health")
def health():
    return {"ok": True, "live": live.live_config_status(), "enterprise": enterprise.status()}


@app.get("/api/items")
def items(q: str = ""):
    return domain.lookup_item(q, limit=10) if q else [dict(r) for r in db.connect().execute("SELECT * FROM items")]


@app.get("/api/slots")
def slots():
    return domain.slots()


@app.get("/api/requests")
def requests(status: str | None = None):
    return domain.list_requests(status)


@app.get("/api/requests/{rid}")
def get_request(rid: str):
    try:
        return domain.get_request(rid)
    except domain.RuleError as e:
        raise HTTPException(404, str(e))


@app.post("/api/requests")
def new_request():
    return _publish(domain.new_draft())


@app.put("/api/requests/{rid}/lines/{code}")
def put_line(rid: str, code: str, body: LineIn):
    return _publish(domain.set_line(rid, code, body.quantity, body.unit, via="hand"))


@app.delete("/api/requests/{rid}/lines/{code}")
def delete_line(rid: str, code: str):
    return _publish(domain.remove_line(rid, code))


@app.put("/api/requests/{rid}/slot")
def put_slot(rid: str, body: SlotIn):
    return _publish(domain.set_slot(rid, body.slot_id))


@app.post("/api/requests/{rid}/read-back")
def read_back(rid: str):
    r = domain.read_back(rid)
    _publish(r["request"])
    return r


@app.post("/api/requests/{rid}/confirm")
def confirm(rid: str):
    return _publish(domain.confirm(rid, via="tap"))


@app.post("/api/requests/{rid}/approve")
def approve(rid: str, body: ApproveIn):
    return _publish(domain.approve(rid, body.actor, body.note))


@app.post("/api/requests/{rid}/shared")
def shared(rid: str, body: ShareIn):
    return _publish(domain.record_share(rid, body.channel, body.audience, body.actor))


@app.get("/api/requests/{rid}/record.json")
def record(rid: str):
    try:
        req = domain.get_request(rid)
    except domain.RuleError as e:
        raise HTTPException(404, str(e))
    return JSONResponse(req, headers={"Content-Disposition": f'attachment; filename="{rid}-record.json"'})


@app.get("/api/audit.csv")
def audit_csv():
    import csv
    import io
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["request_id", "at", "actor", "kind", "detail"])
    for e in db.connect().execute("SELECT request_id, at, actor, kind, detail FROM events ORDER BY id"):
        w.writerow([e["request_id"], e["at"], e["actor"], e["kind"], e["detail"]])
    return Response("\ufeff" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="stockbridge-audit.csv"'})


@app.get("/api/brief")
def daily_brief():
    return brief.brief()


@app.post("/api/requests/{rid}/ack")
def ack(rid: str, body: AckIn):
    return _publish(domain.acknowledge(rid, body.ready, body.actor))


@app.post("/api/requests/{rid}/picked-up")
def picked_up(rid: str):
    return _publish(domain.mark_picked_up(rid))


@app.get("/api/checklist/{code}")
def checklist(code: str):
    return enterprise.checklist_for(domain.item(code))


@app.post("/api/reset")
def reset():
    db.init(reset=True)
    hub.publish("reset", {})
    return {"ok": True}


@app.get("/api/events")
async def events():
    q = hub.subscribe()

    async def gen():
        try:
            while True:
                try:
                    msg = await asyncio.wait_for(q.get(), timeout=15)
                    yield {"event": "update", "data": msg}
                except asyncio.TimeoutError:
                    yield {"event": "ping", "data": "{}"}
        finally:
            hub.unsubscribe(q)

    return EventSourceResponse(gen())


@app.websocket("/ws/live")
async def ws_live(ws: WebSocket, request_id: str = Query(...), demo: bool = Query(False)):
    await live.run_session(ws, request_id, demo)


@app.get("/sources/{name}", response_class=HTMLResponse)
def source_doc(name: str):
    path = (enterprise.DOCS_DIR / name).resolve()
    if path.parent != enterprise.DOCS_DIR.resolve() or not path.exists():
        raise HTTPException(404)
    out = []
    for line in path.read_text().splitlines():
        t = html.escape(line)
        t = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", t)
        if line.startswith("## "):
            anchor = line[3:].split(" ")[0] if re.match(r"^\d", line[3:]) else line[3:].lower().replace(" ", "-")
            out.append(f'<h2 id="{html.escape(anchor)}">{t[3:]}</h2>')
        elif line.startswith("# "):
            out.append(f"<h1>{t[2:]}</h1>")
        elif line.startswith("&gt; "):
            out.append(f"<p class=note>{t[5:]}</p>")
        elif line.startswith("- "):
            out.append(f"<li>{t[2:]}</li>")
        elif line.strip():
            out.append(f"<p>{t}</p>")
    css = ("body{font:17px/1.6 'Hind Madurai',system-ui,sans-serif;max-width:70ch;margin:48px auto;padding:0 24px;color:#1A1A1A;background:#F4F4F2}"
           "h1{font-size:28px;line-height:1.2}h2{margin-top:32px;font-size:20px}h2:target{background:#FCEFC7;outline:6px solid #FCEFC7}"
           ".note{background:#111;color:#F2F2F2;padding:10px 14px;border-radius:4px;font-size:14px}")
    return f"<!doctype html><meta charset=utf-8><title>{html.escape(name)}</title><style>{css}</style>{''.join(out)}"


if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}")
    def spa(path: str):
        f = DIST / path
        if path and f.is_file() and DIST in f.resolve().parents:
            return FileResponse(f)
        return FileResponse(DIST / "index.html")
