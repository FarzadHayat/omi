"""Hands-free voice mode for one phone.

The phone streams its microphone the whole time. A speech detector (Silero, the same
EndpointDetector the PC's wake listener uses) decides when the user starts and stops
talking: speech opens a session utterance, and the end of speech runs the turn like a
released push-to-talk, with the reply played on the phone. Only one phone holds voice
mode at a time (VoiceSeat).

Whether new speech may open an utterance (PhoneVoice._may_talk):
- Omi is idle and nobody else is talking to it: yes.
- Omi is busy with a turn this phone started: a yes/no question takes the answer; a
  running tool is never interrupted; otherwise talking over Omi follows the PC's overlap
  rules (omi.audio.wake): long speech interrupts at once, and a short remark is
  transcribed first, so "mm-hm" or a cough does not cut Omi off.
- Anything else (the desktop key or another phone has an utterance open, a turn that
  started elsewhere, Omi talking on the PC speakers): no.
Speech that may not open an utterance is ignored until the user pauses, so the phone
never takes over what it did not start and never cuts in mid-sentence.

The PC's wake listener reads its own microphone through PipeWire and waits for a wake
word, so it is not reused here; this is only the part after the wake word. It rests
while a phone holds voice mode (Daemon.phone_in_use).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections import deque
from dataclasses import dataclass, field
from time import monotonic
from typing import TYPE_CHECKING, Any, Awaitable, Callable, Protocol

import numpy as np

from omi.audio.wake import is_backchannel
from omi.events import State

if TYPE_CHECKING:
    from omi.web.server import WebClient

log = logging.getLogger(__name__)

RATE = 16000
QUIET_S = 120.0  # voice mode turns off after this long with no speech
PREROLL_S = 0.5  # audio kept from before speech was confirmed, so the first word is whole
QUEUE_FRAMES = 1500  # 30 s of 20 ms frames waiting for the detector before frames are dropped
FRAME_TIMEOUT_S = 5.0  # the phone streams 50 frames a second; none for this long means it is gone
OVERLAP_TAKEOVER_S = 1.2  # this much speech over Omi's reply interrupts it, whatever it says


class Endpoint(Protocol):
    speaking: bool
    ended: bool

    def feed(self, chunk: np.ndarray) -> None: ...
    def reset(self) -> None: ...


def silero(silence_ms: int) -> Endpoint:
    from omi.audio.vad import EndpointDetector

    return EndpointDetector(silence_ms=silence_ms)


class VoiceSeat:
    """Which phone holds voice mode (from voice_start, while the detector loads too),
    and how its speech detector is made (tests swap it). on_change runs when it goes
    from nobody to a phone or back: the daemon then knows the phone is in use."""

    def __init__(self, detector_factory: Callable[[int], Endpoint] = silero,
                 on_change: Callable[[], None] = lambda: None) -> None:
        self.detector_factory = detector_factory
        self.on_change = on_change
        self._holder: WebClient | None = None

    @property
    def holder(self) -> WebClient | None:
        return self._holder

    @holder.setter
    def holder(self, client: WebClient | None) -> None:
        changed = (client is None) != (self._holder is None)
        self._holder = client
        if changed:
            self.on_change()


@dataclass
class _Overlap:
    """The user talking over this phone's own turn, until it is clear whether they mean
    to interrupt."""

    chunks: list[np.ndarray] = field(default_factory=list)
    speech: int = 0  # samples of speech heard so far


class PhoneVoice:
    """One phone's hands-free listening. feed() takes its mic audio; close() stops
    listening and drops a half-said utterance, but a turn already running goes on."""

    def __init__(self, client: WebClient, detector: Endpoint, *, max_samples: int,
                 on_end: Callable[[str], Awaitable[None]]) -> None:
        self.client = client
        self.detector = detector
        self.max_samples = max_samples
        self._on_end = on_end
        self._queue: asyncio.Queue[np.ndarray] = asyncio.Queue(QUEUE_FRAMES)
        self._preroll: deque[np.ndarray] = deque()
        self._preroll_samples = 0
        self._utt: Any = None  # the session utterance this voice mode opened
        self._began = 0.0  # when it opened
        self._overlap: _Overlap | None = None
        self._ignoring = False  # skip the speech going on now, until the user pauses
        self._heard = monotonic()  # last speech, or the end of the last turn
        self._last_frame = monotonic()
        self._dropped = False
        self._task: asyncio.Task[None] | None = None

    @property
    def session(self) -> Any:
        return self.client.session

    def start(self) -> None:
        self._last_frame = monotonic()
        self._task = asyncio.create_task(self._run(), name="omi-phone-voice")

    def feed(self, pcm: np.ndarray) -> None:
        self._last_frame = monotonic()
        try:
            self._queue.put_nowait(pcm)
        except asyncio.QueueFull:
            if not self._dropped:
                log.warning("phone voice mode is behind; dropping microphone audio")
            self._dropped = True

    async def close(self) -> None:
        task, self._task = self._task, None
        if task is not None and task is not asyncio.current_task():
            task.cancel()
            await asyncio.wait([task])  # not `await task`: a cancel aimed at the caller must reach it
        if self._owns_utterance():
            self._utt = None
            await self.session.cancel_utterance()

    def _owns_utterance(self) -> bool:
        return self._utt is not None and getattr(self.session, "_utt", None) is self._utt

    async def _run(self) -> None:
        try:
            reason = await self._listen()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("phone voice mode failed")
            reason = "error"
        await self._on_end(reason)

    def _quiet_left(self) -> float:
        if self.client.turn_running or self._utt is not None:
            return QUIET_S
        return QUIET_S - (monotonic() - self._heard)

    async def _listen(self) -> str:
        """Returns why it stopped: "quiet", "busy" or "disconnected"."""
        vad = self.detector
        while True:
            left = self._quiet_left()
            if left <= 0:
                return "quiet"
            stalled = FRAME_TIMEOUT_S - (monotonic() - self._last_frame)
            if stalled <= 0 and self._queue.empty():
                log.info("phone voice mode: no audio for %.0f s", FRAME_TIMEOUT_S)
                return "disconnected"  # close() drops a half-said utterance
            try:
                chunk = await asyncio.wait_for(self._queue.get(), max(0.0, min(left, stalled)))
            except TimeoutError:
                continue
            self._dropped = False
            await asyncio.to_thread(vad.feed, chunk)
            if vad.speaking:
                self._heard = monotonic()
            if self._utt is not None and not self._owns_utterance():
                self._utt = None  # the desktop key or another phone took it over
                self._ignoring = True
            if self._utt is not None:
                self.session.feed_audio(chunk)
                if vad.ended:
                    await self._end()
                elif self._utt.samples >= self.max_samples or monotonic() - self._began >= self.max_samples / RATE:
                    await self._end(capped=True)
                continue
            self._keep(chunk)
            if self._overlap is not None:
                await self._follow_overlap(chunk)
                continue
            if self._ignoring:  # set only while the detector is in a stretch of speech
                if vad.ended:
                    vad.reset()
                    self._ignoring = False
                continue
            if vad.ended:  # speech ended before anything was opened: start over
                vad.reset()
                continue
            if not vad.speaking:
                continue
            if self.client.daemon.in_voice_call:
                return "busy"
            how = self._may_talk()
            if how == "open":
                await self._begin()
            elif how == "overlap":
                self._overlap = _Overlap(chunks=list(self._preroll))
                self._overlap.speech = len(chunk)
            else:
                log.info("phone voice mode: heard speech while Omi is busy elsewhere; ignored")
                self._ignoring = True

    def _may_talk(self) -> str | None:
        """"open": start an utterance now; "overlap": the user talks over this phone's
        own turn, decide first; None: leave it alone (see the module docstring)."""
        s = self.session
        if getattr(s, "_utt", None) is not None or getattr(self.client.daemon, "_listening", False):
            return None  # someone else is talking to Omi
        if self.client.turn_running:  # a turn of this phone (voice, typed or push-to-talk)
            if s.state is State.CONFIRMING:
                return "open"  # the answer to its yes/no question
            if s.state is State.ACTING:
                return None  # never cut a tool off halfway
            return "overlap"
        if s.state is State.IDLE and getattr(s, "_turn", None) is None:
            return "open"
        return None

    async def _follow_overlap(self, chunk: np.ndarray) -> None:
        """One chunk of the user talking over this phone's turn."""
        o, vad = self._overlap, self.detector
        assert o is not None
        o.chunks.append(chunk)
        if vad.speaking:
            o.speech += len(chunk)
        if not self.client.turn_running or self.session.state is State.CONFIRMING:
            # Omi finished (or asked a question) while the user talked: a normal utterance.
            self._overlap = None
            self._preroll = deque(o.chunks)
            self._preroll_samples = sum(len(c) for c in o.chunks)
            if self._may_talk() == "open":
                await self._begin()
                if vad.ended:
                    await self._end()
            else:
                self._ignoring = True
            return
        if self.session.state is State.ACTING:
            self._overlap = None
            self._ignoring = True
            return
        if o.speech >= OVERLAP_TAKEOVER_S * RATE:
            self._overlap = None
            self._preroll = deque(o.chunks)
            self._preroll_samples = sum(len(c) for c in o.chunks)
            log.info("phone voice mode: the user talks over Omi")
            await self._begin()
            return
        if not vad.ended:
            return
        self._overlap = None
        vad.reset()
        try:
            heard = await self.session.transcribe_clip(np.concatenate(o.chunks))
        except Exception:
            log.warning("phone voice mode: could not transcribe a remark over Omi", exc_info=True)
            heard = ""
        if is_backchannel(heard):  # also no words at all, like a cough
            log.info("phone voice mode: only an acknowledgement, Omi carries on")
            return
        if not self.client.turn_running or self.session.state is State.ACTING:
            return
        log.info("phone voice mode: heard %r over Omi, Omi stops", heard)
        self._preroll.clear()
        self._preroll_samples = 0
        self._start_turn(heard)

    def _keep(self, chunk: np.ndarray) -> None:
        self._preroll.append(chunk)
        self._preroll_samples += len(chunk)
        while self._preroll and self._preroll_samples - len(self._preroll[0]) >= PREROLL_S * RATE:
            self._preroll_samples -= len(self._preroll.popleft())

    async def _begin(self) -> None:
        s = self.session
        await s.begin_utterance()  # talks over Omi when it is replying to this phone
        self._utt = getattr(s, "_utt", None)
        self._began = monotonic()
        for chunk in self._preroll:
            s.feed_audio(chunk)
        self._preroll.clear()
        self._preroll_samples = 0

    async def _end(self, capped: bool = False) -> None:
        """Run the turn. At the cap the user is still talking: the rest of that speech is
        not a new utterance (it would cut off the turn just started), so it is ignored
        until they pause."""
        self._utt = None
        if capped:
            self._ignoring = True
        else:
            self.detector.reset()
        self._start_turn(None)
        await asyncio.sleep(0)  # the turn takes the utterance before more audio comes in

    def _start_turn(self, text: str | None) -> None:
        self.client._spawn(self.client._turn(text)).add_done_callback(self._turn_done)

    def _turn_done(self, _: asyncio.Task[Any]) -> None:
        self._heard = monotonic()
