// Omi phone and tablet client. One WebSocket: mic audio up, reply audio and events down.
// The phone is a thin client: all work runs on the PC, which keeps going while the phone
// is away. A passkey unlocks the socket; a resume token (kept in memory only) skips the
// fingerprint on a quick reconnect. Wire format: see omi/protocol.py.

const $ = (id) => document.getElementById(id);
const app = document.querySelector(".app");
const els = {
  state: $("state-text"), name: $("name"), log: $("log"), list: $("transcript"),
  confirm: $("confirm"), question: $("confirm-q"), detail: $("confirm-detail"),
  yes: $("yes"), no: $("no"), talk: $("talk"), stop: $("stop"), form: $("compose"), text: $("text"),
  voice: $("voice"), voiceMode: document.querySelector(".voice-mode"), lockNow: $("lock-now"),
  banner: $("banner"), lock: $("lock"), unlock: $("unlock"), pairStart: $("pair-start"),
  pairForm: $("pair-form"), pairCode: $("pair-code"), pairSend: $("pair-send"), lockMsg: $("lock-msg"),
};
const LABELS = {
  idle: "Ready", listening: "Listening", thinking: "Thinking", speaking: "Speaking",
  acting: "Working", confirming: "Yes or no?", offline: "Offline", connecting: "Connecting",
};
const VOICE_OFF = {
  quiet: "Voice off after 2 minutes of quiet", busy: "Voice is on another phone",
  error: "Voice stopped", disconnected: "Voice off",
};
const TAP_MS = 300; // a press shorter than this toggles listening on until the next tap
const MIC_IDLE_MS = 120000; // close the microphone after this long unused
const HEADER = 8; // reply audio header: uint32 sample rate, uint32 turn number
const CHALLENGE_MS = 100000; // the server's challenges last 2 minutes; fetch a new one before that
const SEEN_MAX = 2000; // event numbers remembered for de-duplication
const PASSKEY_MS = 60000;

let ws = null;
let online = false;
let retry = 0;
let confirmId = null;
let focusBeforeConfirm = null;

// --- auth state ----------------------------------------------------------------------

let unlocked = false; // this connection is past the lock (server side)
let token = null; // resume token: JS memory only, never stored
let lockAfterMs = 300000;
let auth = null; // latest {"event":"auth"} on this connection
let authAt = 0;
let resumePending = false;
let relock = false; // locked while a resume was in flight: ignore its "unlocked"
let ceremony = null; // AbortController of a passkey prompt in flight
let autoTried = false; // the automatic unlock runs once per load or return to the page
let pairStage = null; // null | "requested" | "code" | "creating"
let quietReconnect = false; // reconnecting only to get a fresh challenge
let refreshTimer = 0;
let hiddenAt = 0;

// --- catch-up state --------------------------------------------------------------------

let lastN = 0; // newest event number seen
const seen = new Set();
let syncing = false;
let pending = []; // numbered events held until "synced", then shown in order
let wasAway = false; // the socket dropped or locked since the last sync

// --- base64url --------------------------------------------------------------------------

function b64e(buf) {
  const bytes = ArrayBuffer.isView(buf) ? new Uint8Array(buf.buffer, buf.byteOffset, buf.byteLength) : new Uint8Array(buf);
  let bin = "";
  for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
  return btoa(bin).replaceAll("+", "-").replaceAll("/", "_").replace(/=+$/, "");
}

