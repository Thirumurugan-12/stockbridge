# Voice robustness, latency and unit cost

Measured on the real stack: test clips are played in real time into the StockBridge backend over the same `/ws/live` WebSocket the browser uses, which bridges to **Gemini Live (`gemini-3.8-live`, Vertex AI)**. The tools write to the real request store, and each clip is scored by reading the saved draft back from the API.

Run: 80 sessions (20 spoken turns × 4 sound conditions). Code: `eval/`. Re-run with the commands at the end.

## Results

| Condition | Before prompt fix | After fix | Wrong values caught (flagged or asked) |
|---|---|---|---|
| clean | 14/16 (88%) | 19/20 (95%) | 20/20 |
| clinic-10dB | 14/16 (88%) | 18/20 (90%) | 19/20 |
| clinic-5dB | 15/16 (94%) | 19/20 (95%) | 19/20 |
| warehouse-5dB | 14/16 (88%) | 18/20 (90%) | 19/20 |
| **All** | **57/64 (89%)** | **74/80 (92%)** | **77/80** |

| Speech type | After fix, all 4 conditions |
|---|---|
| tamil | 9/12 (75%) |
| tanglish | 20/20 (100%) |
| correction | 32/32 (100%) |
| unit check | 8/8 (100%) |
| english | 5/8 (62%) |
| held-out (written after the fix, never tuned on) | 16/16 (100%) |

Conditions: clean; synthetic PHC waiting-room noise (6 overlapping Tamil/English chatter streams, ceiling fan, knocks) at 10 dB and 5 dB speech-to-noise; warehouse noise (forklift rumble, reversing beeper, metal clatter, shouting) at 5 dB. Noise keeps playing after the pharmacist stops, so Gemini must find the end of the turn inside the noise. The harness sends raw audio: the browser's echo cancellation, noise suppression and auto-gain are *not* applied, so the live app hears cleaner audio than this test. The pharmacist's voice is synthetic (Google Cloud TTS Chirp 3 HD, four Tamil and English voices), not recordings of real pharmacists; a field test with real voices is the next step.

## Latency (seconds after the pharmacist stops speaking)

Includes Gemini's own end-of-turn detection, tool calls into the backend, and the network round trip from the test laptop to Vertex AI us-central1.

| Condition | First tool call, median | Draft final on screen, median / p95 | Gemini starts replying, median / p95 |
|---|---|---|---|
| clean | 1.33 | 2.16 / 2.96 | 3.2 / 4.01 |
| clinic-10dB | 1.27 | 2.03 / 3.35 | 2.94 / 4.62 |
| clinic-5dB | 1.24 | 2.08 / 2.6 | 3.06 / 4.51 |
| warehouse-5dB | 1.26 | 2.18 / 3.43 | 3.05 / 5.13 |
| all | 1.27 | 2.12 / 2.99 | 3.04 / 4.8 |

For comparison, the manual path it replaces is a phone call to the warehouse clerk and a paper indent, and a mistake there is found at the warehouse counter, one trip later.

## What still fails, and what the system does about it

