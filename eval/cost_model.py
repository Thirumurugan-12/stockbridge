"""Unit-cost comparison: one StockBridge request vs one manual repeat trip to the district
drug warehouse. Every number marked EST is an assumption you can change below; the Gemini
usage per turn is MEASURED from the eval run (results/<tag>/results.json).

usage: python3 cost_model.py [tag]
"""
import json, statistics, sys
from pathlib import Path

TAG = sys.argv[1] if len(sys.argv) > 1 else "final"
R = json.loads((Path(__file__).parent / "results" / TAG / "results.json").read_text())
R = [r for r in R if "session_s" in r]

USD_INR = 84.0                      # EST exchange rate
# ---- Gemini Live (Vertex). EST: published Gemini 2.5 Flash Live API rates; the
# gemini-3.8-live rate may differ. Audio = 25 tokens per second.
AUDIO_IN_PER_M, AUDIO_OUT_PER_M, TEXT_IN_PER_M = 3.00, 12.00, 0.50
TOK_PER_S = 25
SYSTEM_AND_TOOLS_TOKENS = 1800      # ~900 measured for SYSTEM_INSTRUCTION + tool schemas, doubled for tool results
TURNS_PER_REQUEST = 4               # EST: items, correction/clarify, slot, confirm (as in the demo)
GE_QUERY_USD = 0.004                # EST: one Gemini Enterprise search per item category
GE_QUERIES_PER_REQUEST = 2
CLOUD_RUN_USD_PER_REQUEST = 0.002   # EST: ~2 vCPU-min of a 1 vCPU instance incl. idle
CONTEXT_REBILL = 3.0                # conservative case: earlier turns re-billed as context

# ---- Manual repeat trip (EST, Tirupattur-district style PHC)
ROUND_TRIP_KM = 40                  # 15-25 km each way to the district warehouse
VEHICLE_INR_PER_KM = 15             # hired goods auto / taxi to carry cartons
PHARMACIST_HOURS = 5                # travel + waiting at the warehouse + loading
PHARMACIST_INR_PER_HOUR = 45000 / 176   # ~Rs 45,000 gross a month
REPEAT_TRIP_RATE_MANUAL = 0.20      # EST: 1 in 5 phone/paper indents needs a second trip (unit mix-up, forgotten balance)
SHARE_AVOIDED = 0.5                 # EST: StockBridge avoids half of them (true stock-outs still need a trip)
PHCS, INDENTS_PER_PHC_MONTH = 40, 2  # EST district size

in_s = statistics.median(r["session_s"] for r in R)
out_s = statistics.median(r["agent_audio_s"] for r in R)
def gemini_usd(rebill=1.0):
    per_turn = (in_s * TOK_PER_S * AUDIO_IN_PER_M + out_s * TOK_PER_S * AUDIO_OUT_PER_M + SYSTEM_AND_TOOLS_TOKENS * TEXT_IN_PER_M) / 1e6
    return per_turn * TURNS_PER_REQUEST * rebill

def request_inr(rebill=1.0):
    return (gemini_usd(rebill) + GE_QUERY_USD * GE_QUERIES_PER_REQUEST + CLOUD_RUN_USD_PER_REQUEST) * USD_INR

trip = ROUND_TRIP_KM * VEHICLE_INR_PER_KM + PHARMACIST_HOURS * PHARMACIST_INR_PER_HOUR
typ, cons = request_inr(), request_inr(CONTEXT_REBILL)
saved_per_indent = REPEAT_TRIP_RATE_MANUAL * SHARE_AVOIDED * trip
monthly = PHCS * INDENTS_PER_PHC_MONTH
out = {
    "measured_per_turn": {"mic_open_s": round(in_s, 1), "gemini_speech_s": round(out_s, 1), "clips": len(R)},
    "stockbridge_inr_per_request": {"typical": round(typ, 2), "conservative": round(cons, 2)},
    "manual_repeat_trip_inr": round(trip),
    "trip_parts_inr": {"vehicle": ROUND_TRIP_KM * VEHICLE_INR_PER_KM, "pharmacist_time": round(PHARMACIST_HOURS * PHARMACIST_INR_PER_HOUR)},
    "one_trip_pays_for_requests": {"typical": int(trip // typ), "conservative": int(trip // cons)},
    "expected_saving_per_indent_inr": round(saved_per_indent),
    "district_month": {"indents": monthly, "repeat_trips_manual": monthly * REPEAT_TRIP_RATE_MANUAL,
                       "trips_avoided": monthly * REPEAT_TRIP_RATE_MANUAL * SHARE_AVOIDED,
                       "saving_inr": round(monthly * saved_per_indent), "stockbridge_cost_inr_conservative": round(monthly * cons),
                       "pharmacist_hours_returned": monthly * REPEAT_TRIP_RATE_MANUAL * SHARE_AVOIDED * PHARMACIST_HOURS},
}
print(json.dumps(out, indent=1))
(Path(__file__).parent / "results" / TAG / "cost.json").write_text(json.dumps(out, indent=1))
