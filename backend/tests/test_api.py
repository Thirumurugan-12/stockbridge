import json

from fastapi.testclient import TestClient

from app import db, main


def test_replay_session_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "t.db")
    db._local.__dict__.clear()
    monkeypatch.setattr(main.live.asyncio, "sleep", _nosleep)
    with TestClient(main.app) as c:
        rid = c.post("/api/requests").json()["id"]
        with c.websocket_connect(f"/ws/live?request_id={rid}&demo=1") as ws:
            assert json.loads(ws.receive_text())["type"] == "request"
            assert json.loads(ws.receive_text())["mode"] == "replay"
            ws.send_text(json.dumps({"type": "play"}))
            while True:
                m = json.loads(ws.receive_text())
                if m.get("replay_done"):
                    break
        req = c.get(f"/api/requests/{rid}").json()
        assert req["status"] == "confirmed"
        assert [l["qty_requested"] for l in req["lines"]] == [12, 40, 200]
        r = c.post(f"/api/requests/{rid}/ack", json={"ready": {"DRS-1010": 8, "PCM-500": 40, "ORS-218": 200}}).json()
        assert r["totals"] == {"requested": 252, "ready": 248, "outstanding": 4}
        assert c.post(f"/api/requests/{rid}/ack", json={"ready": {"DRS-1010": 99, "PCM-500": 40, "ORS-218": 200}}).status_code == 409


async def _nosleep(*_):
    return None
