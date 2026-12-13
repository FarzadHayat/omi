import asyncio
import json
import os
import shutil
import signal
import socket
import sys
import stat
import tempfile
import time
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from omi import cli
from omi.config import Config
from omi.daemon import VOICE_SWITCHED, Daemon
from omi.events import TextDelta, TurnDone
from omi.session import Session
from tests.fakes import (
    CaptureOut,
    FakeAudioIn,
    FakeBrain,
    FakeRouter,
    FakeSTT,
    FakeTTS,
    FakeWavOut,
    FakeWorker,
    Route,
    make_registry,
)

FIXTURE = Path(__file__).parent / "fixtures" / "speech_a.wav"


@pytest.fixture
def sock_dir():
    # Unix socket paths are limited to about 108 bytes, so not tmp_path.
    d = Path(tempfile.mkdtemp(prefix="hk", dir="/tmp"))
    yield d
    shutil.rmtree(d, ignore_errors=True)


def make_daemon(sock_dir, brain=None, **kw):
    calls: list = []
    reg = make_registry(calls)
    out = CaptureOut(speed=50)
    session = Session(
        stt=FakeSTT("turn the volume up"),
        tts=FakeTTS(),
        brain=brain or FakeBrain(),
        registry=reg,
        router=FakeRouter({"close it": Route("close_window", {}, "Closed.")}),
        out=out,
        worker=kw.pop("worker", None),
        state_dir=sock_dir,
    )
    reg.confirm = session.confirm

    async def new_brain(value):
        if value == "bad":
            raise ValueError("no such brain")
        return FakeBrain(name=value)

    d = Daemon(
        session,
        Config(),
        audio_in=FakeAudioIn(),
        factories={"brain.talker": new_brain},
        wav_out=FakeWavOut,
        socket_path=sock_dir / "run" / "omi.sock",
        **kw,
    )
    d.out = out
    d.calls = calls
    return d


@pytest.fixture
async def daemon(sock_dir):
    d = make_daemon(sock_dir)
    await d.start()
    yield d
    await d.close()


class Client:
    def __init__(self, reader, writer):
        self.reader, self.writer = reader, writer

    @classmethod
    async def open(cls, d):
        r, w = await asyncio.open_unix_connection(str(d.socket_path), limit=1 << 24)
        return cls(r, w)

    async def send(self, obj):
        raw = obj if isinstance(obj, bytes) else (json.dumps(obj) + "\n").encode()
        self.writer.write(raw)
        await self.writer.drain()

    async def line(self, timeout=3.0):
        raw = await asyncio.wait_for(self.reader.readline(), timeout)
        return json.loads(raw)

    async def until_done(self, streaming=True):
        lines = []
        while True:
            msg = await self.line()
            lines.append(msg)
            if "event" not in msg and (msg.get("done") or not msg.get("ok") or not streaming):
                return lines

    async def close(self):
        self.writer.close()


async def call(d, req):
    c = await Client.open(d)
    await c.send(req)
    lines = await c.until_done(req.get("cmd") in ("say", "wav", "ptt_stop"))
    await c.close()
    return lines


async def test_socket_permissions(daemon):
    assert stat.S_IMODE(daemon.socket_path.stat().st_mode) == 0o600
    assert stat.S_IMODE(daemon.socket_path.parent.stat().st_mode) == 0o700


async def test_elevenlabs_call_returns_the_mic_to_omi(daemon, monkeypatch, tmp_path):
    from omi import elevenlabs

    d = daemon
    entered = asyncio.Event()
    released = asyncio.Event()

    class Wake:
        active = True

        async def stop(self):
            self.active = False

        async def start(self):
            self.active = True

    async def run_call(agent_id, key_env, mic, out, *, connected, transcript, tool, context, initial_audio, playback_speed,
                       voice_id, opening, heard_user=False):
        assert agent_id == "agent_fixture" and key_env == "ELEVENLABS_API_KEY"
        assert not d.wake.active
        await connected(None)
        await transcript("assistant", "Hello from ElevenLabs.")
        entered.set()
        try:
            await asyncio.Future()
        finally:
            released.set()

    checked = []

    async def check_access(agent_id, key_env):
        checked.append((agent_id, key_env))

    monkeypatch.setattr(elevenlabs, "run_call", run_call)
    monkeypatch.setattr(elevenlabs, "check_access", check_access)
    monkeypatch.setattr("omi.daemon.is_user_client", lambda _: True)
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    d.config_path = tmp_path / "omi.toml"
    d.call_mic = FakeAudioIn
    d.wake = Wake()
    await d.ready.wait()
    assert not (await call(d, {"cmd": "call_start"}))[-1]["ok"]
    assert (await call(d, {"cmd": "set", "key": "elevenlabs.agent_id", "value": "agent_fixture", "save": True}))[-1]["ok"]
    assert (await call(d, {"cmd": "call_check"}))[-1]["ok"]
    assert checked == [("agent_fixture", "ELEVENLABS_API_KEY")]
    assert d.wake.active and not entered.is_set()
    monkeypatch.setattr("omi.daemon.is_user_client", lambda _: False)
    assert "Only you" in (await call(d, {"cmd": "call_start"}))[-1]["error"]
    monkeypatch.setattr("omi.daemon.is_user_client", lambda _: True)
    subscriber = await Client.open(d)
    try:
        await subscriber.send({"cmd": "subscribe"})
        await subscriber.until_done(streaming=False)
        assert (await call(d, {"cmd": "call_start"}))[-1]["ok"]
        await asyncio.wait_for(entered.wait(), 2)
        assert d.status()["voice_call"]["phase"] == "active"
        caption = await subscriber.line()
        while caption.get("event") != "transcript":
            caption = await subscriber.line()
        assert caption["source"] == "elevenlabs"
        assert d.session.transcript[-1]["content"] == caption["text"]
        assert (await call(d, {"cmd": "ptt_start"}))[-1]["ok"] is False
        assert (await call(d, {"cmd": "call_start"}))[-1]["voice_call"]["phase"] == "active"
        assert (await call(d, {"cmd": "stop"}))[-1]["ok"]
        assert released.is_set() and d.wake.active
        assert d.status()["voice_call"]["phase"] == "idle"
        assert (await call(d, {"cmd": "say", "text": "hello"}))[-1]["reply"] == "Okay."

        async def refuse(*args, **kwargs):
            raise elevenlabs.CallError("ElevenLabs denied access.")

        monkeypatch.setattr(elevenlabs, "run_call", refuse)
        assert (await call(d, {"cmd": "call_start"}))[-1]["ok"]
        while True:
            event = await subscriber.line()
            if event.get("event") == "voice_call" and event.get("error"):
                break
        assert event["phase"] == "idle" and event["error"] == "ElevenLabs denied access."
        assert d.wake.active
    finally:
        await subscriber.close()
    assert 'agent_id = "agent_fixture"' in d.config_path.read_text()


