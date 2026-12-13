// Omi phone and tablet client: a call app. One WebSocket to the PC carries events and,
// in PC voice mode, mic audio up and reply audio down. A live ElevenLabs call runs its
// audio straight between this page and ElevenLabs (a second WebSocket, from a short-lived
// signed URL the PC hands over); the PC stays the brain: every ElevenLabs event except
// audio and pings is relayed to it, and it answers tool calls through the phone.
// A passkey unlocks the PC socket; a resume token (memory only) skips the fingerprint on
// a quick reconnect. Wire format: see omi/protocol.py.

const $ = (id) => document.getElementById(id);
const app = document.querySelector(".app");
const els = {
  state: $("state-text"), stateLive: $("state-live"), name: $("name"), log: $("log"), list: $("transcript"),
  confirm: $("confirm"), question: $("confirm-q"), detail: $("confirm-detail"), yes: $("yes"), no: $("no"),
  form: $("compose"), text: $("text"), call: $("call"), mute: $("mute"), keyboard: $("keyboard"),
  historyOpen: $("history-open"), callLabel: document.querySelector("#call .call-label"), history: $("history"), away: $("away"), mascot: $("mascot"),
  capUser: $("cap-user"), capOmi: $("cap-omi"), capNote: $("cap-note"), lockNow: $("lock-now"),
  banner: $("banner"), lock: $("lock"), unlock: $("unlock"), pairStart: $("pair-start"),
  pairForm: $("pair-form"), pairCode: $("pair-code"), pairSend: $("pair-send"), lockMsg: $("lock-msg"),
};
const LABELS = {
  idle: "Ready", listening: "Listening", thinking: "Thinking", speaking: "Speaking", acting: "Working",
  confirming: "Yes or no?", offline: "Offline", connecting: "Connecting", calling: "Calling",
  elsewhere: "On a call",
};
// The mascot has no connecting look of its own; another device's call is not this one's.
const MASCOT_PHASE = { connecting: "idle", calling: "idle", elsewhere: "idle" };
const CALL_NOTES = {
  busy: "On another call", timeout: "Call didn't connect", format: "Call audio format not supported",
  mic: "Microphone unavailable", disconnected: "Call dropped", gone: "Call dropped", error: "Call failed",
  quiet: "Call ended after 2 minutes of quiet", stopped: "", user: "", ended: "", closed: "", locked: "",
};
const HEADER = 8; // PC reply audio header: uint32 sample rate, uint32 turn number
const CHALLENGE_MS = 100000; // the server's challenges last 2 minutes; fetch a new one before that
const SEEN_MAX = 2000; // event numbers remembered for de-duplication
const PASSKEY_MS = 60000;
const CONNECT_MS = 15000; // the PC answers call_start, and ElevenLabs says hello, within this
const GRACE_MS = 10000; // a live call outlasts a drop of the PC socket this long
const JITTER_S = 0.04; // first reply chunk (and one after a gap) starts this far ahead
const PREROLL = 50; // mic frames (20 ms each) kept while the call connects
const QUEUE_MAX = 400; // relayed call messages held while the PC socket is down
const THINK_MS = 8000; // "thinking" between your words and Omi's first audio, at most
const NOTE_MS = 8000;
const RATES = new Set([8000, 16000, 22050, 24000, 32000, 44100, 48000]);
// What the PC may send into the ElevenLabs call through this phone.
const SENDABLE = new Set(["client_tool_result", "user_message", "contextual_update", "user_activity"]);
// ElevenLabs events kept on the phone: audio is played here, pings answered here.
const LOCAL_ONLY = new Set(["audio", "ping", "vad_score"]);

let ws = null;
let online = false;
let retry = 0;
let confirmId = null;
let focusBeforeConfirm = null;
let pcState = "connecting"; // the PC's latest state, or connecting/offline
let pcCall = false; // a live call runs on the PC (this phone's, another one's or the desktop's)
const stillMotion = matchMedia("(prefers-reduced-motion: reduce)");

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
let autoCall = false; // start a call once hello arrives (a fresh unlock)
let autoCalled = false; // without passkeys: the automatic call runs once per load

// --- catch-up state --------------------------------------------------------------------

let lastN = 0; // newest event number seen
const seen = new Set();
let syncing = false;
let pending = []; // numbered events held until "synced", then shown in order
let wasAway = false; // the socket dropped or locked since the last sync
let syncedOnce = false; // later replays come after a drop or a lock and get the divider

// --- base64 ----------------------------------------------------------------------------

function b64e(buf) {
  return toBase64(buf).replaceAll("+", "-").replaceAll("/", "_").replace(/=+$/, "");
}

