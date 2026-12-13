"""Build the test clips: Cloud TTS speech for every case, mixed with synthetic clinic or
warehouse noise at a fixed speech-to-noise ratio.

Noise is synthesised, not downloaded:
- clinic: 6 overlapping streams of Tamil/English waiting-room chatter (Cloud TTS voices,
  low-passed and reverberated), a ceiling-fan hum, and chair/door knocks.
- warehouse: forklift engine rumble, a reversing beeper, metal clatter bursts, distant chatter.

Each clip = 0.6 s noise, the spoken turn, then 20 s of the same noise so the model has to
find the end of the turn while the noise keeps going. Output: clips/<case>__<condition>.wav
(16 kHz mono PCM16) and clips/index.json with speech start/end times.

usage: uv run --with numpy python make_clips.py
"""
import base64, json, subprocess, wave, hashlib
from pathlib import Path
import urllib.request
import numpy as np

SR = 16000
HERE = Path(__file__).parent
OUT = HERE / "clips"; OUT.mkdir(exist_ok=True)
CACHE = HERE / "clips" / "tts"; CACHE.mkdir(exist_ok=True)
rng = np.random.default_rng(7)
TOKEN = subprocess.check_output(["gcloud", "auth", "print-access-token"], text=True).strip().splitlines()[-1]
PROJECT = "build-for-gemini"


def tts(text: str, voice: str, lang: str = "ta-IN") -> np.ndarray:
    key = hashlib.sha1(f"{lang}|{voice}|{text}".encode()).hexdigest()[:16]
    f = CACHE / f"{key}.raw"
    if not f.exists():
        body = {"input": {"text": text}, "voice": {"languageCode": lang, "name": f"{lang}-Chirp3-HD-{voice}"},
                "audioConfig": {"audioEncoding": "LINEAR16", "sampleRateHertz": SR}}
        req = urllib.request.Request("https://texttospeech.googleapis.com/v1/text:synthesize", data=json.dumps(body).encode(),
                                     headers={"Authorization": f"Bearer {TOKEN}", "x-goog-user-project": PROJECT, "Content-Type": "application/json"})
        audio = base64.b64decode(json.load(urllib.request.urlopen(req))["audioContent"])[44:]  # drop WAV header
        f.write_bytes(audio)
    return np.frombuffer(f.read_bytes(), dtype=np.int16).astype(np.float32) / 32768


def lowpass(x, cutoff):
    a = np.exp(-2 * np.pi * cutoff / SR); y = np.empty_like(x); s = 0.0
    for i, v in enumerate(x):
        s = (1 - a) * v + a * s; y[i] = s
    return y


def fast_lowpass(x, cutoff):  # FFT brick-ish low-pass, fine for noise beds
    X = np.fft.rfft(x); f = np.fft.rfftfreq(len(x), 1 / SR); X[f > cutoff] *= 0.05
    return np.fft.irfft(X, len(x)).astype(np.float32)


def reverb(x, rt=0.5):
    n = int(rt * SR); ir = rng.standard_normal(n).astype(np.float32) * np.exp(-np.linspace(0, 7, n)).astype(np.float32)
    ir[0] = 1.0
    return np.convolve(x, ir * 0.25)[:len(x)].astype(np.float32)


def rms(x):
    return float(np.sqrt(np.mean(x ** 2)) + 1e-12)


