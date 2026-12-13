"""Fakes for the component contracts, with controllable delays, so the turn pipeline
can be tested and timed without models or speakers."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import time
from collections.abc import AsyncIterator, Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa

from omi.events import BrainEvent, TextDelta, TurnContext, TurnDone, WorkerEvent
from omi.memory.base import Hit
from omi.tools.base import Tool, ToolRegistry, ToolResult

SR = 16000


class FakeSTT:
    def __init__(self, text: str = "hello there", delay: float = 0.0) -> None:
        self.text = text
        self.delay = delay
        self.calls = 0

    def transcribe(self, pcm: np.ndarray) -> str:
        self.calls += 1
        time.sleep(self.delay)
        return self.text


class FakeTTS:
    """Yields `seconds_per_word` of audio per word, after `delay` seconds of 'compute'."""

    def __init__(self, delay: float = 0.0, seconds_per_word: float = 0.05, name: str = "fake") -> None:
        self.sample_rate = SR
        self.delay = delay
        self.seconds_per_word = seconds_per_word
        self.name = name
        self.calls: list[tuple[float, str]] = []

    def synth(self, text: str) -> Iterator[np.ndarray]:
        self.calls.append((time.perf_counter(), text))
        time.sleep(self.delay)
        n = max(1, int(len(text.split()) * self.seconds_per_word * SR))
        yield np.full(n, 0.1, dtype=np.float32)


class CaptureOut:
    """AudioOut that records writes and simulates real-time playback.
    `speed` > 1 plays faster than real time so tests stay quick."""

    def __init__(self, speed: float = 1.0) -> None:
        self.speed = speed
        self.writes: list[tuple[float, int]] = []  # (time, samples)
        self.starts: list[float] = []
        self.stops: list[float] = []
        self.drains: list[float] = []
        self.sample_rate = SR
        self._play_until = 0.0
        self._stopped = asyncio.Event()

    async def start(self, sample_rate: int) -> None:
        self.sample_rate = sample_rate
        self.starts.append(time.perf_counter())
        self._stopped = asyncio.Event()

    async def write(self, pcm: np.ndarray) -> None:
        now = time.perf_counter()
        self.writes.append((now, len(pcm)))
        self._play_until = max(self._play_until, now) + len(pcm) / self.sample_rate / self.speed

    def play_end(self, index: int) -> float:
        """When write `index` finishes playing, given everything before it."""
        until = 0.0
        for t, n in self.writes[: index + 1]:
            until = max(until, t) + n / self.sample_rate / self.speed
        return until

    async def drain(self) -> None:
        wait = self._play_until - time.perf_counter()
        if wait > 0:
            try:
                await asyncio.wait_for(self._stopped.wait(), wait)
            except TimeoutError:
                pass
        self.drains.append(time.perf_counter())

    async def stop(self) -> None:
        self.stops.append(time.perf_counter())
        self._play_until = 0.0
        self._stopped.set()


class FakeWavOut:
    """WavOut-style AudioOut: collects audio and writes a wav on drain."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.sample_rate = SR
        self.chunks: list[np.ndarray] = []

    async def start(self, sample_rate: int) -> None:
        self.sample_rate = sample_rate

    async def write(self, pcm: np.ndarray) -> None:
        self.chunks.append(pcm)

    async def drain(self) -> None:
        data = np.concatenate(self.chunks) if self.chunks else np.zeros(0, np.float32)
        sf.write(self.path, data, self.sample_rate)

    async def stop(self) -> None:
        self.chunks.clear()


class FakeAudioIn:
    def __init__(self, seconds: float = 0.5) -> None:
        self.pcm = np.zeros(int(seconds * SR), dtype=np.float32)
        self.started = False

    async def start(self) -> None:
        self.started = True

    async def read(self) -> np.ndarray | None:
        return None

    async def stop(self) -> np.ndarray:
        self.started = False
        return self.pcm


