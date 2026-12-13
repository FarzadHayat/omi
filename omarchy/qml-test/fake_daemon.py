"""A stand-in omi daemon for the bar widget harness (shell.qml).

Usage: fake_daemon.py SOCKET LOG. Speaks omi.protocol on SOCKET, plays a short
event script to subscribers, writes every request it gets to LOG as JSON lines,
and shuts down (so the widget sees the daemon go) once it has had a say and a stop.
"""

import asyncio
import json
import sys

SCRIPT = [
    {"event": "state", "state": "listening"},
    {"event": "transcript", "role": "user", "text": "delete my notes", "final": True},
    {"event": "state", "state": "thinking"},
    {"event": "state", "state": "speaking"},
    {"event": "speech", "text": "Looking at your screen."},
    {"event": "transcript", "role": "assistant", "text": "<b>not bold</b>", "final": True},
    {"event": "state", "state": "acting"},
    {"event": "cursor", "x": 640, "y": 420},
    {"event": "mascot", "action": "point", "x": 420, "y": 310, "w": 80, "h": 40, "label": "Save button", "duration": 6},
    {"event": "state", "state": "confirming"},
    {"event": "confirm_request", "id": "q-1", "question": "Delete the file notes.txt?", "detail": "rm notes.txt"},
]


async def main(sock_path: str, log_path: str) -> None:
    subs: list[asyncio.StreamWriter] = []
    seen: set[str] = set()
    done = asyncio.Event()
    log = open(log_path, "a")

    def send(w: asyncio.StreamWriter, obj: dict) -> None:
        w.write((json.dumps(obj) + "\n").encode())

    async def client(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            while line := await reader.readline():
                req = json.loads(line)
                log.write(json.dumps(req) + "\n")
                log.flush()
                cmd = req.get("cmd")
                seen.add(cmd)
                if cmd == "status":
                    send(writer, {
                        "ok": True, "state": "idle", "ready": True, "confirm": None, "phone": False,
                        "talker": "claude",
                        "brain": {
                            "worker": "claude",
                            "worker_providers": [{"value": "claude", "label": "Claude Code"}],
                        },
                        "engines": {"stt": "nemotron", "tts": "kokoro", "voice": "af_heart", "speed": 1.15},
                        "providers": [
                            {"name": "claude", "installed": True, "model": "haiku"},
                            {"name": "opencode", "installed": True, "model": "(cli default)"},
                        ],
                        "voices": ["af_heart", "af_bella", "am_adam", "bf_emma", "bm_george"],
                        "wake": {"enabled": True, "call_mode": "auto", "conversational": True, "sensitivity": "medium", "phrases": ["omi", "hey omi"], "look_to_talk": True, "camera": "/dev/video2"},
                        "cameras": [{"id": "/dev/video0", "name": "Built-in"}, {"id": "/dev/video2", "name": "Desk Cam"}],
                        "errors": {},
                    })
                elif cmd == "subscribe":
                    send(writer, {"ok": True, "subscribed": True})
                    subs.append(writer)
                    for ev in SCRIPT:
                        await asyncio.sleep(0.05)
                        send(writer, ev)
                elif cmd == "confirm":
                    send(writer, {"ok": True})
                    for w in subs:
                        send(w, {"event": "state", "state": "idle"})
                elif cmd == "set" and req.get("key") == "wake.look_to_talk":
                    send(writer, {"ok": True})
                    for w in subs:
                        send(w, {"event": "settings", "wake": {"look_to_talk": req.get("value") == "on"}})
                elif cmd == "stop":
                    send(writer, {"ok": True})
                    for w in subs:
                        send(w, {"event": "voice_call", "phase": "idle", "configured": True})
                elif cmd == "say":
                    send(writer, {"ok": False, "error": "a question is waiting for the user's answer"})
                else:
                    send(writer, {"ok": True})
                await writer.drain()
                if {"say", "stop"} <= seen:
                    await asyncio.sleep(0.3)
                    done.set()
        except (ConnectionError, json.JSONDecodeError):
            pass

    server = await asyncio.start_unix_server(client, path=sock_path)
    try:
        await asyncio.wait_for(done.wait(), 20)
    finally:
        server.close()
        for w in subs:
            w.close()
        await asyncio.sleep(0.2)


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1], sys.argv[2]))
