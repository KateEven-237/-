// WebRTC control stays on DC. RTP downlink uses three negotiated channels
// and a remote audio track; the default DC path keeps its original framing.

import { login, parseControl, encodeMicFrame } from './link.js';
import { RTCPlayback } from './playback-rtc.js';
import { UplinkMeter, UPLINK_LOW } from './uplink.js';

/** The one data channel. The server matches on this label. */
export const CHANNEL_LABEL = 'mosslive';

/** How long to wait for ICE gathering before posting the offer anyway.
 * Signalling is non-trickle — there is one POST and one answer, and a
 * candidate found after it has nowhere to go — but a browser that never
 * reaches 'complete' (a blocked STUN server, a permission prompt) must not
 * hang the connect button forever. Host candidates are gathered first and are
 * all a same-host deployment needs, so the timeout is short and what it posts
 * still works. */
export const GATHER_TIMEOUT_MS = 3000;

/** How long to wait for the channel to open after the answer is applied. This
 * covers ICE connectivity checks plus the DTLS handshake plus the SCTP
 * association. */
export const OPEN_TIMEOUT_MS = 15000;

/** The server's attach() context expires after this long without a first frame. */
export const WARM_TTL_MS = 30000;

/** After session_closing arrives, how long to wait for the transport to
 * actually close before saying so anyway. FORCED (1): on the socket the close
 * code arrives in the close frame and the socket is shut in the same act. Here
 * the code arrives as a control frame and the shutdown is a separate event
 * that may never come. */
export const CLOSING_GRACE_MS = 2000;

/** The close code for a connection that ended without anyone saying why. It is
 * the WebSocket code for exactly that, which is what the console and the
 * reports already read. */
const CLOSE_ABNORMAL = 1006;

/**
 * Where signalling is posted: the same origin and the same mount prefix as the
 * session socket, with ws/wss folded back to http/https because this one is an
 * ordinary POST. The mirror image of link.js:socketURL.
 */
export function offerURL(baseURL) {
  const u = new URL(baseURL.replace(/\/+$/, ''), 'http://localhost');
  switch (u.protocol) {
    case 'https:':
    case 'wss:':
      u.protocol = 'https:';
      break;
    case 'http:':
    case 'ws:':
      u.protocol = 'http:';
      break;
    default:
      throw new Error(`bad service URL scheme ${u.protocol}`);
  }
  u.pathname = u.pathname.replace(/\/+$/, '') + '/rtc/offer';
  // Preserve session_id / takeover added by the console before warm().
  return u.toString();
}

/**
 * One signalling round trip: our offer up, the service's answer back.
 *
 * The token travels in an Authorization header, which is the one thing this
 * route can do that the socket cannot — a browser cannot set headers on a
 * WebSocket handshake, which is why link.js:socketURL puts the token in the
 * query string. The refusals are the ones the socket route gives as close
 * codes, carried here as an HTTP status plus {"detail","close_code"}, because
 * at this point there is no connection to close: 401/1008 unauthorized,
 * 503/1013 session limit, 404 when the deployment does not serve WebRTC.
 *
 * @returns {{sdp: string, type: 'answer'}}
 */
export async function postOffer(baseURL, token, sdp, opts = {}) {
  for (let attempt = 0; ; attempt++) {
    if (opts.signal?.aborted) throw new DOMException('connection cancelled', 'AbortError');
    try { return await postOfferOnce(baseURL, token, sdp, opts); }
    catch (err) {
      if (!err.retryAfterMS) throw err;
      if (attempt >= 12) { err.reason = 'queue_retry_exhausted'; throw err; }
      opts.onProgress?.('queued', { attempt: attempt + 1, retryAfterMS: err.retryAfterMS });
      await (opts.sleep || waitOffer)(err.retryAfterMS, opts.signal);
    }
  }
}
function waitOffer(ms, signal) {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) { reject(new DOMException('connection cancelled', 'AbortError')); return; }
    const cleanup = () => signal?.removeEventListener('abort', abort);
    const timer = setTimeout(() => { cleanup(); resolve(); }, ms);
    const abort = () => { clearTimeout(timer); cleanup(); reject(new DOMException('connection cancelled', 'AbortError')); };
    signal?.addEventListener('abort', abort, { once: true });
  });
}
async function postOfferOnce(baseURL, token, sdp, { fetchImpl = null, signal } = {}) {
  const doFetch = fetchImpl || ((...a) => fetch(...a));
  const resp = await doFetch(offerURL(baseURL), {
    method: 'POST',
    signal,
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
    body: JSON.stringify({ sdp, type: 'offer' }),
  });
  const body = await resp.text();
  let parsed = null;
  try {
    parsed = JSON.parse(body);
  } catch {
    /* the refusal shapes are JSON; a proxy's error page is not */
  }
  if (!resp.ok) {
    const detail = (parsed && (parsed.detail || parsed.error)) || body.slice(0, 200) || `HTTP ${resp.status}`;
    const code = parsed && typeof parsed.close_code === 'number' ? parsed.close_code : 0;
    const err = new Error(`signalling refused: ${resp.status} ${detail}${code ? ` (close ${code})` : ''}`);
    err.status = resp.status;
    err.closeCode = code;
    const seconds = Number(resp.headers?.get?.('Retry-After'));
    if (resp.status === 503 && code === 1013 && detail === 'Session limit' && Number.isFinite(seconds) && seconds > 0) err.retryAfterMS = seconds * 1000;
    throw err;
  }
  if (!parsed || typeof parsed.sdp !== 'string' || parsed.sdp === '') {
    throw new Error(`signalling returned no answer SDP: ${body.slice(0, 200)}`);
  }
  if (parsed.type && parsed.type !== 'answer') {
    throw new Error(`signalling returned a ${parsed.type}, not an answer`);
  }
  return { sdp: parsed.sdp, type: 'answer' };
}

