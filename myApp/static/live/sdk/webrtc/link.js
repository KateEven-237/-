// The transport seam.
//
// A session is three lanes: control JSON in both directions, a microphone lane
// of 16 kHz PCM16 frames going up, and a speaker lane of 48 kHz PCM16 chunks
// coming down. This file is the only place that knows they all travel on one
// WebSocket. Everything above it — the acknowledgement ledger, the speaker,
// the session state machine, the console — is written against the Link
// interface below and does not know what carries it, which is the same shape
// cmd/mosslive-probe/link.go keeps on the Go side.
//
// What a WebRTC link would have to provide, and nothing more:
//
//   control(msg)      one JSON object up, ordered with respect to every other
//                     control message. On a peer connection this is a reliable
//                     ordered data channel.
//   mic(pcm16k)       one 20 ms frame of 16 kHz mono s16le up, in order, at
//                     real time. On a peer connection this is an audio track,
//                     and the framing stops being the client's problem — but
//                     the cadence does not: the lane must not go quiet.
//   onEvent(cb)       every inbound frame, tagged 'control' | 'audio' | 'dead',
//                     each stamped with the instant it arrived. Audio events
//                     carry raw 48 kHz mono s16le bytes. A media track would
//                     hand over decoded samples instead, and the chunk
//                     boundaries would come from tts_chunk_context rather than
//                     from the framing — see docs/rtp-confirmed-prefix.md,
//                     which is the design for keeping the confirmed prefix
//                     honest when the audio arrives as RTP.
//   close(code, why)  end the session; the code is WebSocket-shaped because
//                     the reports and the UI read it (1013 = session limit).
//
// Exactly one 'dead' event is delivered, last, whatever went wrong.
//
// rtclink.js is the second implementation: the same four methods over one
// reliable ordered DataChannel. Everything above this file was written before
// it existed and did not change when it arrived.

import { UplinkMeter } from './uplink.js';

/** tagged-v1 microphone: A/B share an absolute 16 kHz AudioContext clock. */
import {encodeMicFrame} from './mic-frame.js';
export {encodeMicFrame} from './mic-frame.js';

/** POST /api/auth/login. The deployment mints a token for anyone who asks:
 * this console exercises the session, not the authentication. */
export async function login(baseURL) {
  const resp = await fetch(joinURL(baseURL, '/api/auth/login'), { method: 'POST' });
  const body = await resp.text();
  if (!resp.ok) throw new Error(`login failed: ${resp.status} ${body.slice(0, 200)}`);
  let parsed;
  try {
    parsed = JSON.parse(body);
  } catch {
    throw new Error(`login returned no JSON: ${body.slice(0, 200)}`);
  }
  if (!parsed.access_token) throw new Error('login response carried no access_token');
  return parsed.access_token;
}

/** Join a base URL with an absolute path, tolerating a trailing slash. */
export function joinURL(baseURL, path) {
  const u = new URL(baseURL, 'http://localhost');
  u.pathname = u.pathname.replace(/\/+$/, '') + path;
  return u.toString();
}

/**
 * The session socket URL: https becomes wss, http becomes ws, the path keeps
 * whatever prefix the deployment is mounted under, and the token travels as a
 * query parameter because a browser cannot set headers on a WebSocket.
 * Ported from cmd/mosslive-probe/link.go:socketURL.
 */
export function socketURL(baseURL, token) {
  const u = new URL(baseURL.replace(/\/+$/, ''), 'http://localhost');
  switch (u.protocol) {
    case 'https:':
    case 'wss:':
      u.protocol = 'wss:';
      break;
    case 'http:':
    case 'ws:':
      u.protocol = 'ws:';
      break;
    default:
      throw new Error(`bad service URL scheme ${u.protocol}`);
  }
  u.pathname = u.pathname.replace(/\/+$/, '') + '/ws';
  u.searchParams.set('access_token', token); // preserve session_id / takeover and mount queries
  return u.toString();
}

/** Fetch the deployment's voice list, persona list and capability document.
 * Any of them may be missing on an older build; the console degrades. */