function b64d(text) {
  const s = String(text).replaceAll("-", "+").replaceAll("_", "/");
  const bin = atob(s + "===".slice((s.length + 3) % 4));
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

// --- state and transcript ---------------------------------------------------------

function setState(state) {
  app.dataset.state = state;
  els.state.textContent = LABELS[state] || state;
  if (state !== "confirming") hideConfirm();
}

function addLine(kind, text) {
  if (!text) return;
  const li = document.createElement("li");
  li.className = kind;
  const who = { user: "You: ", assistant: `${els.name.textContent}: ` }[kind];
  if (who) { // alignment and colour show the speaker; screen readers hear it
    const span = document.createElement("span");
    span.className = "sr-only";
    span.textContent = who;
    li.append(span);
  }
  li.append(text);
  appendItem(li);
}

function addDivider() {
  const li = document.createElement("li");
  li.className = "divider";
  const span = document.createElement("span");
  span.textContent = "While you were away";
  li.append(span);
  appendItem(li);
}

function appendItem(li) {
  els.list.append(li);
  while (els.list.children.length > 200) els.list.firstElementChild.remove();
  els.log.scrollTop = els.log.scrollHeight;
}

function showConfirm(c) {
  if (els.confirm.hidden && document.activeElement instanceof HTMLElement) {
    focusBeforeConfirm = document.activeElement;
  }
  confirmId = c.id;
  els.question.textContent = c.question;
  els.detail.textContent = c.detail || "";
  els.detail.hidden = !c.detail;
  els.confirm.hidden = false;
  els.no.focus();
}

function hideConfirm() {
  const wasOpen = !els.confirm.hidden;
  confirmId = null;
  els.confirm.hidden = true;
  if (wasOpen && focusBeforeConfirm && focusBeforeConfirm.isConnected) {
    focusBeforeConfirm.focus();
  }
  focusBeforeConfirm = null;
}

function syncControls() {
  const ready = online && unlocked;
  els.talk.disabled = !ready || voice !== null;
  els.voice.disabled = !ready;
  els.unlock.disabled = !online || !auth || ceremony !== null || pairStage === "requested";
  els.pairStart.disabled = els.unlock.disabled;
  els.pairSend.disabled = !online || pairStage !== "code";
}

function setBanner(text) {
  if (els.banner.textContent !== text) els.banner.textContent = text;
}

// --- lock screen ----------------------------------------------------------------------

function lockMessage(text) {
  els.lockMsg.textContent = text || "";
}

function showLock() {
  const hadFocus = app.contains(document.activeElement);
  hideConfirm();
  app.hidden = true;
  els.lock.hidden = false;
  renderLock();
  if (hadFocus) (els.pairForm.hidden ? els.unlock : els.pairCode).focus();
}

function showApp() {
  const hadFocus = els.lock.contains(document.activeElement);
  els.lock.hidden = true;
  app.hidden = false;
  lockMessage("");
  els.lockNow.hidden = !auth; // no lock without passkeys (web.passkey = false)
  if (hadFocus) els.log.focus({ preventScroll: true });
  els.log.scrollTop = els.log.scrollHeight;
}

function renderLock() {
  const pairing = pairStage === "code" || pairStage === "creating";
  const firstRun = Boolean(auth) && auth.need === "pair";
  els.pairForm.hidden = !pairing;
  els.unlock.hidden = pairing;
  els.unlock.textContent = firstRun ? "Pair this phone" : "Unlock";
  els.pairStart.hidden = pairing || firstRun;
  syncControls();
}

function onAuth(ev) {
  if (unlocked) leaveUnlocked(); // the PC locked this phone (unlock ran out, or it was removed)
  auth = ev;
  authAt = Date.now();
  unlocked = false;
  if (ev.error) relock = false; // the resume failed, so no "unlocked" is coming
  clearTimeout(refreshTimer);
  refreshTimer = setTimeout(refreshChallenge, CHALLENGE_MS);
  if (resumePending) {
    if (!ev.error) { syncControls(); return; } // the greeting; the answer to resume follows
    resumePending = false;
    token = null;
    ev = { ...ev, error: "" }; // an expired token is not worth a message
  }
  if (pairStage === "requested" || pairStage === "creating") pairStage = null;
  showLock();
  if (ev.error) lockMessage(capital(ev.error));
  if (pairStage === "code") els.pairCode.select();
  maybeAutoUnlock();
}

function capital(text) {
  return text ? text[0].toUpperCase() + text.slice(1) : "";
}

function maybeAutoUnlock() {
  if (autoTried || !auth || auth.need !== "unlock" || pairStage || ceremony) return;
  if (document.visibilityState !== "visible" || !window.PublicKeyCredential) return;
  autoTried = true;
  unlock(false);
}

// A challenge lasts two minutes. While the lock screen waits, quietly reconnect for a
// fresh one so the Unlock button always works on the first tap.
function refreshChallenge() {
  clearTimeout(refreshTimer);
  if (unlocked || !ws || ceremony || pairStage || resumePending) return;
  if (auth && auth.need === "pair") return; // pairing gets its own challenge
  if (document.visibilityState !== "visible") return; // checked again when the page returns
  quietReconnect = true;
  ws.close();
}

function passkeyError(err, fallback) {
  switch (err && err.name) {
    case "NotAllowedError": return "Cancelled";
    case "AbortError": return "";
    case "InvalidStateError": return "This phone is already paired";
    case "SecurityError": return "Passkeys don't work at this address";
    default: return fallback;
  }
}

async function unlock(byUser) {
  if (!auth || !online || ceremony) return;
  if (!window.PublicKeyCredential) { lockMessage("This browser can't use passkeys"); return; }
  if (Date.now() - authAt > CHALLENGE_MS) { autoTried = false; refreshChallenge(); return; }
  const issued = auth;
  const sock = ws;
  ceremony = new AbortController();
  lockMessage("");
  syncControls();
  try {
    const cred = await navigator.credentials.get({
      publicKey: {
        challenge: b64d(issued.challenge),
        rpId: issued.rp_id,
        allowCredentials: (issued.credentials || []).map((id) => ({ type: "public-key", id: b64d(id) })),
        userVerification: "required",
        timeout: PASSKEY_MS,
      },
      signal: ceremony.signal,
    });
    if (sock !== ws || issued !== auth) return; // reconnected meanwhile: that challenge is gone
    const r = cred.response;
    send({
      cmd: "unlock", id: b64e(cred.rawId), client_data: b64e(r.clientDataJSON),
      auth_data: b64e(r.authenticatorData), signature: b64e(r.signature),
    });
  } catch (err) {
    if (byUser) lockMessage(passkeyError(err, "Couldn't unlock"));
  } finally {
    ceremony = null;
    syncControls();
  }
}

function requestPair() {
  if (!online || pairStage === "requested") return;
  pairStage = "requested";
  lockMessage("");
  els.pairCode.value = "";
  send({ cmd: "pair_request" });
  renderLock();
}

async function register(ev) {
  if (!window.PublicKeyCredential) { pairStage = null; renderLock(); lockMessage("This browser can't use passkeys"); return; }
  pairStage = "creating";
  renderLock();
  const sock = ws;
  ceremony = new AbortController();
  syncControls();
  try {
    const cred = await navigator.credentials.create({
      publicKey: {
        rp: { id: ev.rp_id, name: "Omi" },
        user: { id: b64d(ev.user_id), name: ev.user_name, displayName: ev.user_name },
        challenge: b64d(ev.challenge),
        pubKeyCredParams: [{ type: "public-key", alg: -7 }, { type: "public-key", alg: -257 }],
        authenticatorSelection: {
          authenticatorAttachment: "platform", residentKey: "preferred", userVerification: "required",
        },
        attestation: "none",
        excludeCredentials: (ev.exclude || []).map((id) => ({ type: "public-key", id: b64d(id) })),
        timeout: PASSKEY_MS,
      },
      signal: ceremony.signal,
    });
    if (sock !== ws) throw new Error("reconnected");
    const r = cred.response;
    send({
      cmd: "register", id: b64e(cred.rawId), client_data: b64e(r.clientDataJSON),
      attestation: b64e(r.attestationObject), name: deviceName(),
    });
  } catch (err) {
    pairStage = null; // the code was used up; pairing starts over
    renderLock();
    lockMessage(passkeyError(err, "Pairing failed") || "Pairing failed");
  } finally {
    ceremony = null;
    syncControls();
  }
}

function deviceName() {
  const hints = navigator.userAgentData;
  if (hints && hints.platform) return `${hints.platform}${hints.mobile ? " phone" : ""}`;
  const m = /iPhone|iPad|Android|Macintosh|Windows|Linux/.exec(navigator.userAgent);
  return m ? m[0] : "";
}

function onUnlocked(ev) {
  resumePending = false;
  if (relock) { relock = false; return; } // the "lock" sent after it answers with auth
  pairStage = null;
  unlocked = true;
  token = ev.token || null;
  if (ev.lock_after_s > 0) lockAfterMs = ev.lock_after_s * 1000;
  clearTimeout(refreshTimer);
  showApp();
  syncControls();
  startSync();
}

function lockNow() {
  if (voice) stopVoice(true);
  if (capturing) { cancelTalk(); send({ cmd: "stop" }); }
  if (ceremony) ceremony.abort();
  autoTried = true; // locking by hand should not bring the fingerprint prompt straight back
  if (resumePending) { relock = true; resumePending = false; }
  leaveUnlocked();
  send({ cmd: "lock" }); // the server answers with a fresh auth event
  showLock();
}

// No longer unlocked: no voice mode, talk or playback, and the token is gone.
function leaveUnlocked() {
  if (voice) stopVoice(false);
  if (capturing) cancelTalk();
  bargeIn();
  token = null;
  if (unlocked) wasAway = true;
  unlocked = false;
  syncing = false;
  pending = [];
}

// --- catch-up ---------------------------------------------------------------------------

function startSync() {
  syncing = true;
  pending = [];
  send({ cmd: "sync", after: lastN });
}

function onSynced(ev) {
  if (!syncing) return;
  syncing = false;
  const items = pending.sort((a, b) => a.n - b.n);
  pending = [];
  if (items.length && syncedOnce && (ev.gap || wasAway)) addDivider();
  for (const item of items) render(item, true);
  // A question that arrived during the sync is still open if Omi is still waiting on it.
  const ask = items.findLast((item) => item.event === "confirm_request");
  if (ask && app.dataset.state === "confirming" && !confirmId) showConfirm(ask);
  wasAway = false;
  syncedOnce = true;
}
// The page has caught up once: later replays come after a drop or a lock, so they get the
// divider. The first one is what happened before the page was opened.
let syncedOnce = false;

// Numbered events are de-duplicated; while a sync runs they wait so replay and live
// events show in order. Returns true when the event was taken care of here.
function numbered(ev) {
  if (typeof ev.n !== "number") return false;
  if (seen.has(ev.n)) return true;
  seen.add(ev.n);
  if (seen.size > SEEN_MAX) {
    for (const n of seen) { seen.delete(n); if (seen.size <= SEEN_MAX / 2) break; }
  }
  lastN = Math.max(lastN, ev.n);
  if (syncing) { pending.push(ev); return true; }
  return false;
}

// --- connection -------------------------------------------------------------------

function connect() {
  if (!quietReconnect) setState("connecting");
  const sock = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
  sock.binaryType = "arraybuffer";
  sock.onopen = () => {
    ws = sock;
    online = true;
    retry = 0;
    quietReconnect = false;
    setBanner("");
    auth = null;
    if (pairStage === "requested" || pairStage === "creating") pairStage = null;
    if (token) {
      resumePending = true;
      send({ cmd: "resume", token });
    }
    syncControls();
  };
  sock.onmessage = (e) => {
    if (sock !== ws) return;
    if (typeof e.data === "string") onEvent(JSON.parse(e.data));
    else if (unlocked) onAudio(e.data);
  };
  sock.onclose = () => {
    if (ws === sock) ws = null;
    const quiet = quietReconnect;
    online = false;
    resumePending = false;
    relock = false;
    if (unlocked) wasAway = true;
    unlocked = false;
    syncing = false;
    pending = [];
    clearTimeout(refreshTimer);
    if (ceremony) ceremony.abort();
    if (voice) stopVoice(false, "disconnected");
    if (capturing) cancelTalk();
    bargeIn();
    syncControls();
    if (quiet) { connect(); return; }
    setState("offline");
    setBanner("Reconnecting. Omi keeps working on the PC.");
    setTimeout(connect, Math.min(10000, 500 * 2 ** retry++));
  };
}

function send(obj) {
  if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(obj));
}

