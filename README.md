# StockBridge: PHC Stock Handoff

Voice-based stock requests for public clinics. Built for **Build with Google Gemini** (YourStory × Google Cloud × Hack2skill), PS02 *Voice-Driven Agentic Workflow Automation*.

- **Live app:** https://stockbridge-938768536921.asia-south1.run.app (`/phc` pharmacist, `/warehouse` clerk, `/receipt` pickup slip)
- **Demo video (1:34):** [`demo/stockbridge-demo.mp4`](demo/stockbridge-demo.mp4), with a transcript in [`demo/stockbridge-demo-transcript.txt`](demo/stockbridge-demo-transcript.txt). Gemini Live's replies are real audio. The pharmacist's voice is synthesized and played into the mic.
- **Noisy Tanglish demo (1:01):** [`demo/stockbridge-noisy-tanglish-demo.mp4`](demo/stockbridge-noisy-tanglish-demo.mp4). A live session with clinic waiting-room noise mixed into the mic at 5 dB: "Paracetamol நாற்பது strips… இல்ல இல்ல, அம்பது strips" ends up as 50 strips, then slot, Tamil read-back, confirm.
- **Measured robustness, latency and unit cost:** [`eval/RESULTS.md`](eval/RESULTS.md). 80 live Gemini sessions, summary below.

A Tamil-speaking pharmacist at a primary health centre speaks a stock request while counting. Gemini Live drafts the indent, catches unit mistakes ("12 pieces… correction, 12 packs"), reads it back, and saves it only after she confirms. The district warehouse clerk sees it arrive on a live queue, records what is ready for the pickup slot, and the clinic's route board shows **8 ready / 4 outstanding**. Both sides now know what is ready before anyone travels.

## Run it locally

```bash
# backend (Python 3.12, uv)
cd backend && uv sync && uv run uvicorn app.main:app --port 8877

# frontend (dev, proxies to :8877)
cd frontend && npm install && npm run dev        # http://localhost:5173
# or build once and let FastAPI serve it:  npm run build  → http://localhost:8877
```

Without Gemini credentials the pharmacist screen runs a **replay**: a recorded, synthetic Tamil + English session that drives the same tool calls through the same backend. You can force replay with `?demo=1`. To use live voice, copy `.env.example` to `.env`, export the variables, and restart.

Tests: `cd backend && uv run pytest` covers the confirm gate, correction re-read, idempotent confirm, partial acknowledgement, stock limits, and an end-to-end replay over the WebSocket.

## Measured: noisy Tanglish, latency, unit cost

`eval/` plays 20 spoken turns (Tamil, Tanglish, mid-sentence corrections, unit traps, English) in real time into the backend's `/ws/live` → Gemini Live, under four conditions: clean, PHC waiting-room noise at 10 and 5 dB, and warehouse noise at 5 dB. It then scores the saved draft.

| | Result |
|---|---|
| All sessions | **74/80 right** (57/64 before the fixes the test led to) |
| Mid-sentence corrections ("நாற்பது… இல்ல இல்ல, அம்பது") | **32/32** |
| Tanglish | **20/20** |
| Held-out cases written after the fix | **16/16** |
| End of speech → draft final on screen | **2.1 s median, 3.0 s p95** |
| End of speech → Gemini starts replying | 3.0 s median, 4.8 s p95 |
| Cost of one voice request vs one manual repeat trip | **₹2–4 vs ₹1,878** (trip and pricing figures are estimates; Gemini usage is measured) |

Remaining failures: "ஆறு" (six) heard as "அரை" (half), where Gemini asks again and saves nothing; and in loud noise, the second item of a long English sentence is dropped, which Gemini's say-back makes audible. Voices are Cloud TTS and the noise is synthetic. See [`eval/RESULTS.md`](eval/RESULTS.md) for the method and every failure.

## How it works

```
Browser (React)  ── PCM16 16 kHz ──▶  FastAPI /ws/live  ──▶  Gemini Live (native audio, tool calls)
  /phc  /warehouse                      │  tools: find_item, set_line, list_slots, set_slot,
  /receipt/:id   ◀── SSE /api/events ───┤         get_checklist, read_back, confirm_request
                                        ├──▶ Gemini Enterprise search (indent SOP, source links)
                                        └──▶ SQLite (items, stock, slots, requests, lines, events)
```

**Rules the agent cannot skip** (`backend/app/domain.py`):
- Every edit bumps the request `version`. `confirm` requires `read_back_version == version` and no unclear field. Otherwise the request stays in draft.
- A unit that isn't the item's issue unit (pieces for a pack item) makes the line **unclear**, and the agent must ask.
- Confirm is idempotent by request ID. The clerk can't mark more ready than requested or on hand.
- Partial issue keeps the balance on the **same** indent (District Indent SOP §4.2).
- Every change is an event with actor, time and channel (voice, tap, hand).
- **Medical Officer approval.** A line above its per-indent ceiling (synthetic district values in `INDENT_CEILING`) can't be sent until the PHC Medical Officer approves. The approval is tied to the current version, so any later edit needs a new approval. The voice agent explains this but can never approve on its own.

