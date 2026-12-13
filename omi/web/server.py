"""The phone and tablet page: a small HTTP and WebSocket server inside the daemon.

It listens on 127.0.0.1 only and is reached through `tailscale serve`, which proxies
from tailscaled (a root process) and adds the Tailscale-User-Login and X-Forwarded-For
headers. A request is answered only when it came from that proxy, from another device
on the tailnet (tailscaled also stamps the owner's login on requests made from this PC,
so those are refused by address), and the login is on the allowlist; a WebSocket also
needs an Origin of the page itself. The page's origins are a fixed list (web.origins,
plus the `tailscale serve` addresses that lead to this server), never the request's own
Host header, so a page on another port of the same name cannot pass for this one. The
wire format is in omi.protocol.

Each phone gets its own WebSocket. With web.passkey on it starts locked and has to
unlock with a passkey (the phone's fingerprint, omi.web.passkey) or a resume token from
an earlier unlock before it gets anything else. Once unlocked, its turns play their reply
on the phone (PhoneOut), with neither it nor their sounds on the PC speakers, and it
sees every session event like a subscriber. It can talk hands-free (voice mode,
omi.web.voice) and, after a drop, catch up on what it missed from the daemon's
numbered event ring (sync).

Its Call button places a live ElevenLabs call straight from the phone when live calls
are set up (omi.web.phone_call: the phone holds the socket and the audio, the PC the
rest), and otherwise turns on voice mode, so one button talks to Omi either way.
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import re
import secrets
import socket
import struct
import tomllib
from pathlib import Path
from time import monotonic
from typing import TYPE_CHECKING, Any, Awaitable, Callable, Collection
from urllib.parse import urlsplit

import numpy as np

from omi.config import WebConfig
from omi.daemon import CALL_BUSY
from omi.daemon import RequestError as DaemonRequestError
from omi.elevenlabs import HOST as CALL_HOST
from omi.elevenlabs import CallError
from omi.protocol import WEB_AUDIO_HEADER, WEB_AUTH_COMMANDS, WEB_COMMANDS
from omi.web.passkey import CHALLENGE_TTL_S, MAX_FAILURES, AuthError, Passkeys, PhoneStore, b64url, dns_name
from omi.web.phone_call import PhoneCall
from omi.web.voice import PhoneVoice, VoiceSeat
from omi.web.websocket import WebSocket, accept_key

if TYPE_CHECKING:
    from omi.daemon import Daemon

log = logging.getLogger(__name__)

STATIC = Path(__file__).parent / "static"
FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/mic-worklet.js": ("mic-worklet.js", "text/javascript; charset=utf-8"),
    "/sw.js": ("sw.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
    "/icon.svg": ("icon.svg", "image/svg+xml"),
    "/icon-192.png": ("icon-192.png", "image/png"),
    "/icon-512.png": ("icon-512.png", "image/png"),
}
MASCOT_DIR = STATIC / "mascot"
MASCOT_FILE = re.compile(r"[a-z0-9-]+\.js")  # /mascot/<name>.js: one level, no dots or slashes
CALL_ORIGIN = re.compile(r"wss?://[A-Za-z0-9.-]+(:[0-9]{1,5})?|wss?://\[[0-9A-Fa-f:]+\](:[0-9]{1,5})?")


def content_policy(call_hosts: Collection[str] = ()) -> str:
    """The page's CSP. Besides the page itself it may only connect to ElevenLabs for a
    phone call (and to web.call_hosts, test servers standing in for it)."""
    connect = ["'self'", f"wss://{CALL_HOST}"]
    for host in call_hosts:
        origin = host.strip().rstrip("/")
        origin = origin if "://" in origin else f"wss://{origin}"
        if CALL_ORIGIN.fullmatch(origin) and origin not in connect:
            connect.append(origin)
    return (
        f"default-src 'self'; connect-src {' '.join(connect)}; img-src 'self'; style-src 'self'; script-src 'self'; "
        "worker-src 'self'; manifest-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    )


HEADERS = {
    "Content-Security-Policy": content_policy(),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "microphone=(self)",
    "Cache-Control": "no-cache",
}
LOGIN_HEADER = "tailscale-user-login"
FORWARDED_HEADER = "x-forwarded-for"  # set by tailscaled to the connecting device's address
TAILNET = (ipaddress.ip_network("100.64.0.0/10"), ipaddress.ip_network("fd7a:115c:a1e0::/48"))
MAX_HEAD = 16384  # bytes of request line plus headers
KEEPALIVE_S = 30.0
OUTBOX_LIMIT = 4000  # queued frames per phone before a phone that does not read is dropped
DRAIN_SLACK_S = 1.0  # a reply counts as played this long after its expected end, ack or not
MAX_UTTERANCE_S = 60.0  # a phone's push-to-talk is cut after this much audio or wall time
# (in voice mode, an utterance this long is sent as it is)
MAX_SAY_CHARS = 2000
LOCKED_MAX_TEXT = 16384  # bytes of one message from a locked phone (an unlock is about 1 KB)
PING_S = 20.0  # a ping goes to each phone this often...
DEAD_S = 45.0  # ...and a phone silent this long (no pong, no anything) is gone, even if
# its network vanished without closing the connection
SWEEP_S = 30.0  # how often unlocked phones are checked (unlock ran out, passkey removed) and
# the `tailscale serve` addresses are read again
ORIGINS_REFRESH_S = 10.0  # an unknown origin re-reads `tailscale serve` at most this often
INTERNAL_ERROR = "something went wrong on the PC"
THEME_KEYS = {
    "background": "bg", "foreground": "fg", "lighter_background": "surface", "dark_background": "bg-deep",
    "dark_foreground": "muted", "accent": "accent", "red": "red", "green": "green", "yellow": "yellow",
    "orange": "orange", "blue": "blue", "magenta": "magenta", "cyan": "cyan",
}


# --- framing -------------------------------------------------------------------------


def decode_mic(data: bytes) -> np.ndarray:
    """A phone mic frame (16 kHz mono Int16 little-endian) as float32."""
    n = len(data) // 2 * 2
    return np.frombuffer(data[:n], dtype="<i2").astype(np.float32) / 32768.0


def encode_reply(pcm: np.ndarray, sample_rate: int, seq: int) -> bytes:
    """Reply audio for the phone: the header (sample rate, turn number), then Int16 LE."""
    data = (np.clip(np.asarray(pcm, dtype=np.float32).reshape(-1), -1.0, 1.0) * 32767).astype("<i2")
    return struct.pack(WEB_AUDIO_HEADER, sample_rate, seq) + data.tobytes()


def decode_reply(frame: bytes) -> tuple[int, int, np.ndarray]:
    """(sample_rate, seq, float32 pcm) from a reply frame; the inverse of encode_reply."""
    size = struct.calcsize(WEB_AUDIO_HEADER)
    rate, seq = struct.unpack(WEB_AUDIO_HEADER, frame[:size])
    return rate, seq, decode_mic(frame[size:])


# --- who may connect -----------------------------------------------------------------


def owner_login(status: dict[str, Any]) -> str | None:
    """The login of the user who owns this machine, from `tailscale status --json`."""
    try:
        uid = status["Self"]["UserID"]
        return status["User"][str(uid)]["LoginName"] or None
    except (KeyError, TypeError):
        return None


def own_addresses(status: dict[str, Any]) -> set[ipaddress.IPv4Address | ipaddress.IPv6Address]:
    """This machine's own tailnet addresses, from `tailscale status --json`."""
    out = set()
    try:
        for ip in status["Self"]["TailscaleIPs"] or ():
            out.add(ipaddress.ip_address(ip))
    except (KeyError, TypeError, ValueError):
        return set()
    return out


