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
    "ui.mascot": Setting("how Omi looks on screen", "omi, owl, terminal, butler, sticky, cat, ghost, dog"),
    "tts.speed": Setting("speaking speed", "0.5 to 2.0, 1 is normal"),
    "tts.voice": Setting("speaking voice", "a voice name or ID of the current engine, or next or previous; read it to list them", after_turn=True),
    "tts.engine": Setting("text to speech engine", "kokoro, piper, openai, elevenlabs", after_turn=True),
    "stt.engine": Setting("speech recognition engine",
                          "parakeet, nemotron, moonshine, groq, deepgram, openai, elevenlabs", after_turn=True),
    "brain.talker": Setting("the model Omi talks with",
                            "claude, opencode, codex, agy, gemini, elevenlabs, local, auto", after_turn=True),
    "brain.model": Setting("the talker's model", "a model of the current talker; read it to list them", after_turn=True),
    "brain.worker": Setting("the background worker for long jobs",
                            "claude, opencode, codex, agy, gemini, off, auto", after_turn=True),
    "brain.worker_model": Setting("the background worker's model", "a model of the current worker; read it to list them", after_turn=True),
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
    if key == "ui.mascot":
        return {"original": "omi", "classic": "omi", "computer": "terminal", "note": "sticky",
                "sticky note": "sticky", "kitty": "cat", "puppy": "dog"}.get(low, low)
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
        "ui.mascot": c.ui.mascot,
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


def _engines(rows: list[dict[str, Any]]) -> list[tuple[str, str]]:
    return [(r["name"], "" if r["installed"] else "not set up") for r in rows]


def _models(rows: list[dict[str, str]]) -> list[tuple[str, str]]:
    """A model list without the empty "default" entry, which cannot be said back as a value."""
    return [(r["value"], r["label"] if r["label"] != r["value"] else "") for r in rows if r["value"]]


async def _voices(daemon: Any) -> list[tuple[str, str]]:
    c = daemon.cfg.tts
    if c.engine != "elevenlabs":
        return [(v, "") for v in daemon._voice_list()]
    from omi.elevenlabs import list_voices

    try:
        return await list_voices(c.elevenlabs_api_key_env)
    except Exception as exc:
        log.warning("could not list ElevenLabs voices: %s", exc)
        return []


async def _options(daemon: Any, key: str) -> list[tuple[str, str]]:
    """What this setting can be set to right now, as (value, note) pairs: the voices of
    the current speech engine, the models of the current brain, the installed engines."""
    from omi.brain.catalog import model_options, worker_model_options
    from omi.brain.cli_providers import resolve_provider
    from omi.daemon import WAKE_CALL_MODES, WAKE_SENSITIVITY, WORKER_MODES
    from omi.stt import available_stt_engines
    from omi.tts import available_tts_engines

    c = daemon.cfg
    if key == "tts.voice":
        return await _voices(daemon)
    if key == "tts.engine":
        return _engines(available_tts_engines(c.tts))
    if key == "stt.engine":
        return _engines(available_stt_engines(c.stt))
    if key == "brain.talker":
        return [(p["value"], "") for p in daemon._brain_info()["providers"]] + [("auto", "")]
    if key == "brain.worker":
        return [(p["value"], "") for p in daemon._brain_info()["worker_providers"]] + [("auto", "")]
    if key == "brain.model":
        return _models(model_options(c, resolve_provider(c.brain.talker)))
    if key == "brain.worker_model":
        worker = resolve_provider(c.brain.worker, role="worker")
        return [] if worker == "off" else _models(worker_model_options(c, worker))
    if key == "brain.worker_mode":
        return [(m, "") for m in WORKER_MODES]
    if key == "wake.call_mode":
        return [(m, "") for m in WAKE_CALL_MODES]
    if key == "wake.sensitivity":
        return [(m, "") for m in WAKE_SENSITIVITY]
    return []


def _match_voice(voices: list[tuple[str, str]], said: str) -> tuple[str, str] | None:
    """A voice by its ID or its name ("Brian" for "Brian - Relatable Everyman")."""
    low = said.strip().lower()
    for exact in (True, False):
        for vid, name in voices:
            short = name.split(" - ")[0].strip().lower()
            if vid.lower() == low or (exact and short == low) or (not exact and short.startswith(low)):
                return vid, name or vid
    return None


def _step_voice(voices: list[tuple[str, str]], now: str, said: str) -> tuple[str, str] | None:
    """"next" or "previous" from the current voice, wrapping around the list."""
    step = {"next": 1, "previous": -1, "prev": -1, "last": -1}.get(said.strip().lower())
    if step is None:
        return None
    ids = [vid for vid, _ in voices]
    at = ids.index(now) if now in ids else -1
    return voices[(at + step) % len(voices)]


def _say_options(options: list[tuple[str, str]]) -> str:
    return ", ".join(f"{v} ({note})" if note else v for v, note in options)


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
                options = await _options(daemon, key)
                accepts = _say_options(options) if options else SETTINGS[key].values
                if key == "tts.voice" and not options:
                    accepts = ("any ElevenLabs voice ID (I couldn't load the list)" if daemon.cfg.tts.engine == "elevenlabs"
                               else "none: this engine's voice is its model file")
                now = next((f"{v} ({note})" for v, note in options if v == current[key] and note), current[key])
                return ToolResult(True, f"{key} is {now}. Options: {accepts}.",
                                  {"value": current[key], "options": [v for v, _ in options]})
            return ToolResult(True, "; ".join(f"{k} {v}" for k, v in current.items()) + ".", current)
        value = _normal(key, value)
        if SETTINGS[key].values == "on, off" and value not in ("on", "off"):
            return ToolResult(False, f"{key} takes on or off.")
        shown = value
        if key == "tts.voice" and (voices := await _voices(daemon)):
            found = _step_voice(voices, current[key], value) or _match_voice(voices, value)
            if found is None:
                return ToolResult(False, f"No voice called {value}. Voices: {_say_options(voices)}.")
            value, shown = found[0], found[1].split(" - ")[0] or found[0]
        if value == current[key]:
            return ToolResult(True, f"{key} is already {shown}.")
        note = f" You can still hold {TALK_KEY} to talk to me." if _unreachable(daemon, key, value) else ""
        if SETTINGS[key].after_turn:
            task = asyncio.create_task(_after_turn(daemon, key, value), name=f"omi-set-{key}")
            _pending.add(task)
            task.add_done_callback(_pending.discard)
            if key == "tts.voice" and getattr(daemon, "in_voice_call", False):
                # The call reconnects in the new voice, which then speaks first.
                return ToolResult(True, f"Switching to {shown}. Say only a short 'One sec.' Do not ask how it "
                                        "sounds; the new voice speaks next.")
            return ToolResult(True, f"Setting {key} to {shown} once I finish this reply.{note}")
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
                    "Read one setting to hear every option it takes right now (voices, models, engines). "
                    "Changes are saved. Choosing a webcam has its own tool.\n" + lines,
        parameters={"type": "object", "properties": {
            "key": {"type": "string", "enum": list(SETTINGS)},
            "value": {"type": "string", "description": "The new value; empty to read the current one."}}},
        safety="reversible",
        safety_for=_safety,
        confirm_prompt=_confirm,
        fn=omi_settings,
    )
