"""An outbound, voice-only connection to a hosted ElevenAgents agent."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import shutil
from collections.abc import Awaitable, Callable
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlsplit

import httpx
import numpy as np
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosedOK, WebSocketException

from omi.audio.base import AudioIn, AudioOut
from omi.audio.tempo import CALL_TAIL_IDLE_S, SpeechTempo
from omi.stt.base import SAMPLE_RATE
from omi.tools.base import ToolResult

HOST = "api.elevenlabs.io"
CALL_PATH = "/v1/convai/conversation"
CONNECT_TIMEOUT = 10.0
SendText = Callable[[str], Awaitable[None]]


@dataclass(frozen=True)
class CallLink:
    """What Omi can send into a connected call."""

    say: SendText  # the user's own words, shown in the transcript
    notify: SendText  # news for the agent to pass on, such as a finished task; not shown as the user's words


Connected = Callable[[CallLink], Awaitable[None]]
Transcript = Callable[[str, str], Awaitable[None]]
CallTool = Callable[[str, dict[str, Any]], Awaitable[ToolResult]]
CLIENT_TOOL = "omi_desktop"
log = logging.getLogger(__name__)
# The handshake URL carries a short-lived credential. Keep it out of debug logs.
socket_log = logging.getLogger(__name__ + ".socket")
socket_log.setLevel(logging.CRITICAL + 1)


# What Omi may send into a call whose socket another device holds (a phone): answers to
# tool calls, the user's typed words and news, context, and "the user is still here".
RELAY_SENDS = frozenset({"client_tool_result", "user_message", "contextual_update", "user_activity"})
# The speaking speeds an agent's conversation_config_override.tts.speed may set.
LIVE_SPEED = (0.7, 1.2)
OUTPUT_FORMATS = ("pcm_8000", "pcm_16000", "pcm_22050", "pcm_24000", "pcm_32000", "pcm_44100", "pcm_48000")


class CallError(RuntimeError):
    """A safe message for the person starting the call."""


class CallSocket(Protocol):
    """One call's ElevenLabs messages, as JSON text: the WebSocket itself on the PC, or a
    phone relaying its own socket (omi.web.phone_call). recv() raises ConnectionClosedOK
    once the call has ended."""

    async def recv(self) -> str | bytes: ...
    async def send(self, message: str) -> None: ...


def call_origins(extra: tuple[str, ...] | list[str] = ()) -> set[tuple[str, str]]:
    """The (scheme, host[:port]) a signed call URL may lead to: ElevenLabs, plus test hosts
    such as "ws://127.0.0.1:9000" (web.call_hosts; a bare host means wss)."""
    out = {("wss", HOST)}
    for origin in extra:
        parts = urlsplit(origin if "://" in origin else f"wss://{origin}")
        if parts.scheme in ("ws", "wss") and parts.netloc:
            out.add((parts.scheme, parts.netloc.lower()))
    return out


async def _signed_url(agent_id: str, key_env: str, hosts: tuple[str, ...] | list[str] = ()) -> str:
    try:
        key = os.environ.get(key_env, "").strip()
        data = await _sign_with_key(agent_id, key) if key else await _sign_with_cli(agent_id, key_env)
        signed_url = data["signed_url"]
        url = urlsplit(signed_url)
        if (url.scheme, url.netloc.lower()) not in call_origins(hosts) or url.path != CALL_PATH or not url.query:
            raise ValueError
        return signed_url
    except (httpx.HTTPError, AttributeError, KeyError, OSError, TimeoutError, TypeError, ValueError):
        raise CallError("Could not get a call connection from ElevenLabs.") from None


def can_sign(key_env: str) -> bool:
    """A signed call URL can be asked for: the API key is set or the CLI is installed."""
    return bool(os.environ.get(key_env, "").strip()) or cli_path() is not None


def start_message(voice_id: str = "", speed: float = 1.0) -> dict[str, Any]:
    """The first message of a call (conversation_initiation_client_data). speed is the
    agent's speaking speed, for a call whose audio Omi does not play itself (a phone's;
    the PC stretches its own, see run_call). ElevenLabs takes LIVE_SPEED only, so it is
    clamped, and left out at 1.0."""
    start: dict[str, Any] = {"type": "conversation_initiation_client_data"}
    tts: dict[str, Any] = {}
    if voice_id:
        tts["voice_id"] = voice_id
    speed = round(min(max(float(speed), LIVE_SPEED[0]), LIVE_SPEED[1]), 2)
    if speed != 1.0:
        tts["speed"] = speed
    if tts:
        start["conversation_config_override"] = {"tts": tts}
    return start


def after_start(context: str = "", opening: str = "") -> list[dict[str, Any]]:
    """What follows conversation_initiation_metadata: the context, then the hidden opening."""
    out: list[dict[str, Any]] = []
    if context:
        out.append({"type": "contextual_update", "text": context})
    if opening:
        out.append({"type": "user_message", "text": opening})
    return out


async def _sign_with_key(agent_id: str, key: str) -> dict:
    async with httpx.AsyncClient(timeout=CONNECT_TIMEOUT, trust_env=False) as client:
        response = await client.get(
            f"https://{HOST}{CALL_PATH}/get-signed-url",
            params={"agent_id": agent_id}, headers={"xi-api-key": key},
        )
    if response.status_code in (401, 403, 404):
        raise CallError("ElevenLabs denied access. Check the agent ID and the key's ElevenAgents permission.")
    if response.status_code != 200:
        raise CallError(f"ElevenLabs could not start the call (HTTP {response.status_code}).")
    return response.json()


async def _sign_with_cli(agent_id: str, key_env: str) -> dict:
    try:
        return await cli_json(key_env, "agents", "conversations", "get_signed_url", "--agent-id", agent_id)
    except CallError as exc:
        raise CallError(str(exc) + " Check the agent ID.") from None


def cli_path() -> str | None:
    data_home = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    return shutil.which("elevenlabs") or shutil.which(str(data_home / "mise/shims/elevenlabs"))


async def cli_json(key_env: str, *args: str, payload: dict | None = None) -> dict:
    cli = cli_path()
    if cli is None:
        raise CallError(f"Install the ElevenLabs CLI and sign in, or set {key_env} in Omi's environment.")
    body = json.dumps(payload).encode() if payload is not None else None
    if body is not None:
        args += ("--json", "-")
    proc = await asyncio.create_subprocess_exec(
        cli, *args,
        "--no-extract", "--no-retry", "--format", "json", cwd="/",
        stdin=asyncio.subprocess.PIPE if body is not None else asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        async with asyncio.timeout(CONNECT_TIMEOUT):
            output, _ = await proc.communicate(body)
    finally:
        if proc.returncode is None:
            with suppress(ProcessLookupError):
                proc.kill()
            await proc.wait()
    if proc.returncode != 0:
        raise CallError("The ElevenLabs CLI request failed. Check access or run `elevenlabs auth login`.")
    return json.loads(output)


async def list_voices(key_env: str) -> list[tuple[str, str]]:
    """The account's voices, premade and its own, as (voice id, name)."""
    data = await cli_json(key_env, "voices", "search", "--page-size", "100")
    return [(v["voice_id"], v.get("name") or v["voice_id"]) for v in data.get("voices") or [] if v.get("voice_id")]