/**
 * Wait for ICE gathering to finish, because the offer is posted once and
 * whatever is in it is all the service will ever hear about.
 *
 * Two ends are watched, not one: the state change is the specified signal, and
 * the null candidate is the one some browsers deliver instead. Whichever
 * arrives first wins, and a timeout counts as neither — it is reported, so a
 * connection that fails later can be blamed on the half-gathered offer rather
 * than guessed at.
 *
 * @returns {Promise<'complete'|'timeout'>}
 */
export function gatherICE(pc, timeoutMS = GATHER_TIMEOUT_MS, signal) {
  if (pc.iceGatheringState === 'complete') return Promise.resolve('complete');
  return new Promise((resolve) => {
    let timer = null;
    const finish = (how) => {
      if (timer === 'done') return;
      if (timer) clearTimeout(timer);
      timer = 'done';
      off(pc, 'icegatheringstatechange', onState);
      off(pc, 'icecandidate', onCandidate);
      signal?.removeEventListener('abort', cancel);
      resolve(how);
    };
    const onState = () => {
      if (pc.iceGatheringState === 'complete') finish('complete');
    };
    const onCandidate = (ev) => {
      if (!ev || !ev.candidate) finish('complete');
    };
    const cancel = () => finish('cancelled');
    if (signal?.aborted) { cancel(); return; }
    signal?.addEventListener('abort', cancel, {once:true});
    on(pc, 'icegatheringstatechange', onState);
    on(pc, 'icecandidate', onCandidate);
    timer = setTimeout(() => finish('timeout'), timeoutMS);
    onState();
  });
}

const on = (target, name, fn) => target.addEventListener && target.addEventListener(name, fn);
const off = (target, name, fn) => target.removeEventListener && target.removeEventListener(name, fn);

function isDownlinkOpus(bytes) {
  return bytes.byteLength >= 4 && new Uint8Array(bytes).slice(0, 4).every((v, i) => v === [77, 76, 68, 49][i]);
}

export function unpackDownlinkOpus(bytes) {
  const view = new DataView(bytes);
  if (view.byteLength < 6 || !isDownlinkOpus(bytes)) return null;
  const count = view.getUint8(4);
  if (!count || view.byteLength < 6 + count * 2) return null;
  const packets = [];
  let at = 6 + count * 2;
  for (let i = 0; i < count; i++) {
    const length = view.getUint16(6 + i * 2);
    if (!length || at + length > view.byteLength) return null;
    packets.push(bytes.slice(at, at + length));
    at += length;
  }
  return at === view.byteLength ? packets : null;
}

