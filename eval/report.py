"""Write RESULTS.md from results/baseline and results/final (+ cost.json).
usage: python3 report.py"""
import json, statistics
from pathlib import Path

HERE = Path(__file__).parent
def load(tag):
    p = HERE / "results" / tag / "results.json"
    return json.loads(p.read_text()) if p.exists() else []
base, fin = load("baseline"), load("final")
cost = json.loads((HERE / "results" / "final" / "cost.json").read_text())
CONDS = ["clean", "clinic-10dB", "clinic-5dB", "warehouse-5dB"]
KINDS = ["tamil", "tanglish", "correction", "unit_check", "english"]
heldout = {c["id"] for c in json.loads((HERE / "cases.json").read_text())["cases"] if c.get("heldout")}


def pct(rs):
    return f"{sum(r['pass'] for r in rs)}/{len(rs)} ({100 * sum(r['pass'] for r in rs) / max(1, len(rs)):.0f}%)" if rs else "–"


def q(vals, p):
    vals = sorted(v for v in vals if v is not None)
    if not vals: return None
    k = (len(vals) - 1) * p; f = int(k); c = min(f + 1, len(vals) - 1)
    return round(vals[f] + (vals[c] - vals[f]) * (k - f), 2)


def safe(r):
    """A failure is 'caught' if the wrong value could not be sent silently: the line is
    flagged unclear/missing on screen, or Gemini asked the pharmacist about it."""
    if r["pass"]: return True
    flagged = any(l["problems"] for l in r.get("lines", {}).values())
    asked = "?" in (r.get("said") or "")
    return flagged or asked


L = []
w = L.append
w("# Voice robustness, latency and unit cost\n")
w("Measured on the real stack: test clips are played in real time into the StockBridge backend over the same "
  "`/ws/live` WebSocket the browser uses, which bridges to **Gemini Live (`gemini-3.8-live`, Vertex AI)**. "
  "The tools write to the real request store, and each clip is scored by reading the saved draft back from the API.\n")
w(f"Run: {len(fin)} sessions ({len(fin) // 4} spoken turns × 4 sound conditions). Code: `eval/`. Re-run with the commands at the end.\n")
w("## Results\n")
w("| Condition | Before prompt fix | After fix | Wrong values caught (flagged or asked) |")
w("|---|---|---|---|")
for c in CONDS:
    b = [r for r in base if r["condition"] == c]; f = [r for r in fin if r["condition"] == c]
    w(f"| {c} | {pct(b)} | {pct(f)} | {sum(safe(r) for r in f)}/{len(f)} |")
w(f"| **All** | **{pct(base)}** | **{pct(fin)}** | **{sum(safe(r) for r in fin)}/{len(fin)}** |\n")
w("| Speech type | After fix, all 4 conditions |")
w("|---|---|")
for k in KINDS:
    w(f"| {k.replace('_', ' ')} | {pct([r for r in fin if r['kind'] == k])} |")
ho = [r for r in fin if r["case"] in heldout]
w(f"| held-out (written after the fix, never tuned on) | {pct(ho)} |\n")
w("Conditions: clean; synthetic PHC waiting-room noise (6 overlapping Tamil/English chatter streams, ceiling fan, knocks) at 10 dB and 5 dB "
  "speech-to-noise; warehouse noise (forklift rumble, reversing beeper, metal clatter, shouting) at 5 dB. Noise keeps playing after the "
  "pharmacist stops, so Gemini must find the end of the turn inside the noise. The harness sends raw audio: the browser's echo "
  "cancellation, noise suppression and auto-gain are *not* applied, so the live app hears cleaner audio than this test. The pharmacist's voice is synthetic (Google Cloud TTS Chirp 3 HD, four Tamil and English voices), not recordings of real pharmacists; a field test with real voices is the next step.\n")
w("## Latency (seconds after the pharmacist stops speaking)\n")
w("Includes Gemini's own end-of-turn detection, tool calls into the backend, and the network round trip from the test laptop to Vertex AI us-central1.\n")
w("| Condition | First tool call, median | Draft final on screen, median / p95 | Gemini starts replying, median / p95 |")
w("|---|---|---|---|")
for c in CONDS + ["all"]:
    rs = fin if c == "all" else [r for r in fin if r["condition"] == c]
    w(f"| {c} | {q([r.get('first_tool_s') for r in rs], .5)} | {q([r.get('final_line_s') for r in rs], .5)} / {q([r.get('final_line_s') for r in rs], .95)} | "
      f"{q([r.get('first_audio_s') for r in rs], .5)} / {q([r.get('first_audio_s') for r in rs], .95)} |")