Script = list[tuple[float, BrainEvent]]


class FakeWake:
    """The desktop wake listener as the daemon drives it: logs each real start and stop."""

    def __init__(self) -> None:
        self.active = False
        self.log: list[str] = []

    async def start(self) -> None:
        if not self.active:
            self.log.append("start")
        self.active = True

    async def stop(self) -> None:
        if self.active:
            self.log.append("stop")
        self.active = False


class FakeEndpoint:
    """A speech detector (the EndpointDetector contract) that calls a chunk speech when it
    is loud: `onset` loud chunks in a row start speech, then `silence` quiet ones end it."""

    def __init__(self, onset: int = 3, silence: int = 5, level: float = 0.02) -> None:
        self.onset, self.silence, self.level = onset, silence, level
        self.fed = 0
        self.reset()

    def reset(self) -> None:
        self._run = self._quiet = 0
        self._started = self.speaking = self.ended = False

    def feed(self, chunk: np.ndarray) -> None:
        self.fed += 1
        if self.ended:
            return
        if float(np.sqrt(np.mean(np.square(chunk)))) > self.level:
            self._run, self._quiet = self._run + 1, 0
            if self._run >= self.onset:
                self._started = self.speaking = True
        else:
            self._run, self.speaking = 0, False
            if self._started:
                self._quiet += 1
                self.ended = self._quiet >= self.silence


class FakeBrain:
    """Yields a scripted list of (delay_before, event). `script` may also be a
    callable taking the user text, for per-turn scripts."""

    def __init__(self, script: Script | Callable[[str], Script] | None = None, name: str = "fake") -> None:
        self.script = script if script is not None else [(0.0, TextDelta("Okay.")), (0.0, TurnDone())]
        self.name = name
        self.turns: list[tuple[str, TurnContext]] = []
        self.yielded: list[tuple[float, BrainEvent]] = []
        self.cancels = 0
        self.closed = False
        self.started = False
        self.started_with: str | None = None
        self._cancel = asyncio.Event()

    async def start(self, memory_context: str = "") -> None:
        self.started = True
        self.started_with = memory_context

    async def turn(self, user_text: str, ctx: TurnContext) -> AsyncIterator[BrainEvent]:
        self.turns.append((user_text, ctx))
        self._cancel = asyncio.Event()
        script = self.script(user_text) if callable(self.script) else self.script
        for delay, ev in script:
            if delay:
                try:
                    await asyncio.wait_for(self._cancel.wait(), delay)
                    yield TurnDone(cancelled=True)
                    return
                except TimeoutError:
                    pass
            if self._cancel.is_set():
                yield TurnDone(cancelled=True)
                return
            self.yielded.append((time.perf_counter(), ev))
            yield ev
            if isinstance(ev, TurnDone):
                return

    async def cancel(self) -> None:
        self.cancels += 1
        self._cancel.set()

    async def close(self) -> None:
        self.closed = True


class FakeWorker:
    def __init__(self) -> None:
        self.queue: asyncio.Queue[WorkerEvent] = asyncio.Queue()
        self.submitted: list[str] = []
        self.closed = False
        self.name = "fake-worker"

    async def start(self) -> None:
        pass

    async def submit(self, task: str) -> str:
        self.submitted.append(task)
        return f"job{len(self.submitted)}"

    async def events(self) -> AsyncIterator[WorkerEvent]:
        while True:
            yield await self.queue.get()

    def push(self, ev: WorkerEvent) -> None:
        self.queue.put_nowait(ev)

    async def cancel(self, job_id: str | None = None) -> None:
        pass

    async def close(self) -> None:
        self.closed = True