/** One session over one peer connection. */
export class WebRTCLink {
  /**
   * @param {string} baseURL e.g. https://127.0.0.1:17639
   * @param {string} [token] skip the login round trip with a token you have
   * @param {object} [opts]
   * @param {() => any} [opts.peerFactory] for tests; defaults to a real
   *   RTCPeerConnection with no ICE servers — the deployment is same-origin,
   *   so host candidates are the whole answer and a STUN server would be an
   *   external dependency this console does not have.
   * @param {(stage: string, detail?: string) => void} [opts.onProgress] the
   *   connect button's readout: which of the six steps is being waited on.
   */
  static async warm(baseURL, token, opts = {}) {
    const progress = opts.onProgress || (() => {});
    progress('login');
    const tok = token || (await login(baseURL));
    const configuration = opts.rtcConfiguration || { iceServers: opts.iceServers || [], bundlePolicy: 'max-bundle' };
    const pc = opts.peerFactory
      ? opts.peerFactory(configuration)
      : new RTCPeerConnection(configuration);
    let opening = null, openTimer;
    const abort = () => { opening?.cancel(new DOMException('connection cancelled', 'AbortError')); pc.close(); };
    const checkAbort = () => { if (opts.signal?.aborted) throw new DOMException('connection cancelled', 'AbortError'); };
    opts.signal?.addEventListener('abort', abort, { once: true });
    try {
      checkAbort();
      // Ordered and reliable, which is what makes this a socket replacement:
      // no maxRetransmits, no maxPacketLifeTime. An unreliable channel would
      // drop acknowledgements, and the service reads the user's confirmed
      // prefix out of those.
      const rtp = opts.downlink === 'rtp';
      const channels = rtp ? [
        pc.createDataChannel('control', { negotiated: true, id: 0, ordered: true }),
        pc.createDataChannel('rtc-ctl', { negotiated: true, id: 1, ordered: true }),
        pc.createDataChannel('telemetry', { negotiated: true, id: 2, ordered: false, maxRetransmits: 0 }),
      ] : [pc.createDataChannel(CHANNEL_LABEL, { ordered: true })];
      const channel = channels[0];
      const trackState = { event: null };
      pc.ontrack = (ev) => { trackState.event = ev; };
      channel.binaryType = 'arraybuffer';
      // Reserve the microphone m-line before the offer. The actual capture
      // stream is opened after the session is attached; replaceTrack then
      // needs no renegotiation. Test doubles from the PCM-only arm do not
      // implement addTransceiver and keep the old data-channel behavior.
      const audioTransceiver = typeof pc.addTransceiver === 'function'
        ? pc.addTransceiver('audio', { direction: rtp ? 'sendrecv' : 'sendonly' })
        : null;
      // Registered before anything is awaited: on a fast local connection the
      // channel can open in the same turn the answer is applied.
      // A single peer-state waiter plus channel waiters without competing
      // peer callbacks. All three must open before attach can be sent.
      const waits = channels.map((dc, i) => openedPromise(dc, i === 0 ? pc : {}));
      opening = { promise: Promise.all(waits.map((w) => w.promise)), cancel: (err) => waits.forEach((w) => w.cancel(err)) };
      opening.promise.catch(() => {});

      progress('offer');
      const offer = await pc.createOffer();
      await pc.setLocalDescription(offer);
      progress('gathering');
      const gathering = await gatherICE(pc, opts.gatherTimeoutMS ?? GATHER_TIMEOUT_MS, opts.signal);
      checkAbort();
      const local = pc.localDescription || offer;

      progress('signalling');
      const answer = opts.signalOffer ? await opts.signalOffer(local.sdp, gathering) : await postOffer(baseURL, tok, local.sdp, opts);
      const timeoutMS = opts.openTimeoutMS ?? OPEN_TIMEOUT_MS;
      const deadline = new Promise((_, reject) => {
        openTimer = setTimeout(() => reject(Object.assign(
          new Error(`the data channel did not open within ${timeoutMS} ms (ICE or DTLS never completed)`),
          {reason:'open_timeout'},
        )), timeoutMS);
      });
      const applied = pc.setRemoteDescription(answer).then(() => progress('connecting'));
      await Promise.race([Promise.all([applied, opening.promise]), deadline]);
      checkAbort();
      progress('open');
      return new WebRTCLink(pc, channel, tok, {
        ...opts, gathering, channels, trackState, audioSender: audioTransceiver && audioTransceiver.sender,
        warmedAt: (opts.now || (() => performance.now()))(),
      });
    } catch (err) {
      // Signalling can fail long before the channel would have opened, and the
      // timer waiting for it would otherwise outlive the attempt.
      if (opening) opening.cancel();
      try {
        pc.close();
      } catch {
        /* never opened */
      }
      throw err;
    } finally {
      clearTimeout(openTimer);
      opts.signal?.removeEventListener('abort', abort);
    }
  }

  static async connect(baseURL, token, opts = {}) {
    return WebRTCLink.warm(baseURL, token, opts);
  }