function b64d(text) {
  const s = String(text).replaceAll("-", "+").replaceAll("_", "/");
  return fromBase64(s + "===".slice((s.length + 3) % 4));
}

function toBase64(buf) {
  const bytes = ArrayBuffer.isView(buf) ? new Uint8Array(buf.buffer, buf.byteOffset, buf.byteLength) : new Uint8Array(buf);
  let bin = "";
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
  return btoa(bin);
}

function fromBase64(text) {
  const bin = atob(text);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

// --- mascot: loaded on its own, so the page works (state text only) without it ---------

let mascot = null;
let persona = "omi";
let createMascot = null;

function mountMascot() {
  if (!createMascot) return;
  const fallback = els.mascot.querySelector(".fallback");
  try {
    if (mascot) mascot.destroy();
    mascot = null;
    if (fallback) fallback.setAttribute("hidden", "");
    mascot = createMascot(els.mascot, { persona }); // it follows prefers-reduced-motion itself
    mascot.setPhase(mascotPhase(app.dataset.state));
    if (fallback) fallback.remove();
    app.dataset.mascot = "on";
  } catch {
    mascot = null;
    if (fallback) fallback.removeAttribute("hidden");
  }
}

import("/mascot/mascot.js")
  .then((mod) => { createMascot = mod.createMascot; mountMascot(); })
  .catch(() => { /* no mascot: the state label still says everything */ });

function setPersona(name) {
  if (typeof name !== "string" || !name || name === persona) return;
  persona = name;
  if (mascot) { try { mascot.setPersona(name); } catch { /* unknown look: keep the current one */ } }
}

function mascotPhase(view) {
  return MASCOT_PHASE[view] || view;
}

// --- what the screen shows ---------------------------------------------------------

function view() {
  if (call && call.mode === "el" && call.el) {
    if (confirmId) return "confirming";
    if (call.stage !== "active") return "calling";
    if (call.tools.size || pcState === "acting") return "acting";
    if (callPlayer.playing) return "speaking";
    if (call.thinkingSince && performance.now() - call.thinkingSince < THINK_MS) return "thinking";
    return "listening";
  }
  if (pcState === "offline" || pcState === "connecting") return pcState;
  if (confirmId) return "confirming";
  if (call && call.stage !== "active") return "calling";
  // Someone else's call: Omi listens and talks there, not through this phone.
  if (!call && pcCall && ["listening", "thinking", "speaking"].includes(pcState)) return "elsewhere";
  if (pcPlayer.playing || callPlayer.playing) return "speaking";
  if (call && call.mode === "pc" && pcState === "idle") return "listening";
  return LABELS[pcState] ? pcState : "idle";
}

let liveTimer = 0;

function refresh() {
  const v = view();
  if (app.dataset.state !== v) {
    app.dataset.state = v;
    els.state.textContent = LABELS[v];
    if (mascot) mascot.setPhase(mascotPhase(v));
    // Screen readers hear the state once it settles, not every listening/speaking flip.
    clearTimeout(liveTimer);
    liveTimer = setTimeout(() => {
      if (els.stateLive.textContent !== LABELS[app.dataset.state]) els.stateLive.textContent = LABELS[app.dataset.state];
    }, 900);
  }
  app.dataset.call = !call ? "off" : call.stage === "active" ? "on" : "starting";
  syncControls();
  if (call || callPlayer.playing || pcPlayer.playing) startMeter();
}

function setPcState(state) {
  pcState = state;
  if (state !== "confirming") hideConfirm();
  refresh();
}

// --- captions and history -------------------------------------------------------------

let noteTimer = 0;

function caption(role, text) {
  if (typeof text !== "string" || !text.trim()) return;
  const p = role === "user" ? els.capUser : els.capOmi;
  const span = p.querySelector(".cap-text");
  if (span.textContent !== text) span.textContent = text;
  p.hidden = false;
  if (role === "user") els.capNote.hidden = true;
}

function note(text, error) {
  if (!text) return;
  addLine(error ? "note error" : "note", text);
  els.capNote.textContent = text;
  els.capNote.classList.toggle("error", Boolean(error));
  els.capNote.hidden = false;
  clearTimeout(noteTimer);
  noteTimer = setTimeout(() => { els.capNote.hidden = true; }, NOTE_MS);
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
  li.id = "away-mark";
  const old = document.getElementById("away-mark");
  if (old) old.removeAttribute("id");
  const span = document.createElement("span");
  span.textContent = "While you were away";
  li.append(span);
  appendItem(li);
  els.away.hidden = false;
}

function appendItem(li) {
  els.list.append(li);
  while (els.list.children.length > 300) els.list.firstElementChild.remove();
  if (els.history.open) els.log.scrollTop = els.log.scrollHeight;
}

function openHistory(at) {
  if (els.history.open) return;
  els.away.hidden = true;
  els.history.showModal();
  const mark = at && document.getElementById("away-mark");
  if (mark) mark.scrollIntoView({ block: "start" });
  else els.log.scrollTop = els.log.scrollHeight;
}

function showConfirm(c) {
  if (els.history.open) els.history.close(); // the question must be answerable at once
  if (els.confirm.hidden && document.activeElement instanceof HTMLElement) {
    focusBeforeConfirm = document.activeElement;
  }
  confirmId = c.id;
  els.question.textContent = c.question;
  els.detail.textContent = c.detail || "";
  els.detail.hidden = !c.detail;
  els.confirm.hidden = false;
  els.no.focus();
  refresh();
}

function hideConfirm() {
  const wasOpen = !els.confirm.hidden;
  confirmId = null;
  els.confirm.hidden = true;
  if (wasOpen && focusBeforeConfirm && focusBeforeConfirm.isConnected && !app.hidden) {
    focusBeforeConfirm.focus();
  }
  focusBeforeConfirm = null;
}

function syncControls() {
  const ready = online && unlocked;
  els.call.disabled = !ready && !call; // a call can always be ended
  els.call.toggleAttribute("data-on", Boolean(call));
  els.callLabel.textContent = call ? "End" : "Call";
  els.mute.hidden = !call;
  els.mute.setAttribute("aria-pressed", String(muted));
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
  const hadFocus = app.contains(document.activeElement) || els.history.open;
  if (call) endCall(unlocked ? "locked" : "disconnected", false);
  hideConfirm();
  if (els.history.open) els.history.close();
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
  if (hadFocus) els.call.focus({ preventScroll: true });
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
  const resumed = resumePending;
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
  if (call) rejoinCall(); // a live call outlasted the drop
  else autoCall = !resumed; // a fingerprint (or new pairing) means "I want to talk"
}

function lockNow() {
  if (call) endCall("user", true);
  if (ceremony) ceremony.abort();
  autoTried = true; // locking by hand should not bring the fingerprint prompt straight back
  if (resumePending) { relock = true; resumePending = false; }
  leaveUnlocked();
  send({ cmd: "lock" }); // the server answers with a fresh auth event
  showLock();
}

// No longer unlocked: no call or playback, and the token is gone.
function leaveUnlocked() {
  if (call) endCall("locked", false);
  pcBargeIn();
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
  if (ask && pcState === "confirming" && !confirmId) showConfirm(ask);
  wasAway = false;
  syncedOnce = true;
}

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

// --- connection to the PC -------------------------------------------------------------

function connect() {
  if (!quietReconnect) setPcState("connecting");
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
    if (typeof e.data === "string") {
      let ev;
      try { ev = JSON.parse(e.data); } catch { return; }
      if (ev && typeof ev === "object") onEvent(ev);
    } else if (unlocked) onAudio(e.data);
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
    autoCall = false;
    clearTimeout(refreshTimer);
    if (ceremony) ceremony.abort();
    if (call) callLostPc();
    pcBargeIn();
    syncControls();
    if (quiet) { connect(); return; }
    setPcState("offline");
    setBanner("Reconnecting. Omi keeps working on the PC.");
    setTimeout(connect, Math.min(10000, 500 * 2 ** retry++));
  };
}