export async function describe(baseURL) {
  const get = async (path) => {
    try {
      const r = await fetch(joinURL(baseURL, path));
      if (!r.ok) return null;
      return await r.json();
    } catch {
      return null;
    }
  };
  const [voices, personas, capabilities] = await Promise.all([
    get('/api/voices'), get('/api/personas'), get('/api/capabilities'),
  ]);
  return {
    voices: (voices && voices.audios) || [],
    personas: (personas && personas.personas) || [],
    capabilities,
  };
}

/** One session over one WebSocket. */
export class WebSocketLink {
  /**
   * @param {string} baseURL e.g. https://127.0.0.1:17639
   * @param {string} [token] skip the login round trip with a token you have
   */
  static async connect(baseURL, token, opts = {}) {
    const tok = token || (await login(baseURL));
    const Socket = opts.socketFactory || globalThis.WebSocket;
    if (opts.signal?.aborted) throw new DOMException('connection cancelled', 'AbortError');
    const ws = new Socket(socketURL(baseURL, tok));
    ws.binaryType = 'arraybuffer';
    const link = new WebSocketLink(ws, tok);
    await new Promise((resolve, reject) => {
      const cleanup = () => { link.offEvent(onEvent); opts.signal?.removeEventListener('abort', onAbort); ws.onopen = null; };
      const onEvent = (ev) => {
        if (ev.kind !== 'dead') return;
        cleanup();
        reject(Object.assign(new Error(ev.reason || 'socket refused'), { code: ev.code, reason: ev.reason }));
      };
      const onAbort = () => { cleanup(); link.close(); reject(new DOMException('connection cancelled', 'AbortError')); };
      ws.onopen = () => { cleanup(); resolve(); };
      link.onEvent(onEvent);
      opts.signal?.addEventListener('abort', onAbort, { once: true });
    });
    return link;
  }

  constructor(ws, token) {
    this.ws = ws;
    this.token = token;
    this.listeners = [];
    this.dead = false;
    this.sent = { control: 0, mic: 0, micBytes: 0, dropped: 0 };
    // What the carrier has taken but not yet sent, and how long it has been
    // stuck there. Read on every frame; shown in the console's counters. Both
    // arms of the seam account for it the same way, so a stalled uplink looks
    // the same whichever one is carrying it.
    this.meter = new UplinkMeter();
    ws.onmessage = (ev) => {
      if (this.dead) return;
      const at = performance.now();
      if (typeof ev.data === 'string') {
        let raw;
        try {
          raw = JSON.parse(ev.data);
        } catch {
          return; // the gateway never sends anything but JSON on the text lane
        }
        this.emit(parseControl(raw, at, ev.data.length));
        return;
      }
      this.emit({ kind: 'audio', at, audio: new Uint8Array(ev.data), bytes: ev.data.byteLength });
    };
    ws.onerror = () => this.die('the session socket failed');
    ws.onclose = (ev) => this.die(ev.reason || 'closed', ev.code);
  }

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

  die(reason, code = 0) {
    if (this.dead) return;
    this.dead = true;
    this.closedEvent = { kind: 'dead', at: performance.now(), reason, code };
    this.emit(this.closedEvent);
  }

  /** One JSON message up. Returns the bytes written, or 0 when the socket is gone. */
  control(msg) {
    if (this.dead || this.ws.readyState !== 1) return 0;
    const body = JSON.stringify(msg);
    this.ws.send(body);
    this.sent.control++;
    this.meter.record(this.ws.bufferedAmount || 0);
    return body.length;
  }

  /**
   * One microphone frame up.
   *
   * A browser that falls behind buffers without bound, which turns a slow link
   * into an ever-growing delay between what the user said and what the agent
   * answers. Frames are dropped instead, and counted, because a dropped 20 ms
   * of microphone is recoverable and a minute of latency is not.
   */
  mic(pcm16k, metadata) {
    if (this.dead || this.ws.readyState !== 1) return false;
    if (this.meter.record(this.ws.bufferedAmount || 0)) {
      this.sent.dropped++;
      return false;
    }
    if (metadata && !this.taggedMic) {
      if (!this.control({ action: 'media.mode', binary_protocol: 'tagged-v1' })) return false;
      this.taggedMic = true;
    }
    this.ws.send(this.taggedMic ? encodeMicFrame(pcm16k, metadata) : pcm16k);
    this.sent.mic++;
    this.sent.micBytes += pcm16k.byteLength;
    this.meter.record(this.ws.bufferedAmount || 0);
    return true;
  }

