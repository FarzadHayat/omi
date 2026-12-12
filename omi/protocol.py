"""Wire protocol between the omi daemon and its clients (CLI, bar widget, phone and
tablet page). Newline-delimited JSON over a Unix socket at config.SOCKET_PATH; the
phone's WebSocket is described at the end.

Client sends one request object per line:

    {"cmd": "say", "text": "..."}        run a turn from text (as if spoken)
    {"cmd": "wav", "path": "...", "out": "..."}  run a turn from a 16 kHz wav file;
                                         with "out" the reply audio is written to
                                         that wav instead of being played
    {"cmd": "ptt_start"}                 start listening (push-to-talk pressed)
    {"cmd": "ptt_stop"}                  stop listening and run the turn
    {"cmd": "stop"}                      stop speaking and cancel whatever is running
    {"cmd": "call_start"}                start the configured ElevenLabs desktop voice call
    {"cmd": "call_stop"}                 end the ElevenLabs voice call
    {"cmd": "call_check"}                check ElevenLabs agent access without starting a call
    {"cmd": "call_setup"}                connect Omi tools to the private ElevenLabs agent
    {"cmd": "confirm", "answer": true, "id": "..."}  answer the pending confirm_request
                                         with that id. Only from a same-user process the
                                         daemon did not start (CLI, bar); Claude and its
                                         shell are refused, and while a question waits
                                         they cannot start turns either
    {"cmd": "ask_confirm", "question": "...", "detail": "..."}  used by the omi MCP
                                         server: the daemon asks the user (voice plus a
                                         confirm_request event; detail, like a full command,
                                         is only shown), replies {"ok": true, "answer": true|false}
    {"cmd": "tool", "name": "remember", "args": {...}}  used by the omi MCP server for
                                         tools that live in the daemon (memory, delegate);
                                         replies {"ok": true, "result": {"ok": ..., "text": ...}}
    {"cmd": "status"}                    reply with one status object; it includes
                                         "confirm": {"id", "question", "detail"} or null,
                                         and "errors": {component: message}
    {"cmd": "set", "key": "brain.talker", "value": "claude"}  change a setting live
    {"cmd": "overlay", "action": "hide"} hide the on-screen companion while Omi captures the
                                         screen; replies {"ok": true, "token": "..."} once it
                                         is off the screen. Shown again by
    {"cmd": "overlay", "action": "show", "token": "..."}  or after 60 s
    {"cmd": "overlay", "action": "recording"}  keep it hidden until the screen recording
                                         that just started stops
    {"cmd": "subscribe"}                 keep the connection open and receive all events
    {"cmd": "phone_pair"}                a one-time code for pairing a phone's passkey;
                                         replies {"ok": true, "code": "12345678", "expires_s": 300}.
                                         Only from a same-user process the daemon did not start
                                         (nor one in its systemd service, even detached)
    {"cmd": "phones_changed"}            the list of paired phones was edited (`omi phone
                                         remove`): phones whose passkey is gone lock at once

Any request may carry "quiet": true to skip audio playback for that turn (tests).
A request line may be up to 4 MiB; a longer one gets {"ok": false, "error": "request too large ..."}.

The daemon answers each request with {"ok": true, ...} or {"ok": false, "error": "..."}.
For "say", "wav" and "ptt_stop" the events of that turn are streamed on the same
connection, and the final line is {"ok": true, "done": true, "reply": "...", "timing": {...}}.

Events (each has "event"):

    {"event": "state", "state": "idle|listening|thinking|speaking|acting|confirming"}
    {"event": "voice_call", "phase": "idle|connecting|active|ending", "configured": true, "error": ""}
    {"event": "transcript", "role": "user|assistant", "text": "...", "final": true}
    {"event": "tool", "phase": "start|end", "name": "...", "args": {...}, "ok": true, "text": "..."}
    {"event": "confirm_request", "question": "...", "id": "...", "detail": "..."}
    {"event": "progress", "text": "..."}          background worker narration
    {"event": "overlay", "hidden": true}           hide (or show again) the on-screen companion
    {"event": "timing", ...}                      per-turn latency trace, ms from end of speech:
        stt_ms, route_ms, first_text_ms, first_audio_ms (first audio handed to the
        output device), action_ms, brain_done_ms (reply fully generated), total_ms
        (reply finished playing), path ("router|talker|confirm")

Timing traces are also appended to config.STATE_DIR / "turns.jsonl".

Conversation events (transcript with final true, tool, progress, confirm_request,
voice_call) also carry "n", a number one higher than the last one's (it starts from the
boot time in milliseconds, so it keeps rising across restarts), and "at" (unix seconds).
The daemon keeps the last 300 of them, for up to 6 hours, so phones can catch up.

Phones and tablets (omi.web) use one WebSocket at /ws on the daemon's web port, reached
through `tailscale serve`. Every request needs the Tailscale-User-Login header of an
allowed login and an X-Forwarded-For of another tailnet device (programs on the PC
itself are refused), and the WebSocket an Origin that is one of the page's addresses:
web.origins plus the https addresses `tailscale serve` publishes for the port (never
derived from the Host header). Push-to-talk is cut after 60 s and typed text is limited
to 2000 characters. The daemon pings every 20 s and drops a phone it has heard nothing
from (not even a pong) for 45 s.

With web.passkey on (the default) a new WebSocket starts locked. The daemon sends only

    {"event": "auth", "need": "unlock|pair", "rp_id": "...", "challenge": "<b64url>",
     "credentials": ["<b64url credential id>", ...], "error"?: "..."}

and accepts only the commands below until the phone unlocks; anything else gets
{"event": "error", "text": "locked", "cmd": ...} and binary frames are dropped. Each
failure sends a new auth event (fresh challenge, "error"); after 5 failures (a message
over 16 KB counts as one) the connection is closed. Challenges are single-use and expire
after 2 minutes. A passkey only counts when it was used on one of the page's addresses
(clientData origin) on the rp_id host. All binary fields are base64url without padding.

    {"cmd": "resume", "token": "..."}     the token from an earlier "unlocked"; single-use,
                                         refused after web.max_unlock_s, or once the phone
                                         was away (no connection using it) web.lock_after_s.
                                         An older connection still holding it (the phone
                                         changed networks) is dropped
    {"cmd": "unlock", "id", "client_data", "auth_data", "signature"}  a WebAuthn assertion
                                         (navigator.credentials.get, user verification
                                         required) over the auth event's challenge
    {"cmd": "pair_request"}              show a one-time 8-digit code on the PC, naming the
                                         device that asked (5 minutes; at most 3 requests
                                         per 10 minutes, 2 from one device). Reply
                                         {"event": "pair", "phase": "code_sent"}. The code
                                         is that device's own: one pending per device.
                                         `omi phone pair` prints a code any phone may use
    {"cmd": "pair", "code": "12345678"}  reply {"event": "pair", "phase": "register",
                                         "challenge", "rp_id", "user_id", "user_name",
                                         "exclude": [ids]}; 5 wrong codes discard the code
    {"cmd": "register", "id", "client_data", "attestation", "name"?}  the new credential
                                         (navigator.credentials.create, attestation "none")

Unlocking (resume, unlock or register) answers
{"event": "unlocked", "token": "<new resume token>", "lock_after_s": n}, then hello.
{"cmd": "lock"} forgets the connection's token and locks it again (a new auth event).
The daemon locks an unlocked phone the same way, with "error" in the auth event, once
its unlock is older than web.max_unlock_s or its passkey was removed (checked every
30 s, and at once after `omi phone remove`).

    phone -> daemon, binary: 16 kHz mono Int16 little-endian PCM in 20 ms frames, sent
                             between ptt_start and ptt_stop, or all the time in voice mode
    phone -> daemon, text:   {"cmd": "ptt_start"}   start talking (talks over the assistant);
                                                    refused while voice mode is on
                             {"cmd": "ptt_stop"}    stop talking and run the turn
                             {"cmd": "say", "text": "..."}
                             {"cmd": "stop"}
                             {"cmd": "confirm", "answer": true, "id": "..."}
                             {"cmd": "played", "seq": n}  the reply of turn n finished playing
                             {"cmd": "voice_start"}  hands-free: the PC hears when you start and
                                 stop talking and runs a turn each time (its reply plays on this
                                 phone). Talking over this phone's own turn interrupts it (long
                                 speech at once, a short remark unless it is only "mm-hm"), but
                                 never a running tool; speech while someone else talks to Omi or
                                 a turn from elsewhere runs is ignored. One phone at a time
                             {"cmd": "voice_stop"}
                             {"cmd": "sync", "after": n}  replay the kept conversation events
                                 with a number above n, oldest first (after 0: the last 50)
                             {"cmd": "lock"}
    daemon -> phone, binary: reply audio, streamed clause by clause: a WEB_AUDIO_HEADER
                             (uint32 sample rate, uint32 turn number seq) then Int16 LE PCM
    daemon -> phone, text:   every event above, plus
                             {"event": "hello", "name", "state", "confirm", "ready", "jobs"} on
                                 unlock; jobs: the last background worker jobs, each
                                 {"id", "task", "state", "step", "summary"}
                             {"event": "audio", "phase": "end|stop", "seq": n}  all of turn n's
                                 audio was sent, or drop what is left of it now
                             {"event": "done", "ok", "reply", "timing", "cancelled", "error"?}
                             {"event": "error", "text": "...", "cmd": "..."}
                             {"event": "voice", "phase": "on|off", "reason"?:
                                 "stopped|quiet|disconnected|busy|error"}  voice mode; off after
                                 voice_stop or lock, 120 s without speech, no audio for 5 s
                                 (disconnected), another phone holding it or a desktop call
                                 (busy), or a detector failure
                             {"event": "synced", "last": n, "gap": true|false}  end of a sync
                                 replay; last is the newest number, gap means some events after
                                 the asked n were dropped (or not sent, for after 0)

A phone's turns play their reply on that phone only. A turn keeps running on the PC
when its phone drops off; its events stay in the ring for the next sync. Voice mode
sends each utterance at 60 s (and ignores the rest of that speech until a pause);
push-to-talk drops it.
"""

# Accepted while a phone is locked (web.passkey on); everything else needs an unlock.
WEB_AUTH_COMMANDS = ("resume", "unlock", "pair_request", "pair", "register")
WEB_COMMANDS = WEB_AUTH_COMMANDS + ("lock", "ptt_start", "ptt_stop", "say", "stop", "confirm", "played",
                                   "voice_start", "voice_stop", "sync")
WEB_AUDIO_HEADER = "<II"  # struct format: sample rate, seq

COMMANDS = ("say", "wav", "ptt_start", "ptt_stop", "stop", "call_start", "call_stop", "call_check", "call_setup", "confirm", "ask_confirm", "tool", "mascot",
            "overlay", "status", "set", "subscribe", "phone_pair", "phones_changed")
# What the on-screen Omi shows at a spot (mascot command and event): point at it,
# follow a cursor move, click it, type into it or scroll it; clear removes it.
MASCOT_ACTIONS = ("point", "move", "click", "type", "scroll", "clear")
EVENTS = ("state", "voice_call", "transcript", "speech", "tool", "confirm_request", "progress", "mascot", "overlay", "cursor", "wake", "settings", "timing")