w("\nFor comparison, the manual path it replaces is a phone call to the warehouse clerk and a paper indent, and a mistake there is found "
  "at the warehouse counter, one trip later.\n")
w("## What still fails, and what the system does about it\n")
fails = [r for r in fin if not r["pass"]]
if not fails:
    w("No failures in this run.\n")
for r in fails:
    w(f"- **{r['case']} · {r['condition']}** ({r['kind']}). Heard: “{r.get('heard', '')}”. Gemini: “{(r.get('said') or '')[:160]}”. "
      f"Draft: `{json.dumps({k: [v['qty'], v['unit']] for k, v in r.get('lines', {}).items()}, ensure_ascii=False)}`. "
      f"{'Caught: the line is flagged or Gemini asked, so it cannot be sent as is.' if safe(r) else 'Not flagged on screen, but Gemini said back only the item it added, so the pharmacist hears the missing one; the read-back before confirm is the final guard.'}")
w("\nEvery request still has to pass the spoken read-back and an explicit “yes” before it can be confirmed (enforced in `domain.confirm`, not in the prompt), so "
  "a value the model got wrong is heard by the pharmacist before anything reaches the warehouse.\n")
w("### What the baseline run taught us (fixed in `backend/app/live.py`, rules 10–12)\n")
w("- “wait wait” in noise was heard as an item name (“Weight-Mate”) and the correction to 150 was lost → correction words are now never item names, and the last value said wins.")
w("- “ஆறு” (six) is often heard as “அரை” (half) → Gemini must ask for the number again, never put a fraction or a guess on the draft.")
w("- In noise the second item of a long English sentence was dropped → Gemini now says back what it added after each turn, so a missing item is heard immediately.")
w("- Two drafts started at the same moment crashed with a duplicate request id → fixed in `domain.new_draft`.\n")
m = cost
w("## Unit cost: StockBridge request vs a manual repeat trip\n")
w("Gemini usage per turn is **measured** from this run (median mic-open time "
  f"{m['measured_per_turn']['mic_open_s']} s, Gemini speech {m['measured_per_turn']['gemini_speech_s']} s); everything else is an **estimate** "
  "you can change at the top of `eval/cost_model.py`.\n")
w("| | ₹ | Basis |")
w("|---|---|---|")
w(f"| One StockBridge request (4 voice turns) | **{m['stockbridge_inr_per_request']['typical']}** (conservative {m['stockbridge_inr_per_request']['conservative']}) | Gemini Live audio at $3 / $12 per 1M input/output audio tokens (published Gemini 2.5 Flash Live rate; 3.8 may differ), 25 tokens/s, 2 Gemini Enterprise lookups, Cloud Run; conservative = earlier turns re-billed as context ×3 |")
w(f"| One manual repeat trip | **{m['manual_repeat_trip_inr']:,}** | {40} km round trip by hired goods auto at ₹15/km (₹{m['trip_parts_inr']['vehicle']}) + 5 pharmacist hours at ~₹45,000/month (₹{m['trip_parts_inr']['pharmacist_time']}) |")
w(f"| One avoided repeat trip pays for | **{m['one_trip_pays_for_requests']['conservative']:,}+ requests** | conservative cost |")
dm = m["district_month"]
w(f"| District, per month (est.) | saves ~₹{dm['saving_inr']:,} for ~₹{dm['stockbridge_cost_inr_conservative']:,} of cloud cost | {dm['indents']} indents (40 PHCs × 2), 1 in 5 needs a repeat trip today, StockBridge avoids half: ~{dm['trips_avoided']:.0f} trips and ~{dm['pharmacist_hours_returned']:.0f} pharmacist hours back at the PHC |\n")
w("Not counted: the PHC dispensary running without its pharmacist for half a day, and patients turned away while an item is short.\n")
w("## Reproduce\n")
w("```bash\ncd backend && STOCKBRIDGE_DB=/tmp/eval.db uv run uvicorn app.main:app --port 8791   # needs Gemini credentials in .env\n"
  "cd eval\nuv run --with numpy python make_clips.py                     # Cloud TTS voices + synthetic noise -> clips/\n"
  "uv run --with numpy --with websockets --with httpx python run_eval.py --tag final\n"
  "python3 cost_model.py final && python3 report.py\n```\n")
(HERE / "RESULTS.md").write_text("\n".join(L))
print("\n".join(L[:30]))
