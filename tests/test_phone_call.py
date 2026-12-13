"""Live ElevenLabs calls held by a phone: the PC signs the call and stays the brain, the
phone (here a test client standing in for the page) holds the ElevenLabs socket and
relays its events. No network: the signed URL fetch is mocked, and the end-to-end test
uses a local stand-in for ElevenLabs."""

import asyncio
import base64
import json
import logging

import pytest
from websockets.asyncio.server import serve

from omi import elevenlabs
from omi.elevenlabs import CallError
from omi.web import phone_call
from omi.web import server as web
from omi.web.phone_call import PhoneCall, RelayClosed
from omi.web.websocket import connect
from omi.voice_id import Voiceprints
from tests.fakes import FakeEndpoint, FakeWake
from tests.test_web import Phone, http_get, make

SIGNATURE = "conversation_signature=SECRET-SIGNATURE-123"
SIGNED = f"wss://api.elevenlabs.io/v1/convai/conversation?agent_id=agent_fixture&{SIGNATURE}"
METADATA = {"type": "conversation_initiation_metadata", "conversation_initiation_metadata_event": {
    "conversation_id": "conv_1", "user_input_audio_format": "pcm_16000", "agent_output_audio_format": "pcm_24000"}}


def live(d, monkeypatch, url=SIGNED):
    """Turn live calls on, with a mocked signing request (the API key never leaves)."""
    d.cfg.brain.talker = "elevenlabs"
    d.cfg.elevenlabs.live_calls = True
    d.cfg.elevenlabs.agent_id = "agent_fixture"
    d.cfg.tts.elevenlabs_voice_id = "voice_fixture"
    d._overrides_agent = "agent_fixture"
    monkeypatch.setenv("ELEVENLABS_API_KEY", "test-key")
    signed = []

    async def sign(agent_id, key):
        signed.append((agent_id, key))
        return {"signed_url": url}

    monkeypatch.setattr(elevenlabs, "_sign_with_key", sign)
    return signed


async def started(sock_dir, monkeypatch, **kw):
    async def no_setup(*args):
        return None

    monkeypatch.setattr("omi.elevenlabs_setup.prepare_live_agent", no_setup)
    d = make(sock_dir, **kw)
    d.web.voice.detector_factory = lambda silence_ms: FakeEndpoint()
    await d.start()
    await d.ready.wait()
    return d


@pytest.fixture
async def d(sock_dir, monkeypatch):
    daemon = await started(sock_dir, monkeypatch)
    yield daemon
    await daemon.close()


async def hello(d):
    phone = await Phone.open(d)
    await phone.wait(lambda e: e["event"] == "hello")
    return phone


def call_ev(phone, phase):
    return [e for e in phone.kinds("call") if e.get("phase") == phase]


async def connected_call(d, phone):
    """call_start, then what the page does once its ElevenLabs socket is open."""
    await phone.send({"cmd": "call_start"})
    connect_ev = await phone.wait(lambda e: e["event"] == "call" and e["phase"] == "connect")
    await phone.send({"cmd": "call_state", "phase": "active"})
    await phone.send({"cmd": "call_event", "event": METADATA})
    await phone.wait(lambda e: e["event"] == "voice_call" and e["phase"] == "active")
    return connect_ev


async def relay(phone, kind, **fields):
    await phone.send({"cmd": "call_event", "event": {"type": kind, **fields}})


async def until(cond, timeout=3.0):
    end = asyncio.get_running_loop().time() + timeout
    while not cond():
        if asyncio.get_running_loop().time() > end:
            raise AssertionError("condition not met in time")
        await asyncio.sleep(0.02)


# --- the happy path -----------------------------------------------------------------------


