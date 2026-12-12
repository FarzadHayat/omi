"""The recent conversation, kept in memory so a phone that dropped off can catch up.

The daemon stamps every broadcast event of the kinds below with a number "n" (one more
than the last) and "at" (unix seconds) and keeps the last RING_SIZE of them for
RING_MAX_AGE_S. A phone that comes back asks for everything after the last n it saw.

Numbers start from the boot time in milliseconds, so they keep going up across daemon
restarts and a phone never mistakes a new event for one it already has.
"""

from __future__ import annotations

import time
from collections import deque
from typing import Any, Callable

RING_KINDS = frozenset({"transcript", "tool", "progress", "confirm_request", "voice_call"})
RING_SIZE = 300
RING_MAX_AGE_S = 6 * 3600.0
FIRST_SYNC_MAX = 50  # a phone with nothing yet (after=0) gets at most this many


class EventRing:
    def __init__(self, size: int = RING_SIZE, max_age_s: float = RING_MAX_AGE_S,
                 clock: Callable[[], float] = time.time, start: int | None = None) -> None:
        self.max_age_s = max_age_s
        self.clock = clock
        self._events: deque[dict[str, Any]] = deque(maxlen=size)
        self.last = int(clock() * 1000) if start is None else start  # the newest n handed out
        self._first = self.last  # the n before the first event of this daemon

    @staticmethod
    def keeps(event: dict[str, Any]) -> bool:
        kind = event.get("event")
        if kind not in RING_KINDS:
            return False
        return kind != "transcript" or event.get("final", True) is not False

    def add(self, event: dict[str, Any]) -> dict[str, Any]:
        """The event as it should be sent: a stamped copy when it is kept, else itself."""
        if not self.keeps(event):
            return event
        self.last += 1
        stamped = {**event, "n": self.last, "at": round(self.clock(), 3)}
        self._events.append(stamped)
        self._expire()
        return stamped

    def since(self, after: int) -> tuple[list[dict[str, Any]], bool]:
        """Events with n > after, oldest first, and whether some events after `after`
        are not in that list (dropped from the ring, or past the first-sync cap).
        after=0 means the phone has nothing yet. A number this daemon never handed out
        (one from before a restart) is treated like 0, with a gap."""
        self._expire()
        events = list(self._events)
        first = events[0]["n"] if events else self.last + 1
        if self._first < after <= self.last:
            return [e for e in events if e["n"] > after], first > after + 1
        out = events[-FIRST_SYNC_MAX:]
        return out, after != 0 or len(out) < len(events) or first > self._first + 1

    def _expire(self) -> None:
        cutoff = self.clock() - self.max_age_s
        while self._events and self._events[0]["at"] < cutoff:
            self._events.popleft()
