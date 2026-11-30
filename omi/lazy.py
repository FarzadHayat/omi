"""Speech engines that free their memory while Omi sits unused.

Parakeet and Kokoro hold about 1.5 GB between them. Wrapped here, an engine is dropped
after `idle_s` without use and loaded again on the next use (about 2 s for both, and
Session starts it the moment the user starts talking, so it mostly overlaps speech).
"""

from __future__ import annotations

import ctypes
import gc
import logging
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from time import monotonic
from typing import Any

import numpy as np

log = logging.getLogger(__name__)

CHECK_EVERY_S = 30.0  # how often a loaded engine looks at its idle time


def release_memory() -> None:
    """Hand freed heap back to the system. glibc keeps large freed blocks for reuse, so
    without this a dropped model still counts against Omi (about 1.3 GB of 1.5 GB)."""
    gc.collect()
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except (OSError, AttributeError):  # not glibc
        pass


class LazyEngine:
    """Holds one engine: loaded on first use, dropped after `idle_s` unused."""

    def __init__(self, name: str, load: Callable[[], Any], idle_s: float, engine: Any = None) -> None:
        self.name = name
        self._load = load
        self.idle_s = idle_s
        self._engine = engine
        self._lock = threading.Lock()
        self._busy = 0
        self._last = monotonic()
        self._watcher: threading.Thread | None = None
        if engine is not None:
            self._watch()

    @property
    def loaded(self) -> bool:
        return self._engine is not None

    def acquire(self) -> Any:
        with self._lock:
            if self._engine is None:
                started = monotonic()
                self._engine = self._load()
                log.info("%s loaded in %.1f s", self.name, monotonic() - started)
                self._watch()
            self._busy += 1
            return self._engine

    def release(self) -> None:
        with self._lock:
            self._busy -= 1
            self._last = monotonic()

    @contextmanager
    def use(self) -> Iterator[Any]:
        engine = self.acquire()
        try:
            yield engine
        finally:
            self.release()

    def preload(self) -> None:
        """Load now (in a thread) so the coming request does not wait for it."""
        try:
            with self.use():
                pass
        except Exception:
            log.exception("%s failed to load", self.name)

    def unload_if_idle(self, now: float | None = None) -> bool:
        with self._lock:
            now = monotonic() if now is None else now
            if self._engine is None or self._busy or now - self._last < self.idle_s:
                return False
            self._engine = None
        release_memory()
        log.info("%s unloaded after %.0f s unused", self.name, self.idle_s)
        return True

    def _watch(self) -> None:
        """One watcher thread while an engine is loaded. Called with the lock held; the
        watcher also decides to end under the lock, so a reload never goes unwatched."""
        if self.idle_s <= 0 or self._watcher is not None:
            return

        def run() -> None:
            while True:
                time.sleep(min(CHECK_EVERY_S, self.idle_s))
                self.unload_if_idle()
                with self._lock:
                    if self._engine is None:
                        self._watcher = None
                        return

        self._watcher = threading.Thread(target=run, name=f"omi-unload-{self.name}", daemon=True)
        self._watcher.start()


class LazySTT(LazyEngine):
    def transcribe(self, pcm: np.ndarray) -> str:
        with self.use() as engine:
            return engine.transcribe(pcm)


class LazyStreamingSTT(LazySTT):
    """A streaming engine stays held from start() to finish(), so it is never dropped
    mid-utterance. Session calls these from one thread, in order."""

    _held: Any = None

    def start(self) -> None:
        self._drop_held()
        self._held = self.acquire()
        self._held.start()

    def feed(self, pcm: np.ndarray) -> str:
        engine = self._held
        if engine is None:  # feed without start: begin an utterance like the engine would
            self.start()
            engine = self._held
        return engine.feed(pcm)

    def finish(self) -> str:
        engine = self._held
        if engine is None:
            return ""
        try:
            return engine.finish()
        finally:
            self._drop_held()

    def _drop_held(self) -> None:
        if self._held is not None:
            self._held = None
            self.release()


class LazyTTS(LazyEngine):
    """Local TTS. Voice and speed changes are kept, so a reload speaks the same way."""

    def __init__(self, name: str, cfg: Any, create: Callable[[Any], Any], idle_s: float,
                 engine: Any = None) -> None:
        self.cfg = cfg
        super().__init__(name, lambda: create(self.cfg), idle_s, engine)

    @property
    def sample_rate(self) -> int:
        with self.use() as engine:
            return engine.sample_rate

    def synth(self, text: str) -> Iterator[np.ndarray]:
        with self.use() as engine:
            yield from engine.synth(text)

    @property
    def set_voice(self) -> Callable[[str], None]:
        # Only Kokoro switches voice in place; hasattr() must say so without loading it.
        if self.cfg.engine != "kokoro":
            raise AttributeError("set_voice")
        return self._set_voice

    def _set_voice(self, voice: str) -> None:
        with self.use() as engine:
            engine.set_voice(voice)  # checks the name
        self.cfg = replace(self.cfg, kokoro_voice=voice)

    def set_speed(self, speed: float) -> None:
        self.cfg = replace(self.cfg, speed=speed)
        engine = self._engine
        if engine is not None and hasattr(engine, "set_speed"):
            engine.set_speed(speed)
