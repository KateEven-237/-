// The playback acknowledgement ledger: the client half of the playback
// contract.
//
// This is the part of a voice client that is easy to get subtly wrong and
// impossible to notice from the outside. The service reads its confirmed
// prefix — what the user actually heard before interrupting — back out of
// these acknowledgements. Acking on receipt tells it the user heard a sentence
// that never left the speaker, and every barge-in after that is scored against
// a ledger that lies. Not acking at all parks every later turn behind audio
// the service still believes is playing (the watchdog then ends the run with
// reason "playback_timeout").
//
// Nothing here touches Web Audio: the ledger is driven by whoever knows when a
// chunk really finished. In the browser that is speaker.js, reading the audio
// clock; in web/test/replay.test.mjs it is a virtual speaker replaying a
// recorded session, which is how this file is checked against the Go probe.

export const SPEAKER_RATE = 48000;

/** Duration in milliseconds of one mono s16le chunk at the speaker rate. */
export function chunkDurationMS(byteLength, rate = SPEAKER_RATE) {
  return ((byteLength / 2) / rate) * 1000;
}

/**
 * @typedef {{chunkId: string, runId: string, turnId: string}} ChunkRef
 * @typedef {{seq: number, ref: ChunkRef, bytes: number, durationMS: number, payload: any}} Chunk
 */

const emptyRef = () => ({ chunkId: '', runId: '', turnId: '' });

/** One run's playback state: a foreground answer, or a song, which owns its
 * own run id and drains independently. */
class Scope {
  constructor() {
    this.turnId = '';
    this.finished = false;  // the server said all audio of this scope was sent
    this.drained = false;   // playback-finished receipt already sent
    this.stopped = false;   // stop_tts arrived; this scope will never drain
    this.outstanding = 0;   // chunks queued, scheduled or sounding
    this.playedMS = 0;
  }
}

export class PlaybackLedger {
  /**
   * @param {object} opts
   * @param {boolean} opts.legacy acknowledge without identifiers, the way the
   *   Python bench client does. The service still accepts it by matching acks
   *   to the current owner in order; it cannot say which scope was heard.
   *
   * The stop receipt reports only the unacknowledged head — the chunk
   * that was sounding when the stop arrived. That is the service's contract
   * (the played milliseconds describe only that head chunk, not a duration
   * to spread across the scheduled queue), because every finished chunk
   * already went out as its own chunk receipt.
   */
  constructor({ legacy = false, downlink = 'dc' } = {}) {
    this.legacy = legacy;
    this.downlink = downlink;
    /** @type {ChunkRef[]} contexts not yet paired with their binary chunk */
    this.pending = [];
    /** @type {Chunk[]} paired, not yet handed to the speaker */
    this.queue = [];
    /** @type {Map<number, Chunk>} handed to the speaker, not yet finished */
    this.inFlight = new Map();
    /** @type {Map<string, Scope>} */
    this.scopes = new Map();
    this.seq = 0;
  }

  scopeFor(runId, turnId) {
    let s = this.scopes.get(runId);
    if (!s) {
      s = new Scope();
      this.scopes.set(runId, s);
    }
    if (turnId) s.turnId = turnId;
    return s;
  }

  /** start_tts / song_started opens a scope. */
  onStart(runId, turnId) {
    const s = this.scopeFor(runId, turnId);
    s.finished = false;
    s.drained = false;
    s.stopped = false;
    s.playedMS = 0;
  }

  /** A chunk context. The service writes the context and its chunk as one
   * batch, so a FIFO is enough to pair them. */
  onContext(ref) {
    if (this.downlink === 'rtp') { this.context = { ...ref }; return; }
    this.pending.push({ chunkId: ref.chunkId || '', runId: ref.runId || '', turnId: ref.turnId || '' });
  }

  /**
   * Pair one binary chunk with the head context and queue it.
   * @param {number} byteLength
   * @param {any} payload whatever the speaker needs to play it (unused here)
   * @returns {Chunk} its ref is empty for an uncorrelated chunk
   */
  onAudio(byteLength, payload = null) {
    const ref = this.pending.length > 0 ? this.pending.shift() : emptyRef();
    if (ref.runId) this.scopeFor(ref.runId, ref.turnId).outstanding++;
    const chunk = { seq: ++this.seq, ref, bytes: byteLength, durationMS: chunkDurationMS(byteLength), payload };
    this.queue.push(chunk);
    return chunk;
  }