async def check_access(agent_id: str, key_env: str) -> None:
    """Verify the agent and credentials without opening a billable conversation."""
    await _signed_url(agent_id, key_env)


async def run_call(
    agent_id: str, key_env: str, mic: AudioIn, out: AudioOut, *,
    connected: Connected,
    transcript: Transcript,
    tool: CallTool | None = None,
    context: str = "",
    initial_audio: np.ndarray | None = None,
    playback_speed: Callable[[], float] = lambda: 1.0,
    voice_id: str = "",
    opening: str = "",
    heard_user: bool = False,
) -> None:
    """voice_id speaks the call in that voice instead of the agent's own; the agent
    must allow it (prepare_live_agent does). opening is sent as the user's first
    message without showing it, so the agent speaks first. heard_user lets tools run
    before the user speaks, for a call that continues one where they already did.
    The speed is playback_speed, stretched here so a change is heard at once; it is
    never also sent in start_message, which would apply it twice."""
    url = await _signed_url(agent_id, key_env)
    try:
        async with connect(url, proxy=None, open_timeout=CONNECT_TIMEOUT, close_timeout=1, logger=socket_log) as ws:
            await ws.send(json.dumps(start_message(voice_id)))
            async with asyncio.timeout(CONNECT_TIMEOUT):
                rate = await _audio_format(ws)
            for message in after_start(context, opening):
                await _send(ws, message.pop("type"), **message)
            await _stream(ws, mic, out, rate, connected, transcript, tool, initial_audio, playback_speed, heard_user)
    except (OSError, TimeoutError, WebSocketException):
        raise CallError("The call to ElevenLabs disconnected or could not connect.") from None
    except (KeyError, TypeError, ValueError):
        raise CallError("ElevenLabs sent an invalid call message.") from None


