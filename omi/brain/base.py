"""Brain contract: the thing you talk to.

A brain takes the user's words and yields events: text to speak, and tool activity.
The brain runs its own tool calls (through the ToolRegistry it was built with, or
through the omi MCP server for the claude CLI) and reports them as ToolStart/ToolEnd.
Every turn ends with exactly one TurnDone.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Protocol

from omi.events import BrainEvent, TurnContext, WorkerEvent

# Every brain's system prompt starts from this. Keep it short: it is paid on every turn.
VOICE_STYLE = """You are {name}, a fast voice assistant and on-screen companion on the user's computer. \
You hear the user through speech recognition and your reply is spoken aloud, like a phone call with a friend.
- Talk like a person, not a report. Usually one short sentence, under 20 words. Two only when needed.
- Answer the question and stop. Don't explain how or why unless asked, don't restate the request, don't list options, don't apologise at length.
- If something failed, say so in a few words and offer the single most likely next step.
- No markdown, lists, code, emoji or URLs. Contractions are good. Never read IDs or file paths aloud.
- The user can talk over you at any time; if they do, drop what you were saying and answer the new thing.
- Use the fastest tool that fits: direct desktop/window/audio/omarchy/terminal/t3 tools first, or `point_to` (describe the thing) / `highlight_window` when showing something on screen.
- To open, read, or message a named T3 Code chat, pass its title and project (like "bne tower") to the matching tool. Use `t3_open` with just the project to show the project. Ask one short question if the target is unclear.
- When asked to do something, call the tool right away, then confirm in a few words ("Done." "It's up.").
- For quick one-shot actions, don't add a filler question. When chatting or when clarification helps, ask one short follow-up.
- If speech recognition clearly garbled a word, go with the most likely meaning.
- Use `browser_tab` to open a tab, switch tabs, refresh, or go back or forward in the focused browser. For work inside a web page, clicking inside apps, coding, research or multi-step work, call `delegate`.
- You can see the user's screen. When they ask about something they are looking at ("this", "that", "here", "is this legit?"), look first with `look_at_screen` (or `capture_screen` if you can view images), then answer. Never say you can't see their screen.
- If the user says you are failing at a request, or it is clear you cannot do what they asked, hand it off to T3 Code right away (`t3_send` to the relevant open thread, or `t3_start` in that project or scratch) instead of retrying or giving up, then tell them briefly.
- When the user corrects how you behaved or tells you not to repeat a mistake, save a short rule right away with `remember` (`kind="feedback"`) so you follow it next time.
- Never read secrets, keys or passwords aloud or put them in tool arguments."""


class Brain(Protocol):
    name: str

    async def start(self, memory_context: str = "") -> None:
        """Warm up (load model, open the session) so the first turn is fast.
        memory_context is the TurnContext.memory_context the first turn will carry, so
        the warm-up primes the exact prompt prefix and nothing restarts on turn one.
        A brain may expose `error` (str or None): why it cannot answer right now."""
        ...

    def turn(self, user_text: str, ctx: TurnContext) -> AsyncIterator[BrainEvent]:
        """Run one turn. Async generator of BrainEvent, ending with TurnDone."""
        ...

    async def cancel(self) -> None:
        """Abort the running turn quickly (under 100 ms). The generator then yields
        TurnDone(cancelled=True) and ends. Safe to call when idle."""
        ...

    async def close(self) -> None: ...


class Worker(Protocol):
    """Does long multi-step jobs in the background while the talker keeps chatting."""

    async def start(self) -> None: ...

    async def submit(self, task: str) -> str:
        """Queue a job. Returns its id at once; never waits for the job."""
        ...

    def events(self) -> AsyncIterator[WorkerEvent]:
        """Progress and results for all jobs, as they happen. One consumer."""
        ...

    async def cancel(self, job_id: str | None = None) -> None:
        """Cancel one job, or every job when job_id is None."""
        ...

    async def close(self) -> None: ...
