"""Omi changes its own settings by voice."""

from __future__ import annotations

import asyncio

import pytest

from omi import settings_tool
from omi.config import Config
from omi.daemon import Daemon
from omi.events import State
from omi.session import Session
from omi.tools.base import NOT_CONFIRMED, ToolRegistry
from tests.fakes import CaptureOut, FakeBrain, FakeSTT, FakeTTS


class _Wake:
    def __init__(self) -> None:
        self.active = False
        self.looking_active = False

    async def start(self) -> None:
        self.active = True

    async def stop(self) -> None:
        self.active = False


@pytest.fixture
async def daemon(tmp_path, monkeypatch):
    session = Session(stt=FakeSTT(), tts=FakeTTS(), brain=FakeBrain(), registry=ToolRegistry(),
                      router=lambda _: None, out=CaptureOut(), state_dir=tmp_path)
    d = Daemon(session, Config(), socket_path=tmp_path / "s.sock", wake=_Wake())
    saved: list = []
    monkeypatch.setattr(d, "_persist", lambda section, key, value, save: saved.append((section, key, value, save)))
    d.saved = saved
    monkeypatch.setattr(settings_tool, "AFTER_TURN_POLL_S", 0.01)
    yield d
    await session.close()


async def test_reads_current_settings(daemon):
    tool = settings_tool.settings_tool(daemon)
    everything = await tool.fn()
    assert everything.ok and "wake.enabled on" in everything.text
    one = await tool.fn(key="audio.sounds")
    assert one.ok and one.text.startswith("audio.sounds is on")
    assert not (await tool.fn(key="name", value="x")).ok


async def test_changes_now_and_saves(daemon):
    tool = settings_tool.settings_tool(daemon)
    res = await tool.fn(key="audio.sounds", value="disable")
    assert res.ok and daemon.cfg.audio.sounds is False
    assert ("audio", "sounds", False, True) in daemon.saved
    assert (await tool.fn(key="audio.sounds", value="off")).text == "audio.sounds is already off."
    assert not (await tool.fn(key="audio.sounds", value="loud")).ok


async def test_changes_the_mascot_by_its_spoken_name(daemon):
    tool = settings_tool.settings_tool(daemon)
    res = await tool.fn(key="ui.mascot", value="Kitty")
    assert res.ok and daemon.cfg.ui.mascot == "cat"
    assert ("ui", "mascot", "cat", True) in daemon.saved
    assert (await tool.fn(key="ui.mascot")).text.startswith("ui.mascot is cat")
    bad = await tool.fn(key="ui.mascot", value="dragon")
    assert not bad.ok and "omi, owl" in bad.text
    assert daemon.cfg.ui.mascot == "cat"


async def test_turning_off_listening_waits_for_the_reply(daemon):
    tool = settings_tool.settings_tool(daemon)
    daemon.session.state = State.SPEAKING
    res = await tool.fn(key="wake.enabled", value="off")
    assert res.ok and "once I finish" in res.text
    await asyncio.sleep(0.05)
    assert daemon.cfg.wake.enabled is True  # still saying the reply
    daemon.session.state = State.IDLE
    for _ in range(50):
        if not daemon.cfg.wake.enabled:
            break
        await asyncio.sleep(0.01)
    assert daemon.cfg.wake.enabled is False and daemon.wake.active is False


async def test_says_how_to_reach_omi_when_nothing_listens(daemon):
    daemon.cfg.wake.look_to_talk = False
    res = await settings_tool.settings_tool(daemon).fn(key="wake.enabled", value="off")
    assert "hold Super+Alt+V" in res.text


async def test_risky_changes_need_a_yes(daemon):
    reg = ToolRegistry()
    reg.register(settings_tool.settings_tool(daemon))
    asked: list[str] = []

    async def no(question: str) -> bool:
        asked.append(question)
        return False

    res = await reg.call("omi_settings", {"key": "brain.worker_mode", "value": "unrestricted"}, confirm=no)
    assert res.text == NOT_CONFIRMED and asked and daemon.cfg.brain.worker_mode == "auto"
    assert (await reg.call("omi_settings", {"key": "audio.sounds", "value": "off"}, confirm=no)).ok
    assert len(asked) == 1


async def test_reading_a_setting_lists_its_options(daemon):
    tool = settings_tool.settings_tool(daemon)
    voice = await tool.fn(key="tts.voice")
    assert voice.ok and "af_heart, af_bella" in voice.text and "bm_george" in voice.data["options"]
    daemon.cfg.tts.engine = "openai"
    assert "shimmer" in (await tool.fn(key="tts.voice")).data["options"]
    engines = await tool.fn(key="tts.engine")
    assert engines.data["options"] == ["kokoro", "piper", "openai", "elevenlabs"]
    assert (await tool.fn(key="stt.engine")).data["options"][:3] == ["parakeet", "nemotron", "moonshine"]
    daemon.cfg.brain.talker = "claude"
    assert (await tool.fn(key="brain.model")).data["options"] == ["haiku", "sonnet", "opus"]
    assert (await tool.fn(key="wake.call_mode")).data["options"] == ["auto", "continuous", "single"]
    assert (await tool.fn(key="wake.sensitivity")).data["options"] == ["low", "medium", "high"]
    assert "auto" in (await tool.fn(key="brain.talker")).data["options"]
    assert (await tool.fn(key="audio.sounds")).text == "audio.sounds is on. Options: on, off."


async def test_lists_elevenlabs_voices_by_name(daemon, monkeypatch):
    async def voices(_key_env):
        return [("id1", "Sarah"), ("id2", "Roger")]

    monkeypatch.setattr("omi.elevenlabs.list_voices", voices)
    daemon.cfg.tts.engine = "elevenlabs"
    daemon.cfg.tts.elevenlabs_voice_id = "id2"
    res = await settings_tool.settings_tool(daemon).fn(key="tts.voice")
    assert res.text == "tts.voice is id2 (Roger). Options: id1 (Sarah), id2 (Roger)."


async def test_picks_an_elevenlabs_voice_by_name(daemon, monkeypatch):
    async def voices(_key_env):
        return [("id1", "Brian - Relatable Everyman"), ("id2", "Bella - Bright")]

    monkeypatch.setattr("omi.elevenlabs.list_voices", voices)
    daemon.cfg.tts.engine = "elevenlabs"
    tool = settings_tool.settings_tool(daemon)
    assert not (await tool.fn(key="tts.voice", value="Zed")).ok
    monkeypatch.setattr(type(daemon), "in_voice_call", property(lambda _: True))
    res = await tool.fn(key="tts.voice", value="bella")
    assert res.ok and res.text.startswith("Switching to Bella.")


async def test_next_voice_steps_through_the_list(daemon, monkeypatch):
    async def voices(_key_env):
        return [("id1", "Brian"), ("id2", "Bella")]

    monkeypatch.setattr("omi.elevenlabs.list_voices", voices)
    daemon.cfg.tts.engine = "elevenlabs"
    daemon.cfg.tts.elevenlabs_voice_id = "id2"
    res = await settings_tool.settings_tool(daemon).fn(key="tts.voice", value="next")
    assert res.ok and "Brian" in res.text
