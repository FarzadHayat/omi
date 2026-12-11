"""T3 Code threads a live call started, so Omi can say when each is done.

When one finishes, needs an answer, or stops, poll() returns one line to tell the
user: in the call if it is still open, otherwise in Omi's own voice."""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from typing import Any

POLL_S = 15.0  # how often to look at the threads being waited on
START_GRACE_S = 30.0  # a thread that just got a message may still show its old, finished status

Check = Callable[[str, str], Awaitable[dict]]


async def _check(thread_id: str, title: str) -> dict:
    from omi.tools.dev import _require_t3, check_task

    t3 = _require_t3()
    if not t3:
        return {"state": "unknown"}
    return await check_task(t3, thread_id, title)


class T3Watch:
    def __init__(self, check: Check = _check, clock: Callable[[], float] = time.monotonic) -> None:
        self._check = check
        self._clock = clock
        self._threads: dict[str, dict[str, Any]] = {}
        self._next_poll = 0.0

    def track(self, data: dict | None) -> None:
        """Wait on the thread a t3_start or t3_send result names."""
        data = data or {}
        thread_id = str(data.get("threadId") or data.get("id") or "")
        if thread_id:
            self._threads[thread_id] = {"title": str(data.get("title") or ""), "since": self._clock(), "live": False}
            self._next_poll = self._clock() + POLL_S

    @property
    def pending(self) -> bool:
        return bool(self._threads)

    async def poll(self) -> list[str]:
        """Lines for threads that are done, waiting for the user, stopped or failed. Checks
        at most every POLL_S; a thread that can't be read stays pending."""
        now = self._clock()
        if not self._threads or now < self._next_poll:
            return []
        self._next_poll = now + POLL_S
        lines = []
        for thread_id, entry in list(self._threads.items()):
            task = await self._check(thread_id, entry["title"])
            state = task.get("state", "unknown")
            if state in ("running", "stuck", "unknown"):
                entry["live"] = entry["live"] or state != "unknown"
                continue
            if not entry["live"] and now - entry["since"] < START_GRACE_S:
                continue  # the old status of a thread that has not picked up the new message yet
            del self._threads[thread_id]
            title = task.get("title") or entry["title"] or "The T3 Code task"
            lines.append(f"{title}: {str(task.get('said') or state).rstrip('.')}.")
        return lines