async def tailnet_status() -> dict[str, Any]:
    """`tailscale status --json`, or {} when it cannot be read."""
    try:
        proc = await asyncio.create_subprocess_exec(
            "tailscale", "status", "--json", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL
        )
        out, _ = await asyncio.wait_for(proc.communicate(), 5.0)
        status = json.loads(out)
        return status if isinstance(status, dict) else {}
    except (OSError, TimeoutError, ValueError) as exc:
        log.error("could not read the tailnet status: %s", exc)
        return {}


async def serve_status() -> dict[str, Any] | None:
    """`tailscale serve status --json`, or None when it cannot be read."""
    try:
        proc = await asyncio.create_subprocess_exec(
            "tailscale", "serve", "status", "--json", stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL)
        out, _ = await asyncio.wait_for(proc.communicate(), 5.0)
        status = json.loads(out or b"{}")
        return status if isinstance(status, dict) else None
    except (OSError, TimeoutError, ValueError) as exc:
        log.error("could not read the tailscale serve setup: %s", exc)
        return None


def page_origins(status: dict[str, Any], port: int) -> set[str]:
    """The https origins `tailscale serve` publishes this server at: every "host:port"
    whose handler proxies to 127.0.0.1:<port> (or localhost)."""
    out: set[str] = set()
    web = status.get("Web") if isinstance(status, dict) else None
    for hostport, site in (web or {}).items() if isinstance(web, dict) else ():
        handlers = site.get("Handlers") if isinstance(site, dict) else None
        if not isinstance(hostport, str) or not isinstance(handlers, dict):
            continue
        for handler in handlers.values():
            proxy = handler.get("Proxy") if isinstance(handler, dict) else None
            if not isinstance(proxy, str):
                continue
            try:
                target = urlsplit(proxy if "://" in proxy else f"http://{proxy}")
                ours = target.hostname in ("127.0.0.1", "localhost", "::1") and target.port == port
            except ValueError:
                ours = False
            if ours:
                host = hostport.lower()
                out.add("https://" + (host[:-4] if host.endswith(":443") else host))
    return out


def forwarded_for(req: Request) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    """The connecting device's address as tailscaled wrote it (the last hop is its own)."""
    raw = req.headers.get(FORWARDED_HEADER, "").rsplit(",", 1)[-1].strip()
    try:
        return ipaddress.ip_address(raw)
    except ValueError:
        return None


def _proc_addr(host: str, port: int) -> str:
    return "%08X:%04X" % (struct.unpack("<I", socket.inet_aton(host))[0], port)


def peer_uid(sock: socket.socket, table: str = "/proc/net/tcp") -> int | None:
    """Owner uid of the process on the other end of a loopback TCP connection: its socket
    is the /proc/net/tcp row whose local address is our peer's address."""
    try:
        here, there = sock.getsockname(), sock.getpeername()
        want = (_proc_addr(there[0], there[1]), _proc_addr(here[0], here[1]))
        with open(table) as fh:
            for line in fh.readlines()[1:]:
                parts = line.split()
                if (parts[1], parts[2]) == want:
                    return int(parts[7])
    except (OSError, ValueError, IndexError):
        pass
    return None


def theme_css(path: str | Path) -> str:
    """CSS variables from the active Omarchy theme; empty when it cannot be read (the
    page then keeps its dark neutral palette)."""
    try:
        with open(path, "rb") as fh:
            colors = tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError):
        return ""
    lines = []
    for key, var in THEME_KEYS.items():
        value = colors.get(key)
        if isinstance(value, str) and _is_hex(value):
            lines.append(f"  --{var}: {value};")
    if not lines:
        return ""
    scheme = "light" if colors.get("mode") == "light" else "dark"
    return ":root {\n  color-scheme: %s;\n%s\n}\n" % (scheme, "\n".join(lines))


def _is_hex(value: str) -> bool:
    v = value[1:]
    return value.startswith("#") and len(v) in (3, 6, 8) and all(c in "0123456789abcdefABCDEF" for c in v)


def worker_jobs(session: Any, limit: int = 5) -> list[dict[str, str]]:
    """The last few background worker jobs and how each is going, for hello."""
    jobs = getattr(getattr(session, "worker", None), "jobs", None)
    if not isinstance(jobs, dict):
        return []
    return [{"id": str(job_id), "task": str(j.get("task", "")), "state": str(j.get("state", "")),
             "step": str(j.get("step", "")), "summary": str(j.get("summary", ""))}
            for job_id, j in list(jobs.items())[-limit:] if isinstance(j, dict)]


# --- audio to the phone ----------------------------------------------------------------


