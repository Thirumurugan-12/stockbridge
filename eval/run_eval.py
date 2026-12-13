"""Play every test clip into a running StockBridge backend over the same WebSocket the
browser uses (/ws/live -> Gemini Live), in real time, then score the saved draft.

Measured per clip (all times from the moment the pharmacist stops speaking, so they
include Gemini's own end-of-turn detection under noise):
  first_audio_s  first audio byte of Gemini's spoken reply
  first_tool_s   first tool call (find_item / set_line ...)
  final_line_s   the last set_line/remove_line, i.e. when the draft on screen is final

Scoring: the draft's lines are read back from the API. A clip passes when every expected
item is there with the right quantity and unit and nothing else is on the draft. For
unit_check clips the spoken unit ("pieces") must be kept and the line left unclear, never
silently converted; we also record whether Gemini asked about it.

Note: the browser applies echo cancellation, noise suppression and auto gain before audio
reaches Gemini. This harness sends the raw noisy audio, so it is a harder test.

usage: uv run --with numpy --with websockets --with httpx python run_eval.py [--base http://127.0.0.1:8791] [--only C1,M2] [--conditions clean] [--par 4] [--tag baseline]
"""
import argparse, asyncio, json, time, wave, statistics
from pathlib import Path
import httpx, websockets

HERE = Path(__file__).parent
FRAME = 640  # 20 ms of 16 kHz PCM16
UNITS = {"pack": {"pack", "packs", "packet", "packets", "box", "boxes", "பேக்", "பாக்கெட்", "பெட்டி"},
         "strip": {"strip", "strips", "ஸ்ட்ரிப்", "அட்டை"}, "sachet": {"sachet", "sachets", "சாஷே"},
         "bottle": {"bottle", "bottles", "பாட்டில்"}, "piece": {"piece", "pieces", "pcs", "nos", "tablet", "tablets", "பீஸ்"}}


def canon(u):
    u = (u or "").strip().lower()
    return next((k for k, v in UNITS.items() if u in v), u)