  /**
   * @param {any} pc an RTCPeerConnection, or anything shaped like one
   * @param {any} channel its open data channel
   * @param {string} token
   */
  constructor(pc, channel, token, opts = {}) {
    this.pc = pc;
    this.channel = channel;
    this.token = token;
    this.listeners = [];
    this.dead = false;
    this.now = opts.now || (() => performance.now());
    this.gathering = opts.gathering || '';
    this.closingGraceMS = opts.closingGraceMS ?? CLOSING_GRACE_MS;
    this.sent = { control: 0, mic: 0, micBytes: 0, dropped: 0 };
    // Losing a control frame is not the same failure as losing a microphone
    // frame and is not counted with it: a dropped 20 ms of microphone is
    // recoverable, a dropped acknowledgement parks a run until the service's
    // watchdog ends it with playback_timeout.
    this.lost = { control: 0, reason: '' };
    this.meter = new UplinkMeter({ now: this.now });
    this.localClosing = false;
    this.closing = null;   // the code and reason we will report as 'dead'
    this.closeTimer = null;
    this.candidate = null; // filled in by refreshCandidate()
    this.lastError = '';
    this.audioSender = opts.audioSender || null;
    this.downlink = opts.downlink || 'dc';
    this.sideChannels = opts.channels || [channel];
    this.remoteTrack = opts.trackState?.event || null;
    this.sideQueue = [];
    pc.ontrack = (ev) => { this.remoteTrack = ev; this.playback?.onTrack(ev); };
    if (this.downlink === 'rtp') {
      this.sideChannels[1].onmessage = (ev) => {
        if (typeof ev.data !== 'string') return;
        try { const m = JSON.parse(ev.data); this.playbackEvent(m.action, m.data); } catch { /* malformed private message */ }
      };
      for (const dc of this.sideChannels.slice(1)) {
        dc.onclose = () => this.onPrivateChannelLost('the private data channel closed');
        dc.onerror = () => this.onPrivateChannelLost('the private data channel failed');
      }
    }
    this.warmedAt = opts.warmedAt ?? this.now();
    this.expiresAt = this.warmedAt + (opts.warmTTLMS ?? WARM_TTL_MS);
    this.downlinkDecoder = null;
    this.downlinkQueue = [];
    this.readClientMetrics = null;
    this.metricsEnabled = opts.metrics !== false;
    this.metricsTimer = null;
    this.metricsSetInterval = opts.setInterval || ((...args) => globalThis.setInterval(...args));
    this.metricsClearInterval = opts.clearInterval || ((...args) => globalThis.clearInterval(...args));
    this.clientStats = {};
    this.clientStatsPending = false;

    channel.binaryType = 'arraybuffer';
    // The carrier volunteering that it is moving again, between microphone
    // frames. Without it a stall that ends during silence is measured as
    // lasting until the next frame.
    try {
      channel.bufferedAmountLowThreshold = UPLINK_LOW;
    } catch {
      /* an implementation without the property still works, just blinder */
    }
    channel.onbufferedamountlow = () => this.meter.record(channel.bufferedAmount || 0);
    channel.onmessage = (ev) => this.onMessage(ev.data);
    channel.onerror = (ev) => {
      this.lastError = errorText(ev) || 'data channel error';
      this.die(`the data channel failed: ${this.lastError}`, CLOSE_ABNORMAL);
    };
    channel.onclose = () => this.onTransportClosed('the data channel closed');
    pc.onconnectionstatechange = () => {
      const state = pc.connectionState;
      if (state === 'failed') this.die('the peer connection failed', CLOSE_ABNORMAL);
      else if (state === 'closed') this.onTransportClosed('the peer connection closed');
    };
    pc.oniceconnectionstatechange = () => {
      if (pc.iceConnectionState === 'failed') this.die('ICE failed: no candidate pair worked', CLOSE_ABNORMAL);
    };
    pc.onicecandidateerror = (ev) => {
      // Not fatal on its own — one STUN server being unreachable does not stop
      // host candidates from working — but it is the first thing you want to
      // read when nothing connects.
      this.lastError = `ICE candidate error ${ev && ev.errorCode ? ev.errorCode : ''} ${(ev && ev.errorText) || ''}`.trim();
    };
    channel.onopen = () => this.startMetrics();
    if (channel.readyState === 'open') this.startMetrics();
  }

  setPlaybackDestination(ctx, destination, options = {}) {
    if (this.downlink !== 'rtp') return;
    this.playback?.close();
    this.playback = new RTCPlayback({ ctx, destination, ...options, captureSample: () => this.captureClock?.(),
      onUnmuteTimeout: () => {
        this.die('rtc_unmute_timeout', CLOSE_ABNORMAL);
        this.close(CLOSE_ABNORMAL, 'rtc_unmute_timeout');
      },
      onPlayback: (d) => this.emit({ kind: 'playback', runId: d.run_id, turnId: d.turn_id }),
      send: (label, msg) => {
      const dc = this.sideChannels[label === 'telemetry' ? 2 : 1];
      if (this.dead || dc?.readyState !== 'open') return false;
      try { dc.send(JSON.stringify(msg)); return true; }
      catch (err) { this.onPrivateChannelLost(`RTP sideband failed: ${errorText(err)}`); return false; }
    } });
    if (this.remoteTrack) this.playback.onTrack(this.remoteTrack);
    for (const [action, data] of this.sideQueue) void this.playback.handle(action, data);
    this.sideQueue = [];
  }