async def run_relayed_call(
    sock: CallSocket, *,
    connected: Connected,
    transcript: Transcript,
    tool: CallTool | None = None,
    heard_user: bool = False,
) -> None:
    """A call whose WebSocket and audio another device holds (a phone): sock yields the
    ElevenLabs events it relays, from conversation_initiation_metadata on, and carries
    Omi's answers back. Transcripts, tools and the call link work as in run_call; a tool
    still running when the call ends finishes, and its result goes nowhere."""
    try:
        try:
            async with asyncio.timeout(CONNECT_TIMEOUT):
                await _audio_format(sock)
        except TimeoutError:
            raise CallError("The phone's call to ElevenLabs did not start.") from None
        except ConnectionClosedOK:
            return  # hung up before it started
        tools = _CallTools(sock, tool, keep_running=True)
        tools.heard_user = heard_user
        await connected(_link(sock, tools, transcript))
        try:
            while True:
                try:
                    event = await _event(sock)
                    await _on_event(event, transcript, tools)  # may answer a tool into a closed call
                except ConnectionClosedOK:
                    return
        finally:
            await tools.close()
    except (KeyError, TypeError, ValueError):
        raise CallError("ElevenLabs sent an invalid call message.") from None


async def _event(ws: CallSocket) -> dict:
    # Handle application pings even before audio starts.
    while True:
        event = json.loads(await ws.recv())
        if not isinstance(event, dict):
            raise ValueError
        if event.get("type") == "ping":
            await ws.send(json.dumps({"type": "pong", "event_id": event["ping_event"]["event_id"]}))
        elif event.get("type") == "client_error":
            raise CallError("ElevenLabs ended the call with an error. Check the agent's conversation settings.")
        else:
            return event


async def _audio_format(ws: CallSocket) -> int:
    while True:
        event = await _event(ws)
        if event.get("type") == "conversation_initiation_metadata":
            break
    meta = event["conversation_initiation_metadata_event"]
    fmt = meta["agent_output_audio_format"]
    if meta["user_input_audio_format"] != f"pcm_{SAMPLE_RATE}" or fmt not in OUTPUT_FORMATS:
        raise CallError("Set the ElevenLabs agent's input to 16 kHz PCM and its output to PCM.")
    return int(fmt.removeprefix("pcm_"))


def _link(ws: CallSocket, tools: _CallTools, transcript: Transcript) -> CallLink:
    async def send_text(text: str) -> None:
        try:
            await _send(ws, "user_message", text=text)
        except (TimeoutError, WebSocketException) as exc:
            raise CallError("Omi could not send your message to the live call.") from exc
        tools.heard_user = True
        await transcript("user", text)

    async def notify(text: str) -> None:
        try:
            await _send(ws, "user_message", text=text)
        except (TimeoutError, WebSocketException) as exc:
            raise CallError("Omi could not pass the news to the live call.") from exc

    return CallLink(send_text, notify)