@dataclass
class FakeMemory:
    profile: str = "The user is called Sam."
    facts: list[Hit] = field(default_factory=list)
    logged: list[tuple[str, str, str]] = field(default_factory=list)
    ended: list[tuple[str, str]] = field(default_factory=list)

    def context(self) -> str:
        return self.profile

    def recall(self, query: str, k: int = 4) -> list[Hit]:
        return [h for h in self.facts if any(w in h.text.lower() for w in query.lower().split())][:k]

    def save_fact(self, name: str, body: str, description: str = "", type: str = "user") -> str:
        self.facts.append(Hit("fact", name, body, f"facts/{name}.md"))
        return f"facts/{name}.md"

    def forget(self, query: str) -> list[str]:
        return []

    def log_turn(self, session_id: str, role: str, text: str) -> None:
        self.logged.append((session_id, role, text))

    def end_session(self, session_id: str, digest: str) -> None:
        self.ended.append((session_id, digest))


@dataclass
class Route:
    tool: str
    args: dict[str, Any]
    ack: str


class FakeRouter:
    def __init__(self, routes: dict[str, Route] | None = None) -> None:
        self.routes = routes or {}

    def __call__(self, text: str) -> Route | None:
        return self.routes.get(text.lower().strip(" .!?"))


def make_registry(calls: list[tuple[str, dict[str, Any]]] | None = None) -> ToolRegistry:
    """A registry with a reversible volume tool, a destructive close tool and a
    failing tool."""
    calls = calls if calls is not None else []
    reg = ToolRegistry()

    async def set_volume(level: int) -> ToolResult:
        calls.append(("set_volume", {"level": level}))
        return ToolResult(True, f"Volume is {level} percent.")

    async def close_window() -> ToolResult:
        calls.append(("close_window", {}))
        return ToolResult(True, "Closed the window.")

    async def broken() -> ToolResult:
        raise RuntimeError("boom")

    obj = {"type": "object", "properties": {}}
    reg.register(Tool("set_volume", "Set volume.", obj, "reversible", set_volume))
    reg.register(Tool("close_window", "Close the window.", obj, "destructive", close_window, lambda a: "Close the window?"))
    reg.register(Tool("broken", "Always fails.", obj, "reversible", broken))
    return reg


class Events:
    """Collects emitted events with timestamps."""

    def __init__(self) -> None:
        self.items: list[tuple[float, dict[str, Any]]] = []

    async def __call__(self, ev: dict[str, Any]) -> None:
        self.items.append((time.perf_counter(), ev))

    def kinds(self, kind: str) -> list[dict[str, Any]]:
        return [e for _, e in self.items if e.get("event") == kind]

    def states(self) -> list[str]:
        return [e["state"] for e in self.kinds("state")]

    def first_time(self, pred: Callable[[dict[str, Any]], bool]) -> float | None:
        return next((t for t, e in self.items if pred(e)), None)


# --- a phone's passkey ------------------------------------------------------------------


def cbor_encode(obj: Any) -> bytes:
    """Just enough CBOR to build WebAuthn test data (ints, bytes, text, lists, maps, bools, null)."""

    def head(major: int, n: int) -> bytes:
        if n < 24:
            return bytes([major << 5 | n])
        for info, size in ((24, 1), (25, 2), (26, 4), (27, 8)):
            if n < 1 << (8 * size):
                return bytes([major << 5 | info]) + n.to_bytes(size, "big")
        raise ValueError(n)

    if obj is False or obj is True or obj is None:
        return bytes([0xF4 if obj is False else 0xF5 if obj is True else 0xF6])
    if isinstance(obj, int):
        return head(0, obj) if obj >= 0 else head(1, -1 - obj)
    if isinstance(obj, bytes):
        return head(2, len(obj)) + obj
    if isinstance(obj, str):
        raw = obj.encode()
        return head(3, len(raw)) + raw
    if isinstance(obj, list):
        return head(4, len(obj)) + b"".join(cbor_encode(x) for x in obj)
    if isinstance(obj, dict):
        return head(5, len(obj)) + b"".join(cbor_encode(k) + cbor_encode(v) for k, v in obj.items())
    raise TypeError(obj)