- **T2 · clean** (tamil). Heard: “கையூரை மீடியம் அரைப்பெட்டி அனுப்புங்க.”. Gemini: “அரைப்பெட்டி என்பது தெளிவற்றதாக உள்ளது. உங்களுக்கு எத்தனை பாக்கெட்டுகள் தேவை என்பதை மட்டும் கூறுங்கள்?”. Draft: `{}`. Caught: the line is flagged or Gemini asked, so it cannot be sent as is.
- **T2 · clinic-10dB** (tamil). Heard: “கையுறையை மீடியம் அரைப்பெட்டி அனுப்புங்க.”. Gemini: “அரைப்பெட்டி என்று குறிப்பிட்டிருக்கிறீர்கள். ஒரு பெட்டிக்கு 100 pieces வரும். எத்தனை பெட்டிகள் வேண்டும்?”. Draft: `{}`. Caught: the line is flagged or Gemini asked, so it cannot be sent as is.
- **T2 · warehouse-5dB** (tamil). Heard: “கையூரை மீடியம் அரை பெட்டி அனுப்புங்க.”. Gemini: “பாக்ஸ் சைஸ் ஒரு பாக்ஸில் 100 பீஸ்கள் உள்ளன. அரை பெட்டிக்கு பதிலாக நீங்கள் ஒரு முழு பாக்கெட் ஆர்டர் செய்யலாமா?”. Draft: `{}`. Caught: the line is flagged or Gemini asked, so it cannot be sent as is.
- **E1 · clinic-10dB** (english). Heard: “We need 40 strips of paracetamol.”. Gemini: “I've added 40 strips of Paracetamol to your draft. Per the District Indent SOP, these are requested in issue units.”. Draft: `{"PCM-500": [40, "strip"]}`. Not flagged on screen, but Gemini said back only the item it added, so the pharmacist hears the missing one; the read-back before confirm is the final guard.
- **E1 · clinic-5dB** (english). Heard: “We need 40 strips of paracetamol.”. Gemini: “Okay, added 40 strips of Paracetamol.”. Draft: `{"PCM-500": [40, "strip"]}`. Not flagged on screen, but Gemini said back only the item it added, so the pharmacist hears the missing one; the read-back before confirm is the final guard.
- **E1 · warehouse-5dB** (english). Heard: “We need 40 strips of paracetamol.”. Gemini: “I've added 40 strips of Paracetamol to the indent.”. Draft: `{"PCM-500": [40, "strip"]}`. Not flagged on screen, but Gemini said back only the item it added, so the pharmacist hears the missing one; the read-back before confirm is the final guard.

Every request still has to pass the spoken read-back and an explicit “yes” before it can be confirmed (enforced in `domain.confirm`, not in the prompt), so a value the model got wrong is heard by the pharmacist before anything reaches the warehouse.

### What the baseline run taught us (fixed in `backend/app/live.py`, rules 10–12)

- “wait wait” in noise was heard as an item name (“Weight-Mate”) and the correction to 150 was lost → correction words are now never item names, and the last value said wins.
- “ஆறு” (six) is often heard as “அரை” (half) → Gemini must ask for the number again, never put a fraction or a guess on the draft.
- In noise the second item of a long English sentence was dropped → Gemini now says back what it added after each turn, so a missing item is heard immediately.
- Two drafts started at the same moment crashed with a duplicate request id → fixed in `domain.new_draft`.

## Unit cost: StockBridge request vs a manual repeat trip

Gemini usage per turn is **measured** from this run (median mic-open time 13.3 s, Gemini speech 5.0 s); everything else is an **estimate** you can change at the top of `eval/cost_model.py`.

| | ₹ | Basis |
|---|---|---|
| One StockBridge request (4 voice turns) | **1.98** (conservative 4.26) | Gemini Live audio at $3 / $12 per 1M input/output audio tokens (published Gemini 2.5 Flash Live rate; 3.8 may differ), 25 tokens/s, 2 Gemini Enterprise lookups, Cloud Run; conservative = earlier turns re-billed as context ×3 |
| One manual repeat trip | **1,878** | 40 km round trip by hired goods auto at ₹15/km (₹600) + 5 pharmacist hours at ~₹45,000/month (₹1278) |
| One avoided repeat trip pays for | **441+ requests** | conservative cost |
| District, per month (est.) | saves ~₹15,027 for ~₹341 of cloud cost | 80 indents (40 PHCs × 2), 1 in 5 needs a repeat trip today, StockBridge avoids half: ~8 trips and ~40 pharmacist hours back at the PHC |

Not counted: the PHC dispensary running without its pharmacist for half a day, and patients turned away while an item is short.

## Reproduce

```bash
cd backend && STOCKBRIDGE_DB=/tmp/eval.db uv run uvicorn app.main:app --port 8791   # needs Gemini credentials in .env
cd eval
uv run --with numpy python make_clips.py                     # Cloud TTS voices + synthetic noise -> clips/
uv run --with numpy --with websockets --with httpx python run_eval.py --tag final
python3 cost_model.py final && python3 report.py
```