function onEvent(ev) {
  switch (ev.event) {
    case "auth": onAuth(ev); return;
    case "unlocked": onUnlocked(ev); return;
    case "pair":
      if (ev.phase === "code_sent") {
        pairStage = "code";
        renderLock();
        els.pairCode.focus();
      } else if (ev.phase === "register") {
        register(ev);
      }
      return;
    case "error":
      if (!unlocked) {
        if (ev.text === "locked") return; // something sent just before the lock; not news
        if (pairStage === "requested") { pairStage = null; renderLock(); }
        lockMessage(capital(ev.text));
        return;
      }
      if (ev.cmd === "voice_start" && voice) stopVoice(false);
      addLine("note error", ev.text);
      return;
    case "hello":
      if (!unlocked) { // passkeys are off on the PC: no lock
        unlocked = true;
        showApp();
        syncControls();
        startSync();
      }
      if (ev.name) { els.name.textContent = ev.name; document.title = ev.name; }
      setState(ev.state);
      if (ev.confirm) showConfirm(ev.confirm);
      return;
    case "synced": onSynced(ev); return;
  }
  if (!unlocked || numbered(ev)) return;
  render(ev, false);
}

function render(ev, replay) {
  switch (ev.event) {
    case "state":
      // Omi heard us over its own reply: drop the rest of the local playback.
      if (ev.state === "listening" && voice && sources.size) bargeIn();
      setState(ev.state);
      break;
    case "transcript":
      addLine(ev.role === "user" ? "user" : "assistant", ev.text);
      break;
    case "tool":
      if (ev.phase === "start") addLine("note", ev.name.replaceAll("_", " "));
      else if (ev.ok === false) addLine("note error", ev.text);
      break;
    case "confirm_request":
      if (!replay) showConfirm(ev); // a question still open comes with hello
      addLine("note", ev.question);
      break;
    case "progress":
      addLine("note", ev.text);
      break;
    case "voice":
      if (ev.phase === "on") { if (voice) voice.confirmed = true; }
      else if (ev.phase === "off" && voice) {
        stopVoice(false);
        if (VOICE_OFF[ev.reason]) addLine("note", VOICE_OFF[ev.reason]);
      }
      break;
    case "audio":
      if (ev.phase === "stop") { dropSeq = Math.max(dropSeq, ev.seq); if (ev.seq === playSeq) stopPlayback(); }
      else if (ev.phase === "end") { endSeq = ev.seq; maybePlayed(); }
      break;
    case "done":
      if (ev.error) addLine("note error", ev.error);
      break;
  }
}

