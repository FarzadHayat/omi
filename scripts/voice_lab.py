#!/usr/bin/env python3
"""Send speech and camera clips through an isolated Omi and record what it plays."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import re
import shutil
import signal
import socket
import tempfile
from contextlib import AsyncExitStack, asynccontextmanager, suppress
from dataclasses import replace
from pathlib import Path
from time import monotonic, sleep
from unittest.mock import patch

FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures"
MIC_INPUT = "lab_mic_input"
MIC = "lab_microphone"
SPEAKER = "lab_speaker"
PROMPT = "Please check the lantern on the table."
REPLY = "The blue lantern is ready."
INTERRUPTION = "Wait, please check the green lantern instead."
SECOND_REPLY = "The green lantern is ready."
UNSPOKEN = "purple umbrella"
LONG_REPLY = (
    "The blue lantern is ready. There is plenty of time to check its glass, handle, and wick. "
    "We can go over each part slowly. The last thing to look at is the purple umbrella."
)
TIMEOUT = 30


@asynccontextmanager
async def process(*command, log, stop_signal=signal.SIGTERM):
    child = await asyncio.create_subprocess_exec(*command, stdout=log, stderr=log)
    try:
        yield child
    finally:
        if child.returncode is None:
            with suppress(ProcessLookupError):
                child.send_signal(stop_signal)
            try:
                await asyncio.wait_for(child.wait(), 4)
            except TimeoutError:
                with suppress(ProcessLookupError):
                    child.kill()
                await child.wait()


async def command(*args, log):
    async with process(*args, log=log) as child:
        code = await asyncio.wait_for(child.wait(), TIMEOUT)
        if code:
            raise RuntimeError(f"{args[0]} exited with status {code}. See audio.log.")


async def until(predicate, description, timeout=TIMEOUT):
    deadline = monotonic() + timeout
    while not predicate():
        if monotonic() >= deadline:
            raise RuntimeError(f"Timed out waiting for {description}.")
        await asyncio.sleep(0.05)


async def start_audio(stack, runtime, log):
    for args, socket_name in (
        (("dbus-daemon", "--session", "--nofork", f"--address=unix:path={runtime / 'bus'}"), "bus"),
        (("pipewire",), "pipewire-0"),
        (("wireplumber", "-p", "policy"), None),
        (("pipewire-pulse",), "native"),
    ):
        child = await stack.enter_async_context(process(*args, log=log))
        if socket_name:
            await until(lambda: (runtime / socket_name).is_socket() or child.returncode is not None,
                        f"{args[0]} to start", timeout=5)
        if child.returncode is not None:
            raise RuntimeError(f"{args[0]} failed to start. See audio.log.")
    for name in (MIC_INPUT, SPEAKER):
        await command("pactl", "load-module", "module-null-sink", f"sink_name={name}", log=log)
    await command("pactl", "load-module", "module-remap-source", f"master={MIC_INPUT}.monitor",
                  f"source_name={MIC}", log=log)


class Events:
    def __init__(self):
        self.messages = []
        self.started = monotonic()
        self.changed = asyncio.Event()

    async def read(self, reader, trace):
        while line := await reader.readline():
            event = json.loads(line)
            event["elapsed_s"] = round(monotonic() - self.started, 3)
            self.messages.append(event)
            trace.write(json.dumps(event) + "\n")
            trace.flush()
            self.changed.set()

    async def wait(self, description, since=0, *, timeout=TIMEOUT, **fields):
        try:
            async with asyncio.timeout(timeout):
                while True:
                    for index, message in enumerate(self.messages[since:], since):
                        if all(message.get(key) == value for key, value in fields.items()):
                            return index, message
                    since = len(self.messages)
                    self.changed.clear()
                    await self.changed.wait()
        except TimeoutError:
            raise TimeoutError(f"Timed out waiting for {description}. See events.jsonl.") from None


async def connect(path, cmd):
    reader, writer = await asyncio.open_unix_connection(path)
    writer.write(json.dumps({"cmd": cmd}).encode() + b"\n")
    return reader, writer


async def request(path, cmd):
    reader, writer = await connect(path, cmd)
    try:
        while line := await asyncio.wait_for(reader.readline(), TIMEOUT):
            reply = json.loads(line)
            if "ok" in reply:
                if not reply["ok"] or reply.get("error"):
                    raise RuntimeError(reply.get("error") or f"{cmd} failed")
                return reply
        raise RuntimeError(f"Omi disconnected during {cmd}")
    finally:
        writer.close()
        await writer.wait_closed()


class ClipCamera:
    """An OpenCV capture that supplies recorded frames at their original pace."""

    def __init__(self, cv2, video, still):
        self.capture = cv2.VideoCapture(str(video))
        ok, self.frame = self.capture.read()
        if not ok:
            self.capture.release()
            raise RuntimeError(f"Cannot read video: {video}")
        self.period = 1 / (self.capture.get(cv2.CAP_PROP_FPS) or 15)
        self.still = still
        self.next_frame = monotonic()

    def grab(self):
        sleep(max(0, self.next_frame - monotonic()))
        if not self.still and self.capture.grab():
            ok, frame = self.capture.retrieve()
            if ok:
                self.frame = frame
        self.next_frame = monotonic() + self.period
        return True

    def retrieve(self):
        return True, self.frame

    def release(self):
        self.capture.release()


def build_controlled_brain(cfg, args):
    from omi.brain.local import LocalBrain
    from omi.events import TextDelta, TurnDone
    from omi.tools.base import ToolRegistry

    if args.local_model:
        cfg.brain.local.model = str(args.local_model)
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            cfg.brain.local.port = listener.getsockname()[1]
        return LocalBrain(cfg.brain.local, ToolRegistry())

    class ScriptedBrain:
        name = "scripted"

        async def start(self, memory_context=""):
            pass

        async def close(self):
            pass

        async def cancel(self):
            pass

        async def turn(self, text, ctx):
            if args.scenario == "interrupt":
                reply = LONG_REPLY if not ctx.history else SECOND_REPLY
            else:
                reply = REPLY
            yield TextDelta(reply)
            yield TurnDone()

    return ScriptedBrain()


def check_text(actual, expected, description):
    def words(text):
        return " " + " ".join(re.findall(r"\w+", text.casefold())) + " "

    if expected and words(expected) not in words(actual):
        raise RuntimeError(f"Expected {expected!r} in {description}, got {actual!r}.")


def speak_inputs(args, output, cfg):
    import numpy as np
    import soundfile as sf

    from omi.tts import create

    prompts = {}
    if args.wav is None and (args.say is not None or not args.scenario.startswith("look")):
        prompts["input"] = args.say or PROMPT
    if args.scenario in ("wake", "interrupt"):
        prompts["wake"] = "Hey Omi."
        prompts["wake-retry"] = "Okay Omi."
    if args.scenario == "interrupt":
        prompts["interrupt"] = INTERRUPTION
    if prompts:
        voice = create(replace(cfg, engine="kokoro", kokoro_voice="am_michael", speed=1.0))
        for name, prompt in prompts.items():
            pcm = np.concatenate(list(voice.synth(prompt)))
            # Pad so the virtual device can join the graph and the wake model can finish decoding.
            rate = voice.sample_rate
            sf.write(output / f"{name}.wav", np.pad(pcm, (rate // 4, rate // 2)), rate)


async def exercise(args, daemon, events, log, output, tracker):
    scenario = args.scenario
    path = daemon.socket_path
    audio = args.wav or output / "input.wav"
    if scenario.startswith("look") and args.wav is None and args.say is None:
        await command("ffmpeg", "-nostdin", "-loglevel", "error", "-i", args.video, "-vn",
                      "-ac", "1", "-ar", "16000", audio, log=log)

    async def play(wav):
        await command("pw-play", "--target", MIC_INPUT, wav, log=log)

    if scenario in ("wake", "interrupt"):
        start = len(events.messages)
        await play(output / "wake.wav")
        wake_fields = {"event": "wake", "conversing": scenario == "interrupt"}
        try:
            _, wake = await events.wait("Hey Omi", start, timeout=2, **wake_fields)
        except TimeoutError:
            print("Hey Omi did not trigger. Trying Okay Omi.", flush=True)
            await play(output / "wake-retry.wav")
            _, wake = await events.wait("Okay Omi", start, timeout=2, **wake_fields)
        if wake.get("phrase") not in ("omi", "hey_omi", "okay_omi"):
            raise RuntimeError(f"Unexpected wake event: {wake}")
        await events.wait("Omi to listen", start, event="state", state="listening")

    start = len(events.messages)
    if scenario == "ptt":
        await request(path, "ptt_start")
        await asyncio.sleep(0.2)  # pw-record connects asynchronously
    await play(audio)
    if scenario == "ptt":
        await asyncio.sleep(0.15)  # let the last samples travel through PipeWire
        await request(path, "ptt_stop")
    if scenario == "look-still":
        await asyncio.sleep(daemon.cfg.wake.silence_ms / 1000 + 0.5)
        if not tracker.looking() or tracker.lips_moving() is None:
            raise RuntimeError("The camera did not see a face and lips during the still-face check.")
        if any(event.get("phrase") == "look" or event.get("role") == "user" for event in events.messages[start:]):
            raise RuntimeError("Look to Talk accepted speech while the face stayed still.")
        return
    if scenario == "look":
        await events.wait("Look to Talk to trigger", start, event="wake", phrase="look")

    index, heard = await events.wait("a user transcript", start, event="transcript", role="user", final=True)
    print(f"Omi heard: {heard['text']}", flush=True)
    check_text(heard["text"], args.expect_heard, "Omi's transcript")
    if scenario == "interrupt":
        index, _ = await events.wait("Omi to start speaking", index, event="state", state="speaking")
        await asyncio.sleep(0.65)  # let the first words play before talking over them
        await play(output / "interrupt.wav")
        index, heard = await events.wait("the interrupting speech", index, event="transcript", role="user", final=True)
        print(f"Omi heard over its reply: {heard['text']}", flush=True)
        check_text(heard["text"], "green lantern", "Omi's interruption transcript")

    index, _ = await events.wait("an assistant transcript", index, event="transcript", role="assistant", final=True)
    _, timing = await events.wait("reply playback to finish", index, event="timing")
    if timing["first_audio_ms"] is None:
        raise RuntimeError("Omi returned text without starting playback.")
    print(f"First audio: {timing['first_audio_ms']:.0f} ms after the turn started", flush=True)


async def run(args, runtime, output):
    # Keep runtime sockets, echo cancellation, and state private even across simultaneous runs.
    data = runtime / "data"
    data.mkdir()
    (data / "models").symlink_to(args.models, target_is_directory=True)
    os.environ.update(
        XDG_RUNTIME_DIR=str(runtime), XDG_CONFIG_HOME=str(runtime), XDG_STATE_HOME=str(runtime),
        PIPEWIRE_RUNTIME_DIR=str(runtime), PIPEWIRE_CORE="pipewire-0", PIPEWIRE_REMOTE="pipewire-0",
        PULSE_RUNTIME_PATH=str(runtime), PULSE_SERVER=f"unix:{runtime}/native",
        DBUS_SESSION_BUS_ADDRESS=f"unix:path={runtime / 'bus'}",
        OMI_CONFIG=str(runtime / "config.toml"), OMI_DATA_DIR=str(data),
        OMI_STATE_DIR=str(output / "state"), OMI_SOCKET=str(runtime / "omi.sock"), OMI_DRY_RUN="1",
    )

    import numpy as np

    from omi.app import build
    from omi.audio import echo
    from omi.config import Config
    from omi.daemon import read_wav
    from omi.look import LookTracker
    from omi.stt import create as create_stt
    from omi.tools.base import ToolRegistry
    from omi.tools.system import tools as system_tools

    cfg = Config()
    cfg.audio.source, cfg.audio.sink = MIC, SPEAKER
    cfg.audio.echo_cancel = cfg.audio.barge_in = args.echo_cancel
    cfg.audio.sounds = cfg.wake.chime = False
    cfg.memory.enabled = cfg.web.enabled = False
    cfg.stt.engine, cfg.tts.engine = args.stt, args.tts
    cfg.brain.talker, cfg.brain.worker = "local", "off"
    cfg.brain.fallbacks = cfg.brain.worker_fallbacks = []
    cfg.wake.enabled = args.scenario in ("wake", "interrupt")
    cfg.wake.look_to_talk = args.scenario.startswith("look")
    cfg.wake.call_mode = "continuous" if args.scenario == "interrupt" else "single"

    class ReplayLookTracker(LookTracker):
        def _open_camera(self, cv2):
            return ClipCamera(cv2, args.video, args.scenario == "look-still")

    tracker = ReplayLookTracker() if cfg.wake.look_to_talk else None
    registry = ToolRegistry()
    for tool in system_tools():
        if tool.name == "current_time":
            registry.register(tool)
    brain = build_controlled_brain(cfg, args)
    await asyncio.to_thread(speak_inputs, args, output, cfg.tts)
    with (output / "audio.log").open("w") as log, (output / "events.jsonl").open("w") as trace:
        async with AsyncExitStack() as stack:
            await start_audio(stack, runtime, log)
            stack.callback(echo.stop)
            with patch("omi.brain.create_chain", return_value=brain), \
                    patch("omi.tools.build_registry", return_value=registry):
                daemon = await build(cfg, attention_factory=(lambda: tracker) if tracker is not None else None)
            daemon.track_cursor = False
            daemon.warmups.pop("models", None)
            stack.push_async_callback(daemon.close)
            await daemon.start()
            await asyncio.wait_for(daemon.ready.wait(), 150)
            if daemon.errors:
                raise RuntimeError(f"Omi could not start: {daemon.errors}")
            if args.echo_cancel and not daemon.wake.barge_in:
                raise RuntimeError("The private echo canceller did not start. See audio.log.")
            if args.scenario == "interrupt":
                # The private mic has no speaker feed, like a headset with perfect isolation.
                daemon.wake.barge_in = True
            if cfg.wake.enabled or cfg.wake.look_to_talk:
                await until(lambda: daemon.wake.active, "the hands-free microphone")
            if cfg.wake.look_to_talk:
                await until(lambda: daemon.wake.looking_active, "the clip camera")
            events = Events()
            reader, writer = await connect(daemon.socket_path, "subscribe")
            stack.callback(writer.close)
            async with asyncio.TaskGroup() as group:
                monitor = group.create_task(events.read(reader, trace))
                try:
                    await events.wait("the event subscription", subscribed=True)
                    wav = output / "reply.wav"
                    async with AsyncExitStack() as recordings:
                        for target, filename, properties in (
                            (SPEAKER, wav, "stream.capture.sink=true"),
                            (daemon.audio_in.source, output / "microphone.wav", "node.name=omi-lab-observer"),
                        ):
                            await recordings.enter_async_context(process(
                                "pw-record", "--target", target, "-P", properties,
                                "--rate", "16000", "--channels", "1", "--format", "s16", filename,
                                log=log, stop_signal=signal.SIGINT,
                            ))
                        await asyncio.sleep(0.3)
                        await exercise(args, daemon, events, log, output, tracker)
                        await asyncio.sleep(0.15)
                finally:
                    monitor.cancel()

    mic = read_wav(str(output / "microphone.wav"))
    if np.max(np.abs(mic), initial=0.0) < 0.005:
        raise RuntimeError("The virtual microphone recorded no speech input.")
    pcm = read_wav(str(wav))
    audible = np.flatnonzero(np.abs(pcm) > 0.005)
    if args.scenario == "look-still":
        if len(audible):
            raise RuntimeError("Omi played audio while the face stayed still.")
        print("Omi ignored the speech and stayed silent.")
        return
    if not len(audible):
        raise RuntimeError("The recording of Omi's reply was silent.")
    cfg.stt.engine = "parakeet"
    start, end = max(0, audible[0] - 1600), audible[-1] + 1601
    spoken = create_stt(cfg.stt).transcribe(pcm[start:end])
    print(f"Recorded from Omi's speakers: {spoken}")
    if not spoken:
        raise RuntimeError("No speech could be recognized in the speaker recording.")
    if args.scenario == "interrupt":
        check_text(spoken, "blue lantern", "the interrupted reply")
        check_text(spoken, "green lantern", "the reply after interruption")
        if UNSPOKEN in spoken.casefold():
            raise RuntimeError("Omi finished the original reply after the interruption.")
    else:
        expected = args.expect_reply or ("blue lantern" if not args.local_model else None)
        check_text(spoken, expected, "the recorded reply")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", choices=("ptt", "wake", "interrupt", "look", "look-still"))
    inputs = parser.add_mutually_exclusive_group()
    inputs.add_argument("--say", help="Synthesize this prompt with Kokoro")
    inputs.add_argument("--wav", type=Path, help="Play an existing WAV into Omi's virtual microphone")
    parser.add_argument("--video", type=Path, default=FIXTURES / "look-speaking.webm")
    parser.add_argument("--expect-heard", help="Require this phrase in Omi's input transcript")
    parser.add_argument("--expect-reply", help="Require this phrase in the recorded speaker output")
    parser.add_argument("--local-model", type=Path, help="Use a GGUF with llama-server instead of a scripted reply")
    parser.add_argument("--echo-cancel", action="store_true", help="Run Omi's echo canceller on the virtual mic")
    parser.add_argument("--stt", choices=("parakeet", "nemotron", "moonshine"), default="parakeet")
    parser.add_argument("--tts", choices=("kokoro", "piper"), default="kokoro")
    parser.add_argument("--models", type=Path, default=Path.home() / ".local/share/omi/models")
    args = parser.parse_args()
    if args.local_model and args.scenario == "interrupt":
        parser.error("interrupt uses a scripted reply to verify exactly where playback stops")
    for name in ("models", "local_model", "wav", "video"):
        value = getattr(args, name)
        if value is not None:
            setattr(args, name, value.resolve())
    if not args.models.is_dir():
        parser.error(f"Omi's installed models directory was not found: {args.models}")
    if args.expect_heard is None and args.wav is None and not args.scenario.startswith("look"):
        args.expect_heard = args.say or "lantern on the table"
    if args.scenario == "look" and args.expect_heard is None and args.wav is None and args.say is None \
            and args.video == FIXTURES / "look-speaking.webm":
        args.expect_heard = "Nancy Reagan"
    needed = ["dbus-daemon", "pipewire", "pipewire-pulse", "wireplumber", "pactl", "pw-record", "pw-play"]
    if args.scenario.startswith("look") and args.wav is None and args.say is None:
        needed.append("ffmpeg")
    missing = [name for name in needed if not shutil.which(name)]
    if missing:
        parser.error("Missing commands: " + ", ".join(missing))

    output = Path(tempfile.mkdtemp(prefix="omi-voice-lab-", dir="/tmp"))
    print(f"Artifacts: {output}", flush=True)
    logging.basicConfig(filename=output / "omi.log", level=logging.INFO, format="%(asctime)s %(message)s")
    try:
        with tempfile.TemporaryDirectory(prefix="omi-lab-", dir="/tmp") as runtime:
            asyncio.run(run(args, Path(runtime), output))
    except Exception as exc:
        logging.exception("Voice lab failed")
        while isinstance(exc, BaseExceptionGroup):
            exc = exc.exceptions[0]
        parser.exit(1, f"FAIL: {exc}\n")
    print(f"PASS: {args.scenario}")


if __name__ == "__main__":
    main()