class PhoneOut:
    """AudioOut that streams one turn's reply to the phone that asked. drain() waits
    until the phone says it finished playing (or the expected end plus a little)."""

    def __init__(self, client: WebClient, seq: int, hands_free: bool = False) -> None:
        self.client = client
        self.seq = seq
        # Started in voice mode: the phone is in use until it ends, even if voice mode
        # goes off meanwhile (Daemon.phone_in_use).
        self.hands_free = hands_free
        self.rate = 16000
        self._t0: float | None = None
        self._samples = 0
        self._stopped = asyncio.Event()
        self._played = client.played.setdefault(seq, asyncio.Event())

    async def start(self, sample_rate: int) -> None:
        self.rate = sample_rate

    async def write(self, pcm: np.ndarray) -> None:
        if self._t0 is None:
            self._t0 = monotonic()
        self._samples += len(pcm)
        self.client.send_bytes(encode_reply(pcm, self.rate, self.seq))

    async def drain(self) -> None:
        try:
            if self._t0 is None or not self.client.listening:
                return
            self.client.send({"event": "audio", "phase": "end", "seq": self.seq})
            budget = max(0.0, self._t0 + self._samples / self.rate - monotonic()) + DRAIN_SLACK_S
            # Locking or leaving sets every played event: nobody hears the rest.
            waits = [asyncio.ensure_future(e.wait()) for e in (self._played, self._stopped, self.client.gone)]
            try:
                await asyncio.wait(waits, timeout=budget, return_when=asyncio.FIRST_COMPLETED)
            finally:
                for w in waits:
                    w.cancel()
        finally:
            self.client.played.pop(self.seq, None)

    async def stop(self) -> None:
        self._stopped.set()
        self.client.played.pop(self.seq, None)
        self.client.send({"event": "audio", "phase": "stop", "seq": self.seq})


# --- one phone ---------------------------------------------------------------------------


class RequestError(Exception):
    pass


def _call_event(call_id: int | None, **fields: Any) -> dict[str, Any]:
    """A "call" event for a phone, numbered with the call id it sent (if any)."""
    ev: dict[str, Any] = {"event": "call", **fields}
    if call_id is not None:
        ev["id"] = call_id
    return ev