async def test_changing_voice_mid_call_calls_back_in_that_voice(daemon, monkeypatch):
    from omi import elevenlabs

    d = daemon
    calls = []
    connected_again = asyncio.Event()

    async def run_call(agent_id, key_env, mic, out, *, connected, transcript, tool, context, initial_audio,
                       playback_speed, voice_id, opening, heard_user=False):
        calls.append({"voice": voice_id, "opening": opening, "context": context})
        await connected(None)
        if len(calls) == 1:
            await transcript("user", "Use Brian's voice.")
            await out.write(np.zeros(160, dtype=np.float32))  # the agent says it will switch
        else:
            connected_again.set()
        await asyncio.Future()

    async def new_tts(value):
        return FakeTTS()

    monkeypatch.setattr(elevenlabs, "run_call", run_call)
    monkeypatch.setattr("omi.daemon.REDIAL_QUIET_S", 0.05)
    monkeypatch.setattr("omi.daemon.REDIAL_REPLY_S", 0.1)
    d.factories["tts.voice"] = new_tts
    d.cfg.elevenlabs.agent_id = "agent_fixture"
    d.cfg.tts.engine = "elevenlabs"
    d._overrides_agent = "agent_fixture"
    d.call_mic = FakeAudioIn
    await d.ready.wait()
    await d._start_voice_call(quiet=True)
    while not calls:
        await asyncio.sleep(0.01)
    await d._set("tts.voice", "brian_id", save=False)
    await asyncio.wait_for(connected_again.wait(), 3)
    assert [c["voice"] for c in calls] == ["21m00Tcm4TlvDq8ikWAM", "brian_id"]
    assert calls[1]["opening"] == VOICE_SWITCHED and not calls[0]["opening"]
    assert "Use Brian's voice." in calls[1]["context"]
    await d._stop_voice_call()


async def test_live_utterance_uses_omi_confirmation_and_history(daemon, monkeypatch):
    from omi import elevenlabs

    d = daemon
    d.call_mic = FakeAudioIn
    d.cfg.elevenlabs.agent_id = "agent_fixture"
    d.cfg.elevenlabs.live_calls = True
    d.cfg.brain.talker = "elevenlabs"
    approved = asyncio.Event()

    async def run_call(agent_id, key_env, mic, out, *, connected, transcript, tool, context, initial_audio, playback_speed,
                       voice_id, opening, heard_user=False):
        assert len(initial_audio) == 512
        assert "close_window" in context and "omi_desktop" in context
        await connected(None)
        await transcript("user", "Close that window.")
        result = await tool("close_window", {})
        assert result.ok
        await transcript("assistant", "Closed.")
        approved.set()
        await asyncio.Future()

    monkeypatch.setattr(elevenlabs, "run_call", run_call)
    monkeypatch.setattr("omi.daemon.is_user_client", lambda _: True)
    await d.ready.wait()
    subscriber = await Client.open(d)
    try:
        await subscriber.send({"cmd": "subscribe"})
        await subscriber.until_done(streaming=False)
        d.audio_in.pcm = np.full(512, 0.1, np.float32)
        assert (await call(d, {"cmd": "ptt_start"}))[-1]["ok"]
        assert (await call(d, {"cmd": "ptt_stop"}))[-1]["voice_call"]["phase"] == "connecting"
        while (event := await subscriber.line()).get("event") != "confirm_request":
            pass
        assert not d.calls and not d.out.writes
        assert (await call(d, {"cmd": "confirm", "id": event["id"], "answer": True}))[-1]["ok"]
        await asyncio.wait_for(approved.wait(), 2)
        assert d.calls == [("close_window", {})]
        assert d.session.history[-2:] == [
            {"role": "user", "content": "Close that window."},
            {"role": "assistant", "content": "Closed."},
        ]
        assert (await call(d, {"cmd": "stop"}))[-1]["ok"]
    finally:
        await subscriber.close()


async def test_say_streams_events_then_done(daemon):
    lines = await call(daemon, {"cmd": "say", "text": "hello"})
    events = [m["event"] for m in lines if "event" in m]
    assert events[0] == "state" and "transcript" in events and "timing" in events
    final = lines[-1]
    assert final["ok"] and final["done"] and final["reply"] == "Okay." and final["timing"]["path"] == "talker"
    assert daemon.out.writes


