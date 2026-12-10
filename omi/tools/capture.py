"""Keep Omi's on-screen companion (avatar and speech bubble) out of Omi's own
screenshots and screen recordings.

The overlay lives in the Omarchy shell and follows the daemon's "overlay" event, so
hiding it is a daemon request. Inside the daemon, tools reach the veil directly
(attach); elsewhere (the MCP server Claude's worker uses) they go over the socket.
No daemon means no overlay to hide, so every failure here is silent.

    async with overlay_hidden():
        run grim

    await hide_while_recording()   # after a recording started; shows again when it ends
"""

from __future__ import annotations

import asyncio
import json
import logging
import secrets
import subprocess
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any

from omi import config

log = logging.getLogger(__name__)

# How long the compositor gets to drop the overlay before the capture runs.
SETTLE = 0.15
# A capture that never says it is done (its process died) shows the overlay again after this.
HOLD_LIMIT = 60.0
# How often a recording is checked for having ended.
RECORDING_POLL = 1.5


def recording_active() -> bool:
    """Whether Omarchy's screen recording runs (its --status exits 0 while it does)."""
    try:
        return subprocess.run(["omarchy-capture-screenrecording", "--status"],
                              capture_output=True, timeout=5).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


class OverlayVeil:
    """The daemon's record of what is capturing the screen. The overlay is hidden while
    any capture holds it or an Omi-started recording runs."""

    def __init__(
        self,
        broadcast: Callable[[dict[str, Any]], Awaitable[None]],
        has_viewers: Callable[[], bool],
        *,
        recording: Callable[[], bool] = recording_active,
        settle: float = SETTLE,
        hold_limit: float = HOLD_LIMIT,
        poll: float = RECORDING_POLL,
    ) -> None:
        self._broadcast = broadcast
        self._has_viewers = has_viewers
        self._recording = recording
        self._settle = settle
        self._hold_limit = hold_limit
        self._poll = poll
        self._holds: dict[str, asyncio.TimerHandle] = {}
        self._watch: asyncio.Task[None] | None = None
        self._shown_hidden = False

    @property
    def hidden(self) -> bool:
        return bool(self._holds) or self._watch is not None

    async def hide(self) -> str:
        """Hide the overlay until show(token). Returns once it is off the screen."""
        token = secrets.token_hex(8)
        loop = asyncio.get_running_loop()
        self._holds[token] = loop.call_later(self._hold_limit, lambda: asyncio.ensure_future(self.show(token)))
        await self._sync(wait=True)
        return token

    async def show(self, token: str) -> None:
        handle = self._holds.pop(token, None)
        if handle is not None:
            handle.cancel()
            await self._sync()

    async def hide_while_recording(self) -> None:
        """Keep the overlay hidden until the screen recording stops."""
        if self._watch is None:
            self._watch = asyncio.create_task(self._watch_recording(), name="omi-overlay-recording")
        await self._sync(wait=True)

    async def _watch_recording(self) -> None:
        try:
            while await asyncio.to_thread(self._recording):
                await asyncio.sleep(self._poll)
        finally:
            self._watch = None
            await asyncio.shield(self._sync())

    async def _sync(self, *, wait: bool = False) -> None:
        hidden = self.hidden
        if hidden == self._shown_hidden:
            return
        self._shown_hidden = hidden
        await self._broadcast({"event": "overlay", "hidden": hidden})
        if hidden and wait and self._has_viewers():
            await asyncio.sleep(self._settle)

    def close(self) -> None:
        for handle in self._holds.values():
            handle.cancel()
        self._holds.clear()
        if self._watch is not None:
            self._watch.cancel()


_local: OverlayVeil | None = None


def attach(veil: OverlayVeil | None) -> None:
    """The daemon's tools use its veil directly instead of the socket."""
    global _local
    _local = veil


async def _ask(req: dict[str, Any]) -> dict[str, Any] | None:
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_unix_connection(str(config.SOCKET_PATH)), 0.5)
    except (OSError, TimeoutError):
        return None
    try:
        writer.write((json.dumps({"cmd": "overlay", **req}) + "\n").encode())
        await writer.drain()
        while line := await asyncio.wait_for(reader.readline(), 2.0):
            msg = json.loads(line)
            if "event" not in msg:
                return msg if msg.get("ok") else None
        return None
    except (OSError, TimeoutError, ValueError) as exc:
        log.debug("overlay request %r failed: %s", req, exc)
        return None
    finally:
        writer.close()


@asynccontextmanager
async def overlay_hidden() -> AsyncIterator[None]:
    """Hide Omi's overlay for the duration of a screen capture."""
    if _local is not None:
        token: str | None = await _local.hide()
    else:
        reply = await _ask({"action": "hide"})
        token = reply.get("token") if reply else None
    try:
        yield
    finally:
        if token:
            if _local is not None:
                await _local.show(token)
            else:
                await _ask({"action": "show", "token": token})


async def hide_while_recording() -> None:
    """Keep Omi's overlay hidden until the screen recording that just started stops."""
    if _local is not None:
        await _local.hide_while_recording()
    else:
        await _ask({"action": "recording"})
