// NetEq counters supply the RTP position. A render boundary can restrict
// credit or veto it; elapsed time alone cannot advance it.
import { rampGain } from './speaker.js';

const COUNTERS = ['jitterBufferEmittedCount', 'removedSamplesForAcceleration',
  'insertedSamplesForDeceleration', 'concealedSamples', 'totalSamplesReceived'];
const POLL_MS = 100;
const UNMUTE_TIMEOUT_MS = 5000;
const validCounter = n => Number.isSafeInteger(n) && n >= 0;
const RTP_CLOCK_HZ = 48000;
const PACKET_MS = 20; // MOSS-Live's Opus pacer quantum.
const STOP_MARKER_WAIT_MS = 400; // Reserve 100 ms of the owner's default 500 ms for transport.
const reportTime = s => s.timestamp >= performance.timeOrigin ? s.timestamp - performance.timeOrigin : s.timestamp;
const key = (d) => JSON.stringify([d.run_id || '', d.turn_id || '']);
const identity = (d) => ({ run_id: d.run_id || '', turn_id: d.turn_id || '' });
const heard = (report) => {
  const c = report.edge_counters ?? report;
  return Math.max(0, c.jitterBufferEmittedCount + c.removedSamplesForAcceleration
    - c.insertedSamplesForDeceleration - (report.exclude_samples ?? 0));
};

export class RTCPlayback {
  constructor({ ctx, destination = ctx.destination, scoped = false, outputMuted = false, send, onPlayback, onUnmuteTimeout, captureSample, streamFactory = (track) => new MediaStream([track]),
    setInterval = (...args) => globalThis.setInterval(...args), clearInterval = (...args) => globalThis.clearInterval(...args) }) {
    this.ctx = ctx;
    this.send = send;
    this.onPlayback = onPlayback;
    this.onUnmuteTimeout = onUnmuteTimeout;
    this.captureSample = captureSample;
    this.streamFactory = streamFactory;
    this.clearInterval = clearInterval;
    this.gain = ctx.createGain();
    this.gain.connect(destination); // separate from the speaker's VAD ducking gain
    this.scoped = scoped;
    this.edgeStopSupported = false;
    this.edgePositionSupported = false;
    this.outputGapSupported = false;
    this.audibleScopes = new Map();
    this.unmarkedEnds = new Map(); // Public audio.done can precede both private markers.
    this.outputMuted = outputMuted;
    this.outputRevision = 0;
    this.muteEdge = null;
    this.audibleFrom = 0;
    this.needsFence = false;
    this.receivedRTP = false;
    if (outputMuted) this.gain.gain.value = 0;
    this.seq = 0;
    this.ends = new Map();
    this.starts = new Map();
    this.started = new Set();
    this.stops = new Map();
    this.seenStops = new Set();
    // A closed credit interval may still prove a late scope_end. A terminal
    // scope has no remaining proof and cannot settle twice.
    this.settled = new Map();
    this.lastAudible = null;
    // NetEq emits before the WebAudio graph consumes the samples. Keep
    // receiver positions pending until a running render clock drains that buffer.
    this.renderQueue = [];
    this.renderedThrough = 0;
    this.gap = null;
    this.audibleIntervals = []; // Prior audible spans still awaiting ordered scope markers.
    this.speechBreaks = new Map(); // Pacer padding between two PCM spans of the same answer.
    this.suspension = null; // Receiver cursor sampled while the render graph is paused.
    this.outputDone = new Set(); // Terminal or superseded on the ordered media timeline.
    this.lastMediaScope = null;
    this.pendingMedia = new Map();
    this.mutes = new Map();
    this.closed = false;
    this.muted = false;
    this.contextRunning = this.isRunning();
    this.renderAnchor = this.contextRunning ? this.renderClock() : null;
    this.onForeground = () => {
      if (this.closed || !this.scoped || globalThis.document?.visibilityState !== 'visible') return;
      // Safari distinguishes a system audio interruption from an explicit
      // suspend() by the caller. Request output again when the OS allows it.
      if (ctx.state === 'interrupted' && !this.resumingAudio) {
        this.resumingAudio = ctx.resume().catch(() => {}).finally(() => { this.resumingAudio = null; });
      } else if (this.isRunning() && this.media?.paused) {
        this.syncMediaPlayback();
      }
    };
    this.onContextState = () => {
      const running = this.isRunning();
      if (running !== this.contextRunning) {
        this.contextRunning = running;
        this.muteEdge = null;
        this.outputRevision++;
        if (!running) {
          const clock = this.renderClock();
          // currentTime stops on the render thread. statechange can sit on the
          // main thread's task queue for the entire suspension.
          const began = this.renderEdge(clock);
          this.suspension = this.scoped && !this.gap && !this.outputMuted && !this.muted
            ? { first: null, last: null, discarded: null, began } : null;
          this.beginGap(false);
          this.renderAnchor = null;
        } else {
          this.renderAnchor = this.renderClock();
          if (this.outputMuted) this.suspension = null;
          else if (this.suspension) this.suspension.resumed = performance.now();
          this.needsFence = true;
          if (!this.outputMuted) void this.counters();
        }
      }
      this.syncMediaPlayback();
      if (ctx.state === 'interrupted') this.onForeground();
      if (running) void this.poll();
    };
    ctx.addEventListener?.('statechange', this.onContextState);
    if (scoped) globalThis.document?.addEventListener?.('visibilitychange', this.onForeground);
    // Keep a recent local prefix even if the graph stops between two 10 Hz
    // telemetry messages. Sampling the silent graph cannot extend that proof.
    let localOnly = false;
    this.timer = setInterval(() => {
      const report = !localOnly;
      localOnly = this.scoped && !localOnly;
      if (report || (this.isRunning() && !this.muted && !this.outputMuted)) return this.poll(report);
    }, scoped ? POLL_MS / 2 : POLL_MS);
    this.timer?.unref?.();
  }

