"""Exercise the ElevenAgents wire protocol without a cloud account or speakers."""

import asyncio
import base64
import json
import sys

import httpx
import numpy as np
import pytest
from websockets.asyncio.server import serve

from omi import elevenlabs
from omi.audio.tempo import load_sonic
from omi.tools.base import ToolResult
from tests.fakes import CaptureOut


class Mic:
    def __init__(self):
        self.started = False
        self.stopped = False
        self.audio = asyncio.Queue()

    async def start(self):
        self.started = True
        self.audio.put_nowait(np.full(512, 0.5, dtype=np.float32))

    async def read(self):
        return await self.audio.get()

    async def stop(self):
        self.stopped = True
        return np.empty(0, dtype=np.float32)


async def test_duplex_call_plays_pcm_and_cuts_interrupted_reply(monkeypatch):
    async def agent(ws):
        async def emit(kind, **fields):
            await ws.send(json.dumps({"type": kind, **fields}))

        async def audio(event_id, size):
            samples = np.full(size, 1000, dtype="<i2")
            await emit("audio", audio_event={"event_id": event_id,
                                             "audio_base_64": base64.b64encode(samples).decode("ascii")})

        assert json.loads(await ws.recv()) == {"type": "conversation_initiation_client_data"}
        await emit("ping", ping_event={"event_id": 42})
        assert json.loads(await ws.recv()) == {"type": "pong", "event_id": 42}
        assert not mic.started
        await emit("conversation_initiation_metadata", conversation_initiation_metadata_event={
            "user_input_audio_format": "pcm_16000", "agent_output_audio_format": "pcm_24000",
        })
        encoded = json.loads(await ws.recv())["user_audio_chunk"]
        samples = np.frombuffer(base64.b64decode(encoded), dtype="<i2")
        assert len(samples) == 512 and np.all(samples == 16383)
        await emit("user_transcript", user_transcription_event={"user_transcript": "Hi there."})
        await audio(5, 64)
        await emit("interruption", interruption_event={"event_id": 5})
        await audio(5, 128)
        await audio(6, 256)
        await emit("agent_response", agent_response_event={"agent_response": "Hello!"})
        await emit("client_tool_call", client_tool_call={"tool_call_id": "fixture", "tool_name": "desktop_tool"})
        result = json.loads(await ws.recv())
        assert result["tool_call_id"] == "fixture" and result["is_error"] is True

    mic = Mic()
    out = CaptureOut(speed=1000)
    online = asyncio.Event()
    captions = []

    async def connected(send_text):
        online.set()

    async def transcript(role, text):
        captions.append((role, text))

    async with serve(agent, "127.0.0.1", 0) as server:
        async def local_url(*args):
            port = server.sockets[0].getsockname()[1]
            return f"ws://127.0.0.1:{port}"

        monkeypatch.setattr(elevenlabs, "_signed_url", local_url)
        async with asyncio.timeout(3):
            await elevenlabs.run_call("agent_fixture", "TEST_KEY", mic, out,
                                      connected=connected, transcript=transcript)
    assert online.is_set() and mic.started and mic.stopped
    assert out.sample_rate == 24000
    assert [size for _, size in out.writes] == [64, 256]
    assert len(out.starts) == len(out.stops) == 2 and len(out.drains) == 1
    assert captions == [("user", "Hi there."), ("assistant", "Hello!")]