class WebClient:
    """One phone's WebSocket. Duck-types the daemon's Conn (send, abort) so it can sit in
    the daemon's subscriber set and get every event, but only once it is unlocked.

    With passkeys on it starts locked: only WEB_AUTH_COMMANDS are handled, send() and
    send_bytes() drop everything, and it is not a subscriber. Auth replies and errors go
    through _reply(), which works either way. Commands for an unlocked phone are in
    self._commands."""

    def __init__(self, daemon: Daemon, ws: WebSocket, login: str, *, device: str = "",
                 origins: Collection[str] = (), passkeys: Passkeys | None = None,
                 seat: VoiceSeat | None = None, call_hosts: Collection[str] = ()) -> None:
        self.daemon = daemon
        self.ws = ws
        self.login = login
        self.device = device  # the phone's tailnet address (X-Forwarded-For)
        self.origins = origins  # the page's own origins: a passkey must have been used on one
        self.passkeys = passkeys
        self.unlocked = passkeys is None
        self.closed = False
        self.gone = asyncio.Event()
        self.played: dict[int, asyncio.Event] = {}
        self._seq = 0
        self._utt: Any = None  # the session utterance this phone's push-to-talk opened
        self.seat = seat or VoiceSeat()  # shared by all phones: who holds voice mode
        self.voice: PhoneVoice | None = None  # this phone's hands-free listening, when on
        self._turns: set[asyncio.Task[Any]] = set()
        self._limit: asyncio.TimerHandle | None = None  # ends a push-to-talk that runs too long
        self._queue: asyncio.Queue[str | bytes | None] = asyncio.Queue(OUTBOX_LIMIT)
        self._pump = asyncio.create_task(self._run_pump())
        self._voice_loading: asyncio.Task[None] | None = None  # voice_start loading the detector
        self.call_hosts = tuple(call_hosts)  # web.call_hosts, for tests
        self.call: PhoneCall | None = None  # this phone's live ElevenLabs call
        self.call_mode: str | None = None  # "phone" (its own ElevenLabs call) or "pc" (voice mode)
        self._pc_call_id: int | None = None  # the phone's number for its "pc" mode call
        self._fallback: asyncio.Task[None] | None = None  # voice mode after a call could not be signed
        self._session = ""  # the unlock session (survives resumes): this phone, reconnected
        self._persona = ""  # the mascot look this phone was last told about
        # auth state of this connection
        self._challenge: tuple[bytes, str, float] | None = None  # (bytes, "get"|"create", expires)
        self._paired = False  # a pairing code was accepted: a register may follow
        self._failures = 0
        self._token: str | None = None  # sha256 of this connection's resume token
        self._commands: dict[str, Callable[[dict[str, Any]], Awaitable[None]]] = {
            "lock": self._cmd_lock,
            "ptt_start": self._cmd_ptt_start,
            "ptt_stop": self._cmd_ptt_stop,
            "say": self._cmd_say,
            "stop": self._cmd_stop,
            "confirm": self._cmd_confirm,
            "played": self._cmd_played,
            "voice_start": self._cmd_voice_start,
            "voice_stop": self._cmd_voice_stop,
            "sync": self._cmd_sync,
            "call_start": self._cmd_call_start,
            "call_end": self._cmd_call_end,
            "call_event": self._cmd_call_event,
            "call_state": self._cmd_call_state,
        }

    # Conn interface: events reach the phone only once it is unlocked
    def send(self, obj: dict[str, Any]) -> bool:
        if not self.unlocked:
            return not self.closed
        if obj.get("event") == "settings":
            self._persona_changed(obj.get("ui"))
        return self._put(json.dumps(obj))

    def _persona_changed(self, ui: Any) -> None:
        persona = ui.get("mascot") if isinstance(ui, dict) else None
        if isinstance(persona, str) and persona and persona != self._persona:
            self._persona = persona
            self._put(json.dumps({"event": "mascot", "persona": persona}))

    def send_bytes(self, data: bytes) -> bool:
        if not self.unlocked:
            return not self.closed
        return self._put(data)

    def _reply(self, obj: dict[str, Any]) -> bool:
        """Auth events and errors: sent locked or not."""
        return self._put(json.dumps(obj))

    def _put(self, item: str | bytes) -> bool:
        if self.closed:
            return False
        try:
            self._queue.put_nowait(item)
            return True
        except asyncio.QueueFull:
            log.warning("dropping a phone that stopped reading")
            self.abort()
            return False

    def abort(self) -> None:
        """Drop the connection now. abort(), not close(): close() waits to send what is
        queued, which never happens on a connection whose network is gone."""
        self.closed = True
        self.gone.set()
        self._pump.cancel()
        self.ws.writer.transport.abort()

    @property
    def listening(self) -> bool:
        """Someone is there to hear this phone's audio."""
        return self.unlocked and not self.closed

    @property
    def turn_running(self) -> bool:
        """A turn this phone started is still going (thinking, acting or speaking)."""
        return any(not t.done() for t in self._turns)

    async def _keepalive(self) -> None:
        while not self.closed:
            await asyncio.sleep(PING_S)
            if monotonic() - self.ws.last_seen > DEAD_S:
                log.info("a phone stopped answering; dropping its connection")
                self.abort()
                return
            try:
                await asyncio.wait_for(self.ws.ping(), PING_S)
            except (ConnectionError, TimeoutError, RuntimeError):
                pass

    async def _run_pump(self) -> None:
        try:
            while (item := await self._queue.get()) is not None:
                await self.ws.send(item)
        except (ConnectionError, RuntimeError):
            pass
        finally:
            self.closed = True
            self.gone.set()

    async def _flush(self, timeout: float = 1.0) -> None:
        """Let what is queued reach the phone before the socket closes."""
        end = monotonic() + timeout
        while not self._queue.empty() and not self.closed and monotonic() < end:
            await asyncio.sleep(0.01)

    # session side
    @property
    def session(self) -> Any:
        return self.daemon.session

    def _owns_utterance(self) -> bool:
        # The session keeps one open utterance; the desktop key or another phone may
        # have taken it over since this phone pressed talk.
        return self._utt is not None and getattr(self.session, "_utt", None) is self._utt

    async def serve(self) -> None:
        if self.unlocked:
            self._join()
        else:
            self._send_auth()
        keepalive = asyncio.create_task(self._keepalive())
        try:
            while (msg := await self.ws.recv()) is not None:
                if isinstance(msg, bytes):
                    if self.unlocked:
                        await self._audio(msg)
                    continue  # a locked phone's audio goes nowhere
                await self._text(msg)
                if self._failures >= MAX_FAILURES:
                    log.warning("closing a phone connection after %d failed unlock attempts", self._failures)
                    await self._flush()
                    break
        finally:
            keepalive.cancel()
            self._park_call()  # first, so nothing meant for its call is lost meanwhile
            self.unlocked = False
            self._mute()
            await self._leave()
            if self.passkeys is not None:
                self.passkeys.release(self._token, self)
            await self.ws.close()
            self.closed = True
            self.gone.set()
            self._pump.cancel()

    async def _text(self, msg: str) -> None:
        if not self.unlocked and len(msg) > LOCKED_MAX_TEXT:
            self._failures += 1  # nothing a locked phone may send is this big
            self._reply({"event": "error", "text": "message too large"})
            return
        try:
            req = json.loads(msg)
            if not isinstance(req, dict):
                raise ValueError
        except (ValueError, RecursionError):  # RecursionError: nested too deep
            self._reply({"event": "error", "text": "malformed JSON"})
            return
        try:
            await self.handle(req)
        except RequestError as exc:
            self._reply({"event": "error", "text": str(exc), "cmd": req.get("cmd")})
        except Exception:
            log.exception("phone request failed: %r", req.get("cmd"))
            self._reply({"event": "error", "text": INTERNAL_ERROR, "cmd": req.get("cmd")})

    def _join(self) -> None:
        """Unlocked: become a subscriber and say hello."""
        s = self.session
        self.daemon._subs.add(self)
        self._persona = self.daemon.cfg.ui.mascot
        self.send({"event": "hello", "name": self.daemon.cfg.name, "state": s.state.value,
                   "confirm": s.pending_confirm, "ready": self.daemon.ready.is_set(), "jobs": worker_jobs(s),
                   "mascot": self._persona, "call": self.daemon.in_voice_call})

    async def _leave(self) -> None:
        """Stop being a subscriber and let go of a half-said utterance (locked or gone).
        Turns already running finish on the PC."""
        await self._voice_off("disconnected")  # a lock turns it off first
        self._park_call()
        if self._fallback is not None:
            self._fallback.cancel()
            self._fallback = None
        self.daemon._subs.discard(self)
        self._cancel_limit()
        if self._owns_utterance():
            self._utt = None
            await self.session.cancel_utterance()

    async def _audio(self, msg: bytes) -> None:
        if self.voice is not None:
            self.voice.feed(decode_mic(msg))
        elif self._owns_utterance():
            if self._utt.samples + len(msg) // 2 > MAX_UTTERANCE_S * 16000:
                await self._drop_utterance("talked for too long; that was not sent")
            else:
                self.session.feed_audio(decode_mic(msg))

    async def handle(self, req: dict[str, Any]) -> None:
        cmd = req.get("cmd")
        if cmd not in WEB_COMMANDS:
            raise RequestError("locked" if not self.unlocked else f"unknown command: {cmd}")
        if cmd in WEB_AUTH_COMMANDS:
            if self.passkeys is None:
                raise RequestError("passkeys are off")
            if self.unlocked:
                raise RequestError("already unlocked")
            await self._authenticate(cmd, req)
            return
        if not self.unlocked:
            raise RequestError("locked")
        if self.daemon.in_voice_call and cmd in ("ptt_start", "ptt_stop", "stop", "voice_start"):
            raise RequestError(CALL_BUSY)
        await self._commands[cmd](req)

    # --- locked: unlock, resume, pair, register ------------------------------------

    def _new_challenge(self, kind: str) -> str:
        assert self.passkeys is not None
        raw = secrets.token_bytes(32)
        self._challenge = (raw, kind, self.passkeys.clock() + CHALLENGE_TTL_S)
        return b64url(raw)

    def _take_challenge(self, kind: str) -> bytes:
        """The challenge this connection was given, used up whether or not it matches."""
        assert self.passkeys is not None
        issued, self._challenge = self._challenge, None
        if issued is None or issued[1] != kind:
            raise AuthError("wrong challenge")
        if self.passkeys.clock() > issued[2]:
            raise AuthError("challenge expired")
        return issued[0]

    def _send_auth(self, error: str | None = None) -> None:
        assert self.passkeys is not None
        creds = self.passkeys.credentials(self.login)
        ev: dict[str, Any] = {"event": "auth", "need": "unlock" if creds else "pair", "rp_id": self.passkeys.rp_id,
                              "challenge": self._new_challenge("get"), "credentials": creds}
        if error:
            ev["error"] = error
        self._reply(ev)

    async def _authenticate(self, cmd: str, req: dict[str, Any]) -> None:
        pk = self.passkeys
        assert pk is not None
        try:
            if cmd == "pair_request":
                try:
                    pk.new_code(self.device or "an unknown device")
                except AuthError as exc:  # the rate limit; not a failed attempt
                    if not pk.pc_code_waiting():  # a code from `omi phone pair` can still be typed
                        self._send_auth(str(exc))
                        return
                self._reply({"event": "pair", "phase": "code_sent"})
                return
            if cmd == "pair":
                self._paired = False
                pk.take_code(req.get("code"), self.device or "an unknown device")
                self._paired = True
                self._reply({"event": "pair", "phase": "register", "challenge": self._new_challenge("create"),
                             "rp_id": pk.rp_id, "user_id": b64url(secrets.token_bytes(16)),
                             "user_name": self.login, "exclude": pk.credentials(self.login)})
                return
            if cmd == "resume":
                token, digest, left_behind = pk.resume(req.get("token"), self.login, self)
                if left_behind is not None and not left_behind.closed:
                    # The phone came back on a new connection while its old one still
                    # looks open (its network changed): that one is dead, drop it.
                    log.info("a phone came back on a new connection; dropping its old one")
                    left_behind.abort()
            elif cmd == "unlock":
                challenge = self._take_challenge("get")
                cred = pk.verify_unlock(req, login=self.login, origins=self.origins, challenge=challenge)
                token, digest = pk.issue(self.login, cred, self)
            else:  # register
                if not self._paired:
                    raise AuthError("enter a pairing code first")
                self._paired = False
                challenge = self._take_challenge("create")
                cred = pk.verify_register(req, login=self.login, origins=self.origins, challenge=challenge)
                token, digest = pk.issue(self.login, cred, self)
        except AuthError as exc:
            self._failures += 1
            log.warning("phone %s refused (%d of %d): %s", cmd, self._failures, MAX_FAILURES, exc)
            self._send_auth(str(exc))
            return
        self._token, self._failures, self._challenge = digest, 0, None
        self._session = pk.session(digest)
        self.unlocked = True
        self._reply({"event": "unlocked", "token": token, "lock_after_s": pk.lock_after_s})
        self._join()

    async def _cmd_lock(self, req: dict[str, Any]) -> None:
        if self.passkeys is None:
            raise RequestError("passkeys are off")
        await self.relock()

    async def relock(self, error: str | None = None) -> None:
        """Lock this phone again (it asked, its unlock ran out, or its passkey was
        removed): forget its token, stop sending it anything and ask for a fingerprint."""
        if self.passkeys is None or not self.unlocked:
            return
        await self._voice_off("stopped")  # while the phone can still be told
        await self._end_call("locked")
        self.passkeys.forget(self._token)
        self._token = None
        self._session = ""
        self.unlocked = False
        self._mute()
        await self._leave()
        self._send_auth(error)

    def _mute(self) -> None:
        """Nobody hears this phone's replies any more: let their drains end now."""
        for ev in self.played.values():
            ev.set()

    # --- unlocked: talking ----------------------------------------------------------

    async def _cmd_ptt_start(self, req: dict[str, Any]) -> None:
        if self.voice is not None:
            raise RequestError("voice mode is on")
        s = self.session
        await self.daemon.release_mic()  # the desktop key's capture must not feed this one
        await s.begin_utterance()  # talks over the assistant
        self._utt = getattr(s, "_utt", None)
        self._cancel_limit()
        # A phone that drops off the network while holding talk sends nothing more.
        self._limit = asyncio.get_running_loop().call_later(
            MAX_UTTERANCE_S, lambda utt=self._utt: self._spawn(self._expire(utt)))

    async def _cmd_ptt_stop(self, req: dict[str, Any]) -> None:
        self._cancel_limit()
        if not self._owns_utterance():
            self._utt = None
            raise RequestError("not listening")
        self._utt = None
        self._spawn(self._turn(None))

    async def _cmd_say(self, req: dict[str, Any]) -> None:
        text = req.get("text")
        if not isinstance(text, str) or not text.strip():
            raise RequestError("say needs non-empty text")
        if len(text) > MAX_SAY_CHARS:
            raise RequestError(f"say text is limited to {MAX_SAY_CHARS} characters")
        if self.daemon.in_voice_call:  # typed during a call: it goes into the call
            link = self.daemon._call_link
            if link is None:
                raise RequestError(CALL_BUSY)
            try:
                await link.say(text.strip())
            except CallError as exc:
                raise RequestError(str(exc)) from None
            self.send({"event": "done", "ok": True, "reply": "", "timing": {}, "cancelled": False, "call": True})
            return
        self._spawn(self._turn(text))

    async def _cmd_stop(self, req: dict[str, Any]) -> None:
        s = self.session
        self._cancel_limit()
        if self._owns_utterance():
            self._utt = None
            await s.cancel_utterance()
        await s.stop()

    async def _cmd_confirm(self, req: dict[str, Any]) -> None:
        s = self.session
        answer, cid = req.get("answer"), req.get("id")
        if not isinstance(answer, bool) or not isinstance(cid, str) or not cid:
            raise RequestError("confirm needs answer true or false and the question's id")
        if not s.answer(answer, cid):
            raise RequestError("nothing to confirm" if s.pending_confirm is None
                               else "that question is no longer the one waiting")

    async def _cmd_played(self, req: dict[str, Any]) -> None:
        ev = self.played.get(req.get("seq"))  # type: ignore[arg-type]
        if ev is not None:
            ev.set()

    # --- unlocked: hands-free voice mode ----------------------------------------------

    async def _cmd_voice_start(self, req: dict[str, Any]) -> None:
        if self.voice is not None:
            self.send({"event": "voice", "phase": "on"})
            return
        if self._voice_loading is not None:
            return  # "on" follows once the detector is loaded
        seat = self.seat
        holder = seat.holder
        if holder is not None and holder is not self and holder.closed:
            await holder._voice_off("disconnected")  # a dropped phone whose leaving is still under way
        if not self._take_seat():
            self.send({"event": "voice", "phase": "off", "reason": "busy"})
            self._pc_call_over("busy")
            return
        if self._owns_utterance():  # a push-to-talk still held
            self._utt = None
            await self.session.cancel_utterance()

    def _take_seat(self) -> bool:
        """Hold voice mode and start loading its detector, in one step: from here on the
        PC knows the phone is in use, and _voice_off lets go of it. False when another
        phone holds it."""
        seat = self.seat
        if seat.holder is not None and seat.holder is not self:
            return False
        seat.holder = self
        self._cancel_limit()
        # Loading the detector can take a while (the model downloads on first use); the
        # phone's other messages, voice_stop included, are handled meanwhile.
        self._voice_loading = asyncio.create_task(self._voice_load())
        return True

    async def _voice_load(self) -> None:
        seat = self.seat
        try:
            detector = await asyncio.to_thread(seat.detector_factory, self.daemon.cfg.wake.silence_ms)
        except Exception:
            log.exception("could not load the speech detector for phone voice mode")
            detector = None
        if self._voice_loading is not asyncio.current_task():
            return  # voice_stop, lock or leaving came first
        self._voice_loading = None
        if self.closed or not self.unlocked or seat.holder is not self:
            if seat.holder is self:
                seat.holder = None
            return
        if detector is None or self.daemon.in_voice_call:  # or a call started while it loaded
            seat.holder = None
            reason = "error" if detector is None else "busy"
            self.send({"event": "voice", "phase": "off", "reason": reason})
            self._pc_call_over(reason)
            return
        self.voice = PhoneVoice(self, detector, max_samples=int(MAX_UTTERANCE_S * 16000), on_end=self._voice_off)
        self.voice.start()
        log.info("phone voice mode on")
        self.send({"event": "voice", "phase": "on"})

    async def _cmd_voice_stop(self, req: dict[str, Any]) -> None:
        if self.voice is None and self._voice_loading is None:
            self.send({"event": "voice", "phase": "off", "reason": "stopped"})
        await self._voice_off("stopped")

    async def _voice_off(self, reason: str) -> None:
        """Stop this phone's voice mode (on, or still loading) and tell it why. A turn it
        started goes on."""
        loading, self._voice_loading = self._voice_loading, None
        if loading is not None:
            loading.cancel()
        voice, self.voice = self.voice, None
        if voice is None and loading is None:
            return
        if self.seat.holder is self:
            self.seat.holder = None
        if voice is not None:
            await voice.close()
        log.info("phone voice mode off: %s", reason)
        self.send({"event": "voice", "phase": "off", "reason": reason})
        self._pc_call_over(reason)

    # --- unlocked: the Call button ---------------------------------------------------

    async def _cmd_call_start(self, req: dict[str, Any]) -> None:
        """A live ElevenLabs call from this phone, or voice mode on the PC when live
        calls are not set up. One call at a time, across the PC and every phone."""
        call_id = req.get("id")
        if not isinstance(call_id, int) or isinstance(call_id, bool):
            call_id = None
        await self._hang_up_left_over()
        d = self.daemon
        holder = self.seat.holder
        if holder is not None and holder is not self and holder.closed:
            await holder._voice_off("disconnected")  # a dropped phone whose leaving is still under way
        if d.in_voice_call or (self.seat.holder is not None and self.seat.holder is not self):
            self.send(_call_event(call_id, phase="off", reason="busy"))
            return
        if not d.live_calls_ready:
            self._voice_mode(call_id)
            await self._cmd_voice_start(req)
            return
        call = PhoneCall(self, self.call_hosts, owner=self._session, call_id=call_id)
        self.call, self.call_mode = call, "phone"
        try:
            await d.start_phone_call(call)
        except DaemonRequestError as exc:
            self.call = self.call_mode = None
            busy = d.in_voice_call or not d.quiet()
            self.send(call.event(phase="off", reason="busy" if busy else "error", text=str(exc)))
            return
        log.info("phone call starting")

    async def _hang_up_left_over(self) -> None:
        """A phone asks for a call only when it has none, so a call the PC still holds
        for it (just ending, or waiting for it after a drop) is over: finish it first."""
        if self.call_mode == "pc":
            await self._voice_off("stopped")
        d = self.daemon
        left = d.call_transport
        if isinstance(left, PhoneCall) and (left.client is self or self._owns(left)):
            left.close("replaced")  # its "end" carries its own call id: the phone ignores it
            if d.call_is(left):
                await d._stop_voice_call()

    def _voice_mode(self, call_id: int | None) -> None:
        self.call_mode, self._pc_call_id = "pc", call_id
        self.send(_call_event(call_id, phase="connect", mode="pc"))

    async def _cmd_call_end(self, req: dict[str, Any]) -> None:
        if self.call_mode == "pc":
            await self._voice_off("stopped")
        elif self.call is not None or self._claim_call() is not None:
            await self._end_call("stopped")

    async def _cmd_call_event(self, req: dict[str, Any]) -> None:
        call = self.call or self._claim_call()
        if call is None:
            return  # late, after the call ended: the call_state that comes with it gets the answer
        try:
            call.feed(req.get("event"))
        except ValueError as exc:
            raise RequestError(str(exc)) from None

    async def _cmd_call_state(self, req: dict[str, Any]) -> None:
        call = self.call or self._claim_call()
        if call is None:
            if req.get("phase") == "active":
                # A phone back from a drop whose call the PC let go: it must hang up.
                call_id = req.get("id")
                self.send(_call_event(call_id if isinstance(call_id, int) else None, phase="end", reason="gone"))
            return
        try:
            call.state(req.get("phase"), req.get("reason", ""))
        except ValueError as exc:
            raise RequestError(str(exc)) from None

    def _owns(self, call: PhoneCall) -> bool:
        return bool(self._session) and call.owner == self._session

    def _claim_call(self) -> PhoneCall | None:
        """This phone back on a new connection, still in the call it had: take it over."""
        call = self.daemon.call_transport
        if not isinstance(call, PhoneCall) or call.ended.is_set() or call.client is self or not self._owns(call):
            return None
        self._adopt(call)
        return call

    def _adopt(self, call: PhoneCall) -> None:
        old = call.client
        if old is not None and old.call is call:
            old.call = old.call_mode = None
        self.call, self.call_mode = call, "phone"
        call.attach(self)

    def _park_call(self) -> None:
        """This connection is going: its call waits for the phone to come back, or ends."""
        call = self.call
        if call is None:
            return
        self.call = self.call_mode = None
        if call.client is self:
            call.detach()

    async def _end_call(self, reason: str) -> None:
        """End this phone's live call on the PC (tools already running finish)."""
        call = self.call
        if call is None:
            return
        call.close(reason)
        if self.daemon.call_is(call):
            await self.daemon._stop_voice_call()

    def call_over(self, call: PhoneCall, error: str = "") -> None:
        """The daemon's call controller is done with this phone's call."""
        if self.call is not call:
            return
        self.call = self.call_mode = None
        if call.unsigned and error and self.listening:
            # No signed URL (ElevenLabs unreachable, the key or CLI login gone): the same
            # Call goes on as voice mode on the PC.
            log.warning("phone call: no call URL from ElevenLabs (%s); using voice mode on the PC", error)
            self._voice_mode(call.call_id)
            # At once, before the call's end lets the PC's listener start: the phone
            # never stops being in use.
            if not self._take_seat():  # a phone that left may still be letting go of it
                self._fallback = asyncio.create_task(self._cmd_voice_start({}))
            return
        ev = call.event(phase="end")
        if error:
            ev["error"] = error
        self.send(ev)

    def _pc_call_over(self, reason: str) -> None:
        if self.call_mode == "pc":
            self.call_mode = None
            self.send(_call_event(self._pc_call_id, phase="end", reason=reason))

    # --- unlocked: catching up after a drop ------------------------------------------

    async def _cmd_sync(self, req: dict[str, Any]) -> None:
        after = req.get("after", 0)
        if not isinstance(after, int) or isinstance(after, bool) or after < 0:
            raise RequestError("sync needs after: the last n seen, or 0")
        ring = self.daemon.ring
        events, gap = ring.since(after)
        for ev in events:
            self.send(ev)
        self.send({"event": "synced", "last": ring.last, "gap": gap})

    def _cancel_limit(self) -> None:
        if self._limit is not None:
            self._limit.cancel()
            self._limit = None

    async def _drop_utterance(self, why: str) -> None:
        self._cancel_limit()
        self._utt = None
        await self.session.cancel_utterance()
        self.send({"event": "error", "text": why, "cmd": "ptt_start"})

    async def _expire(self, utt: Any) -> None:
        if self._utt is utt and self._owns_utterance():
            await self._drop_utterance("talked for too long; that was not sent")

    def _spawn(self, coro: Any) -> asyncio.Task[Any]:
        task = asyncio.create_task(coro)
        self._turns.add(task)
        task.add_done_callback(self._turns.discard)
        return task

    async def _turn(self, text: str | None) -> None:
        """One turn whose reply plays on this phone."""
        s = self.session
        self._seq += 1
        out = PhoneOut(self, self._seq, hands_free=self.seat.holder is self)
        try:
            if text is None:
                res = await s.end_utterance(out=out)
            else:
                await self.daemon.ready.wait()
                if self.daemon.in_voice_call:
                    self.send({"event": "error", "text": CALL_BUSY, "cmd": "say"})
                    return
                res = await s.run_turn(text, out=out)
        finally:
            self.played.pop(out.seq, None)
            if out.hands_free:
                self.daemon.phone_use_changed()
        final: dict[str, Any] = {"event": "done", "ok": res.error is None, "reply": res.reply,
                                 "timing": res.timing, "cancelled": res.cancelled}
        if res.error is not None:
            final["error"] = res.error
        self.send(final)


