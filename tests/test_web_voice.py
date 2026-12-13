"""Phone hands-free voice mode and catching up after a drop. Speech detection uses a fake
detector that calls loud audio speech (synthetic audio means little to Silero)."""

import asyncio
import threading

import numpy as np
import pytest

from omi.event_ring import FIRST_SYNC_MAX, RING_SIZE, EventRing
from omi.events import State, TextDelta, TurnDone
from omi.web import server as web
from omi.web import voice as phone_voice
from omi.voice_id import Voiceprints
from tests.fakes import FakeBrain, FakeEndpoint, FakeWake
from tests.test_passkey import nth, paired, unlocked
from tests.test_web import Phone, make, mic_frames


def frames(seconds, loud):
    n = int(16000 * seconds)
    pcm = (np.sin(np.arange(n) / 8) * 8000).astype("<i2") if loud else np.zeros(n, "<i2")
    return [pcm[i:i + 320].tobytes() for i in range(0, n, 320)]


async def speak(phone, seconds=0.3, pause=0.2):
    """Talk for a moment, then stay quiet long enough for the turn to end (5 chunks)."""
    for f in frames(seconds, True) + frames(pause, False):
        await phone.send(f)


async def started(d, brain=None, **kw):
    daemon = make(d, brain=brain, **kw)
    daemon.detectors = []

    def detector(silence_ms):
        det = FakeEndpoint()
        daemon.detectors.append((silence_ms, det))
        return det

    daemon.web.voice.detector_factory = detector
    await daemon.start()
    return daemon


@pytest.fixture
async def d(sock_dir):
    daemon = await started(sock_dir)
    yield daemon
    await daemon.close()


async def voice_on(phone):
    await phone.wait(lambda e: e["event"] == "hello")
    await phone.send({"cmd": "voice_start"})
    await phone.wait(lambda e: e["event"] == "voice" and e["phase"] == "on")


def kinds(phone, kind, **match):
    return [e for e in phone.kinds(kind) if all(e.get(k) == v for k, v in match.items())]


async def until(cond, timeout=3.0):
    end = asyncio.get_running_loop().time() + timeout
    while not cond():
        if asyncio.get_running_loop().time() > end:
            raise AssertionError("condition not met in time")
        await asyncio.sleep(0.02)


# --- voice mode ----------------------------------------------------------------------


async def test_the_desktop_stays_quiet_while_a_phone_holds_voice_mode(d, tmp_path):
    d.wake = FakeWake()
    d.voiceprints = Voiceprints(tmp_path / "v.json")
    played: list[str] = []
    d.session.play_sfx = played.append
    await d._sync_listener()
    assert d.wake.active and d.status()["phone"] is False
    phone = await Phone.open(d)
    await voice_on(phone)
    await until(lambda: not d.wake.active)  # no wake word or look to talk on the PC
    assert d.phone_in_use and d.status()["phone"] is True
    await phone.wait(lambda e: e["event"] == "phone" and e["in_use"] is True)  # as the desktop gets it
    await d._set("wake.look_to_talk", "on")  # settings changed meanwhile do not wake it
    await d._set("wake.enabled", "on")
    assert not d.wake.active
    await speak(phone)  # the reply and its sounds are the phone's
    await phone.wait(lambda e: e["event"] == "done")
    assert phone.frames and not d.out.writes and played == []
    asking = asyncio.create_task(d._ask_user("Delete the old logs?"))  # from the worker, say
    await phone.wait(lambda e: e["event"] == "confirm_request")
    await asyncio.sleep(0.05)
    assert not d.out.writes and played == []  # shown, not asked aloud on the PC
    d.session.answer(False)
    assert await asking is False
    await phone.send({"cmd": "voice_stop"})
    await until(lambda: d.wake.active)  # back as configured
    assert not d.phone_in_use and d.status()["phone"] is False
    await phone.wait(lambda e: e["event"] == "phone" and e["in_use"] is False)
    assert d.wake.log == ["start", "stop", "start"]
    await phone.close()