  /** Hand the next chunk to the speaker, or null when there is nothing to play. */
  takeNext() {
    const chunk = this.queue.shift();
    if (!chunk) return null;
    this.inFlight.set(chunk.seq, chunk);
    return chunk;
  }

  /** Acknowledge one chunk that has finished playing, draining its scope when
   * that was the last one. */
  played(chunk) {
    if (this.downlink === 'rtp') return [];
    this.inFlight.delete(chunk.seq);
    const msgs = [this.ackChunk(chunk.ref)];
    if (!chunk.ref.runId) return msgs;
    const s = this.scopeFor(chunk.ref.runId, chunk.ref.turnId);
    if (s.outstanding > 0) s.outstanding--;
    return msgs.concat(this.maybeDrain(chunk.ref.runId, s));
  }

  /** The audio-done event: no more audio for this scope,
   * so it drains as soon as what is already out has been heard. */
  onFinished(runId, turnId) {
    const s = this.scopeFor(runId, turnId);
    s.finished = true;
    return this.maybeDrain(runId, s);
  }

  /**
   * Forget the chunks of one scope that the speaker had already taken, and
   * credit the milliseconds of the one that was sounding.
   *
   * The caller cuts the head chunk off mid-sample on a barge-in, so that
   * chunk is neither "played" (it never finished) nor silent.
   *
   * @returns {Chunk[]} what was dropped, so the speaker can stop the nodes
   */
  cancelInFlight(runId, partialMS = 0) {
    const dropped = [];
    for (const [seq, chunk] of this.inFlight) {
      if (chunk.ref.runId !== runId) continue;
      this.inFlight.delete(seq);
      dropped.push(chunk);
    }
    if (partialMS > 0) this.scopeFor(runId, '').playedMS += partialMS;
    return dropped;
  }

  /**
   * stop_tts: whatever is still queued for this scope is never heard, so it is
   * dropped and the service is told how much really played.
   *
   * Only this scope's chunks are dropped: a song plays in its own scope and an
   * interrupted answer must not silence it.
   *
   * @returns {{messages: object[], dropped: Chunk[]}}
   */
  onStop(runId, turnId, reason) {
    const dropped = [];
    this.queue = this.queue.filter((c) => {
      if (c.ref.runId !== runId) return true;
      dropped.push(c);
      return false;
    });
    const s = this.scopeFor(runId, turnId);
    s.outstanding = 0;
    s.finished = true;
    s.stopped = true;
    s.drained = true;
    const played = s.playedMS;
    s.playedMS = 0;
    // The identifiers are not optional here: the service drops an
    // uncorrelated stop receipt and settles the turn on its own 500 ms
    // timeout instead — which a bench would then measure as stop latency.
    return {
      messages: this.downlink === 'rtp' ? [] : [{
        action: 'playback.stopped',
        reason,
        run_id: runId,
        turn_id: s.turnId,
        played_audio_ms: played,
      }],
      dropped,
    };
  }

  /** Nothing queued, nothing scheduled, nothing sounding. */
  idle() {
    return this.queue.length === 0 && this.inFlight.size === 0;
  }

  /** How much audio is out but unacknowledged, in milliseconds. */
  outstandingMS() {
    let ms = 0;
    for (const c of this.queue) ms += c.durationMS;
    for (const c of this.inFlight.values()) ms += c.durationMS;
    return ms;
  }

  maybeDrain(runId, s) {
    if (this.downlink === 'rtp') return [];
    if (!s.finished || s.drained || s.stopped || s.outstanding > 0) return [];
    s.drained = true;
    return [this.ackDrained(runId, s.turnId)];
  }

  /** The correlated shape is the default because it is the only one that says
   * which scope was heard. */
  ackChunk(ref) {
    if (this.legacy || !ref.chunkId) return { action: 'playback.chunk.completed' };
    return { action: 'playback.chunk.completed', chunk_id: ref.chunkId, run_id: ref.runId, turn_id: ref.turnId };
  }

  ackDrained(runId, turnId) {
    if (this.legacy || !runId) return { action: 'playback.completed' };
    return { action: 'playback.completed', run_id: runId, turn_id: turnId };
  }
}