function canSend() {
  return Boolean(ws && ws.readyState === WebSocket.OPEN);
}

function send(obj) {
  if (canSend()) ws.send(JSON.stringify(obj));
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
      if (call && ev.cmd === "call_start") { endCall("error", false); note(capital(ev.text), true); return; }
      if (call && (ev.cmd === "call_event" || ev.cmd === "call_state")) { endCall("error", false); return; }
      note(capital(ev.text), true);
      return;
    case "hello":
      if (!unlocked) { // passkeys are off on the PC: no lock
        unlocked = true;
        showApp();
        startSync();
        if (call) rejoinCall();
        else if (!autoCalled) autoCall = true;
      }
      if (ev.name) {
        els.name.textContent = ev.name;
        document.title = ev.name;
        els.capOmi.querySelector(".who").textContent = `${ev.name}: `;
      }
      setPersona(ev.mascot);
      pcCall = Boolean(ev.call);
      setPcState(ev.state);
      if (ev.confirm) showConfirm(ev.confirm);
      if (autoCall) { autoCall = false; autoCalled = true; maybeAutoCall(); }
      return;
    case "synced": onSynced(ev); return;
    // Live only, never numbered: the call's own messages (the signed URL among them).
    case "call": if (unlocked) onCallEvent(ev); return;
    case "call_send": if (unlocked) onCallSend(ev.message); return;
  }
  if (!unlocked || numbered(ev)) return;
  render(ev, false);
}