  setCaptureClock(clock) {
    this.captureClock = clock;
  }

  playbackEvent(action, data) {
    if (this.dead) return;
    if (this.playback) void this.playback.handle(action, data);
    else if (this.sideQueue.length < 128) this.sideQueue.push([action, data]);
    else this.die('RTP playback was never attached', CLOSE_ABNORMAL);
  }

  enableAudioTiming({ muteAck = false } = {}) {
    if (this.downlink !== 'rtp' || this.dead) return;
    const dc = this.sideChannels[1];
    if (dc?.readyState !== 'open') return;
    try { dc.send(JSON.stringify({ action: 'rtc.timing', data: { enabled: true, ...(muteAck && { mute_ack: true }) } })); }
    catch (err) { this.die(`RTP timing negotiation failed: ${errorText(err)}`, CLOSE_ABNORMAL); }
  }

  setClientMetrics(read) { this.readClientMetrics = read; }

  startMetrics() {
    if (!this.metricsEnabled || this.dead || this.metricsTimer !== null || this.channel.readyState !== 'open') return;
    this.refreshClientStats();
    this.metricsTimer = this.metricsSetInterval(() => {
      if (this.dead || this.channel.readyState !== 'open') return;
      const data = this.readClientMetrics?.() || { scheduled_ms: 0, gaps: 0, rtt_ms: 0 };
      this.control({ action: 'rtc.metrics', data: { ...data, ...this.clientStats } });
      this.refreshClientStats();
    }, 500);
    // Node replay tests do not own browser lifetime; a timer must not hold
    // their process open. Browser timer IDs have no unref method.
    this.metricsTimer?.unref?.();
  }

  stopMetrics() {
    if (this.metricsTimer !== null) this.metricsClearInterval(this.metricsTimer);
    this.metricsTimer = null;
    this.readClientMetrics = null;
    this.clientStats = {};
  }

  async refreshClientStats() {
    if (this.clientStatsPending) return;
    this.clientStatsPending = true;
    const values = {};
    try {
      const stats = await this.pc.getStats();
      for (const stat of stats.values()) {
        if (stat.type !== 'inbound-rtp' || (stat.kind || stat.mediaType) !== 'audio') continue;
        for (const key of ['packetsLost', 'jitterBufferDelay']) {
          if (Number.isFinite(stat[key])) values[key] = (values[key] || 0) + stat[key];
        }
      }
    } catch { /* optional stats may not exist on the current media path */ }
    finally {
      this.clientStatsPending = false;
      if (!this.dead && this.channel.readyState === 'open') this.clientStats = values;
    }
  }

  isUsable(now = this.now()) {
    return !this.dead && this.channel.readyState === 'open' && now < this.expiresAt;
  }

  // --- inbound --------------------------------------------------------------

  onEvent(cb) {
    this.listeners.push(cb);
    if (this.closedEvent) queueMicrotask(() => { if (this.listeners.includes(cb)) cb(this.closedEvent); });
  }

  offEvent(cb) {
    this.listeners = this.listeners.filter((fn) => fn !== cb);
  }

  emit(ev) {
    for (const cb of this.listeners.slice()) cb(ev);
  }