// --- audio out: reply chunks scheduled back to back -----------------------------------

let ctx = null;
let playHead = 0;
let playSeq = 0; // turn whose audio is playing
let dropSeq = 0; // audio of this turn and older is dropped (barge-in)
let endSeq = 0; // turn whose last chunk has arrived
const sources = new Set();

function audioContext() {
  if (!ctx) ctx = new AudioContext({ latencyHint: "interactive" });
  if (ctx.state === "suspended") ctx.resume();
  return ctx;
}

function onAudio(buf) {
  if (buf.byteLength <= HEADER) return;
  const view = new DataView(buf);
  const rate = view.getUint32(0, true);
  const seq = view.getUint32(4, true);
  if (seq <= dropSeq || !ctx) return;
  const pcm = new Int16Array(buf, HEADER, (buf.byteLength - HEADER) >> 1);
  const samples = new Float32Array(pcm.length);
  for (let i = 0; i < pcm.length; i++) samples[i] = pcm[i] / 32768;
  const audio = ctx.createBuffer(1, samples.length, rate);
  audio.copyToChannel(samples, 0);
  const src = ctx.createBufferSource();
  src.buffer = audio;
  src.connect(ctx.destination);
  const at = Math.max(ctx.currentTime + 0.02, playHead);
  src.start(at);
  playHead = at + audio.duration;
  playSeq = seq;
  sources.add(src);
  src.onended = () => { sources.delete(src); maybePlayed(); };
}

