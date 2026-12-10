"""Pitch-preserving tempo adjustment for streaming mono speech."""

from __future__ import annotations

import ctypes as c
from functools import cache

import numpy as np

CALL_TAIL_IDLE_S = 0.25


@cache
def load_sonic() -> c.CDLL:
    try:
        lib = c.CDLL("libsonic.so.0")
    except OSError:
        raise RuntimeError("Changing live call speed requires libsonic.") from None
    pointer = c.POINTER(c.c_float)
    bindings = (
        (lib.sonicCreateStream, c.c_void_p, [c.c_int, c.c_int]),
        (lib.sonicDestroyStream, None, [c.c_void_p]),
        (lib.sonicSetSpeed, None, [c.c_void_p, c.c_float]),
        (lib.sonicWriteFloatToStream, c.c_int, [c.c_void_p, pointer, c.c_int]),
        (lib.sonicSamplesAvailable, c.c_int, [c.c_void_p]),
        (lib.sonicReadFloatFromStream, c.c_int, [c.c_void_p, pointer, c.c_int]),
        (lib.sonicFlushStream, c.c_int, [c.c_void_p]),
    )
    for fn, result, arguments in bindings:
        fn.restype = result
        fn.argtypes = arguments
    return lib


class SpeechTempo:
    def __init__(self, sample_rate: int) -> None:
        self.sample_rate = sample_rate
        self._lib: c.CDLL | None = None
        self._stream: int | None = None

    @property
    def active(self) -> bool:
        return self._stream is not None

    def feed(self, pcm: np.ndarray, speed: float) -> np.ndarray:
        if speed == 1.0:
            return np.concatenate((self.flush(), pcm)) if self.active else pcm
        if self._stream is None:
            self._lib = load_sonic()
            self._stream = self._lib.sonicCreateStream(self.sample_rate, 1)
            if not self._stream:
                raise RuntimeError("Could not start live speech speed adjustment.")
        assert self._lib is not None
        self._lib.sonicSetSpeed(self._stream, speed)
        pcm = np.ascontiguousarray(pcm, dtype=np.float32)
        if not self._lib.sonicWriteFloatToStream(self._stream, pcm.ctypes.data_as(c.POINTER(c.c_float)), pcm.size):
            raise RuntimeError("Could not adjust live speech speed.")
        return self._read()

    def flush(self) -> np.ndarray:
        if self._stream is None:
            return np.empty(0, np.float32)
        assert self._lib is not None
        try:
            if not self._lib.sonicFlushStream(self._stream):
                raise RuntimeError("Could not finish live speech speed adjustment.")
            return self._read()
        finally:
            self.discard()

    def discard(self) -> None:
        if self._stream is not None:
            assert self._lib is not None
            self._lib.sonicDestroyStream(self._stream)
            self._stream = None

    def _read(self) -> np.ndarray:
        assert self._lib is not None and self._stream is not None
        pcm = np.empty(self._lib.sonicSamplesAvailable(self._stream), np.float32)
        if pcm.size == 0:
            return pcm
        size = self._lib.sonicReadFloatFromStream(self._stream, pcm.ctypes.data_as(c.POINTER(c.c_float)), pcm.size)
        return pcm[:size]
