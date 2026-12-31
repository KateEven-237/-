// Browser entry point for the public TURN profile. grant is obtained by the
// application's own server. No platform API key is accepted by this module.
import { WebRTCLink } from './rtclink.js';

const version = 'moss-live-rtc-v1';
const maxControlBytes = 256 * 1024; // internal/rtc defaultMaxMessage, including the JSON envelope
const pendingOfferCodes = ['rtc_offer_pending', 'rtc_admission_pending'];
const utf8 = new TextEncoder();
function sleep(ms, signal) {
  return new Promise((resolve, reject) => {
    signal?.throwIfAborted();
    const cancel = () => { clearTimeout(timer); reject(signal.reason); };
    const timer = setTimeout(() => {
      signal?.removeEventListener('abort', cancel);
      resolve();
    }, ms);
    signal?.addEventListener('abort', cancel, { once: true });
  });
}

async function post(base, path, credential, body, { key, signal } = {}) {
  const url = new URL(base);
  url.pathname = url.pathname.replace(/\/+$/, '') + '/v1/realtime/rtc/' + path;
  url.search = '';
  url.hash = '';
  const response = await fetch(url, {
    method: 'POST', signal, cache: 'no-store', credentials: 'omit', redirect: 'error',
    headers: { Authorization: 'Bearer ' + credential, 'Content-Type': 'application/json',
      ...(key ? { 'Idempotency-Key': key } : {}) },
    body: JSON.stringify(body),
  });
  return readResponse(response);
}

// A 403 is final at headers. Keep a complete error envelope if it is
// already buffered, but never wait for another network read or EOF.
async function forbiddenDetails(response) {
  let reader;
  try {
    reader = response.body?.getReader();
    if (!reader) return;
    const first = reader.read();
    // Allow an already queued chunk to be delivered in this microtask turn.
    await Promise.resolve();
    const chunk = await Promise.race([first, Promise.resolve(null)]);
    if (chunk?.value) return JSON.parse(new TextDecoder().decode(chunk.value));
  } catch {
    // A missing, unreadable or partial body cannot change the status.
  } finally {
    reader?.cancel().catch(() => {});
  }
}

async function readResponse(response) {
  const body = response.status === 403 ? await forbiddenDetails(response) : await response.json().catch(err => {
    // A gateway or load balancer can return an empty or HTML error response.
    if (response.ok) throw err;
    return {};
  });
  if (!response.ok) {
    const result = isObject(body) ? body : {};
    // AGW's OpenAI envelope carries the specific RTC refusal in message;
    // error.code can classify many unrelated refusals as invalid_field_value.
    const reason = result.error_msg || result.error?.message;
    const err = new Error(typeof reason === 'string' && reason || 'RTC request failed');
    err.code = typeof reason === 'string' && /^[a-z][a-z0-9_]*$/.test(reason)
      ? reason : typeof result.error?.code === 'string' ? result.error.code : undefined;
    err.status = response.status;
    err.upstreamError = result.error?.type === 'upstream_error';
    const retryAfter = response.headers.get('Retry-After');
    const delay = retryAfter === null ? 1000 : /^\d+$/.test(retryAfter)
      ? Number(retryAfter) * 1000 : Date.parse(retryAfter) - Date.now();
    err.retryAfterMS = Number.isFinite(delay) ? Math.max(250, delay) : 1000;
    err.retryable = !requiresRestart(err) && (response.headers.has('Retry-After') ||
      pendingOfferCodes.includes(err.code) || err.code === 'connection_retiring' || err.code === 'rtc_grant_rate_limited');
    throw err;
  }
  return body;
}

function microphoneUnavailable() {
  return Object.assign(new Error('Microphone track unavailable'), {code:'microphone_unavailable'});
}