async def test_a_turn_started_at_the_pc_is_the_pcs_while_a_phone_holds_voice_mode(d, tmp_path):
    """The hotkey works as before: its turn shows and plays on the PC (phone false for
    it, with no flicker), and the phone is in use again once it ends."""
    from tests.test_daemon import Client

    d.wake = FakeWake()
    d.voiceprints = Voiceprints(tmp_path / "v.json")
    await d._sync_listener()
    phone = await Phone.open(d)
    await voice_on(phone)
    await phone.wait(lambda e: e["event"] == "phone" and e["in_use"] is True)
    pc = await Client.open(d)
    await pc.send({"cmd": "ptt_start", "quiet": True})
    assert await pc.line() == {"ok": True}
    await until(lambda: not d.phone_in_use)
    assert d.status()["phone"] is False
    await pc.send({"cmd": "ptt_stop"})
    lines = await pc.until_done()
    assert lines[-1]["done"] and d.out.writes and not phone.frames  # the PC's reply
    await phone.wait(lambda e: e["event"] == "phone" and e["in_use"] is True and len(kinds(phone, "phone")) == 3)
    assert [e["in_use"] for e in kinds(phone, "phone")] == [True, False, True]
    assert d.phone_in_use and not d.wake.active
    await pc.close()
    await phone.close()


async def test_a_voice_mode_turn_keeps_the_phone_in_use_after_voice_mode_goes_off(sock_dir, tmp_path):
    script = [(0.0, TextDelta("Working on it.")), (0.4, TextDelta("Done.")), (0.0, TurnDone())]
    d = await started(sock_dir, brain=FakeBrain(script))
    try:
        d.wake = FakeWake()
        d.voiceprints = Voiceprints(tmp_path / "v.json")
        await d._sync_listener()
        phone = await Phone.open(d)
        await voice_on(phone)
        await speak(phone)
        await until(lambda: d.session.turn_out() is not None)
        await phone.send({"cmd": "voice_stop"})  # or the phone went silent: its turn goes on
        await phone.wait(lambda e: e["event"] == "voice" and e["phase"] == "off")
        await asyncio.sleep(0.1)
        assert d.web.voice.holder is None and d.phone_in_use and not d.wake.active
        await phone.wait(lambda e: e["event"] == "done")
        await until(lambda: d.wake.active)  # now it is over
        assert not d.phone_in_use and [e["in_use"] for e in kinds(phone, "phone")] == [True, False]
        await phone.close()
    finally:
        await d.close()


async def test_voice_mode_runs_a_turn_per_utterance_and_keeps_listening(d):
    phone = await Phone.open(d)
    await voice_on(phone)
    assert d.detectors[0][0] == d.cfg.wake.silence_ms
    for f in frames(0.2, False):  # silence alone does nothing
        await phone.send(f)
    await asyncio.sleep(0.1)
    assert d.session.state.value == "idle" and not phone.kinds("done")
    await speak(phone)
    first = await phone.wait(lambda e: e["event"] == "done")
    assert first["ok"] and first["reply"] == "Sure, all done."
    assert ("user", "turn the volume up") in [(e["role"], e["text"]) for e in phone.kinds("transcript")]
    assert phone.frames and d.out.writes == []  # the reply plays on the phone only
    await speak(phone)  # still listening: a second turn
    await phone.wait(lambda e: len(phone.kinds("done")) == 2)
    assert d.session.stt.calls == 2
    await phone.send({"cmd": "voice_stop"})
    off = await phone.wait(lambda e: e["event"] == "voice" and e["phase"] == "off")
    assert off["reason"] == "stopped" and d.web.voice.holder is None
    await phone.close()


async def test_the_first_word_is_kept(d):
    fed = []
    real = d.session.feed_audio
    d.session.feed_audio = lambda pcm: (fed.append(pcm), real(pcm))
    phone = await Phone.open(d)
    await voice_on(phone)
    for f in frames(0.2, False):
        await phone.send(f)
    await speak(phone, seconds=0.3)
    await phone.wait(lambda e: e["event"] == "done")
    # Speech is confirmed on the third loud chunk; the two before it come from the pre-roll.
    loud = sum(len(c) for c in fed if np.abs(c).max() > 0.01)
    assert loud == int(16000 * 0.3)
    assert sum(len(c) for c in fed) <= 16000 * (0.3 + phone_voice.PREROLL_S + 0.2)
    await phone.close()


