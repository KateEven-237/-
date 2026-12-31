// Uplink backpressure accounting, shared by both arms of the transport seam.
//
// Neither carrier tells you it has stopped moving bytes. A WebSocket's send()
// returns whether or not anything left the machine and grows bufferedAmount
// without bound; a DataChannel's send() does the same until the SCTP send
// buffer fills, at which point it throws. In both cases the visible symptom is
// the same and it is not an error: the agent answers later and later, and the
// only place the truth was ever written down is bufferedAmount, which nobody
// reads.
//
// So it is read here, on every microphone frame, and turned into three numbers
// the console can show: how much is queued now, the worst it has ever been,
// and how long the lane has spent unable to accept a frame. That last one is
// the one that matters, because the microphone lane has a cadence requirement
// — a lane that goes quiet never closes an utterance, and every later turn
// queues behind an utterance that never ends — so a stall is not a slow
// session, it is a session that has stopped.

/** Over this many bytes queued, a microphone frame is dropped rather than
 * queued behind the backlog. 256 KiB of 16 kHz PCM16 is eight seconds: past
 * that the delay between what the user said and what the agent answers is
 * worse than the gap a dropped 20 ms leaves. */
export const UPLINK_LIMIT = 256 * 1024;

/** bufferedAmountLowThreshold for a data channel: the level the channel has to
 * drain back to before it reports that it is moving again. A quarter of the
 * limit, so the report means "drained", not "momentarily under". */
export const UPLINK_LOW = 64 * 1024;

/** An excursion over the limit shorter than this is the buffer doing its job;
 * longer than this, the lane has stopped and the console says so. */
export const STALL_MS = 500;

export class UplinkMeter {
  /**
   * @param {object} [opts]
   * @param {number} [opts.limit] bytes queued past which frames are dropped
   * @param {number} [opts.stallMS] how long over the limit counts as a stall
   * @param {() => number} [opts.now] injectable clock, so a stall can be
   *   measured in a test without waiting one out
   */
  constructor({ limit = UPLINK_LIMIT, stallMS = STALL_MS, now = null } = {}) {
    this.limit = limit;
    this.stallMS = stallMS;
    this.now = now || (() => performance.now());
    this.buffered = 0;
    this.peak = 0;
    this.stalls = 0;       // episodes over the limit that lasted stallMS
    this.stalledMS = 0;    // total time spent in those episodes
    this.longestMS = 0;
    this.since = 0;        // when the current excursion started, 0 = not over
  }

  /**
   * Record what the carrier says is queued, and answer whether the lane is too
   * far behind to accept another frame.
   * @param {number} buffered bytes the carrier has taken but not yet sent
   * @returns {boolean} true when the caller should drop rather than send
   */
  record(buffered) {
    const at = this.now();
    this.buffered = buffered;
    if (buffered > this.peak) this.peak = buffered;
    if (buffered > this.limit) {
      if (!this.since) this.since = at;
      return true;
    }
    this.settle(at);
    return false;
  }

  /** End the current excursion, counting it if it lasted long enough to be a
   * stall. Called by record() when the lane drains, and by the data channel's
   * bufferedamountlow event, which is the carrier volunteering the same news
   * between microphone frames. */
  settle(at = this.now()) {
    if (!this.since) return;
    const ms = at - this.since;
    this.since = 0;
    if (ms < this.stallMS) return;
    this.stalls++;
    this.stalledMS += ms;
    if (ms > this.longestMS) this.longestMS = ms;
  }

  /** True while the lane has been over the limit long enough to be a stall
   * rather than a hiccup. This is what the console shows in red: it is a
   * live condition, not a count of past ones. */
  stalling() {
    return this.since !== 0 && this.now() - this.since >= this.stallMS;
  }

  /** How long the current stall has been going, 0 when the lane is healthy. */
  stallingMS() {
    return this.since === 0 ? 0 : this.now() - this.since;
  }

  snapshot() {
    return {
      buffered: this.buffered,
      peak: this.peak,
      stalls: this.stalls,
      stalledMS: this.stalledMS,
      longestMS: this.longestMS,
      stalling: this.stalling(),
      stallingMS: this.stallingMS(),
    };
  }
}