  close(code = 1000, reason = '') {
    try {
      this.ws.close(code, reason);
    } catch {
      /* already closing */
    }
  }

  /** The connection, for the console's readout. A socket has one state where
   * a peer connection has five; both answer the same question, which is
   * whether anything is actually moving. */
  state() {
    const names = ['connecting', 'open', 'closing', 'closed'];
    return {
      transport: 'websocket',
      socket: names[this.ws.readyState] ?? String(this.ws.readyState),
      url: this.ws.url || '',
      lostControl: 0,
      lastError: '',
      sent: { ...this.sent },
      ...this.meter.snapshot(),
    };
  }
}

/**
 * Unwrap the {"action","data"} envelope. pong and the later queue_status
 * frames are flat by design, so a frame without "data" keeps its remaining
 * keys as the payload rather than arriving empty in the log.
 * Ported from cmd/mosslive-probe/link.go:parseControl.
 */
export function parseControl(raw, at = 0, bytes = 0) {
  const action = typeof raw.action === 'string' ? raw.action : (typeof raw.type === 'string' ? raw.type : '');
  let data = raw.data;
  if (data === null || typeof data !== 'object' || Array.isArray(data)) {
    data = {};
    for (const [k, v] of Object.entries(raw)) {
      if (k !== 'action') data[k] = v;
    }
    if (Object.keys(data).length === 0) data = null;
  }
  return { kind: 'control', at, action, data, bytes };
}


/** Discover the effective deployment switch, retaining older servers' fallback. */
export async function connectAuto(baseURL, token, opts = {}) {
  const { WebRTCLink } = await import('./rtclink.js');
  token = token || await login(baseURL);
  const resp = await (opts.fetchImpl || globalThis.fetch)(joinURL(baseURL, '/api/transport'), {
    method: 'GET', headers: { Authorization: `Bearer ${token}` }, signal: opts.signal,
  });
  if (!resp.ok && resp.status !== 404) throw Object.assign(new Error(`transport discovery: HTTP ${resp.status}`), { status: resp.status });
  // A pre-discovery server may return 404 or its generic page/document.
  // Only an explicit false disables the offer attempt on such deployments.
  const advertised = resp.ok ? JSON.parse(await resp.text()) : null;
  if (advertised?.webrtc?.enabled === false) {
    const link = await WebSocketLink.connect(baseURL, token, opts);
    link.fallbackReason = 'webrtc_disabled';
    return link;
  }
  try {
    return await WebRTCLink.connect(baseURL, token, { ...opts, downlink: opts.downlink || advertised?.webrtc?.downlink || 'dc' });
  } catch (err) {
    let fallbackReason = err && err.reason;
    if (!fallbackReason && err && err.status === 404) fallbackReason = 'offer_404';
    if (!fallbackReason) throw err;
    const link = await WebSocketLink.connect(baseURL, token, opts);
    link.fallbackReason = fallbackReason;
    return link;
  }
}

/** Explicit RTC selection still discovers the deployed downlink mode. */
export async function discoverDownlink(baseURL, token, opts = {}) {
  token = token || await login(baseURL);
  const resp = await (opts.fetchImpl || globalThis.fetch)(joinURL(baseURL, '/api/transport'), {
    headers: { Authorization: `Bearer ${token}` }, signal: opts.signal,
  });
  if (resp.status === 404) return 'dc';
  if (!resp.ok) throw new Error(`transport discovery: HTTP ${resp.status}`);
  const body = JSON.parse(await resp.text());
  return body.webrtc?.downlink === 'rtp' ? 'rtp' : 'dc';
}