function isObject(value) {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

// Validate and remember the same JSON that goes over the wire, even when
// the caller subsequently edits a nested tool definition or session option.
function snapshot(value) {
  const json = JSON.stringify(value);
  if (json === undefined) throw new TypeError('Expected a JSON-serializable object');
  return JSON.parse(json);
}

// Creation options belong to attach_session, not to the mutable session.update.
// Capture them before the first await, including the object form of delegation.
function attachOptions({memory_scope, delegation}) {
  const options = {};
  if (memory_scope !== undefined) {
    if (memory_scope !== 'session' && memory_scope !== 'user') {
      throw Object.assign(new TypeError('Expected memory_scope "session" or "user"'), {code: 'invalid_memory_scope'});
    }
    options.memory_scope = memory_scope;
  }
  if (delegation !== undefined) {
    const object = isObject(delegation);
    const mode = object ? delegation.type : delegation;
    if (mode === 'server') {
      throw Object.assign(new TypeError('Server delegation is unavailable on public WebRTC'), {code: 'delegation_unavailable'});
    }
    if ((mode !== 'none' && mode !== 'client') || (object && Object.keys(delegation).some(k => k !== 'type'))) {
      throw Object.assign(new TypeError('Expected delegation "none" or "client"'), {code: 'invalid_delegation'});
    }
    options.delegation = object ? {type: mode} : mode;
  }
  return options;
}

function sessionConfig(value) {
  if (!isObject(value) || 'memory_scope' in value || 'delegation' in value) {
    throw new TypeError('Expected a session object. Pass memory_scope and delegation to connect() only.');
  }
  return value;
}

function controlFits(message) {
  return utf8.encode(JSON.stringify(message)).byteLength <= maxControlBytes;
}

function checkControlSize(message) {
  if (controlFits(message)) return;
  if ((message.action ?? message.type) === 'session.update') {
    throw Object.assign(new RangeError('RTC session update exceeds 256 KiB'), {code: 'rtc_session_config_too_large'});
  }
  throw Object.assign(new RangeError('RTC event exceeds 256 KiB'), {code: 'rtc_event_too_large'});
}

// A peer replacement resumes the same logical session. Repeat only the
// confirmed values. Tools and knowledge are validated against each other.
function recoveryUpdates(session) {
  const full = {type: 'session.update', session};
  if (controlFits(full)) return [full];
  const {tools, knowledge, ...settings} = session;
  const updates = [settings, {tools, knowledge}].map(session => ({type: 'session.update', session}));
  for (const update of updates) checkControlSize(update);
  return updates;
}

function networkFailure(err) {
  return err instanceof TypeError || err?.name === 'NetworkError';
}

function requiresRestart(err) {
  return err.status === 403 || ['permission_revoked', 'insufficient_drain_budget', 'resume_window_expired',
    'session_owner_lost', 'microphone_unavailable'].includes(err.code);
}

function grantRateLimited(err) {
  return err.status === 429 || err.code === 'rtc_grant_rate_limited';
}

function gatewayUnavailable(err) {
  return [502, 503, 504].includes(err.status) && !requiresRestart(err);
}

function exchange(link, request, expected, timeout = 10000, signal) {
  return new Promise((resolve, reject) => {
    const finish = (err, value) => {
      clearTimeout(timer);
      signal?.removeEventListener('abort', cancel);
      link.offEvent(listener);
      if (err) reject(err); else resolve(value);
    };
    const listener = (ev) => {
      if (ev.kind === 'dead') finish(new Error('RTC connection closed'));
      // Close has its own terminal event. Uncorrelated errors may belong to
      // earlier commands on this ordered channel while a receipt is in flight.
      else if ((ev.action === 'error' && expected !== 'session.closed') || (ev.action === expected && ev.data?.error)) {
        const detail = ev.data?.error;
        const err = new Error(detail?.message || (typeof detail === 'string' && detail) || 'RTC request rejected');
        if (detail?.code) err.code = detail.code;
        else if (detail === 'invalid_public_request' || detail === 'rtc_control_busy') err.code = detail;
        finish(err);
      }
      else if (ev.action === expected) finish(null, ev.data);
    };
    const cancel = () => finish(signal.reason);
    const timer = setTimeout(() => finish(new Error('RTC reply timed out')), timeout);
    if (signal?.aborted) { cancel(); return; }
    signal?.addEventListener('abort', cancel, { once: true });
    link.onEvent(listener);
    if (request && !link.control(request)) finish(new Error('RTC control unavailable'));
  });
}

// The caller supplies an AudioContext and a microphone stream captured after
// user consent. This call owns that stream until hangup. Reconnect retains the
// same instance, swaps its PC, and reapplies session configuration.
export class PublicRTCCall {
  constructor(baseURL, { stream, audioContext, destination, outputMuted = false, session = {}, getResumeGrant, onEvent, onState }) {
    this.base = baseURL;
    this.stream = stream;
    this.audio = audioContext;
    this.destination = destination || audioContext.destination;
    this.outputMuted = Boolean(outputMuted);
    this.session = session;
    this.getResumeGrant = getResumeGrant;
    this.onEvent = onEvent;
    this.onState = onState;
    this.closed = false;
    this.recoveryControls = new Set();
  }

  setOutputMuted(muted) {
    this.outputMuted = Boolean(muted);
    this.link?.playback?.setOutputMuted(this.outputMuted);
  }

  // A true result only means the current DataChannel accepted the message.
  // Business results arrive via onEvent. Never replay commands across PCs.
  sendEvent(event) {
    if (!isObject(event)) throw new TypeError('Expected an RTC event object');
    const msg = snapshot(event);
    const action = msg?.action ?? msg?.type;
    if (!isObject(msg) || typeof action !== 'string' || !action.trim() ||
        ('type' in msg && msg.type !== action) || ('action' in msg && msg.action !== action)) {
      throw new TypeError('Expected a single RTC event name in action or type');
    }
    if (action === 'attach_session' || action === 'session.close' ||
        action.startsWith('rtc.') || action.startsWith('playback.')) {
      throw new TypeError('The SDK manages attachment, hangup and playback. Use hangup() to end a call.');
    }
    if (action === 'session.update' && 'event_id' in msg) {
      throw new TypeError('session.update does not accept event_id');
    }
    const patch = action === 'session.update' ? sessionConfig(msg.session) : null;
    const link = this.link;
    if (!this.attached || this.closed || this.ending || !link || link.dead || link.closing ||
        link.pc.iceConnectionState === 'disconnected') return false;
    // session.updated has no request ID. Allow one outstanding update per PC.
    if (patch && this.pendingSession) return false;
    checkControlSize(msg);
    if (patch) recoveryUpdates({...this.session, ...patch});
    if (!link.control(msg)) return false;
    if (patch) this.pendingSession = patch;
    if (action === 'session.instructions.append') {
      // The owner retains the actual text across rebind. An append may have
      // committed even if its ACK was lost. Neither this snapshot nor an
      // earlier pending update can safely replace it on recovery.
      delete this.session.instructions;
      if (this.pendingSession) delete this.pendingSession.instructions;
    }
    return true;
  }

  notify(observer, ...args) {
    try {
      observer?.call(this, ...args);
    } catch (error) {
      // Surface application errors without interrupting transport cleanup.
      if (typeof globalThis.reportError === 'function') globalThis.reportError(error);
      else queueMicrotask(() => { throw error; });
    }
  }

  static async connect(baseURL, grant, options) {
    const call = new PublicRTCCall(baseURL, options);
    const opening = new AbortController();
    const cancel = () => opening.abort(options.signal.reason);
    let timer;
    const timeSetup = (enabled) => {
      clearTimeout(timer);
      if (enabled) timer = setTimeout(() => {
        opening.abort(Object.assign(new Error('rtc_connect_timeout'), { code: 'rtc_connect_timeout' }));
      }, 30000);
    };
    timeSetup(true);
    let onAbort;
    options.signal?.addEventListener('abort', cancel, { once: true });
    try {
      if (options.signal?.aborted) cancel();
      opening.signal.throwIfAborted();
      call.attachOptions = attachOptions(options);
      call.session = sessionConfig(snapshot(call.session));
      checkControlSize({type: 'session.update', session: call.session});
      const aborted = new Promise((_, reject) => {
        onAbort = () => reject(opening.signal.reason);
        opening.signal.addEventListener('abort', onAbort, { once: true });
      });
      await Promise.race([call.open(grant, opening, false, timeSetup), aborted]);
      return call;
    } catch (err) {
      opening.abort(err);
      call.endLocal(call.link?.closing || err);
      call.closePrepared().catch(() => {});
      throw err;
    } finally {
      clearTimeout(timer);
      if (onAbort) opening.signal.removeEventListener('abort', onAbort);
      options.signal?.removeEventListener('abort', cancel);
    }
  }

  endLocal(reason) {
    if (this.closed) return;
    this.closed = true;
    // A transport loss between session.closing and its receipt ends capture
    // locally. A later hangup still needs to confirm the logical close.
    this.closeUnconfirmed = Boolean(this.credential && !this.serverClosed);
    this.stopMedia(reason);
    this.link?.close();
    this.notify(this.onState, 'ended', reason);
  }

  // Stop capture and recovery independently of the main receipt channel.
  stopMedia(reason) {
    if (this.mediaStopped) return;
    this.mediaStopped = true;
    this.attached = false;
    clearTimeout(this.idleRecoveryTimer);
    this.unwatchMicrophone?.();
    this.unwatchMicrophone = null;
    this.microphone = null;
    this.stream.getTracks().forEach(track => track.stop());
    this.link?.playback?.close();
    this.opening?.abort(new DOMException(reason?.reason || 'Call ended', 'AbortError'));
  }

  async closeHTTP(deadline) {
    const abort = new AbortController();
    let timer;
    const timeout = new Promise((_, reject) => {
      timer = setTimeout(() => {
        abort.abort();
        reject(new Error('RTC close timed out'));
      }, Math.max(0, deadline - performance.now()));
    });
    try {
      const path = 'sessions/' + encodeURIComponent(this.sessionId) + '/close';
      let credential = this.credential;
      const rejected = new Set();
      let networkBackoff = 250;
      for (;;) {
        try {
          const result = await Promise.race([post(this.base, path, credential, {}, { signal: abort.signal }), timeout]);
          if (result.state !== "closed") throw new Error("RTC close was not confirmed");
          this.serverClosed = true;
          return result;
        } catch (err) {
          if (abort.signal.aborted) throw err;
          if (['stale_control_credential', 'invalid_control_credential'].includes(err.code)) {
            rejected.add(credential);
            // A previous lost Answer may still own the session while the next
            // recovery Offer is pending. Each candidate belongs to this call.
            credential = [this.credential, ...this.recoveryControls].findLast(token => !rejected.has(token));
            if (credential) continue;
            throw err;
          }
          // Fetch can lose either the request or its response. Repeating this
          // credential's idempotent close confirms both with the same budget.
          const networkError = networkFailure(err);
          if (!networkError && !err.retryable && !gatewayUnavailable(err)) throw err;
          const wait = networkError ? networkBackoff : err.retryAfterMS;
          if (performance.now() + wait >= deadline) throw err;
          if (networkError) networkBackoff = Math.min(networkBackoff * 2, 1000);
          await Promise.race([sleep(wait), timeout]);
          abort.signal.throwIfAborted();
        }
      }
    } finally {
      clearTimeout(timer);
    }
  }

  closePrepared() {
    if (!this.credential || this.serverClosed || performance.now() >= this.closeDeadline) return Promise.resolve();
    if (!this.closeRequest || this.closeToken !== this.credential) {
      this.closeToken = this.credential;
      const pending = this.closeHTTP(this.closeDeadline ?? performance.now() + 5000);
      this.closeRequest = pending;
      pending.catch(() => { if (this.closeRequest === pending) this.closeRequest = null; });
    }
    return this.closeRequest;
  }

  async open(grant, abort, recovery = null, timeSetup) {
    if (grant.protocol?.version !== version || grant.protocol?.audio !== 'rtp-opus' ||
        grant.rtc_configuration?.iceTransportPolicy !== 'relay' || !grant.connect_credential)
      throw new Error('Unsupported RTC grant');
    this.opening = abort;
    if (recovery && grant.pending_control_credential) {
      this.recoveryControls.add(grant.pending_control_credential);
    }
    const key = crypto.randomUUID();
    const original = this.sessionId;
    let answer;
    const link = await WebRTCLink.warm(this.base, grant.connect_credential, {
      downlink: 'rtp', closingGraceMS: 5000, metrics: false, rtcConfiguration: grant.rtc_configuration, signal: abort.signal,
      gatherTimeoutMS: 10000, openTimeoutMS: 20000,
      signalOffer: async (sdp) => {
        if (!/^a=candidate:.*\btyp relay\b/m.test(sdp)) throw new Error('relay_unavailable');
        const body = { type: 'offer', sdp, protocol_version: version };
        let upstreamFailures = 0;
        for (let i = 0; ; ++i) {
          try {
            answer = await post(this.base, 'offers', grant.connect_credential, body, { key, signal: abort.signal });
            break;
          }
          catch (err) {
            // A refusal is final even if an intermediary adds Retry-After.
            if (requiresRestart(err)) throw err;
            // The owner discarded this PC. A recovery needs a fresh grant,
            // even when the terminal refusal carries an HTTP 5xx status.
            if (err.code === 'rtc_offer_failed' || err.code === 'rtc_connection_ended') throw err;
            // Both pending states refer to this exact Offer. The original
            // dial deadline still bounds every Retry-After wait.
            if (abort.signal.aborted || (!recovery && i >= 3 && !pendingOfferCodes.includes(err.code)) ||
                (err.status && !err.retryable && !gatewayUnavailable(err))) throw err;
            // Older gateways cached an admission 502 even after releasing
            // the recovery action. Only the grant issuer can confirm a new
            // operation. Otherwise keep this PC, idempotency key and SDP.
            upstreamFailures = err.status === 502 && err.upstreamError && !err.retryable ? upstreamFailures + 1 : 0;
            if (recovery && upstreamFailures === 2 && !recovery.rechecked) {
              recovery.rechecked = true;
              const requestedAt = performance.now();
              const next = await this.requestResumeGrant(abort.signal).catch(failure => {
                if (!failure.retryable || requiresRestart(failure)) throw failure;
              });
              abort.signal.throwIfAborted();
              if (next?.connect_credential && next.connect_credential !== grant.connect_credential) {
                recovery.replacement = {grant: next, requestedAt};
                throw err;
              }
            }
            const wait = err.retryAfterMS || Math.min(2000,500*(i+1));
            if (recovery && performance.now()+wait >= this.resumeDeadline) throw this.windowExpired(err);
            await sleep(wait, abort.signal);
            abort.signal.throwIfAborted();
          }
        }
        if (!answer.session_id || !answer.control_credential || answer.type !== 'answer' ||
            (original && original !== answer.session_id)) throw new Error('Unexpected RTC binding');
        // A committed Answer can arrive after cancellation. Retain its credential
        // exclusively for cleanup; an aborted dial must never apply the SDP.
        if (recovery && abort.signal.aborted && !this.closed) throw abort.signal.reason;
        this.sessionId = answer.session_id;
        this.credential = answer.control_credential;
        if (abort.signal.aborted) {
          if (this.closed) await this.closePrepared();
          throw abort.signal.reason;
        }
        this.finalReceipt = undefined; // A new Answer starts a separate physical connection.
        timeSetup?.(false); // The transport now owns the channel-open deadline.
        this.recoveryControls.clear();
        this.maxConnectionSeconds = answer.max_connection_seconds;
        return { type: answer.type, sdp: answer.sdp };
      },
    });
    if (this.closed || abort.signal.aborted) { link.close(); throw new Error('Call ended'); }
    // Bound initial attach/configuration and device binding even if the
    // browser's replaceTrack promise never settles. Recovery has its own deadline.
    timeSetup?.(true);
    this.link = link;
    this.pendingSession = null;
    link.enableAudioTiming({ muteAck: true });
    link.onEvent((event) => {
      if (this.link !== link) return;
      const closing = event.action === 'session.closing', receipt = event.action === 'session.closed';
      if (this.closed && !(this.closeDeadline && (closing || receipt))) return;
      if (this.pendingSession && event.action === 'session.updated') {
        // Unspecified top-level fields survive an update. Commit before the
        // callback, which may itself update or reconnect synchronously.
        if (event.data && !event.data.error) this.session = {...this.session, ...this.pendingSession};
        this.pendingSession = null;
      }
      // Generic errors can belong to another command even without a client_event_id.
      if (closing || event.kind === 'dead') this.pendingSession = null;
      if (closing && event.data?.reconnect === false) {
        // WebRTCLink already armed the five-second receipt deadline. A
        // cancelled resume must not tear down this link while we wait.
        this.ending = true;
        this.closeDeadline ??= performance.now() + 5000;
        this.stopMedia(event.data);
      }
      // Cache before onEvent: the observer may synchronously hang up.
      // A superseded connection can have usage while the session lives on.
      if (receipt && event.data && !event.data.error) this.finalReceipt = event.data;
      if (this.ending && this.finalReceipt) {
        this.serverClosed = true;
        this.closeUnconfirmed = false;
      }
      this.notify(this.onEvent, event);
      if (this.closed || this.link !== link) return;
      if (this.ending && this.finalReceipt) {
        this.endLocal(link.closing);
        return;
      }
      if (event.kind === 'dead') {
        if (this.ending) {
          this.endLocal(event);
        } else if (this.attached && this.getResumeGrant && !this.recovering) {
          this.resume().catch(() => {}); // resume reports disconnected on failure.
        } else if (this.attached && !this.recovering) {
          this.awaitManualRecovery(event);
        } else if (!this.recovering) {
          this.notify(this.onState, 'disconnected', event);
        }
      }
    });
    link.pc.addEventListener('iceconnectionstatechange', () => {
      if (this.link !== link || this.closed || link.dead || link.closing) return;
      const state = link.pc.iceConnectionState;
      if (state === 'disconnected') this.notify(this.onState, 'recovering');
      if (this.attached && (state === 'connected' || state === 'completed')) this.notify(this.onState, 'active');
    });
    const microphone = this.stream.getAudioTracks()[0];
    if (microphone?.readyState !== 'live') throw microphoneUnavailable();
    const attached = await exchange(link, { type: 'attach_session', session_id: this.sessionId, ...this.attachOptions }, 'session_attached', 10000, abort.signal);
    if (attached.session_id !== this.sessionId) throw new Error('RTC attach mismatch');
    if (Number.isSafeInteger(attached.max_connection_seconds)) this.maxConnectionSeconds = attached.max_connection_seconds;
    abort.signal.throwIfAborted();
    const checkLink = () => {
      abort.signal.throwIfAborted();
      if (this.link !== link || this.closed || this.ending || link.dead || link.closing) {
        throw new Error(link.closing?.reason || 'RTC connection closed');
      }
    };
    let updated;
    for (const request of recoveryUpdates(this.session)) {
      checkLink();
      updated = await exchange(link, request, 'session.updated', 10000, abort.signal);
    }
    const confirmedAt = performance.now();
    checkLink();
    link.setPlaybackDestination(this.audio, this.destination, { scoped: true, outputMuted: this.outputMuted });
    const microphoneReady = await link.setAudioStream(this.stream);
    checkLink();
    if (!microphoneReady || microphone.readyState !== 'live') throw microphoneUnavailable();
    // The owner's fresh configuration acknowledgement accounts for uplink, PG
    // and queued attach delivery. One-way latency cannot be inferred from RTT.
    if (Number.isFinite(updated?.remaining_connection_ms)) {
      const remaining = updated.remaining_connection_ms - (performance.now() - confirmedAt);
      if (remaining <= 0) {
        throw Object.assign(new Error('insufficient_drain_budget'), { code: 'insufficient_drain_budget' });
      }
      this.maxConnectionSeconds = Math.min(this.maxConnectionSeconds, Math.floor(remaining / 1000));
    }
    // Capture belongs to the logical call, including time spent without a PC
    // while waiting for a grant. Release removes the listener before stop().
    if (this.microphone !== microphone) {
      this.unwatchMicrophone?.();
      this.microphone = microphone;
      const sourceEnded = () => {
        if (this.closed || this.ending) return;
        const reason = microphoneUnavailable();
        this.opening?.abort(reason);
        void this.stopForRestart(reason);
      };
      microphone.addEventListener('ended', sourceEnded, { once: true });
      this.unwatchMicrophone = () => microphone.removeEventListener('ended', sourceEnded);
    }
    this.attached = true;
    this.notify(this.onState, 'active');
  }

  async requestResumeGrant(signal) {
    signal.throwIfAborted();
    if (this.closed || this.ending || this.serverClosed) throw new DOMException('Call ended', 'AbortError');
    try {
      const value = await this.getResumeGrant({sessionId: this.sessionId, controlCredential: this.credential, signal});
      return value instanceof Response ? await readResponse(value) : value;
    } catch (err) {
      if (requiresRestart(err) || (!networkFailure(err) && !gatewayUnavailable(err))) throw err;
      throw Object.assign(new Error('RTC resume grant unavailable', {cause: err}), {
        retryable: true, retryAfterMS: err.retryAfterMS || 1000,
      });
    }
  }

  async resume() {
    if (this.restartRequired) throw this.restartRequired;
    if (this.closed || this.ending || this.serverClosed || this.recovering) throw new Error('Call cannot resume');
    if (!this.getResumeGrant) throw new Error('A server-side resume grant callback is required');
    clearTimeout(this.idleRecoveryTimer);
    this.recovering = true;
    const old = this.link;
    const healthy = () => old && this.link === old && !this.ending && !old.dead && !old.closing && old.channel.readyState === 'open' &&
      ['connected', 'completed'].includes(old.pc.iceConnectionState);
    const releaseOld = () => {
      if (!old || this.link !== old) return;
      this.link = null;
      old.close();
    };
    // Manual recovery may be rejected before the gateway retires this PC.
    // A dead transport, on the other hand, must be released immediately.
    if (!this.attached || this.resumeDeadline != null || !healthy()) releaseOld();
    this.attached = false;
    this.resumeDeadline ??= performance.now() + 60000;
    const abort = new AbortController();
    const recovery = {rechecked: false, replacement: null};
    this.opening = abort;
    let onAbort;
    let timer, lastError;
    // A timeout while requesting a manual switch says nothing about the
    // lifetime of a still-live original call. A server refusal is definitive.
    const timeoutReason = () => healthy()
      ? lastError ?? new DOMException('RTC resume grant timed out', 'TimeoutError')
      : this.windowExpired(lastError);
    const armDeadline = () => {
      clearTimeout(timer);
      timer = setTimeout(() => abort.abort(timeoutReason()), Math.max(0, this.resumeDeadline - performance.now()));
    };
    armDeadline();
    try {
      // The observer can synchronously hang up before a grant is requested.
      this.notify(this.onState, 'recovering');
      abort.signal.throwIfAborted();
      if (this.closed) throw new Error('Call ended');
      const expired = new Promise((_, reject) => {
        onAbort = () => reject(abort.signal.reason);
        abort.signal.addEventListener('abort', onAbort, { once: true });
      });
      for (;;) {
        abort.signal.throwIfAborted();
        if (performance.now() >= this.resumeDeadline) throw timeoutReason();
        try {
          if (this.microphone?.readyState === 'ended') throw microphoneUnavailable();
          const requestedAt = recovery.replacement?.requestedAt ?? performance.now();
          const grant = recovery.replacement?.grant ?? await Promise.race([this.requestResumeGrant(abort.signal), expired]);
          recovery.replacement = null;
          abort.signal.throwIfAborted();
          if (this.ending || this.closed) throw new Error('Call ended');
          releaseOld();
          if (grant.expires_in > 0) {
            this.resumeDeadline = Math.min(this.resumeDeadline, requestedAt + grant.expires_in * 1000);
            armDeadline();
          }
          if (performance.now() >= this.resumeDeadline) throw this.windowExpired(lastError);
          abort.signal.throwIfAborted();
          if (this.microphone?.readyState === 'ended') throw microphoneUnavailable();
          await Promise.race([this.open(grant, abort, recovery), expired]);
          this.resumeDeadline = undefined;
          return;
        } catch (err) {
          const failed = this.link;
          if (this.closed || this.ending || this.serverClosed) throw abort.signal.reason ?? err;
          if (!healthy()) {
            this.link = null;
            failed?.close();
          }
          abort.signal.throwIfAborted();
          if (recovery.replacement) continue;
          lastError = err;
          if (requiresRestart(err) || (healthy() && grantRateLimited(err))) throw err;
          if (!err.retryable && !['rtc_connection_ended', 'rtc_offer_failed', 'connect_credential_expired'].includes(err.code)) throw err;
          const wait = err.retryAfterMS || 1000;
          if (performance.now() + wait >= this.resumeDeadline) throw timeoutReason();
          await sleep(wait, abort.signal);
        }
      }
    } catch (err) {
      if (!this.closed && !this.ending && !this.serverClosed && !this.attached) {
        if (requiresRestart(err)) {
          releaseOld();
          await this.stopForRestart(err);
        } else if (healthy() && (err.retryable || grantRateLimited(err) || err.name === 'TimeoutError')) {
          this.resumeDeadline = undefined;
          this.attached = true;
          this.notify(this.onState, 'active');
        } else {
          releaseOld();
          this.awaitManualRecovery(err);
        }
      }
      throw err;
    } finally {
      clearTimeout(timer);
      if (onAbort) abort.signal.removeEventListener('abort', onAbort);
      this.recovering = false;
    }
  }

  awaitManualRecovery(reason) {
    // Closing the last PC or retrying manually must not extend capture.
    this.attached = false;
    this.resumeDeadline ??= performance.now() + 60000;
    clearTimeout(this.idleRecoveryTimer);
    this.idleRecoveryTimer = setTimeout(() => this.stopForRestart(this.windowExpired(reason)),
      Math.max(0, this.resumeDeadline - performance.now()));
    this.notify(this.onState, 'disconnected', reason);
  }

  stopForRestart(reason) {
    reason.restartRequired = true;
    this.restartRequired = reason;
    const closing = this.hangup();
    this.notify(this.onState, 'disconnected', reason);
    // A separate HTTPS failure must not replace the reason recovery ended.
    return closing.catch(() => {});
  }

  windowExpired(cause) {
    return Object.assign(new Error('resume_window_expired', { cause }), { code: 'resume_window_expired' });
  }

  hangup() {
    return this.hangingUp ??= this.finishHangup().finally(() => { this.hangingUp = null; });
  }

  async confirmClose(request) {
    let cause;
    try { await request; } catch (err) { cause = err; }
    this.closeUnconfirmed = !this.serverClosed;
    if (this.closeUnconfirmed) {
      throw Object.assign(new Error('RTC session close was not confirmed', {cause}), {code:'session_close_unconfirmed'});
    }
  }

  async finishHangup() {
    if (this.closed) {
      if (this.closeUnconfirmed && !this.serverClosed) {
        this.closeDeadline = performance.now() + 5000;
        await this.confirmClose(this.closePrepared());
      }
      return this.finalReceipt;
    }
    if (this.ending && this.finalReceipt) {
      this.endLocal(this.link?.closing);
      return this.finalReceipt;
    }
    this.closed = true;
    this.stopMedia();
    const deadline = this.closeDeadline ??= performance.now() + 5000;
    const link = this.link;
    let hedgeTimer, httpClose;
    const sendClose = () => {
      if (this.credential) httpClose ??= this.closePrepared();
      return httpClose;
    };
    try {
      if (!this.finalReceipt && link && !link.dead) {
        // Leave two seconds for an idempotent HTTP close, while keeping the
        // DataChannel open for a late usage receipt until the original deadline.
        hedgeTimer = setTimeout(() => sendClose()?.catch(() => {}), Math.max(0, deadline - performance.now() - 2000));
        try {
          // The owner has already stopped a terminal call. Only listen for
          // its receipt, even if the channel no longer accepts writes.
          this.finalReceipt = await exchange(link, this.ending ? null : { type: 'session.close' }, 'session.closed',
            Math.max(0, deadline - performance.now()));
        } catch { /* Also send HTTP immediately if the transport failed early. */ }
      }
      // A superseded PC can emit its own receipt while its session is
      // still resumable. Explicit hangup must also revoke that session.
      // Only a non-resumable closing + its receipt, or HTTP, proves closure.
      this.closeUnconfirmed = Boolean(this.credential && !this.serverClosed);
      if (this.closeUnconfirmed) await this.confirmClose(sendClose());
      return this.finalReceipt;
    } finally {
      clearTimeout(hedgeTimer);
      link?.close();
      this.notify(this.onState, 'ended', this.restartRequired);
    }
  }
}