  onTrack({ receiver, track }) {
    if (this.closed || track.kind !== 'audio') return;
    this.source?.disconnect();
    this.receiver = receiver;
    const stream = this.streamFactory(track);
    // Chromium needs a playing media element to pull remote NetEq samples.
    // Keep this sink silent: the WebAudio graph owns gain/mute and audible output.
    if (!this.media && typeof Audio === 'function') this.media = new Audio();
    if (this.media) {
      this.media.volume = 0;
      this.media.srcObject = stream;
      this.syncMediaPlayback();
    }
    this.source = this.ctx.createMediaStreamSource(stream);
    this.source.connect(this.gain);
  }

  isRunning() {
    return !this.ctx.state || this.ctx.state === 'running';
  }

  renderClock() {
    return { wall: performance.now(), render: this.ctx.currentTime * 1000 };
  }

  renderEdge(clock) {
    const elapsed = clock.render - this.renderAnchor?.render;
    return Number.isFinite(elapsed) && elapsed >= 0 ? Math.min(clock.wall, this.renderAnchor.wall + elapsed) : clock.wall;
  }

  renderLagTolerance() {
    // currentTime can advance by an entire device buffer in one update.
    return POLL_MS + (this.ctx.baseLatency || 0) * 1000;
  }

  renderedPosition(sample) {
    const latency = this.scoped && this.ctx.baseLatency;
    if (!(latency > 0)) return sample;
    const now = this.ctx.currentTime;
    while (this.renderQueue.length && this.renderQueue[0].readyAt <= now) {
      this.renderedThrough = this.renderQueue.shift().sample;
    }
    if (sample != null) {
      const readyAt = now + latency + PACKET_MS / 1000;
      const last = this.renderQueue.at(-1);
      if (last?.readyAt === readyAt) last.sample = sample;
      else this.renderQueue.push({ sample, readyAt });
    }
    return this.renderedThrough;
  }

  syncMediaPlayback() {
    if (!this.media || this.closed) return;
    if (this.ctx.state && this.ctx.state !== 'running') this.media.pause();
    else void this.media.play().catch(() => {});
  }

  // Receiver counters include samples emitted into a silent output graph.
  // Once a scope has an unheard gap its confirmed text remains a prefix.
  setOutputMuted(muted) {
    if (this.closed || muted === this.outputMuted) return;
    const at = this.ctx.currentTime;
    const gain = this.gain.gain;
    const running = this.isRunning();
    // suspend()/resume() may resolve before the queued statechange event.
    if (running !== this.contextRunning) this.onContextState();
    if (this.scoped && muted && running && !this.gap && !this.needsFence && !this.muted && gain.setValueAtTime) {
      this.muteEdge = { at, lastAudible: this.lastAudible };
    }
    if (muted) this.beginGap(running);
    else if (!this.gap) this.beginGap(false); // attached with outputMuted: true
    this.outputMuted = muted;
    gain.cancelScheduledValues?.(at);
    const value = muted || this.muted ? 0 : 1;
    if (gain.setValueAtTime) gain.setValueAtTime(value, at);
    else gain.value = value;
    // No render quantum elapses inside a suspended graph. Its original
    // suspension still owns the boundary unless the graph resumes muted.
    if (!running && !this.contextRunning) return;
    this.outputRevision++;
    this.suspension = null;
    if (!muted && this.muteEdge && this.muteEdge.at === at && !this.muted) {
      // Both scheduled gain changes target the same render frame.
      this.lastAudible = this.muteEdge.lastAudible;
      this.audibleIntervals.pop();
      this.gap = null;
      this.muteEdge = null;
      return;
    }
    if (!muted) this.muteEdge = null;
    // Keep markers for already-buffered future audio. On unmute the raw
    // sample boundary distinguishes it from scopes that crossed the gap.
    if (!muted && this.receiver) {
      this.needsFence = true;
      void this.counters(); // fence delayed scope markers at the first fresh sample
    }
  }