async def test_say_quiet_plays_nothing(daemon):
    final = (await call(daemon, {"cmd": "say", "text": "hello", "quiet": True}))[-1]
    assert final["reply"] == "Okay." and daemon.out.writes == []


async def test_wav_and_wav_out(daemon, tmp_path):
    out = tmp_path / "reply.wav"
    final = (await call(daemon, {"cmd": "wav", "path": str(FIXTURE), "out": str(out)}))[-1]
    assert final["ok"] and final["timing"]["stt_ms"] is not None
    data, sr = sf.read(out)
    assert sr == 16000 and len(data) > 0
    assert daemon.out.writes == []  # went to the file, not the speakers


async def test_wav_wrong_rate_and_missing(daemon, tmp_path):
    bad = tmp_path / "bad.wav"
    sf.write(bad, np.zeros(4410, np.float32), 44100)
    assert "16000" in (await call(daemon, {"cmd": "wav", "path": str(bad)}))[-1]["error"]
    assert not (await call(daemon, {"cmd": "wav", "path": str(tmp_path / "nope.wav")}))[-1]["ok"]


async def test_ptt(daemon):
    assert (await call(daemon, {"cmd": "ptt_stop"}))[-1] == {"ok": False, "error": "not listening"}
    c = await Client.open(daemon)
    await c.send({"cmd": "ptt_start"})
    assert await c.line() == {"ok": True}
    assert daemon.session.state.value == "listening"
    await c.send({"cmd": "ptt_stop", "quiet": True})
    lines = await c.until_done()
    assert any(m.get("role") == "user" and m["text"] == "turn the volume up" for m in lines)
    assert lines[-1]["done"]
    await c.close()


async def test_stop_from_other_connection(sock_dir):
    brain = FakeBrain([(0.0, TextDelta("Start. ")), (5.0, TextDelta("never")), (0.0, TurnDone())])
    d = make_daemon(sock_dir, brain)
    await d.start()
    try:
        c = await Client.open(d)
        await c.send({"cmd": "say", "text": "long one"})
        await asyncio.sleep(0.05)
        t = time.perf_counter()
        assert (await call(d, {"cmd": "stop"}))[-1] == {"ok": True}
        lines = await c.until_done()
        took = (time.perf_counter() - t) * 1000
        assert lines[-1]["cancelled"] and lines[-1]["reply"] == "Start."
        print(f"\nstop over the socket until the turn's final line: {took:.1f} ms")
        assert took < 100
        await c.close()
    finally:
        await d.close()


async def test_new_turn_cancels_running_one(sock_dir):
    brain = FakeBrain(lambda t: [(0.0, TextDelta("A. ")), (5.0 if t == "one" else 0.0, TextDelta("B.")), (0.0, TurnDone())])
    d = make_daemon(sock_dir, brain)
    await d.start()
    try:
        c1 = await Client.open(d)
        await c1.send({"cmd": "say", "text": "one", "quiet": True})
        await asyncio.sleep(0.05)
        second = (await call(d, {"cmd": "say", "text": "two", "quiet": True}))[-1]
        first = (await c1.until_done())[-1]
        assert first["cancelled"] and not second["cancelled"] and second["reply"] == "A. B."
        await c1.close()
    finally:
        await d.close()


async def test_confirm_command_flow(daemon):
    c = await Client.open(daemon)
    await c.send({"cmd": "say", "text": "close it", "quiet": True})
    while (msg := await c.line()).get("event") != "confirm_request":
        pass
    assert msg["question"] == "Close the window?" and msg["id"]
    assert (await call(daemon, {"cmd": "confirm", "answer": True, "id": msg["id"]}))[-1] == {"ok": True}
    final = (await c.until_done())[-1]
    assert final["reply"].endswith("Closed.") and daemon.calls == [("close_window", {})]
    await c.close()


async def test_confirm_nothing_pending_and_bad_answer(daemon):
    assert (await call(daemon, {"cmd": "confirm", "answer": True, "id": "x"}))[-1]["error"] == "nothing to confirm"
    assert not (await call(daemon, {"cmd": "confirm", "answer": "yes", "id": "x"}))[-1]["ok"]
    assert "id" in (await call(daemon, {"cmd": "confirm", "answer": True}))[-1]["error"]


async def test_ask_confirm(daemon):
    c = await Client.open(daemon)
    await c.send({"cmd": "ask_confirm", "question": "Delete it?", "quiet": True})
    await asyncio.sleep(0.05)
    assert daemon.session.state.value == "confirming"
    pending = (await call(daemon, {"cmd": "status"}))[-1]["confirm"]
    assert pending["question"] == "Delete it?"
    await call(daemon, {"cmd": "confirm", "answer": False, "id": pending["id"]})
    assert await c.line() == {"ok": True, "answer": False}
    # a spoken yes answers it too
    await c.send({"cmd": "ask_confirm", "question": "Delete it?"})
    await asyncio.sleep(0.05)
    ans = (await call(daemon, {"cmd": "say", "text": "yes, do it"}))[-1]
    assert ans["timing"]["path"] == "confirm"
    assert await c.line() == {"ok": True, "answer": True}
    await c.close()


