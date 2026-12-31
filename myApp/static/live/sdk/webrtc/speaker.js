// The speaker: schedules the 48 kHz downlink chunks on the audio clock and
// acknowledges each one as it actually finishes playing.
//
// "As it actually finishes" is the requirement the whole confirmed-prefix
// mechanism rests on. A chunk is acknowledged when the AudioContext's own
// clock has passed the end of the interval that chunk was scheduled into —
// never when it arrived, never when it was scheduled. If the tab is
// backgrounded and the context suspends, currentTime stops advancing and the
// acknowledgements stop with it, which is the truth: nothing is playing. The
// service notices with its playback-ack watchdog and ends the run with
// "playback_timeout" instead of believing the user heard the rest.
//
// Nothing in here parses frames or decides what a run means; it is given
// chunks by session.js and reports finished ones back through the ledger.

import { pcm16ToFloat, } from './pcm.js';
import { SPEAKER_RATE } from './playback.js';

/** How far ahead of the audio clock a chunk is scheduled. Enough to survive a
 * jittery network hop without hearing it, small enough that a barge-in cuts
 * within a chunk. */
const LEAD_SECONDS = 0.08;
export const DUCKING_DEFAULTS = Object.freeze({ gain: 0.316, hold_s: 0.3, min_s: 0.75, recovery_s: 1, steps: 20 });

/** Fade an output gain without reading or changing any playback accounting. */
export function rampGain(ctx, param, target, seconds = 0.005) {
  const now = ctx.currentTime;
  if (param.cancelAndHoldAtTime) param.cancelAndHoldAtTime(now);
  else {
    param.cancelScheduledValues(now);
    param.setValueAtTime(param.value, now);
  }
  param.linearRampToValueAtTime(target, now + seconds);
}

export class Speaker {
  /**
   * @param {object} opts
   * @param {AudioContext} opts.ctx
   * @param {import('./playback.js').PlaybackLedger} opts.ledger
   * @param {AudioNode} [opts.destination] defaults to ctx.destination
   * @param {(msgs: object[]) => void} opts.onMessages what to send upstream
   */
  constructor({ ctx, ledger, destination = null, onMessages }) {
    this.ctx = ctx;
    this.ledger = ledger;
    this.ducking = { ...DUCKING_DEFAULTS };
    this.vadSpeaking = false;
    this.backchannelRuns = new Set();
    this.node = destination || ctx.destination;
    this.gainNode = ctx.createGain();
    this.gainNode.connect(this.node);
    this.onMessages = onMessages;
    this.duckStartedAt = null;
    /** @type {{chunk: object, src: any, start: number, end: number}[]} scheduled, not yet finished */
    this.live = [];
    this.nextStart = 0;
    this.gaps = 0; // times the downlink fell behind the clock and left silence
  }

  /** Schedule everything the ledger has ready. Safe to call on every chunk. */
  schedule() {
    const now = this.ctx.currentTime;
    if (this.nextStart < now + LEAD_SECONDS) {
      if (this.live.length > 0 || this.nextStart > 0) this.gaps++;
      this.nextStart = now + LEAD_SECONDS;
    }
    for (;;) {
      const chunk = this.ledger.takeNext();
      if (!chunk) break;
      const samples = chunk.payload instanceof Float32Array ? chunk.payload : pcm16ToFloat(chunk.payload);
      const buf = this.ctx.createBuffer(1, Math.max(1, samples.length), SPEAKER_RATE);
      buf.getChannelData(0).set(samples);
      const src = this.ctx.createBufferSource();
      src.buffer = buf;
      src.connect(this.gainNode);
      const start = this.nextStart;
      const end = start + chunk.durationMS / 1000;
      src.start(start);
      // onended is a hint that something finished; the clock decides which.
      src.onended = () => this.tick();
      this.live.push({ chunk, src, start, end });
      this.nextStart = end;
    }
  }

  /** Accept partial configuration; malformed fields keep their current value. */
  setDucking(config = {}) {
    for (const [key, limit] of Object.entries({ gain: 1, hold_s: 10, min_s: 10, recovery_s: 10, steps: 200 })) {
      const value = config[key];
      if (typeof value !== 'number' || !Number.isFinite(value) || value < 0 || value > limit) continue;
      if (key === 'steps' && (!Number.isInteger(value) || value < 1)) continue;
      this.ducking[key] = value;
    }
    if (this.vadSpeaking) this.setVADSpeaking(true);
  }

  /** Keep the shared WS/RTP output audible while a hum scope is open. A
   * caller that knows the run is one says so (explicit); otherwise the
   * owner's isBackchannelRun hook decides, and without one nothing changes. */
  setBackchannelRun(runId, open, explicit = false) {
    if (!explicit && !this.isBackchannelRun?.(runId)) return;
    if (this.backchannelRuns.has(runId) === open) return;
    if (open) this.backchannelRuns.add(runId);
    else this.backchannelRuns.delete(runId);
    this.setVADSpeaking(this.vadSpeaking);
  }