async def test_live_call_keeps_streaming_while_a_tool_waits(monkeypatch):
    mic = Mic()
    out = CaptureOut(speed=1000)
    returned = asyncio.Event()
    invoked = []

    async def tool(name, args):
        invoked.append((name, args))
        await returned.wait()
        return ToolResult(True, "Found it.")

    async def noop(*args):
        pass

    async def agent(ws):
        async def emit(kind, **fields):
            await ws.send(json.dumps({"type": kind, **fields}))

        assert json.loads(await ws.recv()) == {
            "type": "conversation_initiation_client_data",
            "conversation_config_override": {"tts": {"voice_id": "brian"}},
        }
        await emit("conversation_initiation_metadata", conversation_initiation_metadata_event={
            "user_input_audio_format": "pcm_16000", "agent_output_audio_format": "pcm_24000",
        })
        assert json.loads(await ws.recv()) == {"type": "contextual_update", "text": "Omi tools"}
        assert json.loads(await ws.recv()) == {"type": "user_message", "text": "Say hi."}
        initial = json.loads(await ws.recv())["user_audio_chunk"]
        assert np.frombuffer(base64.b64decode(initial), dtype="<i2").tolist() == [8191] * 12
        assert "user_audio_chunk" in json.loads(await ws.recv())
        await emit("client_tool_call", client_tool_call={
            "tool_call_id": "premature", "tool_name": elevenlabs.CLIENT_TOOL, "parameters": {"action": "recall"},
        })
        assert json.loads(await ws.recv())["is_error"]
        await emit("user_transcript", user_transcription_event={"user_transcript": "Call the memory tool."})
        request = {"tool_call_id": "one", "tool_name": elevenlabs.CLIENT_TOOL,
                   "parameters": {"action": "recall", "arguments_json": '{"query": "coffee"}'}}
        await emit("client_tool_call", client_tool_call=request)
        await emit("client_tool_call", client_tool_call=request)
        await emit("ping", ping_event={"event_id": 1})
        assert json.loads(await ws.recv()) == {"type": "pong", "event_id": 1}
        returned.set()
        assert json.loads(await ws.recv()) == {
            "type": "client_tool_result", "tool_call_id": "one", "result": "Found it.", "is_error": False,
        }

    async with serve(agent, "127.0.0.1", 0) as server:
        async def local_url(*args):
            return f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}"

        monkeypatch.setattr(elevenlabs, "_signed_url", local_url)
        async with asyncio.timeout(3):
            await elevenlabs.run_call("agent_fixture", "TEST_KEY", mic, out, connected=noop,
                                      transcript=noop, tool=tool, context="Omi tools",
                                      initial_audio=np.full(12, 0.25, dtype=np.float32),
                                      voice_id="brian", opening="Say hi.")
    assert invoked == [("recall", {"query": "coffee"})]
    assert mic.stopped


async def test_live_call_changes_tempo_without_changing_pitch(monkeypatch):
    try:
        load_sonic()
    except RuntimeError as exc:
        pytest.skip(str(exc))
    rate = 16000
    signal = (np.sin(2 * np.pi * 200 * np.arange(rate) / rate) * 8192).astype("<i2")
    captured: list[np.ndarray] = []
    faster = asyncio.Event()
    speed = 1.0

    class Output(CaptureOut):
        async def write(self, pcm):
            captured.append(pcm.copy())
            if len(captured) == 10:
                faster.set()

    async def agent(ws):
        nonlocal speed
        # The PC stretches the call's audio itself; sending the speed too would double it.
        assert json.loads(await ws.recv()) == {"type": "conversation_initiation_client_data"}
        await ws.send(json.dumps({
            "type": "conversation_initiation_metadata",
            "conversation_initiation_metadata_event": {
                "user_input_audio_format": "pcm_16000", "agent_output_audio_format": "pcm_16000",
            },
        }))
        for n in range(2):
            if n:
                await faster.wait()
                speed = 1.3
            for index in range(0, rate, 1600):
                data = base64.b64encode(signal[index:index+1600]).decode("ascii")
                await ws.send(json.dumps({
                    "type": "audio",
                    "audio_event": {"event_id": n, "audio_base_64": data},
                }))
            await ws.send(json.dumps({"type": "agent_response_complete"}))

    async def noop(*args):
        pass

    async with serve(agent, "127.0.0.1", 0) as server:
        async def local_url(*args):
            return f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}"

        monkeypatch.setattr(elevenlabs, "_signed_url", local_url)
        async with asyncio.timeout(3):
            await elevenlabs.run_call("agent_fixture", "TEST_KEY", Mic(), Output(), connected=noop,
                                      transcript=noop, playback_speed=lambda: speed)

    np.testing.assert_array_equal(np.concatenate(captured[:10]), signal.astype(np.float32) / 32768)
    shorter = np.concatenate(captured[10:])
    assert len(shorter) == pytest.approx(rate / 1.3, rel=0.025)
    peak_hz = np.fft.rfftfreq(shorter.size, 1 / rate)[np.argmax(np.abs(np.fft.rfft(shorter)))]
    assert peak_hz == pytest.approx(200, abs=2)


