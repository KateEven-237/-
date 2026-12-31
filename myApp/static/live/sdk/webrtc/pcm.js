// PCM plumbing for the microphone lane: anti-alias filtering, rate conversion,
// float to s16le, and 20 ms framing.
//
// The service reads 16 kHz mono PCM16 from the binary lane and repacketizes it
// itself, so the frame size is free but the cadence is not: a
// microphone that stops sending never closes an utterance and the agent never
// answers. Everything here is therefore written to run forever at a fixed
// cadence, and to be exercised without a browser — an AudioContext hands us
// Float32 blocks at whatever rate the hardware runs at, and nothing below this
// line needs to know where they came from.

/** Samples in one frame of the microphone lane. */
export const MIC_RATE = 16000;
export const MIC_FRAME_MS = 20;

/**
 * A windowed-sinc low-pass, evaluated on the input grid.
 *
 * Decimating 48 kHz to 16 kHz without one folds everything above 8 kHz back
 * into the speech band — a hiss that sounds like consonants. The
 * filter is short (the default 48 taps cost ~2 M multiply-adds per second at
 * 48 kHz, which is nothing) and its history carries across blocks, so a
 * continuous capture has no seam at the block boundary.
 */
export class LowPassFIR {
  /**
   * @param {number} cutoff normalized to the input rate, in (0, 0.5)
   * @param {number} taps odd is not required; the delay is (taps-1)/2 samples
   */
  constructor(cutoff, taps = 48) {
    this.taps = taps;
    this.h = new Float32Array(taps);
    const c = (taps - 1) / 2;
    let sum = 0;
    for (let n = 0; n < taps; n++) {
      const x = n - c;
      // sinc(2*fc*x), with the removable singularity at x = 0 filled in.
      const s = x === 0 ? 2 * cutoff : Math.sin(2 * Math.PI * cutoff * x) / (Math.PI * x);
      // Blackman window: -58 dB sidelobes, which is what keeps the stopband quiet.
      const w = 0.42 - 0.5 * Math.cos((2 * Math.PI * n) / (taps - 1)) + 0.08 * Math.cos((4 * Math.PI * n) / (taps - 1));
      this.h[n] = s * w;
      sum += this.h[n];
    }
    for (let n = 0; n < taps; n++) this.h[n] /= sum; // unity gain at DC
    this.history = new Float32Array(taps - 1);
  }

  /** @param {Float32Array} x @returns {Float32Array} same length, delayed by (taps-1)/2 */
  process(x) {
    const n = x.length;
    if (n === 0) return new Float32Array(0);
    const t = this.taps;
    const ext = new Float32Array(t - 1 + n);
    ext.set(this.history, 0);
    ext.set(x, t - 1);
    const out = new Float32Array(n);
    for (let i = 0; i < n; i++) {
      let acc = 0;
      for (let k = 0; k < t; k++) acc += this.h[k] * ext[i + t - 1 - k];
      out[i] = acc;
    }
    this.history = ext.slice(ext.length - (t - 1));
    return out;
  }
}

/**
 * Linear interpolation between two rates, with the fractional read position
 * and the last input sample carried across blocks.
 *
 * Carrying both is the whole point: resetting the phase every block is how a
 * capture picks up a periodic click at the block rate, and the drift adds up
 * to whole samples within a minute.
 */
export class LinearResampler {
  constructor(inputRate, outputRate) {
    this.step = inputRate / outputRate;
    this.pos = 0;   // read position in the current block; -1 addresses `prev`
    this.prev = 0;  // last sample of the previous block
    this.primed = false;
  }

  /** @param {Float32Array} x @returns {Float32Array} */
  process(x) {
    if (x.length === 0) return new Float32Array(0);
    const out = [];
    let pos = this.pos;
    const last = x.length - 1;
    while (pos < last) {
      const i = Math.floor(pos);
      const frac = pos - i;
      const a = i < 0 ? this.prev : x[i];
      const b = x[i + 1];
      out.push(a + (b - a) * frac);
      pos += this.step;
    }
    this.pos = pos - x.length;
    this.prev = x[last];
    this.primed = true;
    return Float32Array.from(out);
  }
}

/** Clamp and convert to s16le. Values outside [-1, 1] clip rather than wrap. */
export function floatToPCM16(x) {
  const out = new Int16Array(x.length);
  for (let i = 0; i < x.length; i++) {
    const v = Math.max(-1, Math.min(1, x[i]));
    out[i] = Math.round(v < 0 ? v * 0x8000 : v * 0x7fff);
  }
  return out;
}

/** Root mean square of a block, for the level meter. */
export function rms(x) {
  if (x.length === 0) return 0;
  let acc = 0;
  for (let i = 0; i < x.length; i++) acc += x[i] * x[i];
  return Math.sqrt(acc / x.length);
}

/**
 * MicFramer turns the AudioContext's Float32 blocks into the exact frames the
 * service expects: 16 kHz mono s16le, 20 ms each, no partial frames, nothing
 * dropped between blocks.
 */
export class MicFramer {
  constructor({ inputRate, outputRate = MIC_RATE, frameMs = MIC_FRAME_MS } = {}) {
    if (!inputRate) throw new Error('MicFramer needs the capture rate');
    this.inputRate = inputRate;
    this.outputRate = outputRate;
    this.frameSamples = Math.round((outputRate * frameMs) / 1000);
    // Only downsampling aliases; going up needs no guard band.
    this.fir = inputRate > outputRate ? new LowPassFIR((0.45 * outputRate) / inputRate) : null;
    this.resampler = inputRate === outputRate ? null : new LinearResampler(inputRate, outputRate);
    this.tail = new Float32Array(0);
  }

  /**
   * @param {Float32Array} block capture samples at the input rate
   * @returns {ArrayBuffer[]} zero or more complete frames, ready for the wire
   */
  push(block) {
    let x = block;
    if (this.fir) x = this.fir.process(x);
    if (this.resampler) x = this.resampler.process(x);
    if (x.length === 0 && this.tail.length < this.frameSamples) return [];
    const merged = new Float32Array(this.tail.length + x.length);
    merged.set(this.tail, 0);
    merged.set(x, this.tail.length);
    const frames = [];
    let off = 0;
    while (merged.length - off >= this.frameSamples) {
      frames.push(floatToPCM16(merged.subarray(off, off + this.frameSamples)).buffer);
      off += this.frameSamples;
    }
    this.tail = merged.slice(off);
    return frames;
  }

  /** One frame of digital silence, for a muted microphone that must keep the cadence. */
  silentFrame() {
    return new Int16Array(this.frameSamples).buffer;
  }
}

/** Decode one 48 kHz mono s16le speaker chunk into Float32 samples. */
export function pcm16ToFloat(bytes) {
  const view = new DataView(bytes.buffer ?? bytes, bytes.byteOffset ?? 0, bytes.byteLength ?? bytes.length);
  const n = Math.floor(view.byteLength / 2);
  const out = new Float32Array(n);
  for (let i = 0; i < n; i++) out[i] = view.getInt16(i * 2, true) / 0x8000;
  return out;
}