  /** Duck while the user speaks, without touching the playback schedule. */
  setVADSpeaking(speaking, at = this.ctx.currentTime) {
    this.vadSpeaking = speaking;
    if (this.backchannelRuns.size > 0) {
      const param = this.gainNode.gain;
      param.cancelScheduledValues?.(at);
      if (param.setValueAtTime) param.setValueAtTime(1, at);
      else param.value = 1;
      this.duckStartedAt = null;
      return;
    }
    // A duplicate end must not cancel the recovery already on the audio clock.
    if (!speaking && this.duckStartedAt === null) return;
    const param = this.gainNode.gain;
    const d = this.ducking;
    param.cancelScheduledValues?.(at);
    if (speaking) {
      if (this.duckStartedAt === null) this.duckStartedAt = at;
      if (param.setValueAtTime) param.setValueAtTime(d.gain, at);
      else param.value = d.gain;
      return;
    }
    const restoreAt = Math.max(at + d.hold_s, this.duckStartedAt + d.min_s);
    const step = d.recovery_s / d.steps;
    if (param.setValueAtTime) {
      param.setValueAtTime(d.gain, at);
      param.setValueAtTime(d.gain, restoreAt);
      for (let i = 1; i <= d.steps; i++) {
        param.setValueAtTime(d.gain + (1 - d.gain) * (i / d.steps), restoreAt + step * i);
      }
    } else param.value = 1;
    this.duckStartedAt = null;
  }

  /**
   * Acknowledge every chunk the audio clock has passed the end of.
   * Idempotent, and safe to call from a timer, from onended, or from a stop.
   */
  tick(now = this.ctx.currentTime) {
    for (const rec of this.live) {
      if (rec.start > now) break;
      if (!rec.onsetReported) {
        rec.onsetReported = true;
        this.onPlayback?.(rec.chunk.ref, rec.start);
      }
    }
    const msgs = [];
    while (this.live.length > 0 && this.live[0].end <= now) {
      const rec = this.live.shift();
      const played = this.ledger.played(rec.chunk);
      const sample = this.captureSampleAt?.(rec.end);
      for (const message of played) {
        if (message.action === 'playback.chunk.completed' && Number.isSafeInteger(sample) && sample >= 0) message.capture_sample = sample;
      }
      msgs.push(...played);
    }
    if (msgs.length > 0) this.onMessages(msgs);
    return msgs;
  }

  /**
   * Cut one run's audio off where the clock stands.
   *
   * Everything that had genuinely finished is acknowledged first (so those
   * chunks stay in the confirmed prefix), the chunk that was sounding is
   * credited for the part of it the user heard, and the rest of that run is
   * dropped — only that run's: a song plays in its own scope and must not be
   * silenced with an interrupted answer.
   *
   * @returns {{partialMS: number, cancelled: number}}
   */
  stopScope(runId) {
    const now = this.ctx.currentTime;
    this.tick(now);
    let partialMS = 0;
    let cancelled = 0;
    const keep = [];
    for (const rec of this.live) {
      if (rec.chunk.ref.runId !== runId) {
        keep.push(rec);
        continue;
      }
      if (rec.start <= now && now < rec.end) partialMS += (now - rec.start) * 1000;
      rec.src.onended = null;
      try {
        rec.src.stop();
      } catch {
        /* never started, or already stopped */
      }
      cancelled++;
    }
    this.live = keep;
    // Pull the schedule back to the clock, or to whatever is still scheduled
    // for another scope: the next reply must not wait out the silence where
    // the dropped audio would have been.
    this.nextStart = keep.length > 0 ? Math.max(now, keep[keep.length - 1].end) : now;
    this.ledger.cancelInFlight(runId, partialMS);
    return { partialMS, cancelled };
  }

  /** Drop everything, for a disconnect. Nothing is acknowledged: none of it played. */
  reset() {
    for (const rec of this.live) {
      rec.src.onended = null;
      try {
        rec.src.stop();
      } catch {
        /* not started */
      }
    }
    this.live = [];
    this.nextStart = 0;
    this.backchannelRuns.clear();
    this.vadSpeaking = false;
    this.duckStartedAt = null;
    const gain = this.gainNode.gain;
    gain.cancelScheduledValues?.(this.ctx.currentTime);
    if (gain.setValueAtTime) gain.setValueAtTime(1, this.ctx.currentTime);
    else gain.value = 1;
  }

  /** Read telemetry without changing the schedule or playback ledger. */
  metrics() {
    return { scheduled_ms: this.scheduledMS(), gaps: this.gaps };
  }

  /** What the console shows: how much audio is scheduled but not yet heard. */
  scheduledMS(now = this.ctx.currentTime) {
    let ms = 0;
    for (const rec of this.live) ms += Math.max(0, rec.end - Math.max(now, rec.start)) * 1000;
    return ms;
  }
}