  beginGap(readAtEdge) {
    if (!this.scoped || this.gap) return;
    const last = this.lastAudible;
    const interval = { from: this.audibleFrom, raw: Promise.resolve(last), beforeMute: readAtEdge && last ? heard(last) : null,
      renderedThrough: this.renderedPosition() };
    this.gap = interval;
    if (!this.muted) {
      if (this.audibleIntervals.at(-1)?.from === interval.from) this.audibleIntervals.pop();
      this.audibleIntervals.push(interval);
    }
    if (!this.outputMuted && !this.muted) {
      const clock = this.renderClock();
      const until = this.suspension?.began ?? this.renderEdge(clock);
      const edge = (readAtEdge || this.suspension) && this.renderAnchor && clock.render > this.renderAnchor.render
        ? { from: this.renderAnchor.wall, until } : null;
      // A late observer cannot move the mute boundary past a stalled render clock.
      const wall = readAtEdge ? (clock.wall - until >= this.renderLagTolerance() ? until : clock.wall) : null;
      if (readAtEdge) {
        interval.raw = this.counters({ muteEdge: wall, pending: this.pollStats }).then(c => c ?? last);
      }
      if (this.suspension || edge) {
        const probe = this.counters({ muteEdge: wall, stopEdge: edge, boundaryProbe: true });
        interval.edge = Promise.all([probe, interval.raw]).then(([sample, cached]) =>
          sample && heard(sample) > (cached ? heard(cached) : 0) ? sample : cached);
      }
    }
    this.lastAudible = null;
  }

  readInterval(interval, stopped = false) {
    if (this.edgePositionSupported || (stopped && this.edgeStopSupported)) return interval?.edge ?? interval?.raw;
    return interval?.raw;
  }

  retireScope(d) {
    const id = key(d);
    this.outputDone.add(id);
    this.pendingMedia.delete(id);
    this.speechBreaks.delete(id);
    this.discardCredit(d);
  }

  discardCredit(d, proof = null) {
    const id = key(d);
    const onset = this.audibleScopes.get(id);
    if (!onset) proof = null;
    const end = this.ends.get(id);
    this.audibleScopes.delete(id);
    this.unmarkedEnds.delete(id);
    this.starts.delete(id);
    this.ends.delete(id);
    this.stops.delete(id);
    this.settled.set(id, proof);
    if (proof) {
      if (end) this.breakState(id).end = end;
      void this.reportPastPrefix(onset, proof);
      if (end) void this.finishBeforeGap(end, proof);
    }
  }

  breakState(id) {
    if (!this.speechBreaks.has(id)) this.speechBreaks.set(id, { gaps: [], end: null });
    return this.speechBreaks.get(id);
  }

  // Each local mute has two independent boundaries. Cross it only when one
  // sender marker covers its entire unobserved range; speech between two
  // mutes belongs to the intervening audible interval.
  async followPadding(id, interval, intervals, current, stopped = false) {
    const gaps = this.speechBreaks.get(id)?.gaps;
    let index = intervals.indexOf(interval);
    let onset;
    while (gaps?.length && index >= 0 && interval.resumeAt != null) {
      const c = await this.readInterval(interval, stopped);
      const gap = c && gaps.find(g => g.from_sample <= heard(c) &&
        g.from_sample <= interval.resumeAt && interval.resumeAt <= g.until_sample);
      const next = intervals[++index] ?? current;
      if (!gap || !next || next === interval || next.from !== interval.resumeAt) break;
      onset = gap.until_sample;
      interval = next;
      if (next === current) break;
    }
    return { interval, onset };
  }

  async bridgeSilence(id) {
    const state = this.speechBreaks.get(id);
    const proof = this.settled.get(id);
    if (!state?.gaps.length || !proof || this.seenStops.has(id)) return;
    const revision = this.outputRevision;
    const current = !this.gap && !this.needsFence && !this.muted && !this.outputMuted && this.isRunning()
      ? { from: this.audibleFrom } : null;
    const reached = await this.followPadding(id, proof, this.audibleIntervals.slice(), current);
    if (this.closed || revision !== this.outputRevision || this.settled.get(id) !== proof ||
        this.seenStops.has(id) || this.outputDone.has(id) || reached.interval === proof) return;
    const onset = { ...identity(state.gaps[0]), start_sample: reached.onset };
    if (reached.interval !== current) {
      this.settled.set(id, reached.interval);
      void this.reportPastPrefix(onset, reached.interval);
      if (state.end) await this.finishBeforeGap(state.end, reached.interval);
      return;
    }
    this.settled.delete(id);
    this.audibleScopes.set(id, onset);
    if (!this.started.has(id)) this.starts.set(id, onset);
    if (state.end) this.ends.set(id, state.end);
    await this.poll();
  }