async def test_short_noises_do_not_start_a_turn(d):
    phone = await Phone.open(d)
    await voice_on(phone)
    for _ in range(5):  # two loud chunks, under the onset debounce of three
        for f in frames(0.04, True) + frames(0.04, False):
            await phone.send(f)
    await asyncio.sleep(0.2)
    assert d.session.state.value == "idle" and d.session.stt.calls == 0
    await phone.close()


LONG_REPLY = [(0.0, TextDelta("Here is a long answer, ")), (5.0, TextDelta("never said")), (0.0, TurnDone())]


async def test_talking_over_the_reply_interrupts_it(sock_dir):
    d = await started(sock_dir, brain=FakeBrain(LONG_REPLY))
    try:
        phone = await Phone.open(d)
        await voice_on(phone)
        await speak(phone)
        await phone.wait(lambda e: e.get("state") == "speaking")
        await speak(phone)  # a short remark over Omi: transcribed first, and it is not "mm-hm"
        done = await phone.wait(lambda e: e["event"] == "done")
        assert done["cancelled"]
        await phone.wait(lambda e: e.get("event") == "audio" and e["phase"] == "stop")
        # the remark is the next turn
        await phone.wait(lambda e: len(kinds(phone, "transcript", role="user")) == 2)
        assert d.session.stt.calls == 2
        await phone.send({"cmd": "voice_stop"})
        await phone.wait(lambda e: e["event"] == "voice" and e["phase"] == "off")
        await d.session.stop()
        await phone.close()
    finally:
        await d.close()


async def test_long_speech_over_the_reply_interrupts_at_once(sock_dir):
    d = await started(sock_dir, brain=FakeBrain(LONG_REPLY))
    try:
        phone = await Phone.open(d)
        await voice_on(phone)
        await speak(phone)
        await phone.wait(lambda e: e.get("state") == "speaking")
        for f in frames(1.4, True):  # past the 1.2 s takeover, no pause
            await phone.send(f)
        done = await phone.wait(lambda e: e["event"] == "done")
        assert done["cancelled"] and d.session.stt.calls == 1  # nothing transcribed to decide
        await until(lambda: d.session.state.value == "listening" and d.session._utt is not None)
        await phone.send({"cmd": "voice_stop"})
        await until(lambda: d.session._utt is None)  # the half-said utterance was dropped
        await phone.close()
    finally:
        await d.close()


async def test_an_acknowledgement_does_not_interrupt(sock_dir):
    script = [(0.0, TextDelta("Here is the answer, ")), (0.8, TextDelta("all of it.")), (0.0, TurnDone())]
    d = await started(sock_dir, brain=FakeBrain(script))
    try:
        phone = await Phone.open(d)
        await voice_on(phone)
        await speak(phone)
        await phone.wait(lambda e: e.get("state") == "speaking")
        d.session.stt.text = "mm-hmm"
        await speak(phone)
        done = await phone.wait(lambda e: e["event"] == "done")
        assert not done["cancelled"] and done["reply"] == "Here is the answer, all of it."
        assert d.session.stt.calls == 2  # the remark was heard, and let go
        assert len(kinds(phone, "transcript", role="user")) == 1
        await phone.close()
    finally:
        await d.close()


async def test_a_running_tool_is_not_interrupted(sock_dir):
    script = [(0.8, TextDelta("Done clicking.")), (0.0, TurnDone())]
    d = await started(sock_dir, brain=FakeBrain(script))
    try:
        phone = await Phone.open(d)
        await voice_on(phone)
        await speak(phone)
        await phone.wait(lambda e: e.get("state") == "thinking")
        d.session.state = State.ACTING  # as while a tool clicks and types on the PC
        await speak(phone, seconds=1.4)  # even long speech
        done = await phone.wait(lambda e: e["event"] == "done")
        assert not done["cancelled"] and done["reply"] == "Done clicking."
        assert d.session.stt.calls == 1
        await phone.close()
    finally:
        await d.close()