function render(ev, replay) {
  switch (ev.event) {
    case "voice_call":
      pcCall = ev.phase === "connecting" || ev.phase === "active" || ev.phase === "ending";
      refresh();
      break;
    case "state":
      // Omi heard us over its own reply: drop the rest of the local playback.
      if (ev.state === "listening" && call && call.mode === "pc" && pcPlayer.playing) pcBargeIn();
      setPcState(ev.state);
      break;
    case "transcript": {
      const role = ev.role === "user" ? "user" : "assistant";
      addLine(role, ev.text);
      // In a call straight to ElevenLabs the captions come from it, without the PC hop.
      if (!(ev.source === "elevenlabs" && call && call.mode === "el")) caption(role === "user" ? "user" : "omi", ev.text);
      break;
    }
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
      if (ev.phase === "off" && call && call.mode === "pc") endCall(ev.reason || "stopped", false);
      break;
    case "mascot":
      setPersona(ev.persona);
      break;
    case "audio":
      if (ev.phase === "stop") { dropSeq = Math.max(dropSeq, ev.seq); if (ev.seq === playSeq) pcPlayer.stop(); }
      else if (ev.phase === "end") { endSeq = ev.seq; maybePlayed(); }
      break;
    case "done":
      if (ev.error) note(ev.error, true);
      break;
  }
}

// --- audio out: one bus (with a level meter) for PC replies and the live call ----------

let ctx = null;
let outBus = null;
let outMeter = null;

function audioContext() {
  if (!ctx) ctx = new AudioContext({ latencyHint: "interactive" });
  if (ctx.state === "suspended") ctx.resume().catch(() => {});
  return ctx;
}

function bus() {
  if (!outBus) {
    const c = audioContext();
    outBus = c.createGain();
    outMeter = c.createAnalyser();
    outMeter.fftSize = 512;
    outBus.connect(outMeter);
    outMeter.connect(c.destination);
  }
  return outBus;
}

// Chunks are scheduled back to back; the first one (and one after a gap) starts a small
// jitter buffer ahead so the next chunk is there before this one ends.
class Player {
  constructor(onChange) {
    this.sources = new Set();
    this.head = 0;
    this.onChange = onChange;
  }

  get playing() { return this.sources.size > 0; }

  play(samples, rate) {
    if (!ctx || !samples.length) return;
    const audio = ctx.createBuffer(1, samples.length, rate);
    audio.copyToChannel(samples, 0);
    const src = ctx.createBufferSource();
    src.buffer = audio;
    src.connect(bus());
    const now = ctx.currentTime;
    const at = this.head > now ? this.head : now + JITTER_S;
    src.start(at);
    this.head = at + audio.duration;
    const was = this.playing;
    this.sources.add(src);
    src.onended = () => {
      this.sources.delete(src);
      if (!this.playing) { this.head = 0; this.onChange(); }
    };
    if (!was) this.onChange();
  }

  stop() {
    const was = this.playing;
    for (const src of this.sources) {
      src.onended = null;
      try { src.stop(); } catch { /* not started */ }
    }
    this.sources.clear();
    this.head = 0;
    if (was) this.onChange();
  }
}

function int16ToFloat(pcm) {
  const out = new Float32Array(pcm.length);
  for (let i = 0; i < pcm.length; i++) out[i] = pcm[i] / 32768;
  return out;
}

// PC replies (typed messages, PC voice mode): uint32 rate, uint32 turn, then PCM.
let playSeq = 0; // turn whose audio is playing
let dropSeq = 0; // audio of this turn and older is dropped (barge-in)
let endSeq = 0; // turn whose last chunk has arrived
const pcPlayer = new Player(() => { maybePlayed(); refresh(); });

function onAudio(buf) {
  if (buf.byteLength <= HEADER || !ctx) return;
  const view = new DataView(buf);
  const rate = view.getUint32(0, true);
  const seq = view.getUint32(4, true);
  if (seq <= dropSeq) return;
  playSeq = seq;
  pcPlayer.play(int16ToFloat(new Int16Array(buf, HEADER, (buf.byteLength - HEADER) >> 1)), rate);
}

function maybePlayed() {
  if (endSeq && !pcPlayer.playing) {
    send({ cmd: "played", seq: endSeq });
    endSeq = 0;
  }
}

function pcBargeIn() {
  if (playSeq) dropSeq = Math.max(dropSeq, playSeq);
  endSeq = 0;
  pcPlayer.stop();
}

// --- audio in: AudioWorklet at 16 kHz Int16, with a level meter --------------------------

let mic = null; // {stream, node, source}
let micReady = null;
let micMeter = null;
let workletLoaded = null;
let muted = false;