  async reportPastPrefix(onset, proof) {
    const c = await this.readInterval(proof);
    const id = key(onset);
    const pending = this.gap === proof && this.audibleScopes.get(id) === onset;
    if (this.closed || (!pending && this.settled.get(id) !== proof) || this.seenStops.has(id) || this.outputDone.has(id)) return;
    const prefix = c ? heard(c) : 0;
    if (prefix > (onset.reportedThrough ?? onset.start_sample)) this.sendPosition(onset, c);
    // Resolve missed speech on the sender's exact PCM timeline, even if
    // scope_gap (padding) or scope_end is still in flight on the other leg.
    // Never advance the user's heard prefix across an unobserved interval.
    const from = Math.max(onset.start_sample, prefix, proof.from);
    if (this.outputGapSupported && from < proof.resumeAt && !proof.reportedGaps?.has(id)) {
      (proof.reportedGaps ??= new Set()).add(id);
      this.send('rtc-ctl', { action: 'rtc.output_gap', data: {
        ...identity(onset), from_sample: from, until_sample: proof.resumeAt,
      } });
    }
  }

  sendPosition(onset, counters) {
    const data = { ...counters, ...identity(onset), scoped: true, seq: ++this.seq };
    if (this.send('telemetry', { action: 'rtc.pos', data }) !== false) onset.reportedThrough = heard(counters);
  }

  async finishBeforeGap(d, proof) {
    const c = await this.readInterval(proof);
    const id = key(d);
    const eligible = this.settled.get(id) === proof || (this.gap === proof && this.ends.has(id));
    if (c && eligible && !this.seenStops.has(id) &&
        Math.min(heard(c), proof.renderedThrough ?? Infinity) >= d.end_sample) {
      this.settle(d, c, false, proof);
    }
  }

  observeSuspension(sample, discarded, at) {
    const p = this.suspension;
    p.first = Math.min(p.first ?? sample, sample);
    p.last = Math.max(p.last ?? 0, sample);
    p.firstObservedAt = Math.min(p.firstObservedAt ?? at, at);
    p.observedAt = Math.max(p.observedAt ?? at, at);
    p.discarded ??= discarded;
  }

  async counters({ muteEdge = null, stopEdge = null, boundaryProbe = false, pending, poll = false } = {}) {
    const running = this.isRunning();
    if (!this.receiver || this.closed || (!running && !this.suspension)) return null;
    if (this.scoped && running !== this.contextRunning) return null; // statechange owns the boundary
    if (this.scoped && running) {
      const clock = this.renderClock();
      const began = this.renderEdge(clock);
      // Both queued statechange callbacks can observe "running". A long
      // unrendered interval still needs a fresh receiver boundary after it.
      if (this.ctx.state === 'running' && !this.gap && !this.needsFence && clock.wall - began >= this.renderLagTolerance()) {
        this.outputRevision++;
        this.beginGap(false);
        this.suspension = { began, resumed: clock.wall };
        this.needsFence = true;
      }
      this.renderAnchor = clock;
    }
    try {
      const revision = this.outputRevision;
      const requestedAt = performance.now();
      const read = pending ?? this.receiver.getStats();
      if (poll) this.pollStats = read;
      const stats = await read;
      if (this.closed || (muteEdge === null && (revision !== this.outputRevision || this.isRunning() !== running))) return null;
      let beforeFirstPacket = true;
      const pause = this.suspension;
      const longPause = running && pause && pause.resumed - pause.began >= POLL_MS;
      let newest = -Infinity;
      for (const s of stats.values()) {
        const at = reportTime(s);
        if (Number.isFinite(at)) newest = Math.max(newest, at);
        if (s.type !== 'inbound-rtp' || (s.kind || s.mediaType) !== 'audio') continue;
        beforeFirstPacket = s.packetsReceived === 0 || s.totalSamplesReceived === 0;
        if (s.packetsReceived > 0 || s.totalSamplesReceived > 0 || s.jitterBufferEmittedCount > 0) this.receivedRTP = true;
        // Unsupported counters cannot be used for playback credit.
        if (!COUNTERS.every(k => validCounter(s[k]))) {
          // The lower bound on drained speech doesn't need concealment, total
          // or acceleration stats. Never pass partial reports to the ledger.
          if (poll && running && (!longPause || at >= pause.resumed) &&
              validCounter(s.jitterBufferEmittedCount) && validCounter(s.insertedSamplesForDeceleration)) {
            this.releaseMute(s, null);
          }
          break;
        }
        const counters = Object.fromEntries(COUNTERS.map((k) => [k, s[k]]));
        if (!running) this.observeSuspension(heard(counters), s.packetsDiscarded, Number.isFinite(at) ? at : requestedAt);
        if (boundaryProbe && stopEdge && at >= stopEdge.from && at <= stopEdge.until + PACKET_MS) {
          // Exclude the packet straddling the edge and any time sampled after it.
          const exclude = Math.ceil((PACKET_MS + Math.max(0, at - stopEdge.until)) * RTP_CLOCK_HZ / 1000);
          return { edge_counters: counters, exclude_samples: exclude };
        }
        if (!running || boundaryProbe) return null;
        if (muteEdge !== null) {
          return Number.isFinite(at) && at <= muteEdge ? counters : null;
        }
        if (longPause && at < pause.resumed) return null; // cached before resume
        if (!this.outputMuted && this.needsFence) this.fenceOutput(heard(counters), s.packetsDiscarded);
        const sample = this.captureSample?.();
        if (Number.isSafeInteger(sample) && sample >= 0) counters.capture_sample = sample;
        return counters;
      }
      // Before the first RTP packet Chrome can return no inbound audio stats
      // at all. Anchor a resumed graph now; the first later nonzero sample
      // already includes audible speech. This baseline never produces a receipt.
      if (muteEdge === null && beforeFirstPacket && !this.receivedRTP && !this.outputMuted) {
        if (!running) {
          this.observeSuspension(0, 0, Number.isFinite(newest) ? newest : requestedAt);
        } else if (this.needsFence && (!longPause || newest >= pause.resumed)) this.fenceOutput(0);
      }
    } catch { /* a closing receiver has no new position */ }
    return null;
  }