async def run_clip(base, clip, case, outdir, sem):
    async with sem:
        async with httpx.AsyncClient(base_url=base, timeout=30) as http:
            rid = (await http.post("/api/requests")).json()["id"]
            pcm = wave.open(str(HERE / "clips" / clip["file"])).readframes(10 ** 9)
            ws_url = base.replace("http", "ws") + f"/ws/live?request_id={rid}"
            ev, agent_audio, user_tx, agent_tx = [], bytearray(), [], []
            async with websockets.connect(ws_url, max_size=None) as ws:
                while True:  # wait for live status
                    m = json.loads(await ws.recv())
                    if m.get("type") == "status":
                        assert m["mode"] == "live", m
                        break
                t0 = time.monotonic()
                s_end = clip["speech_end"]
                state = {"last": None, "turn_done": False, "stop": False}

                async def send():
                    i = 0
                    while i < len(pcm) and not state["stop"]:
                        target = t0 + (i / 2) / 16000
                        await asyncio.sleep(max(0, target - time.monotonic()))
                        await ws.send(pcm[i:i + FRAME]); i += FRAME
                    state["stop"] = True

                async def recv():
                    while not state["stop"]:
                        try:
                            m = await asyncio.wait_for(ws.recv(), 0.25)
                        except asyncio.TimeoutError:
                            m = None
                        now = time.monotonic() - t0
                        if m is not None:
                            state["last"] = now
                            if isinstance(m, bytes):
                                if not agent_audio or ev[-1:] and ev[-1][1] != "audio":
                                    ev.append((now, "audio", None))
                                agent_audio.extend(m)
                            else:
                                d = json.loads(m)
                                if d["type"] == "tool":
                                    ev.append((now, "tool", {"name": d["name"], "args": d["args"], "result": d["result"]}))
                                elif d["type"] == "transcript":
                                    (user_tx if d["role"] == "user" else agent_tx).append((now, d["text"]))
                                elif d["type"] == "turn_complete":
                                    ev.append((now, "turn_complete", None))
                                    if now > s_end:
                                        state["turn_done"] = True
                                elif d["type"] == "error":
                                    ev.append((now, "error", d.get("message")))
                                    state["stop"] = True
                        if state["turn_done"] and state["last"] and now - state["last"] > 3.0:
                            state["stop"] = True
                        if now > s_end + 20:
                            state["stop"] = True

                await asyncio.gather(send(), recv())
            req = (await http.get(f"/api/requests/{rid}")).json()

    after = [e for e in ev if e[0] >= s_end - 0.3]
    def first(kind, names=None):
        for t, k, d in after:
            if k == kind and (names is None or d["name"] in names):
                return round(t - s_end, 2)
    edits = [t for t, k, d in ev if k == "tool" and d["name"] in ("set_line", "remove_line")]
    lines = {l["item_code"]: {"qty": l["qty_requested"], "unit": canon(l["spoken_unit"]), "problems": l["state"]["problems"]} for l in req["lines"]}
    exp = case["expect"]
    if case["kind"] == "unit_check":
        ok_lines = all(c in lines and lines[c]["qty"] == q and lines[c]["unit"] == u and "unit" in lines[c]["problems"] for c, (q, u) in exp.items())
    else:
        ok_lines = all(c in lines and lines[c]["qty"] == q and lines[c]["unit"] == u and not lines[c]["problems"] for c, (q, u) in exp.items())
    extra = sorted(set(lines) - set(exp))
    item_hits = sum(1 for c, (q, u) in exp.items() if c in lines and lines[c]["qty"] == q and lines[c]["unit"] == u)
    said = "".join(t for _, t in agent_tx)
    asked = "?" in said or any(w in said.lower() for w in ("pack", "பேக்", "which", "எத்தனை", "pieces", "பீஸ்"))
    res = {"case": case["id"], "kind": case["kind"], "condition": clip["condition"], "request_id": rid,
           "pass": bool(ok_lines and not extra), "item_hits": item_hits, "items_expected": len(exp), "extra_lines": extra,
           "lines": lines, "first_audio_s": first("audio"), "first_tool_s": first("tool"),
           "final_line_s": round(max(edits) - s_end, 2) if edits else None,
           "asked_about_unit": asked if case["kind"] == "unit_check" else None,
           "heard": "".join(t for _, t in user_tx).strip(), "said": said.strip(),
           "tools": [(round(t - s_end, 2), d["name"], d["args"]) for t, k, d in ev if k == "tool"],
           "errors": [d for t, k, d in ev if k == "error"], "agent_audio_s": round(len(agent_audio) / 48000, 2),
           "session_s": round((state["last"] or 0), 2)}
    with wave.open(str(outdir / f"{case['id']}__{clip['condition']}__gemini.wav"), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000); w.writeframes(bytes(agent_audio))
    print(f"{res['case']:3} {res['condition']:14} {'PASS' if res['pass'] else 'FAIL'}  audio {res['first_audio_s']}s  final {res['final_line_s']}s  lines {lines}", flush=True)
    return res


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8791")
    ap.add_argument("--only"); ap.add_argument("--conditions"); ap.add_argument("--par", type=int, default=4)
    ap.add_argument("--tag", default="run")
    a = ap.parse_args()
    cases = {c["id"]: c for c in json.loads((HERE / "cases.json").read_text())["cases"]}
    clips = json.loads((HERE / "clips" / "index.json").read_text())
    if a.only:
        clips = [c for c in clips if c["case"] in a.only.split(",")]
    if a.conditions:
        clips = [c for c in clips if c["condition"] in a.conditions.split(",")]
    outdir = HERE / "results" / a.tag; outdir.mkdir(parents=True, exist_ok=True)
    sem = asyncio.Semaphore(a.par)

    async def safe(c):
        try:
            return await run_clip(a.base, c, cases[c["case"]], outdir, sem)
        except Exception as e:
            print("ERROR", c["file"], repr(e), flush=True)
            return {"case": c["case"], "condition": c["condition"], "kind": cases[c["case"]]["kind"], "pass": False, "error": repr(e)}
    results = await asyncio.gather(*[safe(c) for c in clips])
    (outdir / "results.json").write_text(json.dumps(results, ensure_ascii=False, indent=1))
    ok = sum(r["pass"] for r in results)
    print(f"\n{ok}/{len(results)} passed")


if __name__ == "__main__":
    asyncio.run(main())