async def test_voice_mode_leaves_a_turn_from_the_pc_alone(sock_dir):
    script = [(0.0, TextDelta("Answer on the PC speakers, ")), (0.6, TextDelta("finished.")), (0.0, TurnDone())]
    d = await started(sock_dir, brain=FakeBrain(script))
    try:
        phone = await Phone.open(d)
        await voice_on(phone)
        desk = asyncio.create_task(d.session.run_turn("what time is it"))
        await phone.wait(lambda e: e.get("state") == "speaking")
        await speak(phone, seconds=1.4)  # the phone hears the PC speakers (or the user)
        res = await desk
        assert not res.cancelled and d.session.stt.calls == 0 and not phone.kinds("done")
        await speak(phone)  # once Omi is idle, the phone talks as usual
        done = await phone.wait(lambda e: e["event"] == "done")
        assert done["ok"] and d.session.stt.calls == 1
        await phone.close()
    finally:
        await d.close()


async def test_voice_mode_does_not_take_another_phones_push_to_talk(d):
    a, b = await Phone.open(d), await Phone.open(d)
    await voice_on(a)
    await b.wait(lambda e: e["event"] == "hello")
    await b.send({"cmd": "ptt_start"})
    await b.wait(lambda e: e.get("state") == "listening")
    utt = d.session._utt
    await speak(a)  # phone A hears someone talk meanwhile
    for f in mic_frames(0.3):
        await b.send(f)
    await asyncio.sleep(0.1)
    assert d.session._utt is utt
    await b.send({"cmd": "ptt_stop"})
    done = await b.wait(lambda e: e["event"] == "done")
    assert done["ok"] and not b.kinds("error") and not a.kinds("done")
    await a.close()
    await b.close()


async def test_voice_mode_turns_off_when_nobody_talks(d, monkeypatch):
    monkeypatch.setattr(phone_voice, "QUIET_S", 0.3)
    phone = await Phone.open(d)
    await voice_on(phone)
    off = await phone.wait(lambda e: e["event"] == "voice" and e["phase"] == "off")
    assert off["reason"] == "quiet" and d.web.voice.holder is None
    await phone.close()


async def test_the_quiet_clock_waits_for_a_running_turn(sock_dir, monkeypatch):
    monkeypatch.setattr(phone_voice, "QUIET_S", 0.3)
    script = [(0.0, TextDelta("Working on it, ")), (0.6, TextDelta("done.")), (0.0, TurnDone())]
    d = await started(sock_dir, brain=FakeBrain(script))
    try:
        phone = await Phone.open(d)
        await voice_on(phone)
        await speak(phone)
        await phone.wait(lambda e: e["event"] == "done", timeout=4)
        assert not kinds(phone, "voice", phase="off")  # not while Omi was busy
        off = await phone.wait(lambda e: e["event"] == "voice" and e["phase"] == "off")
        assert off["reason"] == "quiet"
        await phone.close()
    finally:
        await d.close()


async def test_only_one_phone_holds_voice_mode(d):
    a, b = await Phone.open(d), await Phone.open(d)
    await voice_on(a)
    await b.wait(lambda e: e["event"] == "hello")
    await b.send({"cmd": "voice_start"})
    off = await b.wait(lambda e: e["event"] == "voice")
    assert off == {"event": "voice", "phase": "off", "reason": "busy"}
    await a.close()
    await until(lambda: d.web.voice.holder is None)  # the seat is free once it leaves
    await b.send({"cmd": "voice_start"})
    await b.wait(lambda e: e["event"] == "voice" and e["phase"] == "on")
    await b.close()


async def test_push_to_talk_waits_for_voice_mode_to_end(d):
    phone = await Phone.open(d)
    await voice_on(phone)
    await phone.send({"cmd": "ptt_start"})
    err = await phone.wait(lambda e: e["event"] == "error")
    assert err["text"] == "voice mode is on"
    await phone.send({"cmd": "voice_stop"})
    await phone.wait(lambda e: e["event"] == "voice" and e["phase"] == "off")
    await phone.send({"cmd": "ptt_start"})
    await phone.wait(lambda e: e.get("state") == "listening")
    await phone.send({"cmd": "stop"})
    await phone.close()