class FakeAuthenticator:
    """A phone's platform authenticator: a real ES256 (-7) or RS256 (-257) key that makes
    WebAuthn registration and assertion responses in the shape the phone page sends them.
    Every keyword lets a test break one part on purpose."""

    UP, UV, AT = 0x01, 0x04, 0x40

    def __init__(self, alg: int = -7, rp_id: str = "127.0.0.1") -> None:
        self.alg = alg
        self.rp_id = rp_id
        self.cred_id = os.urandom(16)
        self.count = 0
        if alg == -7:
            self.key = ec.generate_private_key(ec.SECP256R1())
        else:
            self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    @staticmethod
    def b64(data: bytes) -> str:
        return base64.urlsafe_b64encode(data).rstrip(b"=").decode()

    @property
    def id(self) -> str:
        return self.b64(self.cred_id)

    def cose(self) -> dict[int, Any]:
        pub = self.key.public_key().public_numbers()
        if self.alg == -7:
            return {1: 2, 3: -7, -1: 1, -2: pub.x.to_bytes(32, "big"), -3: pub.y.to_bytes(32, "big")}
        return {1: 3, 3: -257, -1: pub.n.to_bytes(256, "big"), -2: pub.e.to_bytes(3, "big")}

    def spki(self) -> str:
        return self.b64(self.key.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo))

    def entry(self, login: str, name: str = "Test phone") -> dict[str, Any]:
        """The phones.json entry a successful registration would save."""
        return {"id": self.id, "alg": self.alg, "public_key": self.spki(), "sign_count": self.count,
                "name": name, "login": login, "created": "2026-01-01T00:00:00+00:00",
                "last_used": "2026-01-01T00:00:00+00:00"}

    def _client_data(self, kind: str, challenge: str, origin: str) -> bytes:
        return json.dumps({"type": kind, "challenge": challenge, "origin": origin, "crossOrigin": False}).encode()

    def _auth_data(self, rp_id: str | None, flags: int, count: int, attested: bytes = b"") -> bytes:
        return hashlib.sha256((rp_id or self.rp_id).encode()).digest() + bytes([flags]) + count.to_bytes(4, "big") + attested

    def _sign(self, data: bytes) -> bytes:
        if self.alg == -7:
            return self.key.sign(data, ec.ECDSA(hashes.SHA256()))
        return self.key.sign(data, padding.PKCS1v15(), hashes.SHA256())

    def register(self, challenge: str, origin: str, *, kind: str = "webauthn.create", rp_id: str | None = None,
                 flags: int = UP | UV | AT, cose: dict | None = None, name: str = "Pixel") -> dict[str, Any]:
        attested = bytes(16) + len(self.cred_id).to_bytes(2, "big") + self.cred_id + cbor_encode(cose or self.cose())
        att = {"fmt": "none", "attStmt": {}, "authData": self._auth_data(rp_id, flags, self.count, attested)}
        return {"cmd": "register", "id": self.id, "client_data": self.b64(self._client_data(kind, challenge, origin)),
                "attestation": self.b64(cbor_encode(att)), "name": name}

    def assertion(self, challenge: str, origin: str, *, kind: str = "webauthn.get", rp_id: str | None = None,
                  flags: int = UP | UV, count: int | None = None, cred_id: str | None = None,
                  bad_signature: bool = False) -> dict[str, Any]:
        if count is None:
            self.count += 1
            count = self.count
        client_data = self._client_data(kind, challenge, origin)
        auth = self._auth_data(rp_id, flags, count)
        sig = self._sign(auth + hashlib.sha256(client_data).digest())
        if bad_signature:
            sig = self._sign(b"something else")
        return {"cmd": "unlock", "id": cred_id or self.id, "client_data": self.b64(client_data),
                "auth_data": self.b64(auth), "signature": self.b64(sig)}