# --- the server ------------------------------------------------------------------------


class Request:
    def __init__(self, method: str, path: str, headers: dict[str, str]) -> None:
        self.method = method
        self.path = path
        self.headers = headers


def parse_head(raw: bytes) -> Request | None:
    try:
        text = raw.decode("latin-1")
        first, *rest = text.split("\r\n")
        method, target, version = first.split(" ")
        if not version.startswith("HTTP/1."):
            return None
    except ValueError:
        return None
    headers: dict[str, str] = {}
    for line in rest:
        if not line:
            continue
        if ":" not in line:
            return None
        k, v = line.split(":", 1)
        k = k.strip().lower()
        if k in (LOGIN_HEADER, FORWARDED_HEADER) and k in headers:
            return None  # one identity per request
        headers[k] = v.strip()
    return Request(method, target.split("?", 1)[0], headers)


class WebServer:
    def __init__(
        self,
        daemon: Daemon,
        cfg: WebConfig,
        *,
        logins: set[str] | None = None,
        own_ips: set[str] | None = None,
        peer_ok: Callable[[socket.socket], bool] | None = None,
        host: str = "127.0.0.1",
        phones: Path | None = None,
        serve_status_fn: Callable[[], Awaitable[dict[str, Any] | None]] | None = None,
    ) -> None:
        self.daemon = daemon
        self.cfg = cfg
        self.logins = set(logins) if logins is not None else None
        # This PC's tailnet addresses: requests from them are local programs, not a phone.
        self.own_ips = {ipaddress.ip_address(ip) for ip in own_ips} if own_ips is not None else None
        self.peer_ok = peer_ok or (lambda sock: peer_uid(sock) == cfg.proxy_uid)
        self.host = host
        self.port = cfg.port
        self.headers = {**HEADERS, "Content-Security-Policy": content_policy(cfg.call_hosts)}
        self.clients: set[WebClient] = set()
        self.voice = VoiceSeat(on_change=daemon.phone_use_changed)  # one phone at a time talks hands-free
        # The page's own origins: web.origins plus what `tailscale serve` publishes. One set,
        # updated in place: every connection checks passkeys against the current one.
        self._configured = {o.strip().rstrip("/") for o in cfg.origins if o.strip()}
        self._published: set[str] = set()
        self.origins: set[str] = set(self._configured)
        self._serve_status = serve_status_fn or serve_status
        self._origins_read = -1e9
        self.passkeys: Passkeys | None = None
        if cfg.passkey:
            self.passkeys = Passkeys(rp_id=cfg.rp_id.strip().lower(), lock_after_s=cfg.lock_after_s,
                                     max_unlock_s=cfg.max_unlock_s,
                                     store=PhoneStore(phones))
        self._server: asyncio.Server | None = None
        self._conns: set[asyncio.Task[Any]] = set()
        self._sweeper: asyncio.Task[None] | None = None

    async def start(self) -> None:
        status: dict[str, Any] | None = None
        if self.logins is None:
            self.logins = set(self.cfg.allowed_logins)
            if not self.logins:
                status = await tailnet_status()
                if owner := owner_login(status):
                    self.logins = {owner}
        if self.own_ips is None:
            status = status if status is not None else await tailnet_status()
            self.own_ips = own_addresses(status)
        if self.passkeys is not None and not self.passkeys.rp_id:
            status = status if status is not None else await tailnet_status()
            self.passkeys.rp_id = dns_name(status)
        self._server = await asyncio.start_server(self._conn, self.host, self.port, limit=MAX_HEAD)
        self.port = self._server.sockets[0].getsockname()[1]
        await self._read_origins()
        self._sweeper = asyncio.create_task(self._sweep())
        log.info("phone page on http://%s:%d for %s", self.host, self.port, ", ".join(sorted(self.origins)) or "nobody")

    def _problem(self) -> str | None:
        if not self.logins:
            return "no Tailscale login is allowed; the phone page refuses everyone"
        if not self.own_ips:
            return "could not read this PC's tailnet addresses; the phone page refuses everyone"
        if not self.origins:
            return (f"`tailscale serve` does not lead to port {self.port} and web.origins is empty; "
                    "the phone page refuses everyone")
        if self.passkeys is not None and not self.passkeys.rp_id:
            return "could not read this PC's Tailscale name; phones cannot unlock the page"
        return None

    async def _read_origins(self) -> None:
        """The addresses `tailscale serve` publishes this server at, plus web.origins.
        They can change while the daemon runs, so an unknown origin reads them again (now
        and then), and one no longer published stops counting."""
        self._origins_read = monotonic()
        status = await self._serve_status()
        if status is not None:  # unreadable for a moment: keep what was found before
            self._published = page_origins(status, self.port)
        self.origins.clear()
        self.origins.update(self._configured | self._published)
        problem = self._problem()
        if problem is not None:
            self.daemon.errors["web"] = problem
        else:
            self.daemon.errors.pop("web", None)

    async def _sweep(self) -> None:
        """Now and then: follow `tailscale serve` changes and lock phones that must be."""
        while True:
            await asyncio.sleep(SWEEP_S)
            try:
                await self._read_origins()
                await self.recheck()
            except Exception:
                log.exception("checking the phone page failed")

    async def recheck(self) -> None:
        """Lock again every phone whose unlock ran out (web.max_unlock_s) or whose passkey
        is no longer paired (`omi phone remove` asks for this at once)."""
        if self.passkeys is None:
            return
        for c in list(self.clients):
            if c.unlocked and not c.closed and (why := self.passkeys.check(c._token)) is not None:
                log.warning("locking a phone again: %s", why)
                await c.relock(why)

    async def close(self) -> None:
        if self._sweeper is not None:
            self._sweeper.cancel()
            self._sweeper = None
        if self._server is not None:
            self._server.close()
            self._server = None
        for c in list(self.clients):
            c.abort()
        for t in list(self._conns):
            t.cancel()
        await asyncio.gather(*self._conns, return_exceptions=True)

    def allowed(self, req: Request, sock: socket.socket | None) -> str | None:
        """None when the request may be answered, else why not."""
        if sock is None or not self.peer_ok(sock):
            return "only through tailscale serve"
        ip = forwarded_for(req)
        if ip is None or not any(ip in net for net in TAILNET):
            return "only from a device on the tailnet"
        if not self.own_ips or ip in self.own_ips:
            return "only from another device, not from this PC"
        login = req.headers.get(LOGIN_HEADER, "")
        if not login or login not in (self.logins or ()):
            return "not an allowed Tailscale login"
        return None

    async def origin_ok(self, req: Request) -> bool:
        origin = req.headers.get("origin", "")
        if not origin:
            return False
        if origin not in self.origins and monotonic() - self._origins_read > ORIGINS_REFRESH_S:
            await self._read_origins()
        return origin in self.origins

    async def _conn(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        if task is not None:
            self._conns.add(task)
        sock = writer.get_extra_info("socket")
        handed_off = False
        try:
            while True:
                try:
                    raw = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), KEEPALIVE_S)
                except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, ValueError, TimeoutError,
                        ConnectionError):
                    break
                req = parse_head(raw)
                if req is None:
                    await _respond(writer, 400, b"bad request")
                    break
                if req.headers.get("content-length", "0") != "0" or "transfer-encoding" in req.headers:
                    await _respond(writer, 400, b"no request bodies")
                    break
                why = self.allowed(req, sock)
                if why is not None:
                    log.warning("phone page refused %s %s: %s", req.method, req.path, why)
                    await _respond(writer, 403, why.encode())
                    break
                if req.path == "/ws":
                    handed_off = True
                    await self._websocket(req, reader, writer)
                    return
                if req.method not in ("GET", "HEAD"):
                    await _respond(writer, 405, b"method not allowed")
                    break
                await self._static(req, writer)
                if req.headers.get("connection", "").lower() == "close":
                    break
        except (ConnectionError, asyncio.CancelledError):
            pass
        finally:
            if task is not None:
                self._conns.discard(task)
            if not handed_off:
                writer.close()

    async def _static(self, req: Request, writer: asyncio.StreamWriter) -> None:
        h = self.headers
        mascot = req.path.removeprefix("/mascot/") if req.path.startswith("/mascot/") else None
        if req.path == "/theme.css":
            body = (await asyncio.to_thread(theme_css, self.cfg.theme)).encode()
            ctype = "text/css; charset=utf-8"
        elif req.path in FILES:
            name, ctype = FILES[req.path]
            body = await asyncio.to_thread((STATIC / name).read_bytes)
        elif mascot is not None and MASCOT_FILE.fullmatch(mascot) and (MASCOT_DIR / mascot).is_file():
            body = await asyncio.to_thread((MASCOT_DIR / mascot).read_bytes)
            ctype = "text/javascript; charset=utf-8"
        else:
            await _respond(writer, 404, b"not found", keep=True, headers=h)
            return
        await _respond(writer, 200, body, ctype, keep=True, head=req.method == "HEAD", headers=h)

    async def _websocket(self, req: Request, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        h = req.headers
        key = h.get("sec-websocket-key", "")
        if (req.method != "GET" or h.get("upgrade", "").lower() != "websocket"
                or "upgrade" not in h.get("connection", "").lower() or h.get("sec-websocket-version") != "13" or not key):
            await _respond(writer, 400, b"websocket upgrade expected")
            writer.close()
            return
        if not await self.origin_ok(req):
            log.warning("phone page refused a websocket from origin %r", h.get("origin"))
            await _respond(writer, 403, b"origin not allowed")
            writer.close()
            return
        writer.write((
            "HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Accept: {accept_key(key)}\r\n\r\n"
        ).encode())
        await writer.drain()
        sock = writer.get_extra_info("socket")
        if sock is not None:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        client = WebClient(self.daemon, WebSocket(reader, writer), h.get(LOGIN_HEADER, ""),
                           device=str(forwarded_for(req) or ""), origins=self.origins,
                           passkeys=self.passkeys, seat=self.voice, call_hosts=self.cfg.call_hosts)
        self.clients.add(client)
        try:
            await client.serve()
        finally:
            self.clients.discard(client)


async def _respond(
    writer: asyncio.StreamWriter, status: int, body: bytes, ctype: str = "text/plain; charset=utf-8",
    keep: bool = False, head: bool = False, headers: dict[str, str] = HEADERS,
) -> None:
    reason = {200: "OK", 400: "Bad Request", 403: "Forbidden", 404: "Not Found", 405: "Method Not Allowed"}[status]
    lines = [f"HTTP/1.1 {status} {reason}", f"Content-Type: {ctype}", f"Content-Length: {len(body)}",
             f"Connection: {'keep-alive' if keep else 'close'}"]
    lines += [f"{k}: {v}" for k, v in headers.items()]
    writer.write(("\r\n".join(lines) + "\r\n\r\n").encode() + (b"" if head else body))
    await writer.drain()