function maybePlayed() {
  if (endSeq && sources.size === 0) {
    send({ cmd: "played", seq: endSeq });
    endSeq = 0;
  }
}

function stopPlayback() {
  for (const src of sources) { try { src.stop(); } catch { /* already stopped */ } }
  sources.clear();
  playHead = 0;
}

function bargeIn() {
  if (playSeq) dropSeq = Math.max(dropSeq, playSeq);
  endSeq = 0;
  stopPlayback();
}

// --- audio in: AudioWorklet at 16 kHz Int16 --------------------------------------------

let mic = null; // {stream, node}
let micReady = null;
let micTimer = 0;
let capturing = false;

async function openMic() {
  const c = audioContext();
  if (!openMic.loaded) { await c.audioWorklet.addModule("/mic-worklet.js"); openMic.loaded = true; }
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
  });
  const node = new AudioWorkletNode(c, "mic-16k", { numberOfOutputs: 1 });
  node.port.onmessage = (e) => {
    if (e.data === "done") send({ cmd: "ptt_stop" });
    else if (unlocked && ws && ws.readyState === WebSocket.OPEN) ws.send(e.data);
  };
  c.createMediaStreamSource(stream).connect(node);
  node.connect(c.destination); // silent; keeps the node pulled by the graph
  mic = { stream, node };
  return mic;
}