async def test_call_start_hands_the_phone_a_signed_url_and_the_call_setup(d, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    signed = live(d, monkeypatch)
    phone = await hello(d)
    other = await hello(d)
    connect_ev = await connected_call(d, phone)
    assert signed == [("agent_fixture", "test-key")]
    assert connect_ev["mode"] == "phone" and connect_ev["url"] == SIGNED
    assert connect_ev["init"] == {"type": "conversation_initiation_client_data",
                                  "conversation_config_override": {"tts": {"voice_id": "voice_fixture"}}}
    [context] = connect_ev["after"]
    assert context["type"] == "contextual_update" and "omi_desktop" in context["text"]
    assert "close_window" in context["text"]
    assert d.in_voice_call and d.status()["voice_call"]["phase"] == "active"
    assert d.session.state.value == "listening"  # the desktop mascot shows the phone call
    # The signed URL went to that phone only: not to other phones, the ring or the logs.
    await other.wait(lambda e: e["event"] == "voice_call" and e["phase"] == "active")
    assert not other.kinds("call")
    assert SIGNATURE not in json.dumps(other.events)
    assert SIGNATURE not in json.dumps(d.ring.since(0)[0])
    assert SIGNATURE not in caplog.text
    await phone.send({"cmd": "call_end"})
    await phone.wait(lambda e: e["event"] == "call" and e["phase"] == "end")
    await until(lambda: not d.in_voice_call)
    assert d.status()["voice_call"]["phase"] == "idle" and d.session.state.value == "idle"
    assert SIGNATURE not in caplog.text
    await phone.close()
    await other.close()


async def test_the_call_speaks_at_the_users_speed_once_the_agent_allows_it(d, monkeypatch):
    live(d, monkeypatch)
    d.cfg.tts.speed = 1.25  # more than ElevenLabs takes
    phone = await hello(d)
    connect_ev = await connected_call(d, phone)
    assert connect_ev["init"]["conversation_config_override"] == {"tts": {"voice_id": "voice_fixture", "speed": 1.2}}
    await phone.send({"cmd": "call_end"})
    await phone.wait(lambda e: e["event"] == "call" and e["phase"] == "end")
    await until(lambda: not d.in_voice_call)
    # Another agent, not set up yet (its setup fails here): it would refuse the call.
    from omi.elevenlabs import CallError

    async def refused(agent_id, key_env):
        raise CallError("no access")

    monkeypatch.setattr("omi.elevenlabs_setup.prepare_live_agent", refused)
    await d._set("elevenlabs.agent_id", "agent_other", save=False)
    await asyncio.gather(*d._jobs)
    phone.events.clear()
    connect_ev = await connected_call(d, phone)
    assert connect_ev["init"] == {"type": "conversation_initiation_client_data"}
    await phone.send({"cmd": "call_end"})
    await phone.wait(lambda e: e["event"] == "call" and e["phase"] == "end")
    await until(lambda: not d.in_voice_call)
    # Once it is set up, its calls send them again.
    prepared = []

    async def setup(agent_id, key_env):
        prepared.append(agent_id)

    monkeypatch.setattr("omi.elevenlabs_setup.prepare_live_agent", setup)
    await d._set("elevenlabs.agent_id", "agent_fixture", save=False)
    await asyncio.gather(*d._jobs)
    assert prepared == ["agent_fixture"]
    phone.events.clear()
    connect_ev = await connected_call(d, phone)
    assert connect_ev["init"]["conversation_config_override"]["tts"]["speed"] == 1.2
    await phone.send({"cmd": "call_end"})
    await phone.wait(lambda e: e["event"] == "call" and e["phase"] == "end")
    await until(lambda: not d.in_voice_call)
    await phone.close()


async def test_a_tool_call_runs_on_the_pc_and_its_result_goes_back_through_the_phone(d, monkeypatch):
    live(d, monkeypatch)
    phone = await hello(d)
    await connected_call(d, phone)
    await relay(phone, "user_transcript", user_transcription_event={"user_transcript": "Turn it up."})
    await relay(phone, "client_tool_call", client_tool_call={
        "tool_call_id": "t1", "tool_name": "omi_desktop",
        "parameters": {"action": "set_volume", "arguments_json": json.dumps({"level": 70})}})
    sent = await phone.wait(lambda e: e["event"] == "call_send" and e["message"]["type"] == "client_tool_result")
    assert sent["message"] == {"type": "client_tool_result", "tool_call_id": "t1",
                               "result": "Volume is 70 percent.", "is_error": False}
    assert d.calls == [("set_volume", {"level": 70})]
    tool_events = [e for e in d.ring.since(0)[0] if e["event"] == "tool"]
    assert [e["phase"] for e in tool_events] == ["start", "end"]
    # The same tool call relayed twice runs once.
    await relay(phone, "client_tool_call", client_tool_call={
        "tool_call_id": "t1", "tool_name": "omi_desktop",
        "parameters": {"action": "set_volume", "arguments_json": "{}"}})
    await asyncio.sleep(0.1)
    assert len(d.calls) == 1
    await phone.send({"cmd": "call_end"})
    await phone.close()


async def test_a_tool_before_the_user_spoke_is_refused(d, monkeypatch):
    live(d, monkeypatch)
    phone = await hello(d)
    await connected_call(d, phone)
    await relay(phone, "client_tool_call", client_tool_call={
        "tool_call_id": "t0", "tool_name": "omi_desktop", "parameters": {"action": "set_volume"}})
    sent = await phone.wait(lambda e: e["event"] == "call_send")
    assert sent["message"]["is_error"] is True and not d.calls
    await phone.send({"cmd": "call_end"})
    await phone.close()


async def test_transcripts_are_recorded_and_shown_everywhere(d, monkeypatch):
    live(d, monkeypatch)
    phone = await hello(d)
    await connected_call(d, phone)
    await relay(phone, "user_transcript", user_transcription_event={"user_transcript": "What's up?"})
    await until(lambda: d.session.state.value == "thinking")
    await relay(phone, "agent_response", agent_response_event={"agent_response": "Not much."})
    await until(lambda: d.session.state.value == "listening")  # the phone plays it
    await relay(phone, "vad_score", vad_score_event={"vad_score": 0.9})  # not for the PC; ignored
    await relay(phone, "interruption", interruption_event={"event_id": 3})
    shown = await phone.wait(lambda e: e["event"] == "transcript" and e["role"] == "assistant")
    assert shown["text"] == "Not much." and shown["source"] == "elevenlabs"
    call_lines = [m for m in d.session.history if m["content"] in ("What's up?", "Not much.")]
    assert call_lines == [{"role": "user", "content": "What's up?"},
                          {"role": "assistant", "content": "Not much."}]  # each once
    await phone.send({"cmd": "call_end"})
    await phone.close()


async def test_finished_work_and_typed_words_go_into_the_call_through_the_phone(d, monkeypatch):
    live(d, monkeypatch)
    phone = await hello(d)
    await connected_call(d, phone)
    await d.session.task_finished("Found three old files.")
    news = await phone.wait(lambda e: e["event"] == "call_send" and e["message"]["type"] == "user_message")
    assert "Found three old files." in news["message"]["text"] and "Omi, not the user" in news["message"]["text"]
    assert not d.session._pending_done
    await phone.send({"cmd": "say", "text": "and the logs?"})
    done = await phone.wait(lambda e: e["event"] == "done")
    assert done["call"] is True
    typed = [e["message"] for e in phone.kinds("call_send")][-1]
    assert typed == {"type": "user_message", "text": "and the logs?"}
    assert d.session.history[-1] == {"role": "user", "content": "and the logs?"}
    await phone.send({"cmd": "call_end"})
    await phone.close()


async def test_the_agent_hanging_up_ends_the_call(d, monkeypatch):
    live(d, monkeypatch)
    phone = await hello(d)
    await connected_call(d, phone)
    await phone.send({"cmd": "call_state", "phase": "ended", "reason": "agent ended the call"})
    end = await phone.wait(lambda e: e["event"] == "call" and e["phase"] == "end")
    assert "error" not in end
    await until(lambda: not d.in_voice_call)
    assert d.session.report_done is None
    await phone.close()


async def test_saying_goodbye_ends_the_call(d, monkeypatch):
    live(d, monkeypatch)
    phone = await hello(d)
    await connected_call(d, phone)
    await relay(phone, "user_transcript", user_transcription_event={"user_transcript": "Bye!"})
    await phone.wait(lambda e: e["event"] == "call" and e["phase"] == "end")
    await until(lambda: not d.in_voice_call)
    await phone.close()


# --- what the PC sends through the phone ---------------------------------------------------


class FakeClient:
    listening = True
    closed = False

    def __init__(self):
        self.sent = []

    def send(self, obj):
        self.sent.append(obj)
        return True


async def test_only_call_answers_and_news_may_be_sent_through_the_phone():
    client = FakeClient()
    call = PhoneCall(client)
    for kind in ("client_tool_result", "user_message", "contextual_update", "user_activity"):
        await call.send(json.dumps({"type": kind}))
    for bad in ({"type": "pong", "event_id": 1}, {"type": "conversation_initiation_client_data"},
                {"user_audio_chunk": "AAAA"}, ["user_message"]):
        with pytest.raises(CallError):
            await call.send(json.dumps(bad))
    assert [m["message"]["type"] for m in client.sent] == [
        "client_tool_result", "user_message", "contextual_update", "user_activity"]
    assert all(m["event"] == "call_send" for m in client.sent)
    call.close("ended")
    with pytest.raises(RelayClosed):
        await call.send(json.dumps({"type": "user_message", "text": "late"}))
    with pytest.raises(RelayClosed):
        await call.recv()


async def test_audio_and_pings_are_not_relayed_and_bad_events_are_refused():
    call = PhoneCall(FakeClient())
    call.feed({"type": "ping", "ping_event": {"event_id": 1}})
    call.feed({"type": "audio", "audio_event": {"audio_base_64": ""}})
    assert not call.active.is_set()
    for bad in ("text", {"no": "type"}, {"type": 3}):
        with pytest.raises(ValueError):
            call.feed(bad)
    call.feed({"type": "user_transcript"})
    assert call.active.is_set() and json.loads(await call.recv()) == {"type": "user_transcript"}


async def test_a_phone_cannot_send_garbage_into_the_call(d, monkeypatch):
    live(d, monkeypatch)
    phone = await hello(d)
    await connected_call(d, phone)
    await phone.send({"cmd": "call_event", "event": "nope"})
    err = await phone.wait(lambda e: e["event"] == "error" and e["cmd"] == "call_event")
    assert "type" in err["text"]
    await phone.send({"cmd": "call_state", "phase": "sideways"})
    await phone.wait(lambda e: e["event"] == "error" and e["cmd"] == "call_state")
    assert d.in_voice_call
    await phone.send({"cmd": "call_end"})
    await phone.close()


# --- one call at a time, and how calls end -----------------------------------------------


async def test_one_call_at_a_time_across_pc_and_phones(d, monkeypatch):
    live(d, monkeypatch)
    phone = await hello(d)
    second = await hello(d)
    await connected_call(d, phone)
    await second.send({"cmd": "call_start"})
    off = await second.wait(lambda e: e["event"] == "call" and e["phase"] == "off")
    assert off["reason"] == "busy" and "url" not in off
    await phone.send({"cmd": "call_end"})
    await until(lambda: not d.in_voice_call)
    d._call_task = asyncio.get_running_loop().create_future()  # a desktop call
    try:
        await second.send({"cmd": "call_start"})
        await second.wait(lambda e: len(call_ev(second, "off")) == 2)
        assert call_ev(second, "off")[-1]["reason"] == "busy"
    finally:
        d._call_task = None
    await phone.close()
    await second.close()


async def test_a_phone_that_drops_off_ends_its_call_but_a_running_tool_finishes(d, monkeypatch):
    live(d, monkeypatch)  # passkeys off: no unlock session, so no coming back to the call
    release = asyncio.Event()
    finished = []
    real_call = d.session.registry.call

    async def slow(name, args, confirm=None):
        await release.wait()
        result = await real_call(name, args, confirm=confirm)
        finished.append(name)
        return result

    monkeypatch.setattr(d.session.registry, "call", slow)
    phone = await hello(d)
    await connected_call(d, phone)
    await relay(phone, "user_transcript", user_transcription_event={"user_transcript": "Volume up."})
    await relay(phone, "client_tool_call", client_tool_call={
        "tool_call_id": "t9", "tool_name": "omi_desktop",
        "parameters": {"action": "set_volume", "arguments_json": json.dumps({"level": 40})}})
    await until(lambda: d.session.state.value == "acting")
    await phone.close()
    await until(lambda: not d.in_voice_call)
    assert d.status()["voice_call"]["phase"] == "idle"
    release.set()
    await until(lambda: finished == ["set_volume"])
    await until(lambda: any(e["event"] == "tool" and e["phase"] == "end" for e in d.ring.since(0)[0]))


async def test_a_call_the_phone_never_opens_ends_after_the_timeout(d, monkeypatch):
    live(d, monkeypatch)
    monkeypatch.setattr(phone_call, "ACTIVE_S", 0.2)
    phone = await hello(d)
    await phone.send({"cmd": "call_start"})
    await phone.wait(lambda e: e["event"] == "call" and e["phase"] == "connect")
    end = await phone.wait(lambda e: e["event"] == "call" and e["phase"] == "end")
    assert "did not start" in end["error"]
    await until(lambda: not d.in_voice_call)
    assert d.status()["voice_call"]["error"] == end["error"]
    await phone.close()


async def test_a_signed_url_for_another_host_is_refused_and_the_call_uses_the_pc(d, monkeypatch, caplog):
    live(d, monkeypatch, url="wss://evil.example/v1/convai/conversation?x=1")
    phone = await hello(d)
    await phone.send({"cmd": "call_start", "id": 4})
    connect_ev = await phone.wait(lambda e: e["event"] == "call" and e["phase"] == "connect")
    assert connect_ev == {"event": "call", "phase": "connect", "mode": "pc", "id": 4}
    await phone.wait(lambda e: e["event"] == "voice" and e["phase"] == "on")
    assert "evil.example" not in json.dumps(phone.events) and "evil.example" not in caplog.text
    assert not call_ev(phone, "end") and not d.in_voice_call
    await phone.send({"cmd": "call_end"})
    end = await phone.wait(lambda e: e["event"] == "call" and e["phase"] == "end")
    assert end["id"] == 4 and d.web.voice.holder is None
    await phone.close()


async def test_when_elevenlabs_cannot_sign_a_call_the_same_call_goes_on_the_pc(d, monkeypatch, tmp_path):
    live(d, monkeypatch)
    d.wake = FakeWake()
    d.voiceprints = Voiceprints(tmp_path / "v.json")
    await d._sync_listener()

    async def refused(agent_id, key):
        raise CallError("Could not get a call connection from ElevenLabs.")

    monkeypatch.setattr(elevenlabs, "_sign_with_key", refused)
    phone = await hello(d)
    await phone.send({"cmd": "call_start", "id": 1})
    connect_ev = await phone.wait(lambda e: e["event"] == "call" and e["phase"] == "connect")
    assert connect_ev["mode"] == "pc" and connect_ev["id"] == 1
    await phone.wait(lambda e: e["event"] == "voice" and e["phase"] == "on")
    # The phone is in use all along: the listener and the desktop never see a gap.
    assert d.wake.log == ["start", "stop"] and d.phone_in_use
    await phone.send({"cmd": "call_end"})
    await phone.wait(lambda e: e["event"] == "call" and e["phase"] == "end")
    await phone.wait(lambda e: e["event"] == "phone" and e["in_use"] is False)
    assert [e["in_use"] for e in phone.kinds("phone")] == [True, False]
    assert d.wake.log == ["start", "stop", "start"]
    await phone.close()


async def test_without_live_calls_the_call_button_uses_voice_mode_on_the_pc(d):
    phone = await hello(d)
    await phone.send({"cmd": "call_start"})
    connect_ev = await phone.wait(lambda e: e["event"] == "call" and e["phase"] == "connect")
    assert connect_ev == {"event": "call", "phase": "connect", "mode": "pc"}
    await phone.wait(lambda e: e["event"] == "voice" and e["phase"] == "on")
    assert d.web.voice.holder is not None and not d.in_voice_call
    second = await hello(d)  # voice mode is the one call now
    await second.send({"cmd": "call_start"})
    off = await second.wait(lambda e: e["event"] == "call")
    assert off["phase"] == "off" and off["reason"] == "busy"
    await phone.send({"cmd": "call_end"})
    end = await phone.wait(lambda e: e["event"] == "call" and e["phase"] == "end")
    assert end["reason"] == "stopped" and d.web.voice.holder is None
    await phone.close()
    await second.close()


async def test_locking_the_phone_ends_its_call(sock_dir, monkeypatch):
    from tests.test_passkey import paired, unlocked

    d = await started(sock_dir, monkeypatch, passkey=True)
    try:
        d.web.passkeys.clock = lambda: 1000.0
        live(d, monkeypatch)
        phone, _ = await unlocked(d, paired(d))
        await connected_call(d, phone)
        await phone.send({"cmd": "lock"})
        await phone.wait(lambda e: e["event"] == "call" and e["phase"] == "end")
        await until(lambda: not d.in_voice_call)
        await phone.close()
    finally:
        await d.close()


# --- a phone that drops off and comes back -------------------------------------------------


@pytest.fixture
async def dk(sock_dir, monkeypatch):
    """A daemon with passkeys on: a phone that drops off comes back with its resume token."""
    daemon = await started(sock_dir, monkeypatch, passkey=True)
    daemon.web.passkeys.clock = lambda: 1000.0
    yield daemon
    await daemon.close()


async def resumed(d, token):
    from tests.test_passkey import nth

    phone = await Phone.open(d)
    await nth(phone, "auth")
    await phone.send({"cmd": "resume", "token": token})
    ok = await nth(phone, "unlocked")
    await nth(phone, "hello")
    return phone, ok["token"]


async def unlocked_phone(d):
    from tests.test_passkey import paired, unlocked

    return await unlocked(d, paired(d))


async def test_a_phone_back_from_a_drop_takes_its_call_back(dk, monkeypatch):
    d = dk
    live(d, monkeypatch)
    phone, token = await unlocked_phone(d)
    await connected_call(d, phone)
    await phone.close()  # Wi-Fi to mobile data: the ElevenLabs call goes on
    await asyncio.sleep(0.2)
    assert d.in_voice_call and d.status()["voice_call"]["phase"] == "active"
    await d.session.task_finished("The backup is done.")  # while the phone is away: held
    back, _ = await resumed(d, token)
    await back.send({"cmd": "call_state", "phase": "active", "id": 1})
    news = await back.wait(lambda e: e["event"] == "call_send")
    assert "The backup is done." in news["message"]["text"]
    await relay(back, "user_transcript", user_transcription_event={"user_transcript": "Volume to 50."})
    await relay(back, "client_tool_call", client_tool_call={
        "tool_call_id": "r1", "tool_name": "omi_desktop",
        "parameters": {"action": "set_volume", "arguments_json": json.dumps({"level": 50})}})
    result = await back.wait(lambda e: e["event"] == "call_send" and e["message"]["type"] == "client_tool_result")
    assert result["message"]["tool_call_id"] == "r1" and result["message"]["is_error"] is False
    assert {"role": "user", "content": "Volume to 50."} in d.session.history
    assert not call_ev(back, "end")
    await back.send({"cmd": "call_end"})
    await back.wait(lambda e: e["event"] == "call" and e["phase"] == "end")
    await until(lambda: not d.in_voice_call)
    await back.close()


async def test_the_desktop_stays_quiet_through_a_phone_call_and_its_drop(dk, monkeypatch, tmp_path):
    d = dk
    live(d, monkeypatch)
    d.wake = FakeWake()
    d.voiceprints = Voiceprints(tmp_path / "v.json")
    played: list[str] = []
    d.session.play_sfx = played.append
    await d._sync_listener()
    phone, token = await unlocked_phone(d)
    await connected_call(d, phone)
    assert not d.wake.active and d.phone_in_use and d.status()["phone"] is True
    await phone.wait(lambda e: e["event"] == "phone" and e["in_use"] is True)
    await phone.close()  # dropped: the call waits for it to come back
    await asyncio.sleep(0.2)
    assert d.in_voice_call and d.phone_in_use and not d.wake.active
    await d.session.task_finished("The backup is done.")  # held for the phone: no sound here
    await d._set("wake.enabled", "on")
    assert not d.wake.active
    back, _ = await resumed(d, token)
    await back.send({"cmd": "call_state", "phase": "active"})
    await back.send({"cmd": "call_end"})
    await back.wait(lambda e: e["event"] == "call" and e["phase"] == "end")
    await until(lambda: d.wake.active)
    assert not d.phone_in_use and d.status()["phone"] is False and played == []
    await back.wait(lambda e: e["event"] == "phone" and e["in_use"] is False)
    assert d.wake.log == ["start", "stop", "start"]
    await back.close()


async def test_a_phone_back_too_late_is_told_its_call_is_over(dk, monkeypatch):
    d = dk
    live(d, monkeypatch)
    monkeypatch.setattr(phone_call, "REJOIN_S", 0.2)
    phone, token = await unlocked_phone(d)
    await connected_call(d, phone)
    await phone.close()
    await until(lambda: not d.in_voice_call)
    back, _ = await resumed(d, token)
    await relay(back, "user_transcript", user_transcription_event={"user_transcript": "Still there?"})
    await back.send({"cmd": "call_state", "phase": "active", "id": 7})
    end = await back.wait(lambda e: e["event"] == "call" and e["phase"] == "end")
    assert end == {"event": "call", "phase": "end", "reason": "gone", "id": 7}
    assert not any(m["content"] == "Still there?" for m in d.session.history)
    await back.close()


async def test_another_phone_cannot_take_over_a_call(dk, monkeypatch):
    d = dk
    live(d, monkeypatch)
    phone, _ = await unlocked_phone(d)
    await connected_call(d, phone)
    await phone.close()
    await asyncio.sleep(0.1)
    other, _ = await unlocked_phone(d)  # a fresh fingerprint: another unlock, not this call's
    await other.send({"cmd": "call_state", "phase": "active"})
    await other.wait(lambda e: e["event"] == "call" and e["phase"] == "end")
    await relay(other, "user_transcript", user_transcription_event={"user_transcript": "Hijack."})
    await asyncio.sleep(0.1)
    assert not any(m["content"] == "Hijack." for m in d.session.history)
    await other.send({"cmd": "call_start"})
    off = await other.wait(lambda e: e["event"] == "call" and e["phase"] == "off")
    assert off["reason"] == "busy"
    await other.close()


async def test_a_phone_that_hung_up_while_away_can_call_again_at_once(dk, monkeypatch):
    """Its Omi connection died silently and its own grace ran out; it comes back and
    taps Call while the PC still holds the old call for it."""
    d = dk
    live(d, monkeypatch)
    phone, token = await unlocked_phone(d)
    await connected_call(d, phone)
    old = d.call_transport
    back, _ = await resumed(d, token)  # the old connection still looked open
    await back.send({"cmd": "call_start", "id": 2})
    connect_ev = await back.wait(lambda e: e["event"] == "call" and e["phase"] == "connect")
    assert connect_ev["id"] == 2 and d.call_transport is not old and old.ended.is_set()
    assert not [e for e in call_ev(back, "end") if e.get("id") == 2]
    await back.send({"cmd": "call_end"})
    await until(lambda: not d.in_voice_call)
    await back.close()
    await phone.close()


async def test_calling_again_right_after_hanging_up_starts_the_new_call(d, monkeypatch):
    live(d, monkeypatch)
    phone = await hello(d)
    await phone.send({"cmd": "call_start", "id": 1})
    await phone.wait(lambda e: e["event"] == "call" and e["phase"] == "connect")
    await phone.send({"cmd": "call_state", "phase": "active", "id": 1})
    await phone.send({"cmd": "call_event", "event": METADATA})
    await phone.send({"cmd": "call_state", "phase": "ended", "reason": "ended", "id": 1})
    await phone.send({"cmd": "call_start", "id": 2})  # before the PC has finished the first
    second = await phone.wait(lambda e: e["event"] == "call" and e["phase"] == "connect" and e.get("id") == 2)
    assert second["mode"] == "phone"
    assert [e.get("id") for e in call_ev(phone, "end")] in ([], [1])  # only the first call's end
    await phone.send({"cmd": "call_end"})
    await phone.wait(lambda e: e["event"] == "call" and e["phase"] == "end" and e.get("id") == 2)
    await phone.close()


async def test_a_relayed_event_has_a_size_limit_and_captions_a_length_limit(d, monkeypatch):
    live(d, monkeypatch)
    phone = await hello(d)
    await connected_call(d, phone)
    await relay(phone, "user_transcript", user_transcription_event={"user_transcript": "x" * 70000})
    err = await phone.wait(lambda e: e["event"] == "error" and e["cmd"] == "call_event")
    assert "too large" in err["text"]
    await relay(phone, "user_transcript", user_transcription_event={"user_transcript": "y" * 20000})
    await until(lambda: any(m["content"].startswith("yyy") for m in d.session.history))
    [line] = [m for m in d.session.history if m["content"].startswith("yyy")]
    assert len(line["content"]) == 4000
    assert not any(m["content"].startswith("xxx") for m in d.session.history)
    await phone.send({"cmd": "call_end"})
    await phone.close()


async def test_a_tool_left_running_by_a_phone_call_keeps_omi_busy_until_done(d, monkeypatch):
    live(d, monkeypatch)
    release = asyncio.Event()

    async def slow(name, args, confirm=None):
        await release.wait()
        return elevenlabs.ToolResult(True, "ok")

    monkeypatch.setattr(d.session.registry, "call", slow)
    phone = await hello(d)
    await connected_call(d, phone)
    await relay(phone, "user_transcript", user_transcription_event={"user_transcript": "Do it."})
    await relay(phone, "client_tool_call", client_tool_call={
        "tool_call_id": "k1", "tool_name": "omi_desktop",
        "parameters": {"action": "set_volume", "arguments_json": "{}"}})
    await until(lambda: d.session.state.value == "acting")
    await phone.send({"cmd": "call_end"})
    await until(lambda: not d.in_voice_call)
    assert not d.quiet()  # one action at a time: the next call waits for it
    await phone.send({"cmd": "call_start"})
    off = await phone.wait(lambda e: e["event"] == "call" and e["phase"] == "off")
    assert "busy" in off["text"].lower()
    release.set()
    await until(d.quiet)
    await phone.close()


# --- end to end, against a stand-in for ElevenLabs ----------------------------------------


async def test_a_phone_call_end_to_end_with_a_stand_in_elevenlabs(sock_dir, monkeypatch):
    """The test phone does what the page does: open the signed URL, send init and the
    after messages, relay events, send what the PC hands it, play nothing."""
    heard = []
    hang_up = asyncio.Event()

    async def agent(ws):
        heard.append(json.loads(await ws.recv()))  # init
        await ws.send(json.dumps(METADATA))
        heard.append(json.loads(await ws.recv()))  # the context
        chunk = json.loads(await ws.recv())
        assert len(base64.b64decode(chunk["user_audio_chunk"])) == 640
        await ws.send(json.dumps({"type": "ping", "ping_event": {"event_id": 7}}))
        assert json.loads(await ws.recv()) == {"type": "pong", "event_id": 7}
        await ws.send(json.dumps({"type": "user_transcript",
                                  "user_transcription_event": {"user_transcript": "Volume to 30."}}))
        await ws.send(json.dumps({"type": "client_tool_call", "client_tool_call": {
            "tool_call_id": "e2e", "tool_name": "omi_desktop",
            "parameters": {"action": "set_volume", "arguments_json": "{\"level\": 30}"}}}))
        heard.append(json.loads(await ws.recv()))  # the tool result
        await ws.send(json.dumps({"type": "agent_response", "agent_response_event": {"agent_response": "Done."}}))
        await hang_up.wait()

    async with serve(agent, "127.0.0.1", 0) as fake:
        port = fake.sockets[0].getsockname()[1]
        d = make(sock_dir)
        d.web.cfg.call_hosts = [f"ws://127.0.0.1:{port}"]
        d.web.headers = {**web.HEADERS, "Content-Security-Policy": web.content_policy(d.web.cfg.call_hosts)}

        async def no_setup(*args):
            return None

        monkeypatch.setattr("omi.elevenlabs_setup.prepare_live_agent", no_setup)
        await d.start()
        try:
            await d.ready.wait()
            live(d, monkeypatch, url=f"ws://127.0.0.1:{port}/v1/convai/conversation?{SIGNATURE}")
            phone = await hello(d)
            await phone.send({"cmd": "call_start"})
            ev = await phone.wait(lambda e: e["event"] == "call" and e["phase"] == "connect")
            el = await connect(ev["url"], {})
            await phone.send({"cmd": "call_state", "phase": "active"})
            await el.send(json.dumps(ev["init"]))
            forwarded = 0

            async def pump():
                nonlocal forwarded
                while (msg := await el.recv()) is not None:
                    event = json.loads(msg)
                    if event["type"] == "ping":
                        await el.send(json.dumps({"type": "pong", "event_id": event["ping_event"]["event_id"]}))
                        continue
                    await phone.send({"cmd": "call_event", "event": event})
                    if event["type"] == "conversation_initiation_metadata":
                        for message in ev["after"]:
                            await el.send(json.dumps(message))
                        await el.send(json.dumps({"user_audio_chunk": base64.b64encode(bytes(640)).decode()}))

            async def outbound():
                nonlocal forwarded
                while True:
                    await phone.wait(lambda e: len(phone.kinds("call_send")) > forwarded)
                    await el.send(json.dumps(phone.kinds("call_send")[forwarded]["message"]))
                    forwarded += 1

            tasks = [asyncio.create_task(pump()), asyncio.create_task(outbound())]
            await phone.wait(lambda e: e["event"] == "transcript" and e["role"] == "assistant")
            assert heard[0]["type"] == "conversation_initiation_client_data"
            assert heard[1]["type"] == "contextual_update"
            assert heard[2] == {"type": "client_tool_result", "tool_call_id": "e2e",
                                "result": "Volume is 30 percent.", "is_error": False}
            hang_up.set()
            await el.close()
            await phone.send({"cmd": "call_state", "phase": "ended", "reason": "closed"})
            await phone.wait(lambda e: e["event"] == "call" and e["phase"] == "end")
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await phone.close()
        finally:
            await d.close()


# --- the page around the call ---------------------------------------------------------------


async def test_the_page_may_connect_to_elevenlabs_only(sock_dir):
    d = make(sock_dir)
    await d.start()
    try:
        _, headers, _ = await http_get(d.web.port, "/", {"Tailscale-User-Login": "me@example.com"})
        csp = headers["Content-Security-Policy"]
        assert "connect-src 'self' wss://api.elevenlabs.io;" in csp
    finally:
        await d.close()
    policy = web.content_policy(["ws://127.0.0.1:9000", "bad host; script-src *", "fake.test"])
    assert "connect-src 'self' wss://api.elevenlabs.io ws://127.0.0.1:9000 wss://fake.test;" in policy
    assert "script-src *" not in policy


async def test_mascot_files_are_served_by_name_only(sock_dir, tmp_path, monkeypatch):
    (tmp_path / "omi.js").write_text("export default 1;\n")
    (tmp_path / "Owl.js").write_text("nope")
    (tmp_path / "secret.txt").write_text("nope")
    monkeypatch.setattr(web, "MASCOT_DIR", tmp_path)
    d = make(sock_dir)
    await d.start()
    try:
        h = {"Tailscale-User-Login": "me@example.com"}
        status, headers, body = await http_get(d.web.port, "/mascot/omi.js", h)
        assert status == 200 and body == b"export default 1;\n"
        assert headers["Content-Type"] == "text/javascript; charset=utf-8"
        for path in ("/mascot/Owl.js", "/mascot/secret.txt", "/mascot/../app.js", "/mascot/%2e%2e/app.js",
                     "/mascot/a.b.js", "/mascot/", "/mascot/missing.js", "/mascot/sub/omi.js"):
            assert (await http_get(d.web.port, path, h))[0] == 404, path
    finally:
        await d.close()


async def test_phones_learn_the_mascot_look_and_its_changes(d):
    phone = await hello(d)
    assert phone.kinds("hello")[0]["mascot"] == d.cfg.ui.mascot == "omi"
    await d._set("ui.mascot", "owl", save=False)
    ev = await phone.wait(lambda e: e["event"] == "mascot")
    assert ev == {"event": "mascot", "persona": "owl"}
    await d._set("tts.speed", 1.1, save=False)  # another setting: no new mascot event
    await asyncio.sleep(0.1)
    assert len(phone.kinds("mascot")) == 1
    await phone.close()