async def test_voice_mode_is_refused_during_a_desktop_call(d):
    phone = await Phone.open(d)
    await phone.wait(lambda e: e["event"] == "hello")
    d._call_task = asyncio.get_running_loop().create_future()
    try:
        await phone.send({"cmd": "voice_start"})
        err = await phone.wait(lambda e: e["event"] == "error")
        assert err["text"] == web.CALL_BUSY and d.web.voice.holder is None
    finally:
        d._call_task = None
    await phone.close()


async def test_a_call_starting_ends_voice_mode_at_the_next_word(d):
    phone = await Phone.open(d)
    await voice_on(phone)
    d._call_task = asyncio.get_running_loop().create_future()
    try:
        for f in frames(0.1, True):
            await phone.send(f)
        off = await phone.wait(lambda e: e["event"] == "voice" and e["phase"] == "off")
        assert off["reason"] == "busy" and d.session._utt is None
    finally:
        d._call_task = None
    await phone.close()


async def test_a_detector_that_fails_to_load_reports_an_error(d):
    def broken(_):
        raise RuntimeError("no model")

    d.web.voice.detector_factory = broken
    phone = await Phone.open(d)
    await phone.wait(lambda e: e["event"] == "hello")
    await phone.send({"cmd": "voice_start"})
    off = await phone.wait(lambda e: e["event"] == "voice")
    assert off["phase"] == "off" and off["reason"] == "error" and d.web.voice.holder is None
    await phone.close()


async def test_a_long_utterance_is_sent_at_the_cap(sock_dir, monkeypatch):
    monkeypatch.setattr(web, "MAX_UTTERANCE_S", 0.3)
    d = await started(sock_dir, brain=FakeBrain([(0.3, TextDelta("Got all of that.")), (0.0, TurnDone())]))
    try:
        phone = await Phone.open(d)
        await voice_on(phone)
        for f in frames(0.6, True):  # never pauses: what comes after the cap is not a new turn
            await phone.send(f)
        done = await phone.wait(lambda e: e["event"] == "done")
        assert done["ok"] and not done["cancelled"] and done["reply"] == "Got all of that."
        assert d.session.stt.calls == 1 and len(phone.kinds("done")) == 1
        await speak(phone, seconds=0.1)  # the pause ends it; the next speech is a turn again
        await speak(phone)
        await phone.wait(lambda e: len(phone.kinds("done")) == 2)
        await phone.close()
    finally:
        await d.close()


async def test_a_phone_that_goes_silent_mid_utterance_lets_go(d, monkeypatch):
    monkeypatch.setattr(phone_voice, "FRAME_TIMEOUT_S", 0.3)
    phone = await Phone.open(d)
    await voice_on(phone)
    for f in frames(0.1, True):  # starts talking, then its network vanishes (no close)
        await phone.send(f)
    await until(lambda: d.session.state.value == "listening")
    off = await phone.wait(lambda e: e["event"] == "voice" and e["phase"] == "off")
    assert off["reason"] == "disconnected"
    assert d.session._utt is None and d.session.state.value == "idle" and d.web.voice.holder is None
    await phone.close()


async def test_voice_stop_is_handled_while_the_detector_loads(d):
    release = threading.Event()

    def slow(_):  # like the first use, when the model downloads
        release.wait(5)
        return FakeEndpoint()

    d.web.voice.detector_factory = slow
    phone = await Phone.open(d)
    await phone.wait(lambda e: e["event"] == "hello")
    await phone.send({"cmd": "voice_start"})
    await phone.send({"cmd": "voice_stop"})
    off = await phone.wait(lambda e: e["event"] == "voice", timeout=1)
    assert off["phase"] == "off" and off["reason"] == "stopped" and d.web.voice.holder is None
    release.set()
    await asyncio.sleep(0.2)
    assert [e["phase"] for e in phone.kinds("voice")] == ["off"]  # the late detector is not used
    await phone.close()