async def test_status_and_set(daemon):
    await call(daemon, {"cmd": "say", "text": "hi", "quiet": True})
    st = (await call(daemon, {"cmd": "status"}))[-1]
    assert st["state"] == "idle" and st["talker"] == daemon.cfg.brain.talker and st["worker"] == "off"
    assert st["engines"] == {
        "stt": daemon.cfg.stt.engine,
        "tts": daemon.cfg.tts.engine,
        "voice": daemon.cfg.tts.kokoro_voice,
        "speed": daemon.cfg.tts.speed,
    }
    assert st["session_id"] == daemon.session.session_id and st["timing"]["path"] == "talker"
    old = daemon.session.brain
    assert (await call(daemon, {"cmd": "set", "key": "brain.talker", "value": "claude"}))[-1]["ok"]
    assert daemon.session.brain.name == "claude"
    await asyncio.sleep(0.01)
    assert old.closed
    assert (await call(daemon, {"cmd": "status"}))[-1]["talker"] == "claude"
    assert "could not switch" in (await call(daemon, {"cmd": "set", "key": "brain.talker", "value": "bad"}))[-1]["error"]
    assert "cannot set" in (await call(daemon, {"cmd": "set", "key": "name", "value": "x"}))[-1]["error"]
    assert "live" in (await call(daemon, {"cmd": "set", "key": "tts.engine", "value": "kokoro"}))[-1]["error"]


async def test_set_worker_swaps_it_live(sock_dir):
    from omi.worker import SwitchableWorker

    first = FakeWorker()
    d = make_daemon(sock_dir, worker=SwitchableWorker(first))
    made = []

    async def new_worker(value):
        made.append(value)
        return None if value == "off" else FakeWorker()

    d.factories["brain.worker"] = new_worker
    await d.start()
    try:
        assert (await call(d, {"cmd": "set", "key": "brain.worker", "value": "codex"}))[-1]["ok"]
        assert first.closed and d.cfg.brain.worker == "codex"
        st = (await call(d, {"cmd": "status"}))[-1]
        assert st["worker"] == "codex" and st["brain"]["worker"] == "codex"
        assert (await call(d, {"cmd": "set", "key": "brain.worker", "value": "off"}))[-1]["ok"]
        assert (await call(d, {"cmd": "status"}))[-1]["worker"] == "off"
        assert made == ["codex", "off"]
    finally:
        await d.close()


async def test_worker_cannot_be_set_without_a_switchable_worker(daemon):
    daemon.factories["brain.worker"] = lambda v: None
    assert "live" in (await call(daemon, {"cmd": "set", "key": "brain.worker", "value": "codex"}))[-1]["error"]


async def test_set_worker_fallbacks_swaps_and_persists(sock_dir, tmp_path):
    from omi.worker import SwitchableWorker

    first = FakeWorker()
    d = make_daemon(sock_dir, worker=SwitchableWorker(first))
    d.config_path = tmp_path / "config.toml"
    made = []

    async def new_worker_fallbacks(value):
        made.append(value)
        return FakeWorker()

    d.factories["brain.worker_fallbacks"] = new_worker_fallbacks
    await d.start()
    try:
        res = (await call(d, {"cmd": "set", "key": "brain.worker_fallbacks", "value": "codex, claude:haiku", "save": True}))[-1]
        assert res["ok"] and first.closed
        assert d.cfg.brain.worker_fallbacks == ["codex", "claude:haiku"]
        st = (await call(d, {"cmd": "status"}))[-1]
        assert st["brain"]["worker_fallbacks"] == ["codex", "claude:haiku"]
        assert 'worker_fallbacks = ["codex", "claude:haiku"]' in d.config_path.read_text()
        assert (await call(d, {"cmd": "set", "key": "brain.worker_fallbacks", "value": ""}))[-1]["ok"]
        assert d.cfg.brain.worker_fallbacks == []
        assert made == ["codex, claude:haiku", ""]
    finally:
        await d.close()


async def test_subscribe_fan_out(daemon):
    subs = [await Client.open(daemon) for _ in range(2)]
    for s in subs:
        await s.send({"cmd": "subscribe"})
        assert (await s.line())["subscribed"]
    await call(daemon, {"cmd": "say", "text": "hello", "quiet": True})
    for s in subs:
        got = []
        while not any(m.get("event") == "timing" for m in got):
            got.append(await s.line())
        said = [m for m in got if m.get("event") == "transcript" and m["role"] == "user"]
        assert [(m["text"], m["final"]) for m in said] == [("hello", True)]
        assert isinstance(said[0]["n"], int) and said[0]["at"] > 0  # numbered for catch-up
        await s.close()
    # every subscriber saw the same numbers
    assert daemon.ring.since(0)[0][0]["text"] == "hello"


async def test_bad_requests_keep_connection_usable(daemon):
    c = await Client.open(daemon)
    await c.send(b"{not json\n")
    assert await c.line() == {"ok": False, "error": "malformed JSON request"}
    await c.send(b"[1, 2]\n")
    assert (await c.line())["ok"] is False
    await c.send({"cmd": "dance"})
    assert await c.line() == {"ok": False, "error": "unknown command: dance"}
    await c.send({"cmd": "say", "text": ""})
    assert (await c.line())["ok"] is False
    await c.send({"cmd": "status"})
    assert (await c.line())["ok"] is True
    await c.close()


async def test_second_daemon_refuses_live_socket(daemon, sock_dir):
    other = make_daemon(sock_dir)
    with pytest.raises(RuntimeError, match="already running"):
        await other.start()
    await other.close()
    assert daemon.socket_path.exists()  # the failed one did not remove it


async def test_sigterm_shuts_down_cleanly(sock_dir):
    worker = FakeWorker()
    d = make_daemon(sock_dir, worker=worker)
    task = asyncio.create_task(d.run())
    while not d.socket_path.exists():
        await asyncio.sleep(0.01)
    os.kill(os.getpid(), signal.SIGTERM)
    await asyncio.wait_for(task, 2)
    assert d.session.brain.closed and worker.closed
    assert not d.socket_path.exists()


