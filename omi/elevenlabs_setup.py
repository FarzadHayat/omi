"""Attach Omi's client tool to an existing private ElevenLabs agent."""

from __future__ import annotations

import os
from urllib.parse import quote

import httpx

from omi.elevenlabs import CLIENT_TOOL, CONNECT_TIMEOUT, HOST, CallError, cli_json

TOOL_DESCRIPTION = "Run a local Omi action using the action list provided by the desktop client."
# Seconds of silence before the agent checks in ("Are you still there?"), the longest
# ElevenLabs allows, and before it ends a call nobody is talking in (one check-in, then bye).
TURN_TIMEOUT_S = 30
SILENCE_END_S = 60
# The agent's own hang-up, used when the conversation is clearly over (see CALL_ENDING
# in the daemon). An empty description keeps ElevenLabs' tuned default.
END_CALL = {"type": "system", "name": "end_call", "description": "", "params": {"system_tool_type": "end_call"}}
CLIENT_EVENTS = ("audio", "interruption", "user_transcript", "agent_response", "agent_response_complete", "client_tool_call")


async def prepare_live_agent(agent_id: str, key_env: str) -> None:
    key = os.environ.get(key_env, "").strip()
    agent_path = f"/agents/{quote(agent_id, safe='')}"

    async with httpx.AsyncClient(timeout=CONNECT_TIMEOUT, trust_env=False) as client:
        async def request(method, path, command, *, body=None, params=None, query=None):
            if not key:
                if query:
                    command += ["--query", query]
                return await cli_json(key_env, "agents", *command, payload=body)
            response = await client.request(
                method, f"https://{HOST}/v1/convai{path}", headers={"xi-api-key": key}, params=params, json=body,
            )
            if not response.is_success:
                raise CallError(f"ElevenLabs could not configure the live agent (HTTP {response.status_code}).")
            return response.json()

        try:
            agent = await request(
                "GET", agent_path, ["get", "--agent-id", agent_id],
                # The same shape the API returns with a key (it has no --query), only less of it.
                query="{platform_settings: {auth: {enable_auth: platform_settings.auth.enable_auth}, "
                      "overrides: {conversation_config_override: {tts: {"
                      "voice_id: platform_settings.overrides.conversation_config_override.tts.voice_id, "
                      "speed: platform_settings.overrides.conversation_config_override.tts.speed}}}}, "
                      "conversation_config: {agent: {prompt: {tool_ids: conversation_config.agent.prompt.tool_ids, "
                      "built_in_tools: {end_call: conversation_config.agent.prompt.built_in_tools.end_call}}}, "
                      "conversation: {client_events: conversation_config.conversation.client_events}, "
                      "turn: {turn_timeout: conversation_config.turn.turn_timeout, "
                      "silence_end_call_timeout: conversation_config.turn.silence_end_call_timeout}}}",
            )
            if not (agent.get("platform_settings") or {}).get("auth", {}).get("enable_auth"):
                raise CallError("Enable authentication on your ElevenLabs agent before connecting desktop tools.")
            conversation = agent["conversation_config"]
            attached = conversation["agent"]["prompt"].get("tool_ids") or []
            events = conversation["conversation"].get("client_events") or []
            tool = await _find_or_create_tool(request)
            updated_events = list(dict.fromkeys([*events, *CLIENT_EVENTS]))
            turn = conversation.get("turn") or {}
            silence = {"turn_timeout": TURN_TIMEOUT_S, "silence_end_call_timeout": SILENCE_END_S}
            tts = _dig(agent, "platform_settings", "overrides", "conversation_config_override", "tts")
            overrides = bool(tts.get("voice_id")) and bool(tts.get("speed"))
            can_hang_up = bool(_dig(conversation, "agent", "prompt", "built_in_tools").get("end_call"))
            if (tool not in attached or updated_events != events or not overrides or not can_hang_up
                    or any(turn.get(k) != v for k, v in silence.items())):
                payload = {"conversation_config": {
                    "agent": {"prompt": {"tool_ids": list(dict.fromkeys([*attached, tool])),
                                         "built_in_tools": {"end_call": END_CALL}}},
                    "conversation": {"client_events": updated_events},
                    "turn": silence,
                }, "platform_settings": {
                    # Calls speak in the voice and speed picked in Omi, not only the agent's
                    # own. Both flags, so neither is lost if the update replaces the tts block.
                    "overrides": {"conversation_config_override": {"tts": {"voice_id": True, "speed": True}}},
                }}
                await request("PATCH", agent_path, ["update", "--agent-id", agent_id], body=payload, query="{agent_id: agent_id}")
        except (httpx.HTTPError, AttributeError, KeyError, OSError, TimeoutError, TypeError, ValueError):
            raise CallError("Could not configure Omi tools on the ElevenLabs agent.") from None


def _dig(data: dict, *keys: str) -> dict:
    """data[k1][k2]..., or {} where a level is missing or null."""
    for key in keys:
        data = data.get(key) or {}
    return data


async def _find_or_create_tool(request) -> str:
    found = await request(
        "GET", "/tools", ["tools", "list", "--search", CLIENT_TOOL, "--page-size", "100"],
        params={"search": CLIENT_TOOL, "page_size": 100},
        query="{has_more: has_more, tools: tools[].{id: id, tool_config: "
              "{type: tool_config.type, name: tool_config.name, description: tool_config.description}}}",
    )
    candidates = [tool for tool in found.get("tools", []) if tool["tool_config"]["name"] == CLIENT_TOOL]
    if candidates:
        for tool in candidates:
            config = tool["tool_config"]
            if config["type"] == "client" and config["description"] == TOOL_DESCRIPTION:
                return tool["id"]
        raise CallError(f"A different ElevenLabs tool already uses the name {CLIENT_TOOL}.")
    if found.get("has_more"):
        raise CallError(f"Could not uniquely identify the ElevenLabs tool {CLIENT_TOOL}.")
    result = await request("POST", "/tools", ["tools", "create"], query="{id: id}", body={
        "tool_config": {
            "type": "client", "name": CLIENT_TOOL, "description": TOOL_DESCRIPTION,
            "expects_response": True, "response_timeout_secs": 120, "pre_tool_speech": "off",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "description": "An action name from the Omi desktop action list."},
                    "arguments_json": {"type": "string", "description": "A JSON object matching that action's input."},
                },
                "required": ["action", "arguments_json"],
            },
        },
    })
    return result["id"]