async function openMic() {
  const c = audioContext();
  if (!workletLoaded) workletLoaded = c.audioWorklet.addModule("/mic-worklet.js").catch((err) => { workletLoaded = null; throw err; });
  const [stream] = await Promise.all([
    navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    }),
    workletLoaded,
  ]);
  const node = new AudioWorkletNode(c, "mic-16k", { numberOfOutputs: 1, outputChannelCount: [1] });
  node.port.onmessage = (e) => onMicFrame(e.data);
  const source = c.createMediaStreamSource(stream);
  source.connect(node);
  node.connect(c.destination); // silent; keeps the node pulled by the graph
  micMeter = c.createAnalyser();
  micMeter.fftSize = 512;
  source.connect(micMeter);
  for (const track of stream.getAudioTracks()) {
    track.addEventListener("ended", () => { if (call && mic && mic.stream === stream) endCall("mic", true); });
  }
  mic = { stream, node, source };
  return mic;
}

function ensureMic() {
  if (!micReady) micReady = openMic().catch((err) => { micReady = null; throw err; });
  return micReady;
}

function closeMic() {
  const m = mic;
  const ready = micReady;
  mic = null;
  micReady = null;
  micMeter = null;
  if (m) {
    m.stream.getTracks().forEach((t) => t.stop());
    m.node.port.postMessage("cancel");
    m.node.disconnect();
    m.source.disconnect();
  } else if (ready) {
    // Still opening: close it as soon as it is open.
    ready.then((late) => {
      if (mic === late) return;
      late.stream.getTracks().forEach((t) => t.stop());
      late.node.disconnect();
      late.source.disconnect();
    }).catch(() => {});
  }
}

let silence = null;

function onMicFrame(buf) {
  const c = call;
  if (!c || !(buf instanceof ArrayBuffer)) return;
  if (muted) {
    // Silence rather than nothing, so both ends keep their timing and turn-taking.
    if (!silence || silence.byteLength !== buf.byteLength) silence = new ArrayBuffer(buf.byteLength);
    buf = silence;
  }
  if (c.stage !== "active") {
    c.preroll.push(buf.slice(0));
    if (c.preroll.length > PREROLL) c.preroll.shift();
    return;
  }
  if (c.mode === "el") elAudio(c, buf);
  else if (c.mode === "pc" && unlocked && canSend()) ws.send(buf);
}

// --- level meter for the mascot -----------------------------------------------------------

let meterRaf = 0;
let level = 0;
const samplesBuf = new Float32Array(512);

function loudness(analyser) {
  analyser.getFloatTimeDomainData(samplesBuf);
  let sum = 0;
  for (let i = 0; i < samplesBuf.length; i++) sum += samplesBuf[i] * samplesBuf[i];
  const rms = Math.sqrt(sum / samplesBuf.length);
  return rms < 0.008 ? 0 : Math.min(1, Math.sqrt(rms) * 1.8);
}

function meterTick() {
  meterRaf = 0;
  const v = app.dataset.state;
  let raw = null;
  if (v === "speaking" && outMeter) raw = loudness(outMeter);
  else if (v === "listening" && call && micMeter) raw = muted ? 0 : loudness(micMeter);
  if (raw !== null) {
    level = raw > level ? raw : level * 0.8 + raw * 0.2; // quick to open, slower to close
    if (mascot) mascot.setLevel(level);
  } else {
    level = 0; // no level for a while: the mascot goes back to its own rhythm
  }
  if (metering()) meterRaf = requestAnimationFrame(meterTick);
}

// The level only moves the mascot: none (or a still one) needs no metering.
function metering() {
  return Boolean(mascot) && !stillMotion.matches && (call || callPlayer.playing || pcPlayer.playing);
}

function startMeter() {
  if (!meterRaf && metering()) meterRaf = requestAnimationFrame(meterTick);
}

// --- the call ------------------------------------------------------------------------------
//
// One Call button for both kinds: the PC answers call_start with either a signed URL
// (this page talks to ElevenLabs itself) or mode "pc" (the mic streams to the PC, which
// hears turns and plays its replies here, as voice mode).

let call = null;
let callSeq = 0; // each call's number: the PC's "call" events about it carry it back
const callPlayer = new Player(() => refresh());

function newCall() {
  return {
    id: ++callSeq,
    mode: null, // "el" | "pc" once the PC answers
    stage: "starting", // starting | connecting (ElevenLabs socket opening) | active
    el: null, // the ElevenLabs WebSocket
    rate: 0, // agent audio sample rate
    preroll: [], // mic frames from before the call was up
    after: [], // sent right after ElevenLabs's metadata
    outbox: [], // call_send messages that came before the socket was up
    queue: [], // relay messages held while the PC socket is down
    tools: new Set(), // tool call ids the PC has not answered yet
    interruptedThrough: -1,
    lastAudioId: -1,
    thinkingSince: 0,
    thinkTimer: 0,
    timer: 0, // connect deadline
    grace: 0, // PC socket lost: end the call at this timer
    wakeLock: null,
  };
}