async def test_warmups_gate_turns(sock_dir):
    gate = asyncio.Event()
    d = make_daemon(sock_dir, warmups=[gate.wait])
    await d.start()
    try:
        assert (await call(d, {"cmd": "status"}))[-1]["ready"] is False
        c = await Client.open(d)
        await c.send({"cmd": "say", "text": "hi", "quiet": True})
        await asyncio.sleep(0.05)
        assert d.session.brain.turns == []
        gate.set()
        assert (await c.until_done())[-1]["reply"] == "Okay."
        await c.close()
    finally:
        await d.close()


# --- CLI against a daemon on fakes ---


async def run_cli(capsys, *argv):
    code = await asyncio.to_thread(cli.main, list(argv))
    out = capsys.readouterr()
    return code, out.out, out.err


async def test_cli_say_status_and_errors(daemon, capsys):
    sock = str(daemon.socket_path)
    code, out, _ = await run_cli(capsys, "--socket", sock, "say", "--quiet", "hello", "there")
    assert code == 0
    assert "you: hello there" in out and "omi: Okay." in out and "timing: path=talker" in out
    code, out, _ = await run_cli(capsys, "--socket", sock, "status")
    assert code == 0 and "state: idle" in out and f"talker: {daemon.cfg.brain.talker}" in out
    code, out, _ = await run_cli(capsys, "--socket", sock, "--json", "say", "hi", "--quiet")
    lines = [json.loads(x) for x in out.splitlines()]
    assert lines[-1]["done"] is True
    code, _, err = await run_cli(capsys, "--socket", sock, "yes")
    assert code == 1 and "nothing to confirm" in err
    code, _, err = await run_cli(capsys, "--socket", sock, "set", "brain.talker", "bad")
    assert code == 1 and "could not switch" in err
    code, out, _ = await run_cli(capsys, "--socket", sock, "wav", str(FIXTURE), "--quiet")
    assert code == 0 and "you: turn the volume up" in out


async def test_cli_ptt_and_stop(daemon, capsys):
    sock = str(daemon.socket_path)
    assert (await run_cli(capsys, "--socket", sock, "ptt", "start"))[0] == 0
    code, out, _ = await run_cli(capsys, "--socket", sock, "--quiet", "ptt", "stop")
    assert code == 0 and "you: turn the volume up" in out
    assert (await run_cli(capsys, "--socket", sock, "stop"))[0] == 0


async def test_cli_events(daemon, capsys):
    task = asyncio.create_task(asyncio.to_thread(cli.main, ["--socket", str(daemon.socket_path), "events"]))
    await asyncio.sleep(0.1)
    await call(daemon, {"cmd": "say", "text": "hello", "quiet": True})
    await asyncio.sleep(0.05)
    await daemon.close()  # ends the stream
    assert await asyncio.wait_for(task, 2) == 0
    lines = [json.loads(x) for x in capsys.readouterr().out.splitlines()]
    assert lines[0] == {"ok": True, "subscribed": True}
    assert any(m.get("event") == "timing" for m in lines)


async def test_cli_daemon_not_running(sock_dir, capsys):
    code, _, err = await run_cli(capsys, "--socket", str(sock_dir / "none.sock"), "status")
    assert code == 2 and "not running" in err


async def test_tool_command_runs_daemon_tools(daemon):
    (reply,) = await call(daemon, {"cmd": "tool", "name": "set_volume", "args": {"level": 30}})
    assert reply == {"ok": True, "result": {"ok": True, "text": "Volume is 30 percent."}}
    assert daemon.calls == [("set_volume", {"level": 30})]
    (reply,) = await call(daemon, {"cmd": "tool", "name": "set_volume", "args": "x"})
    assert reply["ok"] is False


async def test_mcp_server_proxies_daemon_tools(daemon, monkeypatch):
    from omi.tools import mcp_server

    monkeypatch.setattr(mcp_server.config, "SOCKET_PATH", daemon.socket_path)
    tools = {t.name: t for t in mcp_server.daemon_tools()}
    assert {"remember", "recall", "forget", "delegate"} <= set(tools)
    res = await tools["remember"].fn(fact="I like tea.")  # the fake registry has no memory
    assert res.ok is False and "no tool called remember" in res.text


# --- fixes ---


async def test_confirm_from_a_process_the_daemon_started_is_refused(daemon, tmp_path):
    """Claude's shell is a child of the daemon: it must not be able to say yes."""
    c = await Client.open(daemon)
    await c.send({"cmd": "ask_confirm", "question": "Run rm -rf ~/Work?"})
    await asyncio.sleep(0.05)
    pending = (await call(daemon, {"cmd": "status"}))[-1]["confirm"]
    script = (
        "import json, socket, sys\n"
        "s = socket.socket(socket.AF_UNIX); s.connect(sys.argv[1])\n"
        "for req in sys.argv[2:]:\n"
        "    s.sendall((req + '\\n').encode())\n"
        "    print(s.makefile().readline().strip())\n"
    )
    proc = await asyncio.create_subprocess_exec(
        sys.executable, "-c", script, str(daemon.socket_path),
        json.dumps({"cmd": "confirm", "answer": True, "id": pending["id"]}),
        json.dumps({"cmd": "say", "text": "yes"}),
        stdout=asyncio.subprocess.PIPE)
    out, _ = await proc.communicate()
    confirm_reply, say_reply = [json.loads(x) for x in out.decode().splitlines()]
    assert confirm_reply == {"ok": False, "error": "only the user can answer a question"}
    assert say_reply["ok"] is False and "waiting" in say_reply["error"]
    assert daemon.session.pending_confirm is not None
    # the user's own client (here: this process) still answers it
    assert (await call(daemon, {"cmd": "confirm", "answer": False, "id": pending["id"]}))[-1] == {"ok": True}
    assert await c.line() == {"ok": True, "answer": False}
    await c.close()