**Other features:**
- **Languages:** speak Tamil, English, Hindi, Telugu, Kannada or Malayalam, or a mix. Gemini Live replies in the language you used.
- **Gemini daily brief for the warehouse** (`/api/brief`, `gemini-3.8-flash`, Vertex `global`). Numbers are computed from the database, and Gemini only turns them into a short English and Tamil brief. It shows **shortfall alerts**: items where stock on hand is below what was asked, and balances still owed to PHCs. If Gemini is unavailable, a plain template brief is shown and labelled "From the queue".
- **WhatsApp handoff:** "Send on WhatsApp" opens WhatsApp with a ready-made message covering what to collect, what is still owed, and the slip link. It uses a `wa.me` link, so no WhatsApp Business account is needed. Each share is logged in the history.
- **Evidence export:** download any request's full record (`/api/requests/{id}/record.json`), or the whole audit log as CSV (`/api/audit.csv`).
- **Barge-in:** when the pharmacist talks over the agent, its speech stops straight away.

## Gemini Enterprise setup

1. In Google Cloud console, open **Gemini Enterprise → Create app** and add a data store (Cloud Storage or uploaded documents).
2. Upload the files in `enterprise_docs/`. They are synthetic SOPs: the indent SOP, pickup instructions and the consumables checklist.
3. Set `GE_PROJECT`, `GE_LOCATION` (usually `global`) and `GE_ENGINE_ID` (the app ID).
4. Each request's **Indent rules** card then shows a **Gemini Enterprise** badge, and links to the source document. Without it, the card is labelled *Local SOP corpus*, so fallback results are never presented as Enterprise results.

## Deploy to Cloud Run

```bash
PROJECT=your-project GE_ENGINE_ID=your-app-id ./scripts/deploy.sh
```

This deploys as one container with one instance (`--max-instances 1`), because the prototype keeps state in SQLite and live updates in memory. Session affinity and a 60-minute timeout keep the voice WebSocket alive. Give the service account `roles/aiplatform.user` and `roles/discoveryengine.viewer`.

## What is real and what is simulated

Verified on 6 Dec 2026 against project `build-for-gemini`:
- **Gemini Live:** `gemini-3.8-live` on Vertex AI (`us-central1`). It ran a full Tamil + English session with real tool calls: the "12 pieces" unit was refused, Gemini asked back in Tamil, then handled the correction, read-back and confirm.
- **Gemini Enterprise:** search app `stockbridge-sop-app` over data store `stockbridge-sop` (the three SOPs, imported from `gs://build-for-gemini-stockbridge-sop`). Answers carry the "Gemini Enterprise" badge in the UI.
- **Local credentials:** Application Default Credentials, or if none are found, the signed-in gcloud user (`backend/app/gcp.py`).

| Real | Simulated / synthetic |
|---|---|
| Gemini Live streaming voice, transcription and tool calls (when credentials are set) | PHC-014 Kandili, DDW Tirupattur, staff names, inventory and stock levels |
| Gemini Enterprise search over the uploaded SOP docs, with links | The SOP documents themselves (authored for this prototype, marked synthetic, not official TNMSC/GoTN documents) |
| Confirm/version gate, unit check, Medical Officer approval gate, partial acknowledgement, event trail, live updates between roles, Gemini daily brief, WhatsApp share links, audit export | Replay mode's conversation (scripted, labelled "Replay" in the UI) |
| | Indent ceilings and the Medical Officer (Dr. N. Selvi) |
| | Test voices in `eval/` (Cloud TTS) and the clinic/warehouse noise (synthesized); latency and accuracy in `eval/RESULTS.md` are measured on these |

Evidence cited in the deck: NHSRC supply chain assessment (pp. 45–46), median annual requisition fill of 79.15% in sampled Cuddalore facilities, FY 2022–23; and Dinakaran, 24 Jun 2026, reporting shortages at Tirupattur PHCs.

## Repo map

- `backend/app/`: `domain.py` (rules), `live.py` (Gemini Live bridge + replay), `enterprise.py` (Gemini Enterprise search + local fallback), `main.py` (API), `db.py` (schema + synthetic seed)
- `frontend/src/`: `PhcPage.tsx`, `WarehousePage.tsx`, `ReceiptPage.tsx`, `shared.tsx` (route board, history, rules card), `audio.ts` (mic + playback)
- `enterprise_docs/`: synthetic SOPs for the Enterprise data store
- `eval/`: voice robustness, latency and cost evaluation (`make_clips.py`, `run_eval.py`, `cost_model.py`, `report.py`, `RESULTS.md`, audio `samples/`)
