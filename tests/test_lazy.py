"""Speech engines dropped after idle time and loaded again on use (omi.lazy)."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from time import monotonic

import numpy as np

from omi.lazy import LazySTT, LazyStreamingSTT, LazyTTS


class Engine:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.sample_rate = 24000
        self.voice = "af_heart"
        self.speed = 1.0

    def transcribe(self, pcm: np.ndarray) -> str:
        return "hello"

    def start(self) -> None:
        self.calls.append("start")

    def feed(self, pcm: np.ndarray) -> str:
        self.calls.append("feed")
        return "hel"

    def finish(self) -> str:
        self.calls.append("finish")
        return "hello"

    def synth(self, text: str):
        yield np.zeros(10, dtype=np.float32)

    def set_voice(self, voice: str) -> None:
        if voice == "nope":
            raise ValueError("unknown voice")
        self.voice = voice

    def set_speed(self, speed: float) -> None:
        self.speed = speed


def counting_loader():
    made: list[Engine] = []

    def load() -> Engine:
        made.append(Engine())
        return made[-1]

    return made, load


def test_unloads_only_after_idle_and_reloads_on_use():
    made, load = counting_loader()
    stt = LazySTT("stt", load, idle_s=60, engine=load())
    assert not stt.unload_if_idle()  # just used
    assert stt.unload_if_idle(monotonic() + 61) and not stt.loaded
    assert stt.transcribe(np.zeros(16000, np.float32)) == "hello"
    assert len(made) == 2 and stt.loaded


def test_zero_idle_never_starts_a_watcher():
    _, load = counting_loader()
    stt = LazySTT("stt", load, idle_s=0, engine=load())
    assert stt._watcher is None


def test_watcher_unloads_in_the_background(monkeypatch):
    import omi.lazy

    monkeypatch.setattr(omi.lazy, "CHECK_EVERY_S", 0.05)
    _, load = counting_loader()
    stt = LazySTT("stt", load, idle_s=0.1, engine=load())
    deadline = monotonic() + 3
    while stt.loaded and monotonic() < deadline:
        threading.Event().wait(0.05)
    assert not stt.loaded
    stt.preload()  # a reload gets a new watcher
    while stt.loaded and monotonic() < deadline + 3:
        threading.Event().wait(0.05)
    assert not stt.loaded


def test_streaming_utterance_holds_the_engine():
    made, load = counting_loader()
    stt = LazyStreamingSTT("stt", load, idle_s=60, engine=load())
    stt.start()
    stt.feed(np.zeros(160, np.float32))
    assert not stt.unload_if_idle(monotonic() + 999)  # mid-utterance
    assert stt.finish() == "hello"
    assert made[0].calls == ["start", "feed", "finish"]
    assert stt.unload_if_idle(monotonic() + 999)


@dataclass
class TtsCfg:
    engine: str = "kokoro"
    kokoro_voice: str = "af_heart"
    speed: float = 1.0


def test_tts_keeps_voice_and_speed_across_a_reload():
    seen: list[TtsCfg] = []

    def create(cfg: TtsCfg) -> Engine:
        seen.append(cfg)
        e = Engine()
        e.voice, e.speed = cfg.kokoro_voice, cfg.speed
        return e

    tts = LazyTTS("voice", TtsCfg(), create, idle_s=60, engine=create(TtsCfg()))
    tts.set_voice("bm_george")
    tts.set_speed(1.3)
    assert tts.unload_if_idle(monotonic() + 61)
    assert list(tts.synth("hi")) and tts.sample_rate == 24000
    assert seen[-1].kokoro_voice == "bm_george" and seen[-1].speed == 1.3


def test_only_kokoro_offers_set_voice():
    assert hasattr(LazyTTS("v", TtsCfg(), lambda c: Engine(), 60), "set_voice")
    assert not hasattr(LazyTTS("v", TtsCfg(engine="piper"), lambda c: Engine(), 60), "set_voice")