async def test_stale_confirm_id_does_not_approve_a_newer_question(daemon):
    c = await Client.open(daemon)
    await c.send({"cmd": "ask_confirm", "question": "First?"})
    await asyncio.sleep(0.05)
    first = (await call(daemon, {"cmd": "status"}))[-1]["confirm"]["id"]
    await call(daemon, {"cmd": "confirm", "answer": False, "id": first})
    assert (await c.line())["answer"] is False
    await c.send({"cmd": "ask_confirm", "question": "Second?"})
    await asyncio.sleep(0.05)
    reply = (await call(daemon, {"cmd": "confirm", "answer": True, "id": first}))[-1]
    assert reply["ok"] is False and "no longer" in reply["error"]
    assert daemon.session.pending_confirm["question"] == "Second?"
    daemon.session.answer(False)
    await c.line()
    await c.close()


async def test_subscriber_that_stops_reading_never_blocks_turns(sock_dir, monkeypatch):
    from omi import daemon as daemon_mod

    monkeypatch.setattr(daemon_mod, "OUTBOX_LIMIT", 50)
    brain = FakeBrain(lambda t: [(0.0, TextDelta("word " * 2000)), (0.0, TurnDone())])
    d = make_daemon(sock_dir, brain)
    await d.start()
    try:
        # A raw socket that never reads, like a suspended bar widget.
        stuck = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        stuck.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
        stuck.connect(str(d.socket_path))
        stuck.sendall(b'{"cmd": "subscribe"}\n')
        await asyncio.sleep(0.05)
        for i in range(30):
            final = (await asyncio.wait_for(call(d, {"cmd": "say", "text": f"turn {i}", "quiet": True}), 2.0))[-1]
            assert final["done"]
        t = time.perf_counter()
        assert (await asyncio.wait_for(call(d, {"cmd": "stop"}), 1.0))[-1] == {"ok": True}
        assert time.perf_counter() - t < 0.5
        assert not d._subs  # the stuck subscriber was dropped
        stuck.close()
    finally:
        await d.close()


async def test_oversized_request_gets_an_error(daemon):
    c = await Client.open(daemon)
    await c.send({"cmd": "say", "text": "x" * (5 << 20)})
    reply = await c.line(timeout=5)
    assert reply["ok"] is False and "too large" in reply["error"]
    await c.close()


async def test_cli_reports_a_dropped_connection(sock_dir, capsys):
    async def hang_up(reader, writer):
        await reader.readline()
        writer.close()

    path = sock_dir / "x.sock"
    server = await asyncio.start_unix_server(hang_up, path=str(path))
    try:
        code, _, err = await run_cli(capsys, "--socket", str(path), "say", "hi")
        assert code == 1 and "without an answer" in err
    finally:
        server.close()


async def test_ptt_with_no_audio_is_an_error(sock_dir):
    d = make_daemon(sock_dir)
    d.audio_in.pcm = np.zeros(0, np.float32)
    d.audio_in.error = "no microphone device is available (no target node available)"
    await d.start()
    try:
        await call(d, {"cmd": "ptt_start"})
        final = (await call(d, {"cmd": "ptt_stop", "quiet": True}))[-1]
        assert final["ok"] is False and "no microphone" in final["error"]
        st = (await call(d, {"cmd": "status"}))[-1]
        assert "no microphone" in st["errors"]["microphone"] and st["state"] == "idle"
    finally:
        await d.close()


class StreamingSTT:
    """Fake streaming engine that records how audio arrived."""

    def __init__(self):
        self.calls: list[str] = []
        self.samples = 0

    def start(self):
        self.calls.append("start")
        self.samples = 0

    def feed(self, pcm):
        self.calls.append("feed")
        self.samples += len(pcm)
        return ""

    def finish(self):
        self.calls.append("finish")
        return f"heard {self.samples} samples"

    def transcribe(self, pcm):
        self.calls.append("transcribe")
        return "whole"


async def test_wav_is_fed_in_chunks_to_a_streaming_engine(daemon):
    stt = daemon.session.stt = StreamingSTT()
    final = (await call(daemon, {"cmd": "wav", "path": str(FIXTURE), "quiet": True}))[-1]
    n = len(sf.read(FIXTURE)[0])
    assert final["ok"] and "transcribe" not in stt.calls
    assert stt.calls[0] == "start" and stt.calls[-1] == "finish" and stt.calls.count("feed") > 1
    assert stt.samples == n and final["timing"]["stt_ms"] is not None


async def test_ptt_feeds_chunks_while_recording(sock_dir):
    d = make_daemon(sock_dir)
    stt = d.session.stt = StreamingSTT()
    chunks = asyncio.Queue()

    async def read():
        return await chunks.get()

    async def stop():
        chunks.put_nowait(None)
        return np.zeros(3 * 512, np.float32)

    d.audio_in.read, d.audio_in.stop = read, stop
    await d.start()
    try:
        await call(d, {"cmd": "ptt_start"})
        for _ in range(3):
            chunks.put_nowait(np.zeros(512, np.float32))
        await asyncio.sleep(0.05)
        assert stt.calls.count("feed") == 3  # decoded while the key is still down
        final = (await call(d, {"cmd": "ptt_stop", "quiet": True}))[-1]
        assert final["ok"] and stt.calls[-1] == "finish" and stt.samples == 3 * 512
    finally:
        await d.close()