function startCall() {
  if (call || !online || !unlocked) return;
  audioContext(); // inside the tap, so audio may play
  bus();
  const c = newCall();
  call = c;
  muted = false;
  send({ cmd: "call_start", id: c.id });
  c.timer = setTimeout(() => { if (call === c) endCall("timeout", true); }, CONNECT_MS);
  // The microphone opens while the PC and ElevenLabs connect, not after.
  ensureMic().then((m) => { if (call === c) m.node.port.postMessage("stream"); })
    .catch(() => { if (call === c) { endCall("mic", true); } });
  keepAwake(c);
  refresh();
}

async function keepAwake(c) {
  if (!("wakeLock" in navigator) || document.visibilityState !== "visible") return;
  if (c.wakeLock && !c.wakeLock.released) return;
  try {
    const lock = await navigator.wakeLock.request("screen");
    if (call === c) c.wakeLock = lock;
    else lock.release().catch(() => {});
  } catch { /* no wake lock: the screen may sleep, the call still works */ }
}

// reason: why it ended (CALL_NOTES); tellPc: the phone ended it, so the PC must hear;
// detail: the PC's own words for what went wrong, shown instead of the reason's note.
function endCall(reason, tellPc, detail) {
  const c = call;
  if (!c) return;
  call = null;
  muted = false;
  clearTimeout(c.timer);
  clearTimeout(c.grace);
  clearTimeout(c.thinkTimer);
  if (tellPc) {
    if (reason === "user" || !(c.mode === "el" && c.el)) send({ cmd: "call_end" });
    else send({ cmd: "call_state", phase: "ended", reason, id: c.id });
  }
  if (c.el) {
    const sock = c.el;
    sock.onmessage = null;
    sock.onclose = null;
    if (sock.readyState <= WebSocket.OPEN) { try { sock.close(1000); } catch { /* closing */ } }
  }
  // Hanging up yourself cuts Omi off; when the other side ends it, the last words play out.
  if (reason === "user" || reason === "locked") callPlayer.stop();
  if (c.mode === "pc" && (reason === "user" || reason === "locked")) pcBargeIn();
  if (c.wakeLock) c.wakeLock.release().catch(() => {});
  closeMic();
  const text = detail ? capital(detail) : reason in CALL_NOTES ? CALL_NOTES[reason] : "Call ended";
  if (text) note(text, Boolean(detail) || reason !== "quiet");
  refresh();
}

function onCallEvent(ev) {
  const c = call;
  // About an earlier call (ended here already, and the PC was told): not this one's news.
  if (Number.isInteger(ev.id) && (!c || ev.id !== c.id)) return;
  if (ev.phase === "connect") {
    if (!c) { send({ cmd: "call_end" }); return; } // hung up meanwhile (a PC that sends no id)
    if (c.mode) return;
    if (ev.mode === "pc") {
      c.mode = "pc";
      c.stage = "active";
      clearTimeout(c.timer);
      if (unlocked && canSend()) for (const frame of c.preroll) ws.send(frame);
      c.preroll = [];
      refresh();
    } else if (typeof ev.url === "string") {
      openEl(c, ev);
    } else {
      endCall("error", true);
    }
  } else if (ev.phase === "off" || ev.phase === "end") {
    const why = [ev.error, ev.text].find((t) => typeof t === "string" && t) || "";
    if (c) endCall(ev.reason || (ev.phase === "end" && !why ? "ended" : "error"), false, why);
    else if (ev.reason === "busy") note(why ? capital(why) : CALL_NOTES.busy, true);
  }
}

// --- the ElevenLabs side (its Conversational AI WebSocket, no SDK) ----------------------

function openEl(c, ev) {
  let sock;
  try {
    const url = new URL(ev.url);
    if (url.protocol !== "wss:" && url.protocol !== "ws:") throw new Error("scheme");
    sock = new WebSocket(url.href); // the URL carries a short-lived credential: never logged
  } catch {
    endCall("error", true);
    return;
  }
  c.mode = "el";
  c.stage = "connecting";
  c.el = sock;
  c.after = Array.isArray(ev.after) ? ev.after : [];
  const init = { ...(ev.init && typeof ev.init === "object" ? ev.init : {}) };
  if (!init.type) init.type = "conversation_initiation_client_data";
  clearTimeout(c.timer);
  c.timer = setTimeout(() => { if (call === c && c.stage !== "active") endCall("timeout", true); }, CONNECT_MS);
  sock.onopen = () => { if (call === c) sock.send(JSON.stringify(init)); };
  sock.onmessage = (e) => { if (call === c) onElMessage(c, e.data); };
  sock.onclose = () => {
    if (call !== c) return;
    endCall(c.stage === "active" ? "ended" : "error", true);
  };
  refresh();
}