async def _stream(
    ws: ClientConnection, mic: AudioIn, out: AudioOut, rate: int, connected: Connected, transcript: Transcript,
    tool: CallTool | None, initial_audio: np.ndarray | None,
    playback_speed: Callable[[], float], heard_user: bool = False,
) -> None:
    try:
        try:
            await mic.start()
        except (RuntimeError, OSError):
            raise CallError("Omi could not open the microphone for the ElevenLabs call.") from None
        tools = _CallTools(ws, tool)
        tools.heard_user = heard_user
        await connected(_link(ws, tools, transcript))
        capture = asyncio.create_task(_send_audio(ws, mic, initial_audio))
        receive = asyncio.create_task(_receive_audio(ws, out, rate, transcript, tools, playback_speed))
        try:
            done, _ = await asyncio.wait((capture, receive), return_when=asyncio.FIRST_COMPLETED)
            if capture in done:
                capture.result()
            await receive
        finally:
            for task in (capture, receive):
                task.cancel()
            await asyncio.gather(capture, receive, return_exceptions=True)
    finally:
        await asyncio.gather(out.stop(), mic.stop(), return_exceptions=True)


async def _send(ws: CallSocket, kind: str, **fields: Any) -> None:
    async with asyncio.timeout(5):
        await ws.send(json.dumps({"type": kind, **fields}))


async def _audio_chunk(ws: ClientConnection, chunk: np.ndarray) -> None:
    pcm = (np.clip(chunk, -1.0, 1.0) * 32767).astype("<i2")
    payload = base64.b64encode(pcm.tobytes()).decode("ascii")
    async with asyncio.timeout(5):
        await ws.send(json.dumps({"user_audio_chunk": payload}))