async def test_hanging_up_mid_turn_lets_the_pc_finish(sock_dir):
    script = [(0.3, TextDelta("The answer came after you left.")), (0.0, TurnDone())]
    d = await started(sock_dir, brain=FakeBrain(script))
    try:
        phone = await Phone.open(d)
        await voice_on(phone)
        await speak(phone)
        await phone.wait(lambda e: e.get("state") == "thinking")
        await phone.close()
        await until(lambda: any(e.get("role") == "assistant" for e in d.ring.since(0)[0]))
        assert d.web.voice.holder is None
        said = [e for e in d.ring.since(0)[0] if e.get("event") == "transcript"]
        assert [(e["role"], e["text"]) for e in said] == [
            ("user", "turn the volume up"), ("assistant", "The answer came after you left.")]
        await until(lambda: d.session.state.value == "idle")
        # back again: the phone catches up on the reply it missed
        again = await Phone.open(d)
        await again.wait(lambda e: e["event"] == "hello")
        await again.send({"cmd": "sync", "after": said[0]["n"]})
        synced = await again.wait(lambda e: e["event"] == "synced")
        replayed = [e for e in again.kinds("transcript")]
        assert [e["text"] for e in replayed] == ["The answer came after you left."]
        assert synced == {"event": "synced", "last": d.ring.last, "gap": False}
        await again.close()
    finally:
        await d.close()


async def test_hanging_up_mid_utterance_drops_it(d):
    phone = await Phone.open(d)
    await voice_on(phone)
    for f in frames(0.1, True):
        await phone.send(f)
    await until(lambda: d.session.state.value == "listening")
    await phone.close()
    await until(lambda: d.session._utt is None and d.session.state.value == "idle")
    assert d.session.stt.calls == 0 and d.web.voice.holder is None


# --- catching up ---------------------------------------------------------------------


async def test_events_carry_their_number_and_sync_replays_in_order(d):
    phone = await Phone.open(d)
    await phone.wait(lambda e: e["event"] == "hello")
    await phone.send({"cmd": "say", "text": "hi"})
    await phone.wait(lambda e: e["event"] == "done")
    live = [e for e in phone.events if "n" in e]
    assert [e["event"] for e in live] == ["transcript", "transcript"]
    assert all(isinstance(e["at"], float) for e in live)
    assert all(e.get("n") is None for e in phone.kinds("state") + phone.kinds("timing"))
    for i in range(3):
        await d.broadcast({"event": "progress", "text": f"step {i}"})
    await phone.wait(lambda e: e.get("text") == "step 2")
    mark = live[-1]["n"]
    phone.events.clear()
    await phone.send({"cmd": "sync", "after": mark})
    synced = await phone.wait(lambda e: e["event"] == "synced")
    replay = phone.events[:-1]
    assert [e["text"] for e in replay] == ["step 0", "step 1", "step 2"]
    assert [e["n"] for e in replay] == [mark + 1, mark + 2, mark + 3]
    assert synced == {"event": "synced", "last": mark + 3, "gap": False}
    phone.events.clear()
    await phone.send({"cmd": "sync", "after": mark + 3})  # nothing new
    assert await phone.wait(lambda e: e["event"] == "synced") == {"event": "synced", "last": mark + 3, "gap": False}
    assert len(phone.events) == 1
    await phone.close()


async def test_sync_reports_a_gap_when_events_were_dropped(d):
    first = d.ring.last
    for i in range(RING_SIZE + 10):
        await d.broadcast({"event": "progress", "text": f"step {i}"})
    phone = await Phone.open(d)
    await phone.wait(lambda e: e["event"] == "hello")
    await phone.send({"cmd": "sync", "after": first + 5})  # 5 seen, 6 to 10 are gone
    synced = await phone.wait(lambda e: e["event"] == "synced")
    replay = phone.kinds("progress")
    assert synced["gap"] is True and len(replay) == RING_SIZE
    assert replay[0]["text"] == "step 10" and replay[-1]["n"] == synced["last"]
    await phone.close()


async def test_a_new_phone_gets_only_the_last_fifty(d):
    for i in range(80):
        await d.broadcast({"event": "progress", "text": f"step {i}"})
    phone = await Phone.open(d)
    await phone.wait(lambda e: e["event"] == "hello")
    await phone.send({"cmd": "sync", "after": 0})
    synced = await phone.wait(lambda e: e["event"] == "synced")
    replay = phone.kinds("progress")
    assert len(replay) == FIRST_SYNC_MAX == 50
    assert [e["text"] for e in replay] == [f"step {i}" for i in range(30, 80)]
    assert synced["gap"] is True  # thirty older ones were not sent
    await phone.close()