async def test_shutdown_runs_the_memory_job_bounded(sock_dir, monkeypatch):
    from omi import daemon as daemon_mod

    monkeypatch.setattr(daemon_mod, "SHUTDOWN_JOB_S", 0.3)
    d = make_daemon(sock_dir)
    ended = []

    async def on_end(sid, text):
        ended.append(text)

    d.session.on_session_end = on_end
    await d.start()
    await call(d, {"cmd": "say", "text": "hello", "quiet": True})
    await d.close()
    assert ended and "user: hello" in ended[0]

    d = make_daemon(sock_dir)

    async def slow(sid, text):
        await asyncio.sleep(10)

    d.session.on_session_end = slow
    await d.start()
    await call(d, {"cmd": "say", "text": "hello", "quiet": True})
    t = time.perf_counter()
    await d.close()
    assert time.perf_counter() - t < 1.0

    d = make_daemon(sock_dir)  # an empty session runs no job
    d.session.on_session_end = on_end
    await d.start()
    await d.close()
    assert len(ended) == 1


async def test_idle_job_waits_for_quiet_and_yields_to_turns(sock_dir, monkeypatch):
    from omi import daemon as daemon_mod

    monkeypatch.setattr(daemon_mod, "IDLE_JOB_GRACE_S", 0.05)
    monkeypatch.setattr(daemon_mod, "IDLE_POLL_S", 0.01)
    runs = []

    async def job():
        runs.append("start")
        await asyncio.sleep(0.3)
        runs.append("done")

    async def until(pred):
        for _ in range(200):
            if pred():
                return
            await asyncio.sleep(0.01)
        raise AssertionError(runs)

    brain = FakeBrain([(0.2, TextDelta("ok")), (0.0, TurnDone())])
    d = make_daemon(sock_dir, brain, idle_jobs=[job])
    await d.start()
    try:
        await until(lambda: runs == ["start"])
        await call(d, {"cmd": "say", "text": "hi", "quiet": True})  # cancels the job
        assert runs == ["start"]
        await until(lambda: runs[-1] == "done")
        assert runs == ["start", "start", "done"]
    finally:
        await d.close()


async def test_failed_warmup_shows_in_status(sock_dir):
    async def broken():
        raise RuntimeError("llama-server exited during startup: model not found")

    d = make_daemon(sock_dir, warmups={"talker": broken})
    await d.start()
    try:
        await d.ready.wait()
        st = (await call(d, {"cmd": "status"}))[-1]
        assert "model not found" in st["errors"]["talker"] and st["confirm"] is None
        d.session.brain.error = None  # a later turn started it after all
        assert "talker" not in (await call(d, {"cmd": "status"}))[-1]["errors"]
    finally:
        await d.close()


async def test_cli_yes_answers_the_waiting_question_by_id(daemon, capsys):
    c = await Client.open(daemon)
    await c.send({"cmd": "ask_confirm", "question": "Delete the build folder?"})
    await asyncio.sleep(0.05)
    code, out, _ = await run_cli(capsys, "--socket", str(daemon.socket_path), "yes")
    assert code == 0 and "yes to: Delete the build folder?" in out
    assert await c.line() == {"ok": True, "answer": True}
    await c.close()


# --- restarts keep the conversation ---


async def test_stop_waits_for_the_turn_then_hands_the_conversation_over(sock_dir):
    brain = FakeBrain([(0.4, TextDelta("Done waiting.")), (0.0, TurnDone())])
    d = make_daemon(sock_dir, brain)
    task = asyncio.create_task(d.run())
    while not d.socket_path.exists():
        await asyncio.sleep(0.01)
    c = await Client.open(d)
    await c.send({"cmd": "say", "text": "hold on a sec", "quiet": True})
    while not brain.turns:
        await asyncio.sleep(0.01)
    os.kill(os.getpid(), signal.SIGTERM)  # an agent restarts omi mid-reply
    await asyncio.sleep(0.15)
    assert not task.done() and not d.quiet()
    final = (await c.until_done())[-1]
    assert final["reply"] == "Done waiting." and not final["cancelled"]
    await c.close()
    await asyncio.wait_for(task, 2)
    sid = d.session.session_id
    assert (sock_dir / "handoff.json").exists()

    nxt = make_daemon(sock_dir)
    await nxt.start()
    try:
        assert not (sock_dir / "handoff.json").exists()
        assert nxt.session.session_id == sid
        await call(nxt, {"cmd": "say", "text": "what did I say", "quiet": True})
        history = nxt.session.brain.turns[-1][1].history
        assert history[:2] == [{"role": "user", "content": "hold on a sec"},
                               {"role": "assistant", "content": "Done waiting."}]
    finally:
        await nxt.close()


async def test_second_stop_signal_cuts_in_at_once(sock_dir):
    brain = FakeBrain([(5.0, TextDelta("never")), (0.0, TurnDone())])
    d = make_daemon(sock_dir, brain)
    task = asyncio.create_task(d.run())
    while not d.socket_path.exists():
        await asyncio.sleep(0.01)
    c = await Client.open(d)
    await c.send({"cmd": "say", "text": "long one", "quiet": True})
    while not brain.turns:
        await asyncio.sleep(0.01)
    os.kill(os.getpid(), signal.SIGTERM)
    await asyncio.sleep(0.05)
    os.kill(os.getpid(), signal.SIGTERM)
    await asyncio.wait_for(task, 2)
    await c.close()