  /**
   * One inbound message, demultiplexed the way the socket arm does it: a
   * string is a control frame, anything else is a chunk of 48 kHz mono s16le
   * for the speaker.
   */
  onMessage(data) {
    if (this.dead) return;
    const at = this.now();
    if (typeof data === 'string') {
      let raw;
      try {
        raw = JSON.parse(data);
      } catch {
        return; // the gateway never sends anything but JSON on the text lane
      }
      const ev = parseControl(raw, at, data.length);
      // FORCED (2): the socket's close code arrives in a close frame. There is
      // no such frame here, so the service says it in a control frame instead
      // and the code is remembered for the 'dead' event that follows. The
      // frame is still passed through, so the log shows what really arrived.
      if (this.downlink === 'rtp' && (ev.action === 'stop_tts' || ev.action === 'response.audio.stop')) this.playbackEvent('stop_tts', ev.data);
      if (this.downlink === 'rtp' && ev.action === 'response.audio.done') this.playbackEvent(ev.action, ev.data);
      if (this.playback?.scoped && (ev.action === 'response.ended' || ev.action === 'response.interrupted')) {
        this.playback.retireScope(ev.data);
      }
      if (ev.action === 'session_closing' || ev.action === 'session.closing') this.armClose(ev.data);
      if (ev.action === 'session.closed' && ev.data && !ev.data.error) {
        if (this.receivedReceipt) return;
        this.receivedReceipt = true;
      }
      this.emit(ev);
      return;
    }
    const bytes = asBytes(data);
    if (!bytes) {
      // binaryType was not honoured and the payload is a Blob, which can only
      // be read asynchronously — and reading it asynchronously would reorder
      // the speaker lane. Better to fail loudly than to play the agent's
      // sentences in the wrong order or acknowledge audio nobody heard.
      this.die('the data channel delivered a Blob: binaryType is not arraybuffer', CLOSE_ABNORMAL);
      return;
    }
    if (this.downlinkDecoder || isDownlinkOpus(bytes)) {
      this.onOpusMessage(bytes, at);
      return;
    }
    this.emit({ kind: 'audio', at, audio: bytes, bytes: bytes.byteLength });
  }

  onOpusMessage(bytes, at) {
    const packets = unpackDownlinkOpus(bytes);
    if (!packets) {
      this.die('malformed Opus downlink frame', CLOSE_ABNORMAL);
      return;
    }
    if (!this.downlinkDecoder) {
      if (typeof AudioDecoder !== 'function') {
        this.die('this browser has no WebCodecs AudioDecoder', CLOSE_ABNORMAL);
        return;
      }
      this.downlinkDecoder = new AudioDecoder({
        error: (err) => this.die(`Opus decoder failed: ${errorText(err)}`, CLOSE_ABNORMAL),
        output: (audio) => this.onDecodedAudio(audio),
      });
      this.downlinkDecoder.configure({ codec: 'opus', sampleRate: 48000, numberOfChannels: 1 });
    }
    const item = { at, packets: [], expected: packets.length };
    this.downlinkQueue.push(item);
    for (const packet of packets) {
      this.downlinkDecoder.decode(new EncodedAudioChunk({
        type: 'key', timestamp: 0, duration: 20000, data: packet,
      }));
    }
  }

  onDecodedAudio(audio) {
    if (this.dead) { audio.close(); return; }
    const item = this.downlinkQueue[0];
    if (!item) {
      audio.close();
      return;
    }
    const samples = new Float32Array(audio.numberOfFrames);
    audio.copyTo(samples, { planeIndex: 0, format: 'f32-planar' });
    audio.close();
    item.packets.push(samples);
    if (item.packets.length !== item.expected) return;
    this.downlinkQueue.shift();
    const joined = new Int16Array(item.packets.reduce((n, p) => n + p.length, 0));
    let at = 0;
    for (const packet of item.packets) {
      for (const sample of packet) joined[at++] = Math.max(-32768, Math.min(32767, Math.round(sample * 32767)));
    }
    this.emit({ kind: 'audio', at: item.at, audio: joined.buffer, bytes: joined.byteLength });
  }

  /** Remember what the service said before it goes, and guarantee the 'dead'
   * event even if the transport never actually closes. */
  armClose(data) {
    const d = data || {};
    const code = typeof d.code === 'number' ? d.code : (typeof d.close_code === 'number' ? d.close_code : CLOSE_ABNORMAL);
    const reason = typeof d.reason === 'string' ? d.reason : '';
    if (this.closing) return;
    this.closing = { code, reason, reconnect: d.reconnect };
    this.waitForClose();
  }

  waitForClose() {
    if (!this.closeTimer) {
      this.closeTimer = setTimeout(() => this.onTransportClosed('receipt deadline expired'), this.closingGraceMS);
    }
  }

  onPrivateChannelLost(reason) {
    // Local and remote close share one deadline. Only the main channel carries the receipt.
    if ((this.localClosing || this.closing?.reconnect === false) && this.channel.readyState === 'open') return;
    this.onTransportClosed(reason);
  }

  onTransportClosed(what) {
    const c = this.closing;
    this.die(c ? (c.reason || what) : what, c ? c.code : CLOSE_ABNORMAL);
  }

  /** Exactly one, last, whatever went wrong. */
  die(reason, code = 0) {
    if (this.dead) return;
    this.dead = true;
    this.playback?.close();
    this.stopMetrics();
    this.downlinkQueue = [];
    try { this.downlinkDecoder?.close(); } catch { /* decoder already closed */ }
    this.downlinkDecoder = null;
    if (this.closeTimer) {
      clearTimeout(this.closeTimer);
      this.closeTimer = null;
    }
    this.closedEvent = { kind: 'dead', at: this.now(), reason, code, ...this.closing };
    this.emit(this.closedEvent);
  }

