"""A live ElevenLabs call held by a phone: the fast path for talking to Omi from it.

The phone opens the ElevenLabs Conversational AI WebSocket itself, with a short-lived
signed URL the PC asks for (the API key never leaves the PC), and plays and records
audio there, so no audio goes through the PC. It relays every other event it gets
from ElevenLabs to the PC ({"cmd": "call_event"}), and sends into its socket what the
PC hands it ({"event": "call_send"}): answers to tool calls, typed words, news of
finished work. Everything else (context, voice, tools and confirmations, transcripts
into memory, hang-up) is the daemon's call controller, the same as for a desktop
call; PhoneCall is only the transport (omi.daemon.CallTransport).

The signed URL goes to the one unlocked phone that asked, never to the other
subscribers, never into the event ring, never into a log.

A phone's connection to Omi can drop mid-call (Wi-Fi to mobile data) while its
ElevenLabs call goes on. The call then waits REJOIN_S for the same phone to come back
(the same unlock, resumed: its owner), holding what Omi sends meanwhile; a phone that
comes back says so with its next call_state or call_event and takes the call over.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import TYPE_CHECKING, Any, Awaitable, Callable

from websockets.exceptions import ConnectionClosedOK

from omi import elevenlabs
from omi.elevenlabs import RELAY_SENDS, CallError

if TYPE_CHECKING:
    from omi.daemon import _Heard
    from omi.web.server import WebClient

log = logging.getLogger(__name__)

ACTIVE_S = 15.0  # a phone whose ElevenLabs socket is not open by then ends the call
REJOIN_S = 10.0  # a phone whose Omi connection dropped may come back to its call this long
QUEUE_MAX = 1000  # relayed events not yet handled before the phone counts as flooding
HOLD_MAX = 200  # messages for the phone held while it is away
EVENT_MAX = 64 * 1024  # one relayed event, as JSON
NOT_RELAYED = frozenset({"audio", "ping", "vad_score"})  # the phone handles these itself
REASON_MAX = 64


class RelayClosed(ConnectionClosedOK):
    """The phone's call ended: what a closed WebSocket raises, for the call code."""

    def __init__(self) -> None:
        super().__init__(None, None)