def test_start_message_sends_the_speed_elevenlabs_takes():
    start = elevenlabs.start_message
    assert start() == {"type": "conversation_initiation_client_data"}
    assert start(speed=1.0) == start()  # the agent's own speed: nothing to override
    assert start("brian", 1.0)["conversation_config_override"] == {"tts": {"voice_id": "brian"}}
    assert start("brian", 1.1)["conversation_config_override"] == {"tts": {"voice_id": "brian", "speed": 1.1}}
    assert start(speed=1.25)["conversation_config_override"] == {"tts": {"speed": 1.2}}  # clamped
    assert start(speed=0.5)["conversation_config_override"] == {"tts": {"speed": 0.7}}
    assert start(speed=2.0)["conversation_config_override"] == {"tts": {"speed": 1.2}}


def _agent(voice=True, speed=True):
    """prepare_live_agent's GET reply for an agent that has all else Omi needs."""
    from omi.elevenlabs_setup import CLIENT_EVENTS, END_CALL, SILENCE_END_S, TURN_TIMEOUT_S

    return {
        "platform_settings": {"auth": {"enable_auth": True}, "overrides": {"conversation_config_override": {
            "tts": {"voice_id": voice or None, "speed": speed or None}}}},
        "conversation_config": {
            "agent": {"prompt": {"tool_ids": ["tool_1"], "built_in_tools": {"end_call": END_CALL}}},
            "conversation": {"client_events": list(CLIENT_EVENTS)},
            "turn": {"turn_timeout": TURN_TIMEOUT_S, "silence_end_call_timeout": SILENCE_END_S},
        },
    }


@pytest.mark.parametrize("voice, speed, patched", [
    (True, True, False), (True, False, True), (False, True, True), (False, False, True),
])
async def test_prepare_live_agent_lets_calls_set_voice_and_speed(monkeypatch, voice, speed, patched):
    """Through the CLI (no API key), with the CLI itself faked: no ElevenLabs."""
    from omi import elevenlabs_setup

    monkeypatch.delenv("TEST_KEY", raising=False)
    sent: list[tuple[tuple, dict | None]] = []

    async def cli(key_env, *args, payload=None):
        sent.append((args, payload))
        if args[1] == "get":
            return _agent(voice, speed)
        if args[1] == "tools":
            return {"has_more": False, "tools": [{"id": "tool_1", "tool_config": {
                "type": "client", "name": elevenlabs.CLIENT_TOOL, "description": elevenlabs_setup.TOOL_DESCRIPTION}}]}
        return {"agent_id": "agent_fixture"}

    monkeypatch.setattr(elevenlabs_setup, "cli_json", cli)
    await elevenlabs_setup.prepare_live_agent("agent_fixture", "TEST_KEY")
    query = sent[0][0][sent[0][0].index("--query") + 1]
    assert "voice_id: platform_settings.overrides.conversation_config_override.tts.voice_id" in query
    assert "speed: platform_settings.overrides.conversation_config_override.tts.speed" in query
    updates = [payload for args, payload in sent if args[1] == "update"]
    if not patched:
        assert updates == []
        return
    [payload] = updates
    # Both flags every time, so turning one on never leaves the other off.
    assert payload["platform_settings"]["overrides"] == {
        "conversation_config_override": {"tts": {"voice_id": True, "speed": True}}}