  // --- outbound -------------------------------------------------------------

  /** One JSON message up. Returns the bytes written, or 0 when nothing was. */
  control(msg) {
    if (this.dead || this.channel.readyState !== 'open') return 0;
    const body = JSON.stringify(msg);
    if ((msg?.type ?? msg?.action) === 'session.close') {
      // Private channels may close synchronously with send, before the peer
      // announces its reason. The original deadline also bounds raw link users.
      this.localClosing = true;
      this.waitForClose();
    }
    try {
      this.channel.send(body);
    } catch (err) {
      // FORCED (3): a WebSocket buffers a send it cannot make; a data channel
      // throws when the SCTP send buffer is full, so the frame is simply gone.
      // Control frames are never dropped on purpose — dropping one loses an
      // acknowledgement or a tool result — so this is counted separately and
      // shown on its own line in the console.
      this.lost.control++;
      this.lost.reason = errorText(err);
      return 0;
    }
    this.sent.control++;
    this.meter.record(this.channel.bufferedAmount || 0);
    return body.length;
  }

  /**
   * One microphone frame up, or a counted drop.
   *
   * Same rule as the socket arm, for the same reason: past the limit the lane
   * is so far behind that queueing another frame buys latency nobody wants. A
   * dropped 20 ms is recoverable; a minute of latency is not.
   */
  setAudioStream(stream, { dualMic = false } = {}) {
    if (!this.audioSender || !stream || typeof this.audioSender.replaceTrack !== 'function') return false;
    const track = stream.getAudioTracks && stream.getAudioTracks()[0];
    if (!track || track.readyState === 'ended') return false;
    // Shared-clock PCM on the ordered channel avoids two independent Opus
    // clocks. Once selected, keep A on DC for this connection too: old RTP
    // packets can still be in flight when the operator disables raw capture.
    this.dualMic = this.dualMic || dualMic;
    return this.audioSender.replaceTrack(this.dualMic ? null : track).then(() => track.readyState !== 'ended').catch((err) => {
      this.lastError = errorText(err) || 'microphone track failed';
      return false;
    });
  }

  mic(pcm16k, metadata) {
    if (this.audioSender && !this.dualMic && !metadata) {
      if (this.dead || this.channel.readyState !== 'open') return false;
      this.sent.mic++;
      this.sent.micBytes += pcm16k.byteLength;
      return true;
    }
    if (this.dead || this.channel.readyState !== 'open') return false;
    if (this.meter.record(this.channel.bufferedAmount || 0)) {
      this.sent.dropped++;
      return false;
    }
    try {
      if (metadata && !this.taggedMic) {
        if (!this.control({ action: 'media.mode', binary_protocol: 'tagged-v1' })) return false;
        this.taggedMic = true;
      }
      this.channel.send(this.taggedMic ? encodeMicFrame(pcm16k, metadata) : pcm16k);
    } catch (err) {
      this.lastError = errorText(err);
      this.sent.dropped++;
      return false;
    }
    this.sent.mic++;
    this.sent.micBytes += pcm16k.byteLength;
    this.meter.record(this.channel.bufferedAmount || 0);
    return true;
  }

  /**
   * End the session.
   *
   * FORCED (4): ws.close(code, reason) puts the code on the wire and the close
   * event brings it back, which is where the socket arm's 'dead' event gets
   * its code from. Neither half exists here — there is no close frame, and
   * RTCPeerConnection.close() is specified not to fire the channel's close
   * event — so the event is synthesized from what the caller asked for. It is
   * deferred by a microtask so it lands after the caller's stack has unwound,
   * which is where a close event would have landed.
   */
  close(code = 1000, reason = '') {
    this.playback?.close();
    this.stopMetrics();
    try {
      this.channel.close();
    } catch {
      /* already closing */
    }
    try {
      this.pc.close();
    } catch {
      /* already closed */
    }
    const say = () => this.die(reason || 'closed', code);
    if (typeof queueMicrotask === 'function') queueMicrotask(say);
    else Promise.resolve().then(say);
  }

  // --- what the console shows ----------------------------------------------