async def _send_audio(ws: ClientConnection, mic: AudioIn, initial_audio: np.ndarray | None) -> None:
    try:
        if initial_audio is not None:
            for start in range(0, initial_audio.size, SAMPLE_RATE // 10):
                await _audio_chunk(ws, initial_audio[start:start + SAMPLE_RATE // 10])
        while (chunk := await mic.read()) is not None:
            await _audio_chunk(ws, chunk)
    except ConnectionClosedOK:
        return  # The receive task finishes playback when the other side ends the call.
    raise CallError("The microphone stopped during the ElevenLabs call.")


class _CallTools:
    """Run one local tool at a time without blocking audio or WebSocket keepalives.
    keep_running: a tool still running when the call ends finishes instead of being
    cancelled (a phone call, whose end Omi does not decide)."""

    def __init__(self, ws: CallSocket, handler: CallTool | None, *, keep_running: bool = False) -> None:
        self.ws = ws
        self.handler = handler
        self.keep_running = keep_running
        self.heard_user = False
        self.seen: set[str] = set()
        self.pending: asyncio.Task[None] | None = None

    async def receive(self, request: dict) -> None:
        call_id = request["tool_call_id"]
        if not isinstance(call_id, str) or not call_id:
            raise ValueError("invalid tool call ID")
        if call_id in self.seen:
            return
        self.seen.add(call_id)
        if not self.heard_user or self.handler is None or request.get("tool_name") != CLIENT_TOOL:
            log.info("call tool refused: %s (heard user: %s)", request.get("tool_name"), self.heard_user)
            await self._result(call_id, ToolResult(False, "That tool is unavailable in this call."))
        elif self.pending is not None and not self.pending.done():
            await self._result(call_id, ToolResult(False, "Omi is still running another action."))
        else:
            if self.pending is not None:
                self.pending.result()
            self.pending = asyncio.create_task(self._run(call_id, request.get("parameters")))

    async def _run(self, call_id: str, parameters: Any) -> None:
        assert self.handler is not None
        try:
            name = parameters["action"]
            args = json.loads(parameters.get("arguments_json", "{}"))
            if not isinstance(name, str) or not isinstance(args, dict):
                raise ValueError
        except (AttributeError, KeyError, TypeError, ValueError):
            result = ToolResult(False, "Pass an Omi action and a JSON object of arguments.")
        else:
            result = await self.handler(name, args)
        with suppress(ConnectionClosedOK):
            await self._result(call_id, result)

    async def _result(self, call_id: str, result: ToolResult) -> None:
        await _send(self.ws, "client_tool_result", tool_call_id=call_id, result=result.text, is_error=not result.ok)

    async def close(self) -> None:
        if self.pending is None:
            return
        if self.keep_running:
            self.pending.add_done_callback(_log_failure)
            return
        self.pending.cancel()
        await asyncio.gather(self.pending, return_exceptions=True)


def _log_failure(task: asyncio.Task[None]) -> None:
    if not task.cancelled() and task.exception() is not None:
        log.error("a call tool failed after its call ended: %s", task.exception())


async def _receive_audio(
    ws: ClientConnection, out: AudioOut, rate: int, transcript: Transcript, tools: _CallTools,
    playback_speed: Callable[[], float],
) -> None:
    tempo = SpeechTempo(rate)
    try:
        await _play_response(ws, out, rate, transcript, tools, tempo, playback_speed)
    finally:
        tempo.discard()
        await tools.close()


async def _play_response(
    ws: ClientConnection, out: AudioOut, rate: int, transcript: Transcript, tools: _CallTools,
    tempo: SpeechTempo, playback_speed: Callable[[], float],
) -> None:
    playing = False
    interrupted_through = -1
    last_audio_id = -1
    flush_at: float | None = None
    loop = asyncio.get_running_loop()

    async def flush_tempo() -> None:
        nonlocal flush_at
        flush_at = None
        if tempo.active:
            await out.write(tempo.flush())

    while True:
        try:
            async with asyncio.timeout_at(flush_at):
                event = await _event(ws)
        except TimeoutError:
            await flush_tempo()
            continue
        except ConnectionClosedOK:
            if playing:
                try:
                    await flush_tempo()
                    await out.drain()
                except (RuntimeError, OSError):
                    raise CallError("Omi could not play the ElevenLabs reply.") from None
            return
        kind = event.get("type")
        if kind == "audio":
            audio = event["audio_event"]
            audio_id = audio.get("event_id")
            if isinstance(audio_id, int):
                if audio_id <= interrupted_through:
                    continue
                last_audio_id = max(last_audio_id, audio_id)
            pcm = np.frombuffer(base64.b64decode(audio["audio_base_64"], validate=True), dtype="<i2")
            if len(pcm):
                if not playing:
                    try:
                        await out.start(rate)
                    except (RuntimeError, OSError):
                        raise CallError("Omi could not open the speakers for the ElevenLabs call.") from None
                    playing = True
                samples = tempo.feed(pcm.astype(np.float32) / 32768.0, playback_speed())
                if samples.size:
                    await out.write(samples)
                flush_at = loop.time() + CALL_TAIL_IDLE_S if tempo.active else None
        elif kind == "agent_response_complete":
            await flush_tempo()
        elif kind == "interruption":
            interruption_id = event.get("interruption_event", {}).get("event_id")
            if isinstance(interruption_id, int):
                interrupted_through = max(interrupted_through, last_audio_id, interruption_id)
            else:
                interrupted_through = max(interrupted_through, last_audio_id)
            tempo.discard()
            flush_at = None
            await out.stop()
            playing = False
        else:
            await _on_event(event, transcript, tools)


async def _on_event(event: dict, transcript: Transcript, tools: _CallTools) -> None:
    """What both kinds of call do with an event that is not audio: captions and tools."""
    kind = event.get("type")
    if kind == "user_transcript":
        message = event["user_transcription_event"]["user_transcript"]
        if isinstance(message, str) and message.strip():
            tools.heard_user = True
            await transcript("user", message)
    elif kind == "agent_response":
        await transcript("assistant", event["agent_response_event"]["agent_response"])
    elif kind == "client_tool_call":
        await tools.receive(event["client_tool_call"])