  fenceOutput(sample, discarded) {
    this.renderQueue.length = 0;
    this.renderedThrough = 0;
    const pause = this.suspension;
    this.suspension = null;
    let reset = false;
    if (pause?.last != null) {
      const discontinuity = sample < pause.last ||
        (discarded != null && pause.discarded != null && discarded > pause.discarded);
      if (discontinuity) {
        reset = true;
        // A receiver counter reset breaks the timeline, including answers
        // already emitted whose ordered markers were still in flight.
        const before = this.audibleIntervals.at(-1);
        for (const [id, interval] of this.unmarkedEnds) {
          if (!interval) this.unmarkedEnds.set(id, before);
        }
        for (const [id, d] of this.audibleScopes) if (!this.stops.has(id)) this.discardCredit(d, this.gap);
        sample = Math.max(sample, pause.last);
      } else {
        // A blocked main thread can miss the entire tail of a suspension.
        // An unobserved jump cannot be assigned to the audible side. Allow
        // ordinary stats batching across a short pause (one reporting period).
        const missedHead = pause.firstObservedAt - pause.began >= POLL_MS;
        const missedTail = pause.resumed - Math.max(pause.began, pause.observedAt) >= POLL_MS;
        const largeJump = sample - pause.last > POLL_MS * RTP_CLOCK_HZ / 1000;
        if (sample === pause.last || (!missedTail && !largeJump)) {
          sample = missedHead || pause.last > pause.first ? pause.last : this.audibleFrom;
        }
      }
    }
    // No receiver progress during a short toggle means no missing interval.
    // Keep the existing scope eligible for both progress and completion.
    if (!pause && this.gap?.beforeMute === sample) {
      sample = this.audibleFrom;
    }
    this.needsFence = false;
    this.audibleFrom = Math.max(this.audibleFrom, sample);
    if (this.gap && !reset) this.gap.resumeAt = this.audibleFrom;
    for (const [id, d] of this.audibleScopes) {
      if (!this.stops.has(id) && d.start_sample < this.audibleFrom) this.discardCredit(d, this.gap);
    }
    if (!this.outputMuted && this.isRunning()) this.gap = null;
    for (const id of this.speechBreaks.keys()) void this.bridgeSilence(id);
  }

  async poll(telemetry = true) {
    if (this.polling || this.closed) return;
    this.polling = true;
    try {
      const revision = this.outputRevision;
      const c = await this.counters({ poll: true });
      if (c && !this.closed && this.outputRevision === revision) this.update(c, telemetry);
    } finally { this.pollStats = null; this.polling = false; }
  }