function elSend(c, msg) {
  if (c.el && c.el.readyState === WebSocket.OPEN) c.el.send(JSON.stringify(msg));
}

function elAudio(c, buf) {
  if (c.el && c.el.readyState === WebSocket.OPEN) c.el.send(JSON.stringify({ user_audio_chunk: toBase64(buf) }));
}

function onElMessage(c, data) {
  if (typeof data !== "string") return;
  let msg;
  try { msg = JSON.parse(data); } catch { return; }
  if (!msg || typeof msg !== "object" || Array.isArray(msg)) return;
  const kind = msg.type;
  if (kind === "ping") {
    elSend(c, { type: "pong", event_id: msg.ping_event && msg.ping_event.event_id });
    return;
  }
  if (kind === "audio") { onElAudioEvent(c, msg.audio_event); return; }
  if (LOCAL_ONLY.has(kind)) return;
  relay(c, { cmd: "call_event", event: msg });
  switch (kind) {
    case "conversation_initiation_metadata": onMetadata(c, msg.conversation_initiation_metadata_event); break;
    case "interruption": {
      const id = msg.interruption_event && msg.interruption_event.event_id;
      c.interruptedThrough = Math.max(c.interruptedThrough, c.lastAudioId, Number.isInteger(id) ? id : -1);
      callPlayer.stop(); // barge-in: ElevenLabs decided you are talking
      break;
    }
    case "user_transcript": {
      const text = msg.user_transcription_event && msg.user_transcription_event.user_transcript;
      if (typeof text === "string" && text.trim()) {
        caption("user", text);
        if (!callPlayer.playing) {
          c.thinkingSince = performance.now();
          clearTimeout(c.thinkTimer);
          c.thinkTimer = setTimeout(refresh, THINK_MS + 20);
        }
      }
      break;
    }
    case "agent_response":
      caption("omi", msg.agent_response_event && msg.agent_response_event.agent_response);
      break;
    case "agent_response_correction":
      caption("omi", msg.agent_response_correction_event && msg.agent_response_correction_event.corrected_agent_response);
      break;
    case "client_tool_call": {
      const id = msg.client_tool_call && msg.client_tool_call.tool_call_id;
      if (typeof id === "string" && id) c.tools.add(id);
      break;
    }
    case "client_error":
      endCall("error", true);
      return;
  }
  refresh();
}

function onMetadata(c, meta) {
  const fmt = meta && typeof meta.agent_output_audio_format === "string" ? meta.agent_output_audio_format : "";
  const rate = /^pcm_\d+$/.test(fmt) ? Number(fmt.slice(4)) : 0;
  if (!meta || meta.user_input_audio_format !== "pcm_16000" || !RATES.has(rate)) {
    endCall("format", true);
    return;
  }
  c.rate = rate;
  c.stage = "active";
  clearTimeout(c.timer);
  relay(c, { cmd: "call_state", phase: "active", id: c.id });
  for (const m of c.after) if (sendable(m)) elSend(c, m);
  for (const m of c.outbox) elSend(c, m);
  c.after = [];
  c.outbox = [];
  for (const frame of c.preroll) elAudio(c, frame);
  c.preroll = [];
}

function onElAudioEvent(c, a) {
  if (!a || typeof a.audio_base_64 !== "string" || !c.rate) return;
  if (Number.isInteger(a.event_id)) {
    if (a.event_id <= c.interruptedThrough) return; // audio from before the interruption
    c.lastAudioId = Math.max(c.lastAudioId, a.event_id);
  }
  let bytes;
  try { bytes = fromBase64(a.audio_base_64); } catch { return; }
  if (bytes.length < 2) return;
  c.thinkingSince = 0;
  callPlayer.play(int16ToFloat(new Int16Array(bytes.buffer, 0, bytes.length >> 1)), c.rate);
}

function sendable(m) {
  return Boolean(m) && typeof m === "object" && !Array.isArray(m) && SENDABLE.has(m.type);
}

function onCallSend(message) {
  const c = call;
  if (!c || c.mode !== "el" || !sendable(message)) return;
  if (message.type === "client_tool_result" && typeof message.tool_call_id === "string") {
    c.tools.delete(message.tool_call_id);
  }
  if (c.stage === "active") elSend(c, message);
  else c.outbox.push(message);
  refresh();
}