def active_rms(x):
    fr = x[: len(x) // 320 * 320].reshape(-1, 320); e = np.sqrt((fr ** 2).mean(1)); thr = e.max() * 0.1
    return float(np.sqrt((fr[e > thr] ** 2).mean()))


CHATTER = [
    ("Kore", "ta-IN", "அக்கா, டோக்கன் நம்பர் இருபத்தி மூணு கூப்பிட்டாங்களா?"),
    ("Charon", "ta-IN", "குழந்தைக்கு காய்ச்சல் மூணு நாளா இருக்கு, டாக்டர் இன்னும் வரலையா?"),
    ("Aoede", "ta-IN", "இந்த சீட்டை அந்த ரூம்ல குடுங்க, அங்க ஊசி போடுவாங்க."),
    ("Puck", "ta-IN", "பஸ் லேட்டா வந்துச்சு, அதான் இவ்வளவு நேரம் ஆச்சு."),
    ("Kore", "en-IN", "Token twenty four, please come to the BP counter."),
    ("Charon", "ta-IN", "வரிசையில நில்லுங்க, எல்லாருக்கும் மாத்திரை கிடைக்கும்."),
    ("Aoede", "en-IN", "Sister, where should I give this sugar test report?"),
    ("Puck", "ta-IN", "அம்மா கொஞ்சம் உட்காருங்க, பேர் கூப்பிடுவாங்க."),
    ("Kore", "ta-IN", "நேத்து குடுத்த மருந்து முடிஞ்சிருச்சு, இன்னும் வேணும்."),
    ("Charon", "en-IN", "Next patient, number twenty five."),
]
WAREHOUSE_TALK = [
    ("Charon", "ta-IN", "அந்த பெட்டியை லாரியில ஏத்துங்க, சீக்கிரம்."),
    ("Puck", "ta-IN", "இந்த லாட் எக்ஸ்பையரி டேட் பாருங்க."),
    ("Kore", "en-IN", "Rack B three is full, keep it near the gate."),
]


def chatter_bed(lines, seconds, streams):
    n = seconds * SR; bed = np.zeros(n, np.float32)
    clips = [tts(t, v, l) for v, l, t in lines]
    for _ in range(streams):
        pos = int(rng.uniform(0, 2) * SR)
        while pos < n:
            c = clips[rng.integers(len(clips))] * rng.uniform(0.5, 1.0)
            end = min(n, pos + len(c)); bed[pos:end] += c[: end - pos]
            pos = end + int(rng.uniform(0.3, 2.5) * SR)
    return reverb(fast_lowpass(bed, 3500), 0.6)


def clinic(seconds):
    t = np.arange(seconds * SR) / SR
    talk = chatter_bed(CHATTER, seconds, 6)
    fan = fast_lowpass(rng.standard_normal(len(t)).astype(np.float32), 400) * 0.6 + 0.08 * np.sin(2 * np.pi * 50 * t) + 0.04 * np.sin(2 * np.pi * 100 * t)
    fan *= (1 + 0.2 * np.sin(2 * np.pi * 3.3 * t))  # blade beat
    knocks = np.zeros_like(talk)
    for _ in range(int(seconds / 4)):
        p = int(rng.uniform(0, seconds - 0.3) * SR); k = int(0.15 * SR)
        knocks[p:p + k] += rng.standard_normal(k) * np.exp(-np.linspace(0, 12, k)) * rng.uniform(0.6, 1.2)
    bed = talk / rms(talk) + 0.35 * fan / rms(fan) + 0.25 * fast_lowpass(knocks, 2500) / (rms(knocks) + 1e-9)
    return bed.astype(np.float32)


def warehouse(seconds):
    t = np.arange(seconds * SR) / SR
    engine = fast_lowpass(rng.standard_normal(len(t)).astype(np.float32), 150) + 0.5 * np.sin(2 * np.pi * 38 * t) * (1 + 0.3 * np.sin(2 * np.pi * 0.4 * t))
    beep = (np.sin(2 * np.pi * 1000 * t) * ((t % 1.0) < 0.5)) * ((t % 14) < 7)  # reversing beeper, on 7 s of every 14
    clatter = np.zeros_like(t, dtype=np.float32)
    for _ in range(int(seconds / 2.5)):
        p = int(rng.uniform(0, seconds - 0.4) * SR); k = int(0.3 * SR)
        clatter[p:p + k] += rng.standard_normal(k) * np.exp(-np.linspace(0, 9, k)) * rng.uniform(0.5, 1.3)
        clatter[p:p + k] += 0.6 * np.sin(2 * np.pi * rng.uniform(900, 2500) * np.arange(k) / SR) * np.exp(-np.linspace(0, 6, k))
    talk = chatter_bed(WAREHOUSE_TALK, seconds, 2)
    bed = engine / rms(engine) + 0.3 * beep / rms(beep) + 0.6 * clatter / rms(clatter) + 0.5 * talk / rms(talk)
    return reverb(bed.astype(np.float32), 0.9)


def save(path, x):
    x = np.clip(x, -1, 1)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR); w.writeframes((x * 32767).astype(np.int16).tobytes())


def main():
    spec = json.loads((HERE / "cases.json").read_text())
    beds = {"clinic": clinic(60), "warehouse": warehouse(60)}
    for k, b in beds.items():
        save(OUT / f"_noise_{k}.wav", 0.1 * b / rms(b))
    index = []
    for c in spec["cases"]:
        sp = tts(c["text"], c["voice"], c.get("lang", "ta-IN"))
        sp = sp * (0.1 / active_rms(sp))  # about -20 dBFS while speaking
        lead, tail = int(0.6 * SR), int(20 * SR)
        for cond in spec["conditions"]:
            n = lead + len(sp) + tail
            x = np.zeros(n, np.float32); x[lead:lead + len(sp)] += sp
            if cond["noise"]:
                b = beds[cond["noise"]]; off = rng.integers(0, len(b) - n)
                nz = b[off:off + n]; nz = nz * (active_rms(sp) / rms(nz)) / (10 ** (cond["snr_db"] / 20))
                x += nz
            peak = np.abs(x).max()
            if peak > 0.98:
                x *= 0.98 / peak
            name = f"{c['id']}__{cond['id']}.wav"; save(OUT / name, x)
            index.append({"case": c["id"], "condition": cond["id"], "file": name,
                          "speech_start": lead / SR, "speech_end": (lead + len(sp)) / SR})
    (OUT / "index.json").write_text(json.dumps(index, indent=1))
    print(len(index), "clips")


if __name__ == "__main__":
    main()