  settle(d, c, stopped, proof) {
    const id = key(d);
    if (this.closed || (this.settled.has(id) && this.settled.get(id) !== proof)) return;
    // Round 10 consumes kind; stopped also makes the client intent explicit.
    if (this.send('rtc-ctl', { action: 'rtc.settle', data: {
      ...identity(d), ...c, kind: stopped ? 'stopped' : 'finished', stopped,
    } }) !== false) {
      this.retireScope(d);
    }
  }

  setMuted(muted) {
    if (muted === this.muted) return;
    this.muteEdge = null;
    this.muted = muted;
    // currentTime belongs to gain automation in speaker.js, never position.
    rampGain(this.ctx, this.gain.gain, (muted || this.outputMuted) ? 0 : 1);
  }

  settleStop(id) {
    const stop = this.stops.get(id);
    if (stop?.ready) this.settle(stop, stop.counters, true, stop.closedProof);
  }

  async bindStop(stop, startSample) {
    if (stop.bound) return;
    stop.bound = true;
    // Both channels can deliver first. Select the span containing the onset
    // from the evidence frozen at stop, even if the user has since unmuted.
    // A null historical interval means the onset was inaudible. A later
    // live snapshot cannot establish the missing prefix.
    let proof = stop.closedProof === undefined ? stop.snapshot : stop.closedProof;
    if (stop.closedProof === undefined && (stop.prior || startSample < stop.floor)) {
      const interval = stop.prior && stop.prior.from <= startSample ? stop.prior :
        stop.intervals.findLast(i => i.from <= startSample);
      proof = interval;
    }
    const id = key(stop);
    if (proof?.resumeAt != null && this.edgePositionSupported) {
      // scope_end or the first rtc.mute fences all padding markers on the
      // ordered channel. Audio is already muted and the stop snapshot frozen.
      if (!this.mutes.get(id)?.reports && !this.speechBreaks.get(id)?.end && !stop.markersComplete) {
        await new Promise(resolve => {
          stop.releaseMarkers = resolve;
          stop.markerTimer = setTimeout(resolve, Math.max(0, stop.markerDeadline - performance.now()));
        });
        clearTimeout(stop.markerTimer);
        stop.releaseMarkers = null;
      }
      const reached = await this.followPadding(id, proof, stop.intervals, stop.snapshot, true);
      proof = reached.interval;
    }
    const c = await this.readInterval(proof, true);
    if (this.closed || this.stops.get(id) !== stop) return;
    // With no audible observation the owner can close at its existing credit.
    // Never substitute counters sampled from the silent graph.
    stop.counters = c ?? { confirmed_only: true };
    stop.ready = Boolean(c) || this.scoped;
    this.settleStop(id);
    if (c && !c.edge_counters && stop.live && proof === stop.snapshot && this.outputRevision === stop.revision) this.update(c);
  }

  releaseMute(c, sample) {
    const muted = [...this.mutes.values()].filter(m => m.stopped);
    // The first marker ends old speech. Between it and an acknowledged
    // successor marker the pacer emits only padding and holds all new PCM.
    // Waiting for Safari to consume that entire stretch of silence can keep
    // both peers waiting. Allow NetEq plus the output buffer to drain the
    // *old speech* before opening gain. Keep the original gate for peers
    // without the matched pair. This cursor is not used as playback credit.
    const buffered = Math.ceil(((this.ctx.baseLatency || 0) + PACKET_MS / 1000) * RTP_CLOCK_HZ);
    const drained = c.jitterBufferEmittedCount - c.insertedSamplesForDeceleration - buffered;
    // Adjacent stops can close a previous interval without asking for
    // an ACK. In that case drain through its end, never just its start.
    const cursor = sample ?? drained;
    if (muted.length && muted.every(m => m.boundary &&
        (cursor >= m.until || (m.heldPadding && drained >= m.from)))) {
      if (this.scoped && this.muted) {
        // With the negotiated ACK the sender is still emitting padding. A
        // batched or accelerated receiver cursor can already exceed the next
        // scope_start, even though none of its PCM can have been sent yet.
        // Keep independent output mute/suspension fences and legacy peers'
        // unacknowledged transitions on the observed receiver boundary.
        const held = muted.every(m => m.heldPadding) && !this.outputMuted && !this.gap && !this.needsFence;
        const boundary = held ? Math.max(...muted.map(m => m.until)) : sample;
        if (boundary !== null) this.fenceOutput(boundary);
      }
      this.setMuted(false);
      for (const m of muted) {
        if (this.awaitingUnmute === m) {
          if (this.send('rtc-ctl', { action: 'rtc.unmuted', data: {
            ...identity(m), until_sample: m.until,
          } }) === false) continue;
          clearTimeout(m.timer);
          this.awaitingUnmute = null;
        }
        this.mutes.delete(key(m));
      }
    }
  }