function ensureMic() {
  clearTimeout(micTimer);
  if (!micReady) micReady = openMic().catch((err) => { micReady = null; throw err; });
  return micReady;
}

function closeMic() {
  if (!mic) return;
  mic.stream.getTracks().forEach((t) => t.stop());
  mic.node.disconnect();
  mic = null;
  micReady = null;
}

function idleMic() {
  clearTimeout(micTimer);
  micTimer = setTimeout(() => { if (!capturing && !voice) closeMic(); }, MIC_IDLE_MS);
}

async function startTalk() {
  if (!online || !unlocked || capturing || voice) return;
  audioContext();
  bargeIn();
  capturing = true;
  els.talk.setAttribute("aria-pressed", "true");
  send({ cmd: "ptt_start" });
  try {
    const m = await ensureMic();
    if (capturing) m.node.port.postMessage("start");
  } catch (err) {
    capturing = false;
    held = toggled = false;
    els.talk.setAttribute("aria-pressed", "false");
    send({ cmd: "stop" });
    addLine("note error", "Microphone unavailable");
  }
}

async function finishTalk() {
  if (!capturing) return;
  capturing = false;
  els.talk.setAttribute("aria-pressed", "false");
  try {
    const m = await ensureMic();
    m.node.port.postMessage("stop"); // the worklet sends its last samples, then "done"
  } catch {
    send({ cmd: "stop" });
  }
  idleMic();
}

function cancelTalk() {
  capturing = false;
  held = toggled = false;
  els.talk.setAttribute("aria-pressed", "false");
  if (mic) mic.node.port.postMessage("cancel");
  idleMic();
}

// --- voice mode: the mic streams, the PC finds where each turn starts and ends -----------

let voice = null; // {confirmed, wakeLock} while on

function setVoiceUi(on) {
  els.voice.setAttribute("aria-pressed", String(on));
  els.voiceMode.textContent = on ? "On" : "Off";
  app.dataset.voice = on ? "on" : "off";
  syncControls();
}

async function startVoice() {
  if (!online || !unlocked || voice) return;
  if (capturing) { cancelTalk(); send({ cmd: "stop" }); }
  audioContext();
  const v = { confirmed: false, wakeLock: null };
  voice = v;
  setVoiceUi(true);
  try {
    const m = await ensureMic();
    if (voice !== v) return;
    m.node.port.postMessage("stream");
    send({ cmd: "voice_start" });
  } catch {
    if (voice === v) stopVoice(false);
    addLine("note error", "Microphone unavailable");
    return;
  }
  try {
    const lock = await navigator.wakeLock.request("screen");
    if (voice === v) v.wakeLock = lock;
    else lock.release().catch(() => {});
  } catch { /* no wake lock: the screen may sleep, voice mode still works */ }
}