async def test_sync_checks_its_argument(d):
    phone = await Phone.open(d)
    for bad in (-1, "5", True, 1.5):
        await phone.send({"cmd": "sync", "after": bad})
    await phone.wait(lambda e: len(phone.kinds("error")) == 4)
    assert all("sync needs" in e["text"] for e in phone.kinds("error"))
    await phone.close()


def test_ring_keeps_only_conversation_events():
    ring = EventRing(start=0)
    for ev in ({"event": "state", "state": "idle"}, {"event": "timing", "total_ms": 1},
               {"event": "audio", "phase": "end"}, {"event": "transcript", "role": "user", "text": "hm", "final": False},
               {"event": "mascot", "action": "clear"}):
        assert ring.add(ev) is ev and "n" not in ev
    kept = [ring.add({"event": k}) for k in ("transcript", "tool", "progress", "confirm_request", "voice_call")]
    assert [e["n"] for e in kept] == [1, 2, 3, 4, 5]
    assert ring.since(0) == (kept, False)


def test_ring_forgets_after_six_hours():
    now = [1000.0]
    ring = EventRing(start=0, clock=lambda: now[0])
    ring.add({"event": "progress", "text": "old"})
    now[0] += 3 * 3600
    ring.add({"event": "progress", "text": "newer"})
    now[0] += 3 * 3600 + 1  # the first is now over six hours old
    events, gap = ring.since(0)
    assert [e["text"] for e in events] == ["newer"] and gap is True
    assert ring.since(1) == (events, False)
    now[0] += 3 * 3600
    assert ring.since(1) == ([], True)  # n=2 existed but is gone too


def test_numbers_keep_going_up_across_restarts():
    before = EventRing()
    stale = before.add({"event": "progress"})["n"]
    after = EventRing(clock=lambda: 10**10)  # a later boot
    after.add({"event": "progress", "text": "new"})
    events, gap = after.since(stale)  # a number the new daemon never handed out
    assert [e["text"] for e in events] == ["new"] and gap is True and events[0]["n"] > stale


# --- with the passkey lock -----------------------------------------------------------


@pytest.fixture
async def locked(sock_dir):
    daemon = await started(sock_dir, passkey=True)
    daemon.web.passkeys.clock = lambda: 1000.0
    yield daemon
    await daemon.close()


async def test_nothing_is_replayed_before_unlock(locked):
    d = locked
    await d.broadcast({"event": "progress", "text": "private"})
    auth = paired(d)
    phone = await Phone.open(d)
    await nth(phone, "auth")
    for cmd in ({"cmd": "sync", "after": 0}, {"cmd": "voice_start"}):
        await phone.send(cmd)
    await phone.wait(lambda e: len(phone.kinds("error")) == 2)
    assert all(e["text"] == "locked" for e in phone.kinds("error"))
    assert not phone.kinds("progress") and not phone.kinds("synced") and not phone.kinds("voice")
    assert d.web.voice.holder is None
    await phone.close()
    phone, _ = await unlocked(d, auth)
    await phone.send({"cmd": "sync", "after": 0})
    await phone.wait(lambda e: e["event"] == "synced")
    assert [e["text"] for e in phone.kinds("progress")] == ["private"]
    await phone.close()


async def test_locking_turns_voice_mode_off(locked):
    d = locked
    phone, _ = await unlocked(d, paired(d))
    await phone.send({"cmd": "voice_start"})
    await phone.wait(lambda e: e["event"] == "voice" and e["phase"] == "on")
    await phone.send({"cmd": "lock"})
    off = await phone.wait(lambda e: e["event"] == "voice" and e["phase"] == "off")
    assert off["reason"] == "stopped" and d.web.voice.holder is None
    await nth(phone, "auth", 1)
    for f in frames(0.3, True):  # a locked phone's audio goes nowhere
        await phone.send(f)
    await asyncio.sleep(0.1)
    assert d.session.state.value == "idle" and d.detectors[0][1].fed == 0
    await phone.close()