  update(c, telemetry = false) {
    const sample = heard(c);
    // Onset markers can lead playout. An older stop is obsolete only once
    // the receiver has actually passed the next onset on the ordered RTP clock.
    for (const [id, from] of this.pendingMedia) {
      if (sample <= from) break;
      if (this.lastMediaScope !== null) this.outputDone.add(this.lastMediaScope);
      this.lastMediaScope = id;
      this.pendingMedia.delete(id);
    }
    this.releaseMute(c, sample);
    for (const id of this.stops.keys()) this.settleStop(id);
    if (this.outputMuted || !this.isRunning() || this.scoped && this.muted) return;
    this.lastAudible = c;
    if (telemetry) {
      if (this.scoped) {
        for (const [id, d] of this.audibleScopes) {
          if (!this.stops.has(id)) this.sendPosition(d, c);
        }
      } else {
        this.send('telemetry', { action: 'rtc.pos', data: { ...c, seq: ++this.seq } });
      }
    }
    const rendered = this.renderedPosition(sample);
    for (const d of this.ends.values()) if (Math.min(sample, rendered) >= d.end_sample) this.settle(d, c, false);
    for (const [id, d] of this.starts) {
      if (this.muted || sample <= d.start_sample) continue;
      this.starts.delete(id);
      this.started.add(id);
      this.onPlayback?.(identity(d));
    }
  }