@pytest.mark.parametrize("ready", [True, False])
async def test_prepare_live_agent_with_a_key_reads_the_full_agent(monkeypatch, ready):
    """With an API key the GET returns the whole agent (no --query projection): an agent
    already set up is left alone, one missing the speed flag is updated. No ElevenLabs."""
    from omi import elevenlabs_setup

    monkeypatch.setenv("TEST_KEY", "fake-key")
    agent = _agent(speed=ready)
    agent["name"] = "Omi"  # and the rest of a real agent, which Omi ignores
    agent["conversation_config"]["tts"] = {"voice_id": "agent-voice"}
    patches: list[dict] = []

    def api(request):
        assert request.headers["xi-api-key"] == "fake-key"
        if request.url.path == "/v1/convai/tools":
            return httpx.Response(200, json={"has_more": False, "tools": [{"id": "tool_1", "tool_config": {
                "type": "client", "name": elevenlabs.CLIENT_TOOL, "description": elevenlabs_setup.TOOL_DESCRIPTION}}]})
        assert request.url.path == "/v1/convai/agents/agent_fixture"
        if request.method == "PATCH":
            patches.append(json.loads(request.content))
            return httpx.Response(200, json={"agent_id": "agent_fixture"})
        return httpx.Response(200, json=agent)

    client = httpx.AsyncClient(transport=httpx.MockTransport(api))
    monkeypatch.setattr(elevenlabs_setup.httpx, "AsyncClient", lambda **_: client)
    await elevenlabs_setup.prepare_live_agent("agent_fixture", "TEST_KEY")
    if ready:
        assert patches == []
    else:
        [payload] = patches
        assert payload["platform_settings"]["overrides"]["conversation_config_override"]["tts"] == {
            "voice_id": True, "speed": True}


@pytest.mark.parametrize("url, valid", [
    ("wss://api.elevenlabs.io/v1/convai/conversation?signature=fake", True),
    ("wss://other.example/v1/convai/conversation?signature=fake", False),
])
async def test_signed_call_url_stays_on_elevenlabs(monkeypatch, url, valid):
    monkeypatch.setenv("TEST_KEY", "fake-key")

    def sign(request):
        assert request.url.path == "/v1/convai/conversation/get-signed-url"
        assert request.url.params["agent_id"] == "agent_fixture"
        assert request.headers["xi-api-key"] == "fake-key"
        return httpx.Response(200, json={"signed_url": url})

    client = httpx.AsyncClient(transport=httpx.MockTransport(sign))
    monkeypatch.setattr(elevenlabs.httpx, "AsyncClient", lambda **_: client)
    if valid:
        assert await elevenlabs._signed_url("agent_fixture", "TEST_KEY") == url
    else:
        with pytest.raises(elevenlabs.CallError, match="Could not get a call connection"):
            await elevenlabs._signed_url("agent_fixture", "TEST_KEY")


async def test_call_can_use_cli_login_without_a_key(monkeypatch, tmp_path):
    cli = tmp_path / "elevenlabs"
    cli.write_text(f"#!{sys.executable}\n"
                   "import sys, json\n"
                   "assert sys.argv[1:6] == ['agents', 'conversations', 'get_signed_url', '--agent-id', 'agent_fixture']\n"
                   "print(json.dumps({'signed_url': 'wss://api.elevenlabs.io/v1/convai/conversation?signature=fake'}))\n")
    cli.chmod(0o700)
    monkeypatch.delenv("TEST_KEY", raising=False)
    monkeypatch.setattr(elevenlabs.shutil, "which", lambda command: str(cli) if command == "elevenlabs" else None)
    assert await elevenlabs.check_access("agent_fixture", "TEST_KEY") is None



async def test_call_passes_news_to_the_agent_without_a_caption(monkeypatch):
    seen = []

    async def agent(ws):
        await ws.recv()
        await ws.send(json.dumps({"type": "conversation_initiation_metadata", "conversation_initiation_metadata_event": {
            "user_input_audio_format": "pcm_16000", "agent_output_audio_format": "pcm_16000"}}))
        while True:
            message = json.loads(await ws.recv())
            if message.get("type") == "user_message":
                seen.append(message)
                return

    captions = []

    async def connected(link):
        await link.notify("A task finished.")

    async def transcript(role, text):
        captions.append((role, text))

    async with serve(agent, "127.0.0.1", 0) as server:
        async def local_url(*args):
            return f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}"

        monkeypatch.setattr(elevenlabs, "_signed_url", local_url)
        async with asyncio.timeout(3):
            await elevenlabs.run_call("agent_fixture", "TEST_KEY", Mic(), CaptureOut(speed=1000),
                                      connected=connected, transcript=transcript)
    assert seen == [{"type": "user_message", "text": "A task finished."}]
    assert captions == []