  /**
   * The connection, in the terms the failures are described in. A page that
   * cannot say whether ICE, DTLS or the channel is the thing that did not come
   * up sends its user to the browser console, which on a deployed console is
   * nobody.
   */
  state() {
    return {
      transport: 'webrtc',
      signaling: this.pc.signalingState || '',
      ice: this.pc.iceConnectionState || '',
      gathering: this.pc.iceGatheringState || this.gathering,
      connection: this.pc.connectionState || '',
      channel: this.channel.readyState || '',
      candidate: this.candidate,
      lastError: this.lastError || this.lost.reason || '',
      lostControl: this.lost.control,
      sent: { ...this.sent },
      ...this.meter.snapshot(),
    };
  }

  /**
   * The selected candidate pair, when the implementation will say. Async
   * because getStats is; the console refreshes it on a timer rather than on
   * every frame.
   */
  async refreshCandidate() {
    if (!this.pc.getStats) return null;
    let report;
    try {
      report = await this.pc.getStats();
    } catch {
      return null;
    }
    this.candidate = selectedPair(report);
    return this.candidate;
  }
}

/**
 * Pick the candidate pair actually in use out of a stats report, and render it
 * as one line: which of this machine's addresses is talking to which of
 * theirs, over what, and how long the round trip is.
 */
export function selectedPair(report) {
  if (!report) return null;
  const byId = new Map();
  const pairs = [];
  const each = (stat) => {
    if (!stat || !stat.id) return;
    byId.set(stat.id, stat);
    if (stat.type === 'candidate-pair') pairs.push(stat);
  };
  if (typeof report.forEach === 'function') report.forEach(each);
  else for (const stat of Object.values(report)) each(stat);

  const chosen = pairs.find((p) => p.selected || p.nominated && p.state === 'succeeded')
    || pairs.find((p) => p.state === 'succeeded')
    || null;
  if (!chosen) return null;
  const local = byId.get(chosen.localCandidateId);
  const remote = byId.get(chosen.remoteCandidateId);
  const where = (c) => (c ? `${c.address || c.ip || '?'}:${c.port ?? '?'} ${c.protocol || ''}/${c.candidateType || ''}`.trim() : '?');
  const rtt = typeof chosen.currentRoundTripTime === 'number'
    ? ` · rtt ${(chosen.currentRoundTripTime * 1000).toFixed(0)} ms` : '';
  return `${where(local)} → ${where(remote)}${rtt}`;
}

/**
 * Resolve when the channel opens, reject when it will not, and be cancellable
 * — the wait is armed before signalling starts (a local connection can open
 * the channel in the same turn the answer is applied) and signalling is
 * exactly what fails first, so the caller has to be able to call the wait off
 * without leaving a timer and an unhandled rejection behind it.
 */
function openedPromise(channel, pc) {
  let rejectWait;
  const oldICE = pc.oniceconnectionstatechange;
  const oldConnection = pc.onconnectionstatechange;
  const cleanup = () => {
    channel.onopen = null;
    channel.onclose = null;
    channel.onerror = null;
    pc.oniceconnectionstatechange = oldICE;
    pc.onconnectionstatechange = oldConnection;
  };
  const fail = (message, reason) => {
    const err = new Error(message);
    err.reason = reason;
    cleanup();
    return err;
  };
  const promise = new Promise((resolve, reject) => {
    rejectWait = reject;
    if (channel.readyState === 'open') {
      resolve();
      return;
    }
    const open = () => { cleanup(); resolve(); };
    channel.onopen = open;
    channel.onclose = () => reject(fail('the data channel closed before it opened', 'open_timeout'));
    channel.onerror = (ev) => reject(fail(
      `the data channel failed before it opened: ${errorText(ev) || 'no detail'}`,
      'open_timeout',
    ));
    pc.oniceconnectionstatechange = (ev) => {
      if (oldICE) oldICE.call(pc, ev);
      if (pc.iceConnectionState === 'failed') reject(fail(
        'ICE failed before the data channel opened', 'ice_failed',
      ));
    };
    pc.onconnectionstatechange = (ev) => {
      if (oldConnection) oldConnection.call(pc, ev);
      if (pc.connectionState === 'failed') reject(fail(
        'peer connection failed before the data channel opened', 'ice_failed',
      ));
    };
  });
  promise.catch(() => {});
  return {
    promise,
    cancel(error) { cleanup(); if (error) rejectWait(error); },
  };
}

/** An inbound binary payload as bytes, or null when it is a Blob (which cannot
 * be read without reordering the lane). */
function asBytes(data) {
  if (data instanceof ArrayBuffer) return new Uint8Array(data);
  if (ArrayBuffer.isView(data)) return new Uint8Array(data.buffer, data.byteOffset, data.byteLength);
  return null;
}

function errorText(err) {
  if (!err) return '';
  if (err.error && err.error.message) return String(err.error.message);
  if (err.message) return String(err.message);
  return String(err);
}