  async handle(action, d = {}) {
    if (this.closed) return;
    if (this.isRunning() !== this.contextRunning) this.onContextState();
    const id = key(d);
    if (action === 'response.audio.done') {
      if (this.scoped && !this.settled.has(id) && !this.audibleScopes.has(id) && !this.unmarkedEnds.has(id)) {
        this.unmarkedEnds.set(id, null);
      }
      return;
    }
    if (action === 'rtc.mute') {
      // The first message freezes the tail; the second, on the same ordered
      // channel, announces the first following audio packet. Silence alone
      // never ends a mute. stop_tts may arrive on either side of these messages.
      const m = this.mutes.get(id) || { ...identity(d), stopped: false, reports: 0 };
      if (!m.reports && Number.isSafeInteger(d.from_sample) && d.from_sample >= 0 && d.from_sample === d.until_sample) {
        m.from = d.from_sample;
        // The ordered first marker supersedes any pending ACK at the pacer.
        clearTimeout(this.awaitingUnmute?.timer);
        this.awaitingUnmute = null;
      }
      m.reports++;
      m.until = d.until_sample;
      m.boundary = m.reports >= 2;
      m.ack = d.ack_required === true;
      m.heldPadding = m.boundary && m.ack && m.from !== undefined && m.from === d.from_sample &&
        Number.isSafeInteger(m.until) && m.until >= m.from;
      if (this.seenStops.has(id)) {
        m.stopped = true;
        if (!this.outputDone.has(id) || this.lastMediaScope === id) this.setMuted(true);
      }
      this.mutes.set(id, m);
      // Only the ACK request blocks the next PCM. The first marker may
      // legitimately be followed by a long silence before the next answer.
      if (m.ack && this.awaitingUnmute !== m) {
        clearTimeout(this.awaitingUnmute?.timer);
        this.awaitingUnmute = m;
        m.timer = setTimeout(() => {
          if (!this.closed && this.awaitingUnmute === m) this.onUnmuteTimeout?.();
        }, UNMUTE_TIMEOUT_MS);
        m.timer.unref?.();
      }
      this.stops.get(id)?.releaseMarkers?.();
    } else if (action === 'stop_tts') {
      if (this.seenStops.has(id)) return;
      this.seenStops.add(id);
      const m = this.mutes.get(id) || { ...identity(d), reports: 0, boundary: false };
      // A terminal may precede the stop on another channel. If the server
      // already settled it too there will be no mute markers to release.
      if (this.outputDone.has(id) && (!m.reports || this.lastMediaScope !== id)) {
        // A negotiated boundary may still need its acknowledgement.
        if (m.reports) { m.stopped = true; await this.poll(); }
        return;
      }
      const audible = !this.muted && !this.outputMuted && this.isRunning() && !this.needsFence;
      const revision = this.outputRevision;
      const closedProof = this.settled.get(id);
      const live = audible && !this.gap;
      const last = this.lastAudible;
      const snapshot = this.gap ?? (live ? { from: this.audibleFrom, raw: this.counters().then(c => c ?? last) } : null);
      m.stopped = true;
      this.mutes.set(id, m);
      this.setMuted(true);
      if (this.outputDone.has(id)) return;
      this.ends.delete(id);
      this.starts.delete(id);
      const stop = { ...identity(d), snapshot, closedProof, floor: this.audibleFrom,
        intervals: this.audibleIntervals.slice(), prior: this.unmarkedEnds.get(id), live, revision,
        markerDeadline: performance.now() + STOP_MARKER_WAIT_MS };
      this.stops.set(id, stop);
      const onset = this.audibleScopes.get(id);
      if (!this.scoped || onset || closedProof !== undefined) {
        await this.bindStop(stop, onset?.start_sample);
      }
      return;
    } else if (action === 'rtc.scope_start') {
      if (!Number.isSafeInteger(d.start_sample) || d.start_sample < 0) return;
      if (d.edge_stop === true) this.edgeStopSupported = true;
      if (d.edge_position === true) this.edgePositionSupported = true;
      if (d.output_gap === true && this.scoped) this.outputGapSupported = true;
      if (this.scoped && !this.outputDone.has(id) && this.lastMediaScope !== id) this.pendingMedia.set(id, d.start_sample);
      const stop = this.stops.get(id);
      if (stop) {
        await this.bindStop(stop, d.start_sample);
        return;
      }
      if (this.settled.has(id)) return;
      if (this.started.has(id) || this.audibleScopes.has(id)) return;
      const prior = this.unmarkedEnds.get(id);
      this.unmarkedEnds.delete(id);
      if (this.scoped) {
        // Starts share one ordered channel. Once a newer start passes an
        // interval, no later marker needs an older interval's proof.
        let i = this.audibleIntervals.length - 1;
        while (i >= 0 && this.audibleIntervals[i].from > d.start_sample) i--;
        if (i > 0) this.audibleIntervals.splice(0, i);
        if (!prior && !this.gap && d.start_sample >= this.audibleFrom) this.audibleIntervals.length = 0;
      }
      if (prior || d.start_sample < this.audibleFrom) {
        const interval = prior && prior.from <= d.start_sample ? prior : this.audibleIntervals[0];
        if (interval && interval.from <= d.start_sample) {
          this.settled.set(id, interval);
          await this.reportPastPrefix({ ...identity(d), start_sample: d.start_sample }, interval);
          await this.bridgeSilence(id);
        } else this.settled.set(id, null);
        return;
      }
      const onset = { ...identity(d), start_sample: d.start_sample };
      this.starts.set(id, onset);
      if (this.scoped) {
        this.audibleScopes.set(id, onset);
        if (this.gap) void this.reportPastPrefix(onset, this.gap);
      }
    } else if (action === 'rtc.scope_gap') {
      if (!this.scoped || this.outputDone.has(id) ||
          !Number.isSafeInteger(d.from_sample) || !Number.isSafeInteger(d.until_sample) ||
          d.from_sample < 0 || d.until_sample <= d.from_sample) return;
      const state = this.breakState(id);
      if (this.lastAudible && this.audibleScopes.has(id) && !this.gap && !this.needsFence) {
        const sample = heard(this.lastAudible);
        state.gaps = state.gaps.filter(g => g.until_sample >= sample);
      }
      state.gaps.push(d);
      await this.bridgeSilence(id);
      return;
    } else if (action === 'rtc.scope_end') {
      const stop = this.stops.get(id);
      if (stop) {
        stop.markersComplete = true;
        stop.releaseMarkers?.();
        return;
      }
      const proof = this.settled.get(id);
      if (proof) {
        this.breakState(id).end = d;
        return this.finishBeforeGap(d, proof);
      }
      if (this.settled.has(id) || this.stops.has(id)) return;
      if (this.scoped && !this.audibleScopes.has(id)) return;
      this.ends.set(id, { ...identity(d), end_sample: d.end_sample });
      if (this.gap) {
        void this.finishBeforeGap(d, this.gap);
        return;
      }
    } else return;
    const revision = this.outputRevision;
    const c = await this.counters();
    if (c && this.outputRevision === revision) this.update(c);
  }

  close() {
    this.closed = true;
    for (const stop of this.stops.values()) stop.releaseMarkers?.();
    this.clearInterval(this.timer);
    clearTimeout(this.awaitingUnmute?.timer);
    this.awaitingUnmute = null;
    this.ctx.removeEventListener?.('statechange', this.onContextState);
    if (this.scoped) globalThis.document?.removeEventListener?.('visibilitychange', this.onForeground);
    this.source?.disconnect();
    if (this.media) { this.media.pause(); this.media.srcObject = null; }
    this.gain.disconnect();
    this.audibleScopes.clear(); this.unmarkedEnds.clear(); this.settled.clear(); this.outputDone.clear(); this.pendingMedia.clear(); this.seenStops.clear();
    this.audibleIntervals.length = 0; this.suspension = null;
    this.speechBreaks.clear();
    this.ends.clear(); this.stops.clear(); this.mutes.clear(); this.starts.clear(); this.started.clear();
  }
}
