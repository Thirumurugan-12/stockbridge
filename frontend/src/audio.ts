/** Mic capture (PCM16 mono 16 kHz, ~20 ms frames) and Gemini audio playback (PCM16 24 kHz). */

const WORKLET = `
class Capture extends AudioWorkletProcessor {
  constructor() { super(); this.buf = []; this.ratio = sampleRate / 16000; this.acc = 0; }
  process(inputs) {
    const ch = inputs[0] && inputs[0][0];
    if (!ch) return true;
    for (let i = 0; i < ch.length; i++) {
      this.acc += 1;
      if (this.acc >= this.ratio) { this.acc -= this.ratio; this.buf.push(ch[i]); }
    }
    if (this.buf.length >= 320) {
      const out = new Int16Array(this.buf.length);
      let peak = 0;
      for (let i = 0; i < this.buf.length; i++) {
        const s = Math.max(-1, Math.min(1, this.buf[i]));
        peak = Math.max(peak, Math.abs(s));
        out[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
      }
      this.port.postMessage({ pcm: out.buffer, peak }, [out.buffer]);
      this.buf = [];
    }
    return true;
  }
}
registerProcessor('capture', Capture);
`

export class Mic {
  private ctx?: AudioContext
  private stream?: MediaStream
  private node?: AudioWorkletNode

  async start(onFrame: (pcm: ArrayBuffer, peak: number) => void) {
    this.stream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    })
    this.ctx = new AudioContext()
    const url = URL.createObjectURL(new Blob([WORKLET], { type: 'application/javascript' }))
    await this.ctx.audioWorklet.addModule(url)
    URL.revokeObjectURL(url)
    const src = this.ctx.createMediaStreamSource(this.stream)
    this.node = new AudioWorkletNode(this.ctx, 'capture')
    this.node.port.onmessage = (e) => onFrame(e.data.pcm, e.data.peak)
    src.connect(this.node)
  }

  stop() {
    this.node?.disconnect()
    this.stream?.getTracks().forEach((t) => t.stop())
    this.ctx?.close()
    this.ctx = this.stream = this.node = undefined
  }
}

export class Player {
  private ctx = new AudioContext({ sampleRate: 24000 })
  private at = 0
  private sources = new Set<AudioBufferSourceNode>()

  play(pcm: ArrayBuffer) {
    if (this.ctx.state === 'suspended') this.ctx.resume()
    const i16 = new Int16Array(pcm)
    const buf = this.ctx.createBuffer(1, i16.length, 24000)
    const f = buf.getChannelData(0)
    for (let i = 0; i < i16.length; i++) f[i] = i16[i] / 0x8000
    const src = this.ctx.createBufferSource()
    src.buffer = buf
    src.connect(this.ctx.destination)
    this.at = Math.max(this.at, this.ctx.currentTime + 0.03)
    src.start(this.at)
    this.at += buf.duration
    this.sources.add(src)
    src.onended = () => this.sources.delete(src)
  }

  /** Barge-in: the pharmacist interrupted, drop queued speech. */
  flush() {
    this.sources.forEach((s) => s.stop())
    this.sources.clear()
    this.at = 0
  }

  close() {
    this.flush()
    this.ctx.close()
  }
}

/** Replay mode has no Gemini audio; speak agent lines with the browser voice so the demo is audible. */
export function speak(text: string) {
  if (!('speechSynthesis' in window)) return
  const u = new SpeechSynthesisUtterance(text)
  const voices = speechSynthesis.getVoices()
  const v = voices.find((x) => x.lang === 'ta-IN') ?? voices.find((x) => x.lang === 'en-IN')
  if (v) u.voice = v
  u.lang = v?.lang ?? 'en-IN'
  u.rate = 1.05
  speechSynthesis.speak(u)
}
