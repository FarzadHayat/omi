"""Eleven Realtime as a talker in Omi's regular conversation pipeline."""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import AsyncIterator
from typing import Any

import httpx
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import WebSocketException

from omi.brain.base import VOICE_STYLE
from omi.brain.local import Cancelled, REFUSED_REPLY, SpeechFilter, new_recall, race
from omi.config import ELEVENLABS_REALTIME_MODELS, Config
from omi.elevenlabs import CONNECT_TIMEOUT, HOST, CallError, cli_json, cli_path, socket_log
from omi.events import BrainEvent, TextDelta, ToolEnd, ToolStart, TurnContext, TurnDone
from omi.tools.base import NOT_CONFIRMED, ToolRegistry, ToolResult

REALTIME_PATH = "/v1/convai/realtime"
MAX_ROUNDS = 4


async def _credential(session: dict[str, Any], key_env: str) -> str:
    payload = {"session": session, "expires_after": {"seconds": 60}}
    key = os.environ.get(key_env, "").strip()
    if key:
        async with httpx.AsyncClient(timeout=CONNECT_TIMEOUT, trust_env=False) as client:
            response = await client.post(
                f"https://{HOST}{REALTIME_PATH}/client_secrets", headers={"xi-api-key": key}, json=payload,
            )
        if response.status_code != 200:
            raise CallError(f"ElevenLabs could not open a Realtime session (HTTP {response.status_code}).")
        data = response.json()
    else:
        data = await cli_json(key_env, "agents", "realtime", "create_client_secret", payload=payload)
    value = data.get("value") if isinstance(data, dict) else None
    if not isinstance(value, str) or not value:
        raise CallError("ElevenLabs returned an invalid Realtime credential.")
    return value


async def _send(ws: ClientConnection, cancel: asyncio.Event, kind: str, **payload: Any) -> None:
    await race(ws.send(json.dumps({"type": kind, **payload})), cancel)


async def _receive(ws: ClientConnection, cancel: asyncio.Event) -> dict[str, Any]:
    async with asyncio.timeout(45):
        event = json.loads(await race(ws.recv(), cancel))
    if not isinstance(event, dict):
        raise ValueError("invalid response")
    if event.get("type") == "error":
        raise CallError("ElevenLabs rejected a Realtime request.")
    return event


class ElevenLabsBrain:
    name = "elevenlabs"

    def __init__(self, cfg: Config, registry: ToolRegistry) -> None:
        self.model = cfg.brain.elevenlabs.model
        if self.model not in ELEVENLABS_REALTIME_MODELS:
            raise ValueError("Select Eleven Realtime Max or Mini.")
        self.key_env = cfg.elevenlabs.api_key_env
        self.registry = registry
        self.style = VOICE_STYLE.format(name=cfg.name) + (
            "\nAnswer or act on only the current request. If the user message starts with background context, "
            "the request follows the 'Current request:' heading. Use earlier messages and recalled notes for reference only."
            "\nFor questions that require seeing a screenshot, use the background worker via `delegate`."
        )
        self._cancel = asyncio.Event()

    async def start(self, memory_context: str = "") -> None:
        if not os.environ.get(self.key_env, "").strip() and cli_path() is None:
            raise CallError(f"Sign in with the ElevenLabs CLI or set {self.key_env} in Omi's environment.")

    async def cancel(self) -> None:
        self._cancel.set()

    async def close(self) -> None:
        await self.cancel()

    async def turn(self, user_text: str, ctx: TurnContext) -> AsyncIterator[BrainEvent]:
        cancel = self._cancel = asyncio.Event()
        session = {
            "type": "realtime", "model": self.model, "output_modalities": ["text"],
            "instructions": f"{self.style}\n\n{ctx.memory_context}".strip(),
            "tools": [{"type": "function", **tool["function"]} for tool in self.registry.openai_tools()],
            "tool_choice": "auto",
        }
        done = TurnDone()
        try:
            secret = await race(_credential(session, self.key_env), cancel)
            # Same ephemeral authentication used by browser Realtime clients.
            async with connect(
                f"wss://{HOST}{REALTIME_PATH}", subprotocols=["realtime", f"openai-insecure-api-key.{secret}"],
                proxy=None, open_timeout=CONNECT_TIMEOUT, close_timeout=0.2, logger=socket_log,
            ) as ws:
                history = [msg for msg in ctx.history if msg["role"] in ("user", "assistant") and msg["content"].strip()]
                recalled = new_recall(ctx.recalled, history, user_text)
                if history or recalled:
                    context = json.dumps({"earlier_messages": history, "recalled_notes": recalled}, ensure_ascii=False)
                    user_text = f"Background context for reference only:\n{context}\n\nCurrent request:\n{user_text}"
                await _send(ws, cancel, "conversation.item.create", item={
                    "type": "message", "role": "user", "content": [{"type": "input_text", "text": user_text}],
                })
                async for event in self._respond(ws, cancel):
                    yield event
        except Cancelled:
            done = TurnDone(cancelled=True)
        except CallError as exc:
            done = TurnDone(cancelled=cancel.is_set(), error=None if cancel.is_set() else str(exc))
        except (httpx.HTTPError, WebSocketException, KeyError, TypeError, ValueError, OSError, TimeoutError):
            done = TurnDone(cancelled=cancel.is_set(), error=None if cancel.is_set()
                            else "The ElevenLabs Realtime connection failed.")
        yield done

    async def _respond(self, ws: ClientConnection, cancel: asyncio.Event) -> AsyncIterator[BrainEvent]:
        seen = set()
        for round_number in range(MAX_ROUNDS):
            allow_tools = round_number < MAX_ROUNDS - 1
            response = {"output_modalities": ["text"], "tool_choice": "auto" if allow_tools else "none"}
            await _send(ws, cancel, "response.create", response=response)
            speech = SpeechFilter()
            streamed = False
            while True:
                event = await _receive(ws, cancel)
                if event.get("type") == "response.output_text.delta":
                    streamed = True
                    if text := speech.feed(event["delta"]):
                        yield TextDelta(text)
                elif event.get("type") == "response.done":
                    result = event["response"]
                    if result.get("status") != "completed":
                        raise CallError("ElevenLabs did not finish its reply.")
                    break
            output = result.get("output") or []
            if not streamed:
                for item in output:
                    for part in item.get("content", []):
                        if part.get("type") == "output_text" and (text := speech.feed(part["text"])):
                            yield TextDelta(text)
            if tail := speech.flush():
                yield TextDelta(tail)
            calls = [item for item in output if item.get("type") == "function_call"]
            if not calls:
                return
            if not allow_tools:
                raise CallError("ElevenLabs did not finish after using Omi's tools.")
            for call in calls:
                call_id, name = call["call_id"], call["name"]
                if call_id in seen:
                    continue
                seen.add(call_id)
                try:
                    args = json.loads(call.get("arguments") or "{}")
                except ValueError:
                    args = None
                yield ToolStart(call_id, name, args if isinstance(args, dict) else {})
                if isinstance(args, dict):
                    result = await race(self.registry.call(name, args), cancel)
                else:
                    result = ToolResult(False, f"Bad arguments for {name}.")
                yield ToolEnd(call_id, name, result.ok, result.text)
                if result.text == NOT_CONFIRMED:
                    yield TextDelta(REFUSED_REPLY)
                    return
                text = result.text
                if result.images:
                    text += " Use the background worker if you need to inspect the captured image."
                await _send(ws, cancel, "conversation.item.create", item={
                    "type": "function_call_output", "call_id": call_id, "output": text,
                })