async def test_stale_handoff_is_digested_not_resumed(sock_dir, monkeypatch):
    from omi import daemon as daemon_mod

    monkeypatch.setattr(daemon_mod, "IDLE_JOB_GRACE_S", 0.05)
    monkeypatch.setattr(daemon_mod, "IDLE_POLL_S", 0.01)
    (sock_dir / "handoff.json").write_text(json.dumps({
        "session_id": "old", "history": [{"role": "user", "content": "hi"}],
        "transcript": [{"role": "user", "content": "hi"}], "idle_s": 0, "saved_at": time.time() - 3600,
    }))
    d = make_daemon(sock_dir)
    ended = []

    async def on_end(sid, text):
        ended.append((sid, text))

    d.session.on_session_end = on_end
    await d.start()
    try:
        assert d.session.session_id != "old" and d.session.history == []
        for _ in range(200):
            if ended:
                break
            await asyncio.sleep(0.01)
        assert ended == [("old", "user: hi")]
    finally:
        await d.close()


async def test_an_open_call_mic_that_heard_nothing_is_quiet(daemon):
    class Wake:
        waiting_for_speech = True

    assert daemon.quiet()
    daemon.wake = Wake()
    await daemon.session.begin_utterance()  # the call reopened the mic for a follow-up
    assert daemon.quiet()
    Wake.waiting_for_speech = False  # the user started talking
    assert not daemon.quiet()
    await daemon.session.cancel_utterance()
    daemon.wake = None



async def test_a_call_shows_what_omi_is_doing(daemon, monkeypatch):
    """A live ElevenLabs call keeps Omi listening, so the call itself drives what the
    mascot shows: thinking after a request, acting while a tool runs, speaking while
    the agent's voice plays, and listening again when it stops or is interrupted."""
    from omi import daemon as daemon_mod
    from omi import elevenlabs
    from omi.tools.base import ToolResult

    d = daemon
    monkeypatch.setattr(daemon_mod, "CALL_SPEAKING_TAIL_S", 0.05)
    seen: dict[str, str] = {}
    done = asyncio.Event()

    async def registry_call(name, args, confirm=None):
        seen["tool"] = d.session.state.value
        return ToolResult(True, "done")

    async def run_call(agent_id, key_env, mic, out, *, connected, transcript, tool, context, initial_audio,
                       playback_speed, voice_id, opening, heard_user=False):
        await connected(None)
        seen["open"] = d.session.state.value
        await transcript("user", "open the browser")
        seen["asked"] = d.session.state.value
        await tool("open_app", {"name": "firefox"})
        seen["after_tool"] = d.session.state.value
        await out.start(1000)
        await out.write(np.zeros(200, dtype=np.float32))  # 0.2 s of voice
        seen["voice"] = d.session.state.value
        await asyncio.sleep(0.4)
        seen["voice_done"] = d.session.state.value
        await out.write(np.zeros(1000, dtype=np.float32))
        await out.stop()  # interrupted
        seen["interrupted"] = d.session.state.value
        done.set()
        await asyncio.Future()

    async def check_access(agent_id, key_env):
        return None

    monkeypatch.setattr(elevenlabs, "run_call", run_call)
    monkeypatch.setattr(elevenlabs, "check_access", check_access)
    monkeypatch.setattr(d.session.registry, "call", registry_call)
    monkeypatch.setattr("omi.daemon.is_user_client", lambda _: True)
    d.cfg.elevenlabs.agent_id = "agent_fixture"
    d.call_mic = FakeAudioIn
    await d.ready.wait()
    assert (await call(d, {"cmd": "call_start"}))[-1]["ok"]
    await asyncio.wait_for(done.wait(), 3)
    assert seen == {"open": "listening", "asked": "thinking", "tool": "acting", "after_tool": "thinking",
                    "voice": "speaking", "voice_done": "listening", "interrupted": "listening"}
    assert (await call(d, {"cmd": "stop"}))[-1]["ok"]
    assert d.session.state.value == "idle"



async def test_finished_work_is_told_in_the_call_or_after_it(daemon, monkeypatch, tmp_path):
    from omi import elevenlabs

    d = daemon
    told: list[str] = []
    contexts = []
    hang_up = asyncio.Event()

    async def notify(text):
        told.append(text)

    async def run_call(agent_id, key_env, mic, out, *, connected, transcript, tool, context, initial_audio,
                       playback_speed, voice_id, opening, heard_user=False):
        contexts.append(context)
        await connected(elevenlabs.CallLink(notify, notify))
        await hang_up.wait()  # the agent decided the conversation was over

    async def check_access(agent_id, key_env):
        pass

    monkeypatch.setattr(elevenlabs, "run_call", run_call)
    monkeypatch.setattr(elevenlabs, "check_access", check_access)
    monkeypatch.setattr("omi.daemon.is_user_client", lambda _: True)
    d.config_path = tmp_path / "omi.toml"
    d.call_mic = FakeAudioIn
    await d.ready.wait()
    assert (await call(d, {"cmd": "set", "key": "elevenlabs.agent_id", "value": "agent_fixture"}))[-1]["ok"]
    assert (await call(d, {"cmd": "call_start"}))[-1]["ok"]
    while d._call_link is None:
        await asyncio.sleep(0.01)
    assert "end_call" in contexts[0] and "Don't stay on the line" in contexts[0]

    # Done while the call is open: the agent says it.
    await d.session.task_finished("Found three old files.")
    assert "Found three old files." in told[-1] and "Omi, not the user" in told[-1]
    assert not d.session._pending_done

    # The call ends; the next result waits for Omi's own voice instead.
    hang_up.set()
    while d.status()["voice_call"]["phase"] != "idle":
        await asyncio.sleep(0.01)
    assert d.session.report_done is None
    spoken = []
    monkeypatch.setattr(d.session, "_narrate", spoken.append)
    await d.session.task_finished("The build passed.")
    assert spoken == ["The build passed."] and len(told) == 1