class PhoneCall:
    """One phone call. To the call code it is the call's socket (recv, send); the phone's
    WebClient feeds it (feed, state) and closes it when the phone goes."""

    kind = "phone"
    redials = False  # a new voice or speed applies from the next call
    speaks_here = False  # the agent's voice plays on the phone

    def __init__(self, client: WebClient | None, hosts: tuple[str, ...] | list[str] = (),
                 active_s: float | None = None, *, owner: str = "", call_id: int | None = None) -> None:
        self.client = client  # the phone's connection to Omi; None while it is away
        self.owner = owner  # the phone's unlock session ("" when it has none: no coming back)
        self.call_id = call_id  # the phone's own number for this call, echoed in "call" events
        self.hosts = tuple(hosts)  # web.call_hosts: test servers a signed URL may lead to
        self.active_s = ACTIVE_S if active_s is None else active_s
        self.active = asyncio.Event()  # the phone's ElevenLabs socket is open
        self.ended = asyncio.Event()
        self.reason = ""
        self.connecting = False  # the phone has the signed URL
        self.unsigned = False  # no signed URL could be had: the call never reached the phone
        self._events: asyncio.Queue[str | None] = asyncio.Queue()
        self._held: list[dict[str, Any]] = []  # for the phone, while it is away
        self._rejoin: asyncio.TimerHandle | None = None

    def event(self, **fields: Any) -> dict[str, Any]:
        """A "call" event for the phone, numbered with its call id."""
        ev: dict[str, Any] = {"event": "call", **fields}
        if self.call_id is not None:
            ev["id"] = self.call_id
        return ev

    # --- the transport, for the daemon's call controller -----------------------------

    def output(self, changed: Callable[[], Awaitable[None]]) -> _Heard:
        from omi.audio.file import NullOut
        from omi.daemon import _Heard

        return _Heard(NullOut(), changed)  # nothing plays on the PC

    async def run(self, agent_id: str, key_env: str, out: _Heard, *, connected: Any, transcript: Any,
                  tool: Any, context: str, voice_id: str, speed: float, opening: str, heard_user: bool) -> None:
        try:
            url = await elevenlabs._signed_url(agent_id, key_env, self.hosts)
        except CallError:
            self.unsigned = True
            raise
        if self.ended.is_set():
            return
        client = self.client
        connect = self.event(phase="connect", mode="phone", url=url, init=elevenlabs.start_message(voice_id, speed),
                             after=elevenlabs.after_start(context, opening))
        if client is None or not client.send(connect):
            raise CallError("The phone left before its call connected.")
        self.connecting = True
        await self._until_active()
        await elevenlabs.run_relayed_call(self, connected=connected, transcript=transcript, tool=tool,
                                          heard_user=heard_user)

    def done(self, error: str) -> None:
        self.close("ended")
        if self.client is not None:
            self.client.call_over(self, error)

    async def _until_active(self) -> None:
        waits = [asyncio.ensure_future(self.active.wait()), asyncio.ensure_future(self.ended.wait())]
        try:
            await asyncio.wait(waits, timeout=self.active_s, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for w in waits:
                w.cancel()
        if self.active.is_set():
            return
        if self.ended.is_set():
            raise CallError("The phone could not connect the call to ElevenLabs.")
        log.info("phone call: the phone's call did not open in %.0f s", self.active_s)
        raise CallError("The phone's call to ElevenLabs did not start in time.")

    # --- the call's socket, for omi.elevenlabs ----------------------------------------

    async def recv(self) -> str:
        item = await self._events.get()
        if item is None:
            self._events.put_nowait(None)  # every later recv ends too
            raise RelayClosed()
        return item

    async def send(self, message: str) -> None:
        msg = json.loads(message)
        kind = msg.get("type") if isinstance(msg, dict) else None
        if kind not in RELAY_SENDS:
            log.warning("phone call: refused to send a %r message through the phone", kind)
            raise CallError("Omi may not send that into a phone call.")
        if self.ended.is_set():
            raise RelayClosed()
        client = self.client
        if client is not None and not client.closed:
            if not client.listening:
                raise RelayClosed()  # locked: the call is ending
            if client.send({"event": "call_send", "message": msg}):
                return
        # Away (or just dropped): the phone gets it if it comes back in time.
        if len(self._held) >= HOLD_MAX:
            self.close("flooded")
            raise RelayClosed()
        self._held.append(msg)

    # --- the phone going away and coming back -----------------------------------------

    @property
    def away(self) -> bool:
        return self.client is None

    def detach(self) -> None:
        """The phone's connection to Omi is gone. Its ElevenLabs call may still be up:
        wait for it to come back, unless it cannot (no unlock session, or it never had
        the signed URL)."""
        if self.ended.is_set():
            return
        self.client = None
        if not self.owner or not self.connecting:
            self.close("disconnected")
            return
        log.info("phone call: the phone dropped off; waiting %.0f s for it to come back", REJOIN_S)
        self._rejoin = asyncio.get_running_loop().call_later(REJOIN_S, self.close, "disconnected")

    def attach(self, client: WebClient) -> None:
        """The phone is back on a new connection: hand it what was held."""
        if self._rejoin is not None:
            self._rejoin.cancel()
            self._rejoin = None
        self.client = client
        held, self._held = self._held, []
        for msg in held:
            client.send({"event": "call_send", "message": msg})
        log.info("phone call: the phone came back")

    # --- the phone's side ----------------------------------------------------------------

    def feed(self, event: Any) -> None:
        """An ElevenLabs event the phone relayed."""
        if self.ended.is_set():
            return
        if not isinstance(event, dict) or not isinstance(event.get("type"), str):
            raise ValueError("call_event needs an ElevenLabs event object with a type")
        if event["type"] in NOT_RELAYED:
            return
        item = json.dumps(event)
        if len(item) > EVENT_MAX:
            raise ValueError("call_event is too large")
        self.active.set()  # it got an event, so its socket is open
        if self._events.qsize() >= QUEUE_MAX:
            log.warning("phone call: the phone relays faster than Omi can follow; ending the call")
            self.close("flooded")
            return
        self._events.put_nowait(item)

    def state(self, phase: Any, reason: Any = "") -> None:
        """The phone's ElevenLabs socket opened ("active") or closed ("ended")."""
        if phase == "active":
            self.active.set()
        elif phase == "ended":
            self.close(reason if isinstance(reason, str) else "")
        else:
            raise ValueError("call_state phase must be active or ended")

    def close(self, reason: str = "") -> None:
        if self.ended.is_set():
            return
        self.reason = reason[:REASON_MAX]
        self.ended.set()
        self._events.put_nowait(None)
        if self._rejoin is not None:
            self._rejoin.cancel()
            self._rejoin = None
        self._held.clear()
