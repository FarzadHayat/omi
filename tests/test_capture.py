"""Omi's own overlay is kept out of the screenshots and recordings Omi takes."""

import asyncio

import pytest

from omi.tools import capture, gui, omarchy, system
from tests.test_daemon import Client, call, daemon, sock_dir  # noqa: F401 (fixtures)


def make_veil(*, recording=lambda: False, viewers=True, **kw):
    events: list[dict] = []

    async def broadcast(ev):
        events.append(ev)

    veil = capture.OverlayVeil(broadcast, lambda: viewers, recording=recording, settle=0, poll=0.01, **kw)
    return veil, events


async def test_overlay_hides_for_a_capture_and_comes_back():
    veil, events = make_veil()
    first = await veil.hide()
    second = await veil.hide()
    assert veil.hidden and events == [{"event": "overlay", "hidden": True}]
    await veil.show(first)
    assert veil.hidden, "still hidden while another capture runs"
    await veil.show(second)
    await veil.show("unknown")
    assert not veil.hidden and events[-1] == {"event": "overlay", "hidden": False} and len(events) == 2


async def test_a_capture_that_never_finishes_lets_the_overlay_back():
    veil, events = make_veil(hold_limit=0.02)
    await veil.hide()
    await asyncio.sleep(0.1)
    assert not veil.hidden and events[-1]["hidden"] is False


async def test_overlay_stays_hidden_until_the_recording_stops():
    running = [True]
    veil, events = make_veil(recording=lambda: running[0])
    await veil.hide_while_recording()
    await asyncio.sleep(0.05)
    assert veil.hidden and events == [{"event": "overlay", "hidden": True}]
    running[0] = False
    await asyncio.sleep(0.1)
    assert not veil.hidden and events[-1] == {"event": "overlay", "hidden": False}


@pytest.mark.parametrize(("command", "args", "kind"), [
    ("capture-screenshot", ["fullscreen", "save"], "still"),
    ("capture screenshot", [], "still"),
    ("capture-text", [], "still"),
    ("capture-qr", [], "still"),
    ("capture-screenrecording", ["--fullscreen"], "recording"),
    ("capture-screenrecording", ["--stop-recording"], None),
    ("capture-screenrecording", ["--status"], None),
    ("theme-bg-next", [], None),
])
def test_capture_kind(command, args, kind):
    assert omarchy.capture_kind(command, args) == kind


async def _with_local_veil(monkeypatch, **kw):
    veil, events = make_veil(**kw)
    monkeypatch.setattr(capture, "_local", veil)
    return veil, events


async def test_screenshots_run_with_the_overlay_hidden(tmp_path, monkeypatch):
    veil, events = await _with_local_veil(monkeypatch)
    seen: list[bool] = []

    async def fake_run(argv, timeout=3.0, stdin=None):
        seen.append(veil.hidden)
        if argv[0] == "grim":
            from pathlib import Path
            Path(argv[-1]).write_bytes(b"x")
        return 0, "", ""

    monkeypatch.setattr(gui, "logical_screen_size", lambda: (1920, 1080, 1.0))
    monkeypatch.setattr(gui.tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setattr(gui, "run", fake_run)
    monkeypatch.setattr(system, "run", fake_run)
    monkeypatch.setattr(system, "screenshot_dir", lambda: tmp_path)
    monkeypatch.setattr(omarchy, "run", fake_run)
    assert (await gui.capture_screen()).ok
    assert (await system.screenshot()).ok
    tool = omarchy.make_tool()
    assert (await tool.fn(command="capture-screenshot", args=["fullscreen"])).ok
    assert (await tool.fn(command="theme-bg-next")).ok
    assert seen == [True, True, True, False]
    assert not veil.hidden


async def test_a_recording_started_by_omi_keeps_the_overlay_hidden(monkeypatch):
    running = [True]
    veil, _ = await _with_local_veil(monkeypatch, recording=lambda: running[0])

    async def fake_run(argv, timeout=3.0, stdin=None):
        return 0, "", ""

    monkeypatch.setattr(omarchy, "run", fake_run)
    assert (await omarchy.make_tool().fn(command="capture-screenrecording", args=["--fullscreen"])).ok
    await asyncio.sleep(0.03)
    assert veil.hidden
    running[0] = False
    await asyncio.sleep(0.1)
    assert not veil.hidden


async def test_without_a_daemon_captures_still_run():
    async with capture.overlay_hidden():
        pass
    await capture.hide_while_recording()


async def test_daemon_overlay_command(daemon, monkeypatch):  # noqa: F811
    monkeypatch.setattr(capture, "SETTLE", 0)
    sub = await Client.open(daemon)
    await sub.send({"cmd": "subscribe"})
    assert (await sub.line())["subscribed"]
    [reply] = await call(daemon, {"cmd": "overlay", "action": "hide"})
    assert reply["ok"] and reply["token"]
    assert await sub.line() == {"event": "overlay", "hidden": True}
    [status] = await call(daemon, {"cmd": "status"})
    assert status["overlay_hidden"] is True
    await call(daemon, {"cmd": "overlay", "action": "show", "token": reply["token"]})
    assert await sub.line() == {"event": "overlay", "hidden": False}
    [bad] = await call(daemon, {"cmd": "overlay", "action": "nope"})
    assert not bad["ok"]
    await sub.close()


async def test_tools_over_the_socket_reach_the_daemon(daemon, monkeypatch):  # noqa: F811
    from omi import config

    monkeypatch.setattr(config, "SOCKET_PATH", daemon.socket_path)
    monkeypatch.setattr(capture, "_local", None)
    async with capture.overlay_hidden():
        assert daemon.overlay.hidden
    assert not daemon.overlay.hidden