// Relay to the PC, holding messages while its socket is down (the call outlives a drop).
function relay(c, obj) {
  if (unlocked && canSend() && !c.queue.length) { send(obj); return; }
  c.queue.push(obj);
  if (c.queue.length > QUEUE_MAX) c.queue.shift();
}

// The PC socket dropped. A call straight to ElevenLabs keeps going for a while (tool
// results come late); a PC voice mode call cannot.
function callLostPc() {
  const c = call;
  if (!(c.mode === "el" && c.el)) { endCall("disconnected", false); return; }
  if (c.grace) return; // still counting from the first drop, through failed reconnects
  c.grace = setTimeout(() => { if (call === c) endCall("disconnected", false); }, GRACE_MS);
}

// Back on the PC within the grace time: say the call is still up, then send what was held.
// A PC that already let it go answers with an error or call end, and the call ends.
function rejoinCall() {
  const c = call;
  clearTimeout(c.grace);
  c.grace = 0;
  if (!(c.mode === "el" && c.el)) { endCall("disconnected", false); return; }
  const held = c.queue;
  c.queue = [];
  if (c.stage === "active" && !held.some((m) => m.cmd === "call_state")) send({ cmd: "call_state", phase: "active", id: c.id });
  for (const m of held) send(m);
}

async function maybeAutoCall() {
  if (call || !online || !unlocked) return;
  let allowed = false;
  try {
    const perm = await navigator.permissions.query({ name: "microphone" });
    if (perm.state === "granted") {
      const c = audioContext();
      if (c.state !== "running") await Promise.race([c.resume().catch(() => {}), new Promise((r) => setTimeout(r, 300))]);
      allowed = c.state === "running";
    }
  } catch { /* no permission query for the mic here: wait for a tap */ }
  if (call || !online || !unlocked) return;
  if (allowed) startCall();
  else if (!els.history.open && els.confirm.hidden) els.call.focus({ preventScroll: true });
}

// --- controls ----------------------------------------------------------------------------------

els.call.addEventListener("click", () => {
  if (call) endCall("user", true);
  else startCall();
});

els.mute.addEventListener("click", () => {
  if (!call) return;
  muted = !muted;
  syncControls();
});

els.keyboard.addEventListener("click", () => {
  const open = els.form.hidden;
  els.form.hidden = !open;
  els.keyboard.setAttribute("aria-expanded", String(open));
  if (open) els.text.focus();
});

els.historyOpen.addEventListener("click", () => openHistory(false));
els.away.addEventListener("click", () => openHistory(true));
// A tap outside closes it (closedby="any"); browsers without closedby get the same here.
// The pointer position decides, since the dialog is also the target for its own padding.
if (!("closedBy" in HTMLDialogElement.prototype)) {
  const outside = (e) => {
    const r = els.history.getBoundingClientRect();
    return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
  };
  let pressedOutside = false;
  els.history.addEventListener("pointerdown", (e) => { pressedOutside = outside(e); });
  els.history.addEventListener("pointerup", (e) => { if (pressedOutside && outside(e)) els.history.close(); });
}
// Focus goes back to the button that opened it; the away button hides on open.
els.history.addEventListener("close", () => {
  if (!app.hidden && (document.activeElement === document.body || !document.activeElement)) els.historyOpen.focus();
});

els.yes.addEventListener("click", () => answer(true));
els.no.addEventListener("click", () => answer(false));
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && !els.confirm.hidden && !els.history.open && !app.hidden) {
    e.preventDefault();
    answer(false);
  }
});

function answer(yes) {
  if (confirmId) send({ cmd: "confirm", answer: yes, id: confirmId });
  hideConfirm();
  refresh();
}

els.form.addEventListener("submit", (e) => {
  e.preventDefault();
  const text = els.text.value.trim();
  if (!text || !online || !unlocked) return;
  audioContext();
  bus();
  if (!call) pcBargeIn();
  send({ cmd: "say", text }); // in a call the PC passes it into the call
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

// A call keeps going with the screen off or another app in front, as a phone call does.
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "hidden") {
    hiddenAt = Date.now();
    if (!call) closeMic();
    return;
  }
  const away = hiddenAt ? Date.now() - hiddenAt : 0;
  hiddenAt = 0;
  autoTried = false;
  if (call) keepAwake(call); // the browser let go of the wake lock while hidden
  if (token && away > lockAfterMs && !(call && unlocked)) {
    if (unlocked || resumePending) lockNow();
    else { token = null; showLock(); } // too long away: the fingerprint is needed again
    autoTried = false;
    return;
  }
  if (!unlocked && auth && Date.now() - authAt > CHALLENGE_MS) refreshChallenge();
  else if (!unlocked) maybeAutoUnlock();
});

refresh();
connect();

if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("/sw.js").catch(() => {});
}
