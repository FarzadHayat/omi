"""Omi changes its own settings when asked ("stop listening for your name", "talk
faster", "switch to the local brain").

Every change goes through the daemon's live `set`, the same path as the Settings panel
and `omi set`, and is saved to the config file so it lasts across restarts.

Some changes would cut off the reply that confirms them: turning off the wake word or
look to talk stops the listener that is running this very turn, and swapping a brain or
a speech engine replaces what is speaking. Those wait until the reply has been said.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from time import monotonic
from typing import Any

from omi.events import State
from omi.tools.base import Safety, Tool, ToolResult

log = logging.getLogger(__name__)

AFTER_TURN_POLL_S = 0.1
AFTER_TURN_MAX_S = 60.0  # apply anyway if the conversation never pauses this long
TALK_KEY = "Super+Alt+V"  # hold to talk (omarchy/hypr/bindings.lua)
BUSY = (State.THINKING, State.SPEAKING, State.ACTING, State.CONFIRMING)
_pending: set[asyncio.Task] = set()  # changes waiting for the reply to end


@dataclass(frozen=True)
class Setting:
    about: str  # what it does, for the model
    values: str  # what it accepts
    after_turn: bool = False  # applying it now would cut off the reply


SETTINGS: dict[str, Setting] = {
    "wake.enabled": Setting("answer to the wake word 'Omi'", "on, off", after_turn=True),
    "wake.look_to_talk": Setting("listen while the user faces the screen, no wake word", "on, off", after_turn=True),
    "wake.lip_check": Setting("look to talk also needs moving lips", "on, off"),
    "wake.only_my_voice": Setting("only answer saved voices (off deletes the saved voiceprint)", "on, off"),
    "wake.call_mode": Setting("after a reply keep listening (continuous), decide (auto), or stop (single)",
                              "auto, continuous, single"),
    "wake.sensitivity": Setting("how easily the wake word triggers", "low, medium, high"),
    "audio.sounds": Setting("chimes and sound effects", "on, off"),
    "tts.speed": Setting("speaking speed", "0.5 to 2.0, 1 is normal"),
    "tts.voice": Setting("speaking voice", "a voice name, like af_heart or coral", after_turn=True),
    "tts.engine": Setting("text to speech engine", "kokoro, piper, openai, elevenlabs", after_turn=True),
    "stt.engine": Setting("speech recognition engine",
                          "parakeet, nemotron, moonshine, groq, deepgram, openai, elevenlabs", after_turn=True),
    "brain.talker": Setting("the model Omi talks with",
                            "claude, opencode, codex, agy, gemini, elevenlabs, local, auto", after_turn=True),
    "brain.model": Setting("the talker's model", "a model name, like haiku or sonnet", after_turn=True),
    "brain.worker": Setting("the background worker for long jobs",
                            "claude, opencode, codex, agy, gemini, off, auto", after_turn=True),
    "brain.worker_model": Setting("the background worker's model", "a model name", after_turn=True),
    "brain.worker_mode": Setting("whether the worker asks before risky steps", "auto, unrestricted"),
}
ON = ("on", "true", "yes", "1", "enable", "enabled")
OFF = ("off", "false", "no", "0", "disable", "disabled")


def _normal(key: str, value: str) -> str:
    """Spoken forms the daemon does not take ("enable", "fast") in its own words."""
    v = value.strip()
    low = v.lower()
    if SETTINGS[key].values == "on, off":
        return "on" if low in ON else "off" if low in OFF else v
    if key == "wake.call_mode" and low == "smart":
        return "auto"
    return v


def _safety(args: dict[str, Any]) -> Safety:
    key = str(args.get("key") or "")
    value = _normal(key, str(args.get("value") or "")).lower() if key in SETTINGS else ""
    if not value:
        return "read"
    if key == "brain.worker_mode" and value == "unrestricted":
        return "destructive"  # the worker stops asking before risky steps
    if key == "wake.only_my_voice" and value == "off":
        return "destructive"  # deletes the saved voiceprint
    return "reversible"


def _confirm(args: dict[str, Any]) -> str:
    if args.get("key") == "brain.worker_mode":
        return "Let the background worker run risky steps without asking you?"
    return "Turn off only my voice and delete your saved voiceprint?"


def _current(daemon: Any) -> dict[str, str]:
    from omi.daemon import sensitivity_label

    c = daemon.cfg

    def onoff(b: bool) -> str:
        return "on" if b else "off"

    return {
        "wake.enabled": onoff(c.wake.enabled),
        "wake.look_to_talk": onoff(c.wake.look_to_talk),
        "wake.lip_check": onoff(c.wake.lip_check),
        "wake.only_my_voice": onoff(c.wake.only_my_voice),
        "wake.call_mode": daemon._call_mode(),
        "wake.sensitivity": sensitivity_label(c.wake.threshold),
        "audio.sounds": onoff(c.audio.sounds),
        "tts.speed": f"{c.tts.speed:g}",
        "tts.voice": daemon._active_voice(),
        "tts.engine": c.tts.engine,
        "stt.engine": c.stt.engine,
        "brain.talker": c.brain.talker,
        "brain.model": daemon._active_model(c.brain.talker),
        "brain.worker": c.brain.worker,
        "brain.worker_model": str(getattr(getattr(c.brain, c.brain.worker, None), "worker_model", "") or ""),
        "brain.worker_mode": c.brain.worker_mode,
    }


def _unreachable(daemon: Any, key: str, value: str) -> bool:
    """This change leaves no hands-free way to start a conversation."""
    after = {"wake.enabled": daemon.cfg.wake.enabled, "wake.look_to_talk": daemon.cfg.wake.look_to_talk}
    if key not in after:
        return False
    after[key] = value == "on"
    return not any(after.values())


async def _after_turn(daemon: Any, key: str, value: str) -> None:
    s = daemon.session
    deadline = monotonic() + AFTER_TURN_MAX_S
    while monotonic() < deadline and (s._turn is not None or s.state in BUSY):
        await asyncio.sleep(AFTER_TURN_POLL_S)
    try:
        await daemon._set(key, value, save=True)
    except Exception as exc:
        log.warning("could not set %s to %s: %s", key, value, exc)
        await s.announce(f"I couldn't change that. {exc}")


def settings_tool(daemon: Any) -> Tool:
    async def omi_settings(key: str = "", value: str = "") -> ToolResult:
        if daemon is None:
            return ToolResult(False, "Changing settings is not available.")
        current = _current(daemon)
        if key and key not in SETTINGS:
            return ToolResult(False, f"No setting called {key}. Settings: {', '.join(SETTINGS)}.")
        if not value.strip():
            if key:
                return ToolResult(True, f"{key} is {current[key]}. Accepts {SETTINGS[key].values}.")
            return ToolResult(True, "; ".join(f"{k} {v}" for k, v in current.items()) + ".", current)
        value = _normal(key, value)
        if SETTINGS[key].values == "on, off" and value not in ("on", "off"):
            return ToolResult(False, f"{key} takes on or off.")
        if value == current[key]:
            return ToolResult(True, f"{key} is already {value}.")
        note = f" You can still hold {TALK_KEY} to talk to me." if _unreachable(daemon, key, value) else ""
        if SETTINGS[key].after_turn:
            task = asyncio.create_task(_after_turn(daemon, key, value), name=f"omi-set-{key}")
            _pending.add(task)
            task.add_done_callback(_pending.discard)
            return ToolResult(True, f"Setting {key} to {value} once I finish this reply.{note}")
        try:
            reply = await daemon._set(key, value, save=True)
        except Exception as exc:
            return ToolResult(False, f"Could not change {key}: {exc}")
        return ToolResult(True, f"{key} is now {reply.get('value', value)}.{note}")

    lines = "\n".join(f"- {k}: {s.about} ({s.values})" for k, s in SETTINGS.items())
    return Tool(
        name="omi_settings",
        description="Read or change Omi's own settings when the user asks, including turning off how Omi "
                    "listens. Leave value empty to read; leave both empty to list every current value. "
                    "Changes are saved. Choosing a webcam has its own tool.\n" + lines,
        parameters={"type": "object", "properties": {
            "key": {"type": "string", "enum": list(SETTINGS)},
            "value": {"type": "string", "description": "The new value; empty to read the current one."}}},
        safety="reversible",
        safety_for=_safety,
        confirm_prompt=_confirm,
        fn=omi_settings,
    )
