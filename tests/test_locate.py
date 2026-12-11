import json
from pathlib import Path

import pytest

from omi.tools import gui, locate


def result_line(text: str) -> str:
    return json.dumps({"type": "result", "result": text})


def test_parse_box_reads_the_result_line():
    out = "\n".join([json.dumps({"type": "system"}),
                     result_line('Here: {"found": true, "x": 300, "y": 30, "w": 720, "h": 28, "label": "address bar"}')])
    assert locate.parse_box(out) == {"x": 300.0, "y": 30.0, "w": 720.0, "h": 28.0, "label": "address bar"}


@pytest.mark.parametrize("text", ['{"found": false}', "no idea", '{"found": true}', ""])
def test_parse_box_returns_none_when_nothing_found(text):
    assert locate.parse_box(result_line(text)) is None


def test_shot_is_capped_for_speed():
    assert locate.shot_scale(1920) == 0.75
    assert locate.shot_scale(1280) == 1.0


@pytest.mark.asyncio
async def test_point_to_maps_screenshot_box_to_desktop_and_points(tmp_path, monkeypatch):
    monkeypatch.setattr(locate.shutil, "which", lambda _: "/usr/bin/claude")
    monkeypatch.setattr(locate.tempfile, "gettempdir", lambda: str(tmp_path))
    monitor = {"name": "DP-2", "x": 1920, "y": 0, "width": 1920, "height": 1080, "scale": 1.0, "focused": True}
    monkeypatch.setattr(gui, "_focused_monitor", lambda: monitor)
    calls: list[list[str]] = []
    pointed: dict = {}

    async def fake_run(argv, timeout=3.0, stdin=None):
        calls.append(argv)
        if argv[0] == "grim":
            Path(argv[-1]).write_bytes(b"jpeg")
            return 0, "", ""
        assert b"1440x810" in stdin and b"the search box" in stdin
        return 0, result_line('{"found": true, "x": 300, "y": 30, "w": 720, "h": 30, "label": "search box"}'), ""

    async def fake_point_at(x, y, label="", w=0, h=0, duration=8):
        pointed.update(x=x, y=y, w=w, h=h, label=label)

    monkeypatch.setattr(locate, "run", fake_run)
    monkeypatch.setattr(gui, "point_at", fake_point_at)
    res = await locate.point_to("the search box")
    assert res.ok and res.text == "Pointing at search box, center 2800, 60."
    assert calls[0][:7] == ["grim", "-t", "jpeg", "-q", "82", "-s", "0.750"] and "DP-2" in calls[0]
    # 300/0.75 = 400 left, 960 wide -> center 880, plus the monitor's 1920 offset
    assert pointed == {"x": 2800, "y": 60, "w": 960, "h": 40, "label": "search box"}


@pytest.mark.asyncio
async def test_point_to_says_when_it_cannot_see_it(tmp_path, monkeypatch):
    monkeypatch.setattr(locate.shutil, "which", lambda _: "/usr/bin/claude")
    monkeypatch.setattr(locate.tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setattr(gui, "_focused_monitor", lambda: {"width": 1920, "height": 1080, "scale": 1.0})

    async def fake_run(argv, timeout=3.0, stdin=None):
        if argv[0] == "grim":
            Path(argv[-1]).write_bytes(b"jpeg")
            return 0, "", ""
        return 0, result_line('{"found": false}'), ""

    monkeypatch.setattr(locate, "run", fake_run)
    res = await locate.point_to("the purple button")
    assert not res.ok and res.text == "I can't see the purple button on screen."


@pytest.mark.asyncio
async def test_look_at_screen_answers_the_question_from_a_screenshot(tmp_path, monkeypatch):
    monkeypatch.setattr(locate.shutil, "which", lambda _: "/usr/bin/claude")
    monkeypatch.setattr(locate.tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setattr(gui, "_focused_monitor", lambda: {"width": 1920, "height": 1080, "scale": 1.0})
    sent: list[bytes] = []

    async def fake_run(argv, timeout=3.0, stdin=None):
        if argv[0] == "grim":
            Path(argv[-1]).write_bytes(b"jpeg")
            return 0, "", ""
        sent.append(stdin)
        return 0, result_line("It's a post about a bankruptcy auction; it looks like a scam."), ""

    monkeypatch.setattr(locate, "run", fake_run)
    res = await locate.look_at_screen("Is this bankruptcy auction thing legit?")
    assert res.ok and res.text == "It's a post about a bankruptcy auction; it looks like a scam."
    msg = json.loads(sent[0])["message"]["content"]
    assert msg[0]["type"] == "image" and "Is this bankruptcy auction thing legit?" in msg[1]["text"]


@pytest.mark.asyncio
async def test_look_at_screen_says_when_it_gets_no_answer(tmp_path, monkeypatch):
    monkeypatch.setattr(locate.shutil, "which", lambda _: "/usr/bin/claude")
    monkeypatch.setattr(locate.tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setattr(gui, "_focused_monitor", lambda: {"width": 1920, "height": 1080, "scale": 1.0})

    async def fake_run(argv, timeout=3.0, stdin=None):
        if argv[0] == "grim":
            Path(argv[-1]).write_bytes(b"jpeg")
            return 0, "", ""
        return 1, "", ""

    monkeypatch.setattr(locate, "run", fake_run)
    res = await locate.look_at_screen("what is this?")
    assert not res.ok