function stopVoice(tellServer, reason) {
  const v = voice;
  if (!v) return;
  voice = null;
  if (tellServer) send({ cmd: "voice_stop" });
  if (mic) mic.node.port.postMessage("cancel");
  if (v.wakeLock) v.wakeLock.release().catch(() => {});
  setVoiceUi(false);
  idleMic();
  if (reason === "disconnected") addLine("note", VOICE_OFF.disconnected);
}

els.voice.addEventListener("click", () => {
  if (voice) stopVoice(true);
  else startVoice();
});

// --- talk button: hold to talk, tap to toggle -------------------------------------------

let held = false;
let toggled = false;
let pressedAt = 0;
let keyDown = false;

function press() {
  if (toggled) { toggled = false; finishTalk(); return; }
  held = true;
  pressedAt = performance.now();
  startTalk();
}

function release() {
  if (!held) return;
  held = false;
  if (!capturing) return;
  if (performance.now() - pressedAt < TAP_MS) toggled = true;
  else finishTalk();
}

els.talk.addEventListener("pointerdown", (e) => {
  if (e.button !== 0) return;
  e.preventDefault();
  els.talk.setPointerCapture(e.pointerId);
  press();
});
els.talk.addEventListener("pointerup", release);
els.talk.addEventListener("pointercancel", release);
els.talk.addEventListener("contextmenu", (e) => e.preventDefault());
els.talk.addEventListener("keydown", (e) => {
  if (e.key !== " " && e.key !== "Enter") return;
  e.preventDefault();
  if (e.repeat || keyDown) return;
  keyDown = true;
  press();
});
els.talk.addEventListener("keyup", (e) => {
  if (e.key !== " " && e.key !== "Enter") return;
  e.preventDefault();
  keyDown = false;
  release();
});
// Assistive tech activates with a click that has no pointer or key behind it: toggle.
els.talk.addEventListener("click", (e) => {
  if (e.detail !== 0 || keyDown) return;
  if (capturing) { toggled = false; finishTalk(); } else { toggled = true; startTalk(); }
});

els.stop.addEventListener("click", () => {
  bargeIn();
  if (capturing) cancelTalk();
  send({ cmd: "stop" });
});

els.yes.addEventListener("click", () => answer(true));
els.no.addEventListener("click", () => answer(false));
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && !els.confirm.hidden) {
    e.preventDefault();
    answer(false);
  }
});
function answer(yes) {
  if (confirmId) send({ cmd: "confirm", answer: yes, id: confirmId });
  hideConfirm();
}

els.form.addEventListener("submit", (e) => {
  e.preventDefault();
  const text = els.text.value.trim();
  if (!text || !online || !unlocked) return;
  audioContext();
  bargeIn();
  send({ cmd: "say", text });
  els.text.value = "";
});

// --- lock screen controls ----------------------------------------------------------------

els.unlock.addEventListener("click", () => {
  if (!auth || auth.need === "pair") requestPair();
  else unlock(true);
});
els.pairStart.addEventListener("click", requestPair);
els.pairForm.addEventListener("submit", (e) => {
  e.preventDefault();
  const code = els.pairCode.value.replace(/\D/g, "");
  if (code.length !== 8) { lockMessage("Enter the 8 digit code"); els.pairCode.focus(); return; }
  lockMessage("");
  send({ cmd: "pair", code });
});
els.lockNow.addEventListener("click", lockNow);

document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "hidden") {
    hiddenAt = Date.now();
    if (voice) stopVoice(true);
    if (capturing) { cancelTalk(); send({ cmd: "stop" }); }
    closeMic();
    return;
  }
  const away = hiddenAt ? Date.now() - hiddenAt : 0;
  hiddenAt = 0;
  autoTried = false;
  if (token && away > lockAfterMs) {
    if (unlocked || resumePending) lockNow();
    else { token = null; showLock(); } // too long away: the fingerprint is needed again
    autoTried = false;
    return;
  }
  if (!unlocked && auth && Date.now() - authAt > CHALLENGE_MS) refreshChallenge();
  else if (!unlocked) maybeAutoUnlock();
});

// Rotating the device keeps the newest line in view.
addEventListener("resize", () => { els.log.scrollTop = els.log.scrollHeight; });

syncControls();
connect();

if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("/sw.js").catch(() => {});
}
