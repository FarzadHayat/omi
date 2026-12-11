"""Look at the screen for talkers that cannot see images.

`point_to` finds something from a plain description and points Omi's arrow at it.
Chrome, Electron apps and games often hide their buttons from AT-SPI, so it looks at
a screenshot instead: one Claude Code CLI call with the image finds the box (about
2.5 s with Sonnet, measured on a 1440x810 shot). `look_at_screen` answers a question
about what is on screen the same way. Both work in live voice calls, which cannot look
at screenshots themselves.
"""

from __future__ import annotations

import base64
import json
import re
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from omi.tools import gui
from omi.tools.base import Tool, ToolResult
from omi.tools.capture import overlay_hidden
from omi.tools.system import run

LOCATE_MODEL = "sonnet"  # Haiku was as fast but Sonnet places small targets more reliably
MAX_SHOT_WIDTH = 1440  # Claude scales larger images down anyway; smaller is faster
TIMEOUT_S = 30.0

_PROMPT = (
    "This screenshot is {w}x{h} pixels. Find: {target}. Reply with only JSON "
    '{{"found": true, "x": left, "y": top, "w": width, "h": height, "label": "short name"}} '
    'giving its bounding box in screenshot pixels, or {{"found": false}} if it is not visible.'
)

_LOOK_PROMPT = (
    "This is a screenshot of the user's screen. They asked by voice, about what they are looking at: "
    "{question}\nAnswer from what the screenshot shows, in one to three short plain sentences that will "
    "be read aloud. Name the specific thing you mean (the page, post, app or text). If the answer "
    "is not visible, say what is on screen instead."
)


def shot_scale(logical_width: int) -> float:
    return min(1.0, MAX_SHOT_WIDTH / max(1, logical_width))


def build_capture(path: Path, monitor: str, scale: float) -> list[str]:
    argv = ["grim", "-t", "jpeg", "-q", "82", "-s", f"{scale:.3f}"]
    if monitor:
        argv += ["-o", monitor]
    return [*argv, str(path)]


def build_locate(model: str = LOCATE_MODEL) -> list[str]:
    return [
        "claude", "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
        "--model", model, "--tools", "", "--setting-sources=", "--no-session-persistence",
        "--disable-slash-commands", "--strict-mcp-config", "--permission-prompts", "none",
    ]


def image_message(image: bytes, text: str) -> bytes:
    msg = {"type": "user", "message": {"role": "user", "content": [
        {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                     "data": base64.b64encode(image).decode()}},
        {"type": "text", "text": text},
    ]}}
    return (json.dumps(msg) + "\n").encode()


def locate_message(image: bytes, target: str, w: int, h: int) -> bytes:
    return image_message(image, _PROMPT.format(w=w, h=h, target=target))


def result_text(stdout: str) -> str:
    """The reply text from the CLI's result line, or "" when there is none."""
    for line in stdout.splitlines():
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        if msg.get("type") == "result":
            return str(msg.get("result") or "").strip()
    return ""


def parse_box(stdout: str) -> dict[str, Any] | None:
    """The box from the CLI's result line, or None when it found nothing."""
    found = re.search(r"\{.*\}", result_text(stdout), re.S)
    if not found:
        return None
    try:
        box = json.loads(found.group(0))
    except ValueError:
        return None
    if not box.get("found"):
        return None
    try:
        return {"x": float(box["x"]), "y": float(box["y"]), "w": float(box.get("w", 0)),
                "h": float(box.get("h", 0)), "label": str(box.get("label") or "")}
    except (KeyError, TypeError, ValueError):
        return None


@dataclass
class Shot:
    """A screenshot of the focused monitor, scaled down by `scale`."""

    image: bytes
    monitor: dict[str, Any]
    scale: float
    width: int
    height: int


async def _capture(name: str) -> Shot | ToolResult:
    """Screenshot the focused monitor with Omi's own overlay hidden, or say why not."""
    if not shutil.which("claude"):
        return ToolResult(False, "I need Claude Code installed to look at the screen.")
    mon = gui._focused_monitor()
    lw, lh, _ = gui.logical_screen_size(mon)
    scale = shot_scale(lw)
    path = Path(tempfile.gettempdir()) / "omi-vision" / f"{name}.jpg"
    path.parent.mkdir(parents=True, exist_ok=True)
    async with overlay_hidden():
        rc, _, err = await run(build_capture(path, str(mon.get("name") or ""), scale), timeout=5.0)
    if rc != 0:
        return ToolResult(False, f"Screen capture failed: {err.strip() or rc}")
    return Shot(path.read_bytes(), mon, scale, round(lw * scale), round(lh * scale))


async def _ask(message: bytes) -> str | ToolResult:
    """Send one image message to the Claude CLI and return its raw stdout."""
    try:
        rc, out, err = await run(build_locate(), timeout=TIMEOUT_S, stdin=message)
    except TimeoutError:
        return ToolResult(False, "Looking at the screen took too long.")
    if rc != 0 and not out:
        return ToolResult(False, f"I couldn't look at the screen: {err.strip()[-160:] or rc}")
    return out


async def point_to(target: str, label: str = "", duration: int = 8) -> ToolResult:
    """Look at the screen, find `target`, and point Omi's arrow at it."""
    target = target.strip()
    if not target:
        return ToolResult(False, "Tell me what to point at.")
    shot = await _capture("locate")
    if isinstance(shot, ToolResult):
        return shot
    out = await _ask(locate_message(shot.image, target, shot.width, shot.height))
    if isinstance(out, ToolResult):
        return out
    box = parse_box(out)
    if box is None:
        return ToolResult(False, f"I can't see {target} on screen.")
    # Screenshot pixels to logical desktop coordinates on the focused monitor.
    mon, scale = shot.monitor, shot.scale
    ox, oy = int(mon.get("x") or 0), int(mon.get("y") or 0)
    x, y = ox + box["x"] / scale, oy + box["y"] / scale
    w, h = box["w"] / scale, box["h"] / scale
    cx, cy = round(x + w / 2), round(y + h / 2)
    shown = label or box["label"] or target
    await gui.point_at(cx, cy, label=shown, w=round(w), h=round(h), duration=duration)
    # The coordinates go in the text too: live calls only see a tool's text.
    return ToolResult(True, f"Pointing at {shown}, center {cx}, {cy}.",
                      {"x": cx, "y": cy, "w": round(w), "h": round(h), "label": shown})


async def look_at_screen(question: str = "") -> ToolResult:
    """Look at the screen and answer `question` about what is on it."""
    question = question.strip() or "What is on the screen right now?"
    shot = await _capture("look")
    if isinstance(shot, ToolResult):
        return shot
    out = await _ask(image_message(shot.image, _LOOK_PROMPT.format(question=question)))
    if isinstance(out, ToolResult):
        return out
    answer = result_text(out)
    if not answer:
        return ToolResult(False, "I couldn't make out the screen.")
    return ToolResult(True, answer)


def tools() -> list[Tool]:
    s = {"type": "string"}
    return [
        Tool("point_to",
             "Find something on screen from a description (like 'the search box' or 'the Save button') "
             "and point Omi's arrow at it. Returns its center x, y for a follow-up click.",
             {"type": "object", "properties": {"target": s, "label": s, "duration": {"type": "integer"}},
              "required": ["target"]},
             "read", point_to),
        Tool("look_at_screen",
             "Look at the user's screen and answer a question about it. Use it whenever the user says "
             "'this', 'that' or 'here', or asks about something they are looking at or reading. "
             "Pass their question as they asked it.",
             {"type": "object", "properties": {"question": s}, "required": ["question"]},
             "read", look_at_screen),
    ]
