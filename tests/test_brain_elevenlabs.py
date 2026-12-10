import json

import pytest
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve

from omi import brain
from omi.brain import elevenlabs
from omi.brain.catalog import brain_catalog, worker_catalog
from omi.config import Config
from omi.events import TextDelta, ToolEnd, TurnContext, TurnDone
from omi.tools.base import Tool, ToolRegistry, ToolResult


@pytest.mark.parametrize("approve", [True, False])
async def test_realtime_talker_uses_omi_history_and_confirmations(monkeypatch, approve):
    requests = []
    confirmed = []
    acted = []
    cfg = Config()
    cfg.brain.talker = "elevenlabs"

    async def confirm(question):
        confirmed.append(question)
        return approve

    async def close_window():
        acted.append(True)
        return ToolResult(True, "Window closed.")

    registry = ToolRegistry(confirm=confirm)
    registry.register(Tool("close_window", "Close the active window.", {"type": "object"}, "destructive", close_window))
    talker = brain.create_talker(cfg, registry)

    async def mock_realtime(ws):
        async for raw in ws:
            msg = json.loads(raw)
            requests.append(msg)
            if msg["type"] != "response.create":
                continue
            rounds = sum(r["type"] == "response.create" for r in requests)
            if rounds == 1:
                output = [{"type": "function_call", "name": "close_window", "call_id": "call_1", "arguments": "{}"}]
            else:
                await ws.send(json.dumps({"type": "response.output_text.delta", "delta": "That window is closed."}))
                output = []
            await ws.send(json.dumps({"type": "response.done", "response": {"status": "completed", "output": output}}))

    async def credential(session, key_env):
        assert session["model"] == "eleven_realtime_v1_max"
        assert session["output_modalities"] == ["text"]
        assert "User prefers short answers." in session["instructions"]
        assert session["tools"][0]["name"] == "close_window"
        assert key_env == "ELEVENLABS_API_KEY"
        return "fake"

    monkeypatch.setattr(elevenlabs, "_credential", credential)
    async with serve(mock_realtime, "127.0.0.1", 0, subprotocols=["realtime"]) as server:
        def local_connection(url, **kwargs):
            assert url.endswith("/v1/convai/realtime")
            assert kwargs["subprotocols"] == ["realtime", "openai-insecure-api-key.fake"]
            return connect(f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}", **kwargs)

        monkeypatch.setattr(elevenlabs, "connect", local_connection)
        ctx = TurnContext("fixture", memory_context="User prefers short answers.", history=[
            {"role": "user", "content": "I am in a browser."},
            {"role": "assistant", "content": "What should I do?"},
            {"role": "user", "content": "This earlier request was interrupted."},
        ])
        events = [event async for event in talker.turn("Close that window.", ctx)]
    assert confirmed == ["Run close_window?"]
    assert acted == ([True] if approve else [])
    assert any(isinstance(event, ToolEnd) and event.ok is approve for event in events)
    assert events[-1] == TurnDone()
    assert "".join(e.text for e in events if isinstance(e, TextDelta)) == (
        "That window is closed." if approve else "Okay, I left it alone."
    )
    messages = [r["item"] for r in requests if r.get("item", {}).get("type") == "message"]
    assert [m["role"] for m in messages] == ["user"]
    text = messages[0]["content"][0]["text"]
    context, current = text.split("\n\nCurrent request:\n")
    assert "This earlier request was interrupted." in context
    assert current == "Close that window."
    assert any(r.get("item", {}).get("call_id") == "call_1" for r in requests) is approve


def test_elevenlabs_is_a_talker_and_not_a_background_worker():
    cfg = Config()
    assert brain_catalog(cfg, {"elevenlabs"})["models"]["elevenlabs"][0]["label"] == "Realtime Max"
    assert worker_catalog(cfg, {"elevenlabs"})["worker_providers"] == [{"value": "off", "label": "Off"}]
