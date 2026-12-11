"""Developer tools: terminal control (Herdr / tmux) and T3 Code control (`t3` CLI).

Pure `build_*` functions return exact argv lists for testing. Every terminal command
passes through `omi.tools.safety` so secrets are blocked and non-read commands ask
the user for confirmation aloud before running.
"""

from __future__ import annotations

import difflib
import json
import os
import re
import shutil
import unicodedata
from pathlib import Path
from typing import Any

from omi.tools import hyprland, safety
from omi.tools.base import Safety, Tool, ToolResult
from omi.tools.system import run, spawn

HERDR_SOCK = Path.home() / ".config/herdr/herdr.sock"
T3_RUNTIME = Path.home() / ".t3/runtime"
# Where spoken project names ("bne tower") are looked up as folders.
PROJECT_ROOTS = (Path.home() / "Work", Path.home() / "Projects", Path.home() / "src", Path.home())
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)
_THREAD_LINK = re.compile(r"(?:https://app\.t3\.codes/threads|t3code(?:-[a-z]+)?://threads)/([^/\s]+)/([^/\s?#]+)(?:[?#]\S*)?")


# --- backend discovery ---


def find_herdr_binary() -> str | None:
    return shutil.which("herdr")


def herdr_available() -> bool:
    return bool(find_herdr_binary()) and HERDR_SOCK.exists()


def find_tmux_binary() -> str | None:
    return shutil.which("tmux")


def find_t3_binary() -> str | None:
    """Locate the `t3` CLI matching the running T3 Code runtime if present, else PATH."""
    if env := os.environ.get("T3_BIN"):
        if os.access(env, os.X_OK):
            return env
    state_file = T3_RUNTIME / "service-state.json"
    if state_file.is_file():
        try:
            ver = json.loads(state_file.read_text(encoding="utf-8")).get("activeVersion")
            if isinstance(ver, str) and ver:
                cand = T3_RUNTIME / "versions" / ver / "t3"
                if cand.is_file() and os.access(cand, os.X_OK):
                    return str(cand)
        except (OSError, ValueError):
            pass
    versions_dir = T3_RUNTIME / "versions"
    if versions_dir.is_dir():
        cands = sorted(versions_dir.glob("*/t3"), reverse=True)
        for cand in cands:
            if cand.is_file() and os.access(cand, os.X_OK):
                return str(cand)
    return shutil.which("t3")


def _expand_path(path: str) -> str:
    return str(Path(os.path.expandvars(os.path.expanduser(path))).resolve()) if path else ""


def _clamp(value: int, lo: int, hi: int) -> int:
    return max(lo, min(hi, int(value)))


def _parse_json(text: str) -> Any:
    raw = text.strip()
    if not raw:
        return None
    try:
        return json.loads(raw)
    except ValueError:
        for line in reversed(raw.splitlines()):
            line = line.strip()
            if line.startswith(("{", "[")):
                try:
                    return json.loads(line)
                except ValueError:
                    continue
    return None


# --- terminal command builders ---


def build_herdr_list(workspace: str = "") -> list[str]:
    argv = ["herdr", "pane", "list"]
    if workspace:
        argv += ["--workspace", workspace]
    return argv


def build_herdr_read(pane: str, lines: int = 40) -> list[str]:
    return ["herdr", "pane", "read", "--source", "recent", "--lines", str(_clamp(lines, 1, 200)), pane]


def build_herdr_run(pane: str, command: str) -> list[str]:
    return ["herdr", "pane", "run", pane, "--", command]


def build_herdr_split(directory: str = "", direction: str = "right") -> list[str]:
    argv = ["herdr", "pane", "split", "--current", "--focus"]
    if direction in ("right", "down"):
        argv += ["--direction", direction]
    if directory:
        argv += ["--cwd", _expand_path(directory)]
    return argv


def build_tmux_list() -> list[str]:
    return [
        "tmux", "list-panes", "-a", "-F",
        "#{session_name}:#{window_index}.#{pane_index}\t#{pane_current_path}\t#{pane_current_command}\t#{pane_title}\t#{pane_active}",
    ]


def build_tmux_read(pane: str = "", lines: int = 40) -> list[str]:
    argv = ["tmux", "capture-pane", "-p", "-S", f"-{_clamp(lines, 1, 200)}"]
    if pane:
        argv += ["-t", pane]
    return argv


def build_tmux_send(pane: str, command: str) -> list[list[str]]:
    target = ["-t", pane] if pane else []
    return [
        ["tmux", "send-keys", *target, "-l", "--", command],
        ["tmux", "send-keys", *target, "Enter"],
    ]


# --- terminal safety ---


def terminal_command_safety(args: dict[str, Any]) -> Safety:
    cmd = str(args.get("command", "")).strip()
    if not cmd:
        return "reversible"
    if reason := safety.secret_reason(cmd):
        raise ValueError(f"blocked because {reason}")
    if len(cmd) > 400:
        raise ValueError("that terminal command is too long")
    level = safety.classify_command(cmd)
    return "reversible" if level == "read" else "destructive"


def terminal_run_question(args: dict[str, Any]) -> str:
    cmd = " ".join(str(args.get("command", "")).strip().split())
    if len(cmd) > 120:
        cmd = cmd[:117] + "..."
    return f"Run {cmd} in the terminal?"


def terminal_open_question(args: dict[str, Any]) -> str:
    cmd = " ".join(str(args.get("command", "")).strip().split())
    if len(cmd) > 120:
        cmd = cmd[:117] + "..."
    return f"Open a terminal and run {cmd}?" if cmd else "Open a terminal?"


# --- terminal tools ---


async def _resolve_herdr_pane(pane: str) -> str | None:
    if pane:
        return pane
    rc, out, _ = await run(["herdr", "pane", "current"], timeout=3.0)
    if rc == 0:
        data = _parse_json(out)
        if isinstance(data, dict):
            pid = ((data.get("result") or {}).get("pane") or {}).get("pane_id")
            if pid:
                return str(pid)
    rc, out, _ = await run(["herdr", "pane", "list"], timeout=3.0)
    if rc == 0:
        data = _parse_json(out)
        panes = ((data or {}).get("result") or {}).get("panes") or []
        if panes:
            focused = next((p for p in panes if p.get("focused")), panes[0])
            return str(focused.get("pane_id", "")) or None
    return None


async def _tmux_active() -> bool:
    if not find_tmux_binary():
        return False
    rc, _, _ = await run(["tmux", "list-sessions"], timeout=2.0)
    return rc == 0


async def terminal_list(workspace: str = "") -> ToolResult:
    if herdr_available():
        rc, out, err = await run(build_herdr_list(workspace), timeout=4.0)
        if rc != 0:
            return ToolResult(False, f"Could not list Herdr panes: {(err or out).strip()}")
        data = _parse_json(out) or {}
        panes = ((data.get("result") or {}).get("panes")) or []
        if not panes:
            return ToolResult(True, "No open terminal panes in Herdr.", {"backend": "herdr", "panes": []})
        items = [
            {
                "pane": p.get("pane_id", ""),
                "workspace": p.get("workspace_id", ""),
                "cwd": p.get("foreground_cwd") or p.get("cwd", ""),
                "title": p.get("terminal_title_stripped") or p.get("terminal_title", ""),
                "focused": bool(p.get("focused")),
            }
            for p in panes
        ]
        summary = "; ".join(
            f"{p['pane']} ({Path(p['cwd']).name or p['cwd']}{', focused' if p['focused'] else ''})"
            for p in items[:6]
        )
        return ToolResult(True, f"{len(items)} terminal pane(s) in Herdr: {summary}.",
                          {"backend": "herdr", "panes": items})

    if await _tmux_active():
        rc, out, err = await run(build_tmux_list(), timeout=3.0)
        if rc != 0:
            return ToolResult(False, f"Could not list tmux panes: {(err or out).strip()}")
        items = []
        for line in out.splitlines():
            parts = line.split("\t")
            if len(parts) >= 5:
                items.append({
                    "pane": parts[0], "cwd": parts[1], "command": parts[2],
                    "title": parts[3], "focused": parts[4] == "1",
                })
        summary = "; ".join(f"{p['pane']} ({p['command']} in {Path(p['cwd']).name})" for p in items[:6])
        return ToolResult(True, f"{len(items)} tmux pane(s): {summary}." if items else "No tmux panes.",
                          {"backend": "tmux", "panes": items})

    return ToolResult(False, "No Herdr or tmux terminal session is running. Use terminal_open to start a terminal.")


async def terminal_read(pane: str = "", lines: int = 40) -> ToolResult:
    n = _clamp(lines, 1, 200)
    if herdr_available():
        pid = await _resolve_herdr_pane(pane)
        if not pid:
            return ToolResult(False, "No open Herdr terminal pane found.")
        rc, out, err = await run(build_herdr_read(pid, n), timeout=4.0)
        if rc != 0:
            return ToolResult(False, f"Could not read pane {pid}: {(err or out).strip()}")
        text = out.strip()
        tail = "\n".join(text.splitlines()[-n:]) if text else "(empty pane)"
        return ToolResult(True, f"Output from terminal pane {pid}:\n{tail[-3000:]}",
                          {"backend": "herdr", "pane": pid, "output": tail})

    if await _tmux_active():
        rc, out, err = await run(build_tmux_read(pane, n), timeout=3.0)
        if rc != 0:
            return ToolResult(False, f"Could not read tmux pane: {(err or out).strip()}")
        text = out.strip()
        tail = "\n".join(text.splitlines()[-n:]) if text else "(empty pane)"
        return ToolResult(True, f"Output from tmux pane {pane or 'current'}:\n{tail[-3000:]}",
                          {"backend": "tmux", "pane": pane or "current", "output": tail})

    return ToolResult(False, "No Herdr or tmux terminal session is running.")


async def terminal_run(command: str, pane: str = "") -> ToolResult:
    cmd = command.strip()
    if not cmd:
        return ToolResult(False, "No command given.")
    if reason := safety.secret_reason(cmd):
        return ToolResult(False, f"Blocked because {reason}.")

    if herdr_available():
        pid = await _resolve_herdr_pane(pane)
        if not pid:
            return ToolResult(False, "No open Herdr terminal pane found.")
        rc, out, err = await run(build_herdr_run(pid, cmd), timeout=5.0)
        if rc != 0:
            return ToolResult(False, f"Could not run command in pane {pid}: {(err or out).strip()}")
        return ToolResult(True, f"Sent command to terminal pane {pid}.", {"backend": "herdr", "pane": pid})

    if await _tmux_active():
        for argv in build_tmux_send(pane, cmd):
            rc, out, err = await run(argv, timeout=3.0)
            if rc != 0:
                return ToolResult(False, f"Could not send command to tmux: {(err or out).strip()}")
        return ToolResult(True, f"Sent command to tmux pane {pane or 'current'}.",
                          {"backend": "tmux", "pane": pane or "current"})

    return ToolResult(False, "No Herdr or tmux terminal session is running. Open one first with terminal_open.")


async def terminal_open(directory: str = "", command: str = "", direction: str = "right") -> ToolResult:
    cmd = command.strip()
    if cmd and (reason := safety.secret_reason(cmd)):
        return ToolResult(False, f"Blocked because {reason}.")
    cwd = _expand_path(directory) if directory else ""

    if herdr_available():
        rc, out, err = await run(build_herdr_split(cwd, direction), timeout=5.0)
        if rc == 0:
            data = _parse_json(out) or {}
            pid = ((data.get("result") or {}).get("pane") or {}).get("pane_id", "")
            if cmd and pid:
                await run(build_herdr_run(str(pid), cmd), timeout=5.0)
            return ToolResult(True, f"Opened a new terminal pane{f' ({pid})' if pid else ''}.",
                              {"backend": "herdr", "pane": pid})
        # Fall back to launching a terminal window if Herdr has no active window to split.

    if await _tmux_active():
        argv = ["tmux", "split-window", "-h" if direction != "down" else "-v"]
        if cwd:
            argv += ["-c", cwd]
        rc, out, err = await run(argv, timeout=3.0)
        if rc == 0:
            if cmd:
                for step in build_tmux_send("", cmd):
                    await run(step, timeout=3.0)
            return ToolResult(True, "Opened a new tmux pane.", {"backend": "tmux"})

    term = shutil.which("omarchy-launch-terminal") or shutil.which("ghostty") or shutil.which("alacritty") or shutil.which("foot")
    if not term:
        return ToolResult(False, "Could not find a terminal launcher on this system.")
    argv = [term]
    if cwd and Path(term).name != "omarchy-launch-terminal":
        argv += ["--working-directory", cwd]
    spawn(argv)
    return ToolResult(True, "Opened the terminal.", {"backend": Path(term).name})


# --- T3 Code command builders ---


def _squash(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def resolve_project(project: str, roots: tuple[Path, ...] = PROJECT_ROOTS) -> str:
    """A project as the t3 CLI takes it: a path, a project id, or a spoken folder name
    ("bne tower" finds ~/Work/bne-tower). Unknown names are passed through unchanged."""
    project = project.strip()
    if not project or project.startswith(("~", "/", ".")):
        return _expand_path(project)
    if _UUID.match(project):
        return project
    want = _squash(project)
    folders: dict[str, Path] = {}
    for root in roots:
        try:
            for child in root.iterdir():
                if child.is_dir() and not child.name.startswith("."):
                    folders.setdefault(_squash(child.name), child)
        except OSError:
            continue
    if want in folders:
        return str(folders[want])
    contains = [k for k in folders if k and (want in k or k in want)]
    if len(contains) == 1:
        return str(folders[contains[0]])
    close = difflib.get_close_matches(want, list(folders), n=1, cutoff=0.6)
    return str(folders[close[0]]) if close else project


def build_t3_threads(t3_bin: str, project: str = "") -> list[str]:
    argv = [t3_bin, "thread", "list", "--json"]
    if project:
        argv += ["--project", resolve_project(project)]
    return argv


def build_t3_read(t3_bin: str, thread: str, messages: int = 5) -> list[str]:
    return [t3_bin, "thread", "show", "--json", "--messages", str(_clamp(messages, 1, 20)), thread]


def build_t3_start(t3_bin: str, project: str, message: str, title: str = "") -> list[str]:
    proj = resolve_project(project)
    argv = [t3_bin, "thread", "start", "--json"]
    if title:
        argv += ["--title", title]
    else:
        argv.append("--generate-title")
    argv += [proj, message]
    return argv


def build_t3_send(t3_bin: str, thread: str, message: str) -> list[str]:
    return [t3_bin, "thread", "send", "--json", thread, message]


def build_t3_open(t3_bin: str, project: str) -> list[str]:
    return [t3_bin, "app", resolve_project(project)]


def t3_app_link(link: str) -> str | None:
    """The desktop deep link (t3code://threads/<environment>/<thread>) for a thread link."""
    m = _THREAD_LINK.search(link or "")
    return f"t3code://threads/{m.group(1)}/{m.group(2)}" if m else None


def build_open_link(url: str) -> list[list[str]]:
    """Ways to hand a link to its registered app, best first."""
    return [[exe, *args, url] for exe, args in (("gio", ["open"]), ("xdg-open", [])) if shutil.which(exe)]


# --- T3 Code tools ---


def _require_t3() -> str | None:
    return find_t3_binary()


async def _list_t3_threads(t3: str, project: str) -> ToolResult:
    rc, out, err = await run(build_t3_threads(t3, project), timeout=15.0)
    if rc != 0 and not project.strip():
        scratch = Path.home() / ".t3/scratch"
        if scratch.is_dir():
            rc, out, err = await run(build_t3_threads(t3, str(scratch)), timeout=15.0)
    if rc != 0:
        msg = (err or out).strip().splitlines()
        return ToolResult(False, f"Could not list T3 Code threads: {msg[0] if msg else 'exit ' + str(rc)}")
    data = _parse_json(out)
    threads = data.get("threads") if isinstance(data, dict) else data
    if not isinstance(threads, list):
        return ToolResult(False, "I couldn't read the list of T3 Code threads.")
    return ToolResult(True, "", {"threads": threads})


async def t3_threads(project: str = "", limit: int = 8) -> ToolResult:
    t3 = _require_t3()
    if not t3:
        return ToolResult(False, "T3 Code CLI is not installed on this machine.")
    listed = await _list_t3_threads(t3, project)
    if not listed.ok:
        return listed
    threads = listed.data["threads"]
    n = _clamp(limit, 1, 25)
    slim = [
        {
            "id": t.get("threadId") or t.get("id", ""),
            "title": t.get("title", "Untitled"),
            "status": t.get("status", ""),
            "model": t.get("model", ""),
            "projectId": t.get("projectId", ""),
            "updatedAt": t.get("updatedAt", ""),
            "link": t.get("link", ""),
        }
        for t in threads[:n]
    ]
    if not slim:
        return ToolResult(True, "No T3 Code threads found.", {"threads": []})
    spoken = "; ".join(f"{t['title']} ({t['status']})" for t in slim[:5])
    return ToolResult(True, f"{len(threads)} T3 Code threads. Most recent: {spoken}.", {"threads": slim})


def _spoken_title(title: str) -> str:
    return " ".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFC", title).casefold()))


async def _resolve_t3_thread(t3: str, thread: str, project: str) -> ToolResult:
    """Resolve a thread reference without guessing between matching titles."""
    link = _THREAD_LINK.fullmatch(thread)
    if link:
        return ToolResult(True, "", {"id": link[2], "link": t3_app_link(thread)})
    if not project or _UUID.fullmatch(thread):
        return ToolResult(True, "", {"id": thread})

    listed = await _list_t3_threads(t3, project)
    if not listed.ok:
        return listed
    candidates = listed.data["threads"]
    for candidate in candidates:
        if thread == (candidate.get("threadId") or candidate.get("id")):
            return ToolResult(True, "", {**candidate, "id": thread})

    title = _spoken_title(thread)
    matches = [candidate for candidate in candidates
               if title and _spoken_title(candidate.get("title") or "") == title]
    if len(matches) > 1:
        return ToolResult(False, f"More than one chat in {project} has that title. Give me the chat link.")
    if matches and (thread_id := matches[0].get("threadId") or matches[0].get("id")):
        return ToolResult(True, "", {**matches[0], "id": thread_id})
    return ToolResult(False, f"I couldn't find a chat called {thread} in {project}.")


# --- tasks Omi handed to T3 Code: done, running, stuck, waiting or stopped -------------

TASKS_FILE = "t3_tasks.json"
TASKS_KEEP = 30
TASKS_RECENT_S = 24 * 3600
STUCK_AFTER_S = 10 * 60  # a running task with nothing new for this long may be stuck
_LIVE = {"running", "starting", "preparing", "queued"}


def _tasks_path() -> Path:
    from omi import config

    return config.STATE_DIR / TASKS_FILE


def remember_task(thread_id: str, title: str, path: Path | None = None) -> None:
    """Note a thread Omi started, so "how are my tasks going?" can find it later."""
    import time

    path = path or _tasks_path()
    try:
        tasks = json.loads(path.read_text())
    except (OSError, ValueError):
        tasks = []
    tasks = [t for t in tasks if t.get("id") != thread_id]
    tasks.append({"id": thread_id, "title": title, "started": time.time()})
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(tasks[-TASKS_KEEP:]))
    except OSError:
        pass


def _ago(seconds: float) -> str:
    m = int(seconds // 60)
    if m < 1:
        return "under a minute"
    if m < 60:
        return f"{m} minute{'s' if m != 1 else ''}"
    h = round(m / 60)
    return f"{h} hour{'s' if h != 1 else ''}"


def _first_sentence(text: str, limit: int = 180) -> str:
    plain = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)  # links: keep the words
    plain = re.sub(r"[*_`#>]+", "", plain)
    plain = " ".join(plain.split())
    m = re.match(r"(.+?[.!?])(\s|$)", plain)
    out = m.group(1) if m else plain
    return out if len(out) <= limit else out[: limit - 1].rstrip() + "…"


def describe_task(thread: dict, last_reply: str, now: float) -> dict:
    """Plain words for one task: done, running, stuck, waiting, stopped or failed."""
    from datetime import datetime

    status = str(thread.get("status") or "")
    try:
        updated = datetime.fromisoformat(str(thread.get("updatedAt")).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        updated = now
    quiet = max(0.0, now - updated)
    if status in _LIVE:
        state = "stuck" if quiet >= STUCK_AFTER_S else "running"
    elif status == "waiting":
        state = "waiting"
    elif status == "completed":
        state = "done"
    elif status in ("interrupted", "cancelled", "rolled_back"):
        state = "stopped"
    elif status == "failed":
        state = "failed"
    else:
        state = status or "unknown"
    said = {
        "running": f"still running, last active {_ago(quiet)} ago",
        "stuck": f"may be stuck: nothing new for {_ago(quiet)}",
        "waiting": "waiting for an answer from you",
        "stopped": "stopped before it finished",
        "failed": "failed",
    }.get(state, state)
    if state == "done":
        said = "done" + (f": {_first_sentence(last_reply)}" if last_reply.strip() else "")
    return {"id": thread.get("threadId") or thread.get("id", ""), "title": thread.get("title", "Untitled"),
            "state": state, "said": said, "link": thread.get("link", ""), "status": status}


async def check_task(t3: str, thread_id: str, title: str = "", now: float | None = None) -> dict:
    """One thread's state in plain words (see describe_task); "unknown" if it can't be read."""
    import time

    rc, out, err = await run(build_t3_read(t3, thread_id, 1), timeout=15.0)
    data = _parse_json(out) if rc == 0 else None
    if not isinstance(data, dict):
        return {"id": thread_id, "title": title, "state": "unknown", "said": "I couldn't check it", "link": ""}
    thread = data.get("thread") or data
    replies = [m for m in data.get("messages") or [] if m.get("role") == "assistant"]
    return describe_task(thread, str(replies[-1].get("text", "")) if replies else "", now or time.time())


async def t3_tasks(path: Path | None = None) -> ToolResult:
    import asyncio
    import time

    t3 = _require_t3()
    if not t3:
        return ToolResult(False, "T3 Code CLI is not installed on this machine.")
    try:
        tasks = json.loads((path or _tasks_path()).read_text())
    except (OSError, ValueError):
        tasks = []
    now = time.time()
    tasks = [t for t in tasks if now - float(t.get("started", 0)) <= TASKS_RECENT_S][-6:]
    if not tasks:
        return ToolResult(True, "I haven't handed any tasks to T3 Code in the last day.", {"tasks": []})

    found = await asyncio.gather(*(check_task(t3, t["id"], t.get("title", ""), now) for t in reversed(tasks)))
    spoken = " ".join(f"{t['title']}: {t['said'].rstrip('.…')}." for t in found)
    n = len(found)
    return ToolResult(True, f"{n} task{'s' if n != 1 else ''} from today. {spoken}", {"tasks": found})


async def t3_read(thread: str, messages: int = 5, project: str = "") -> ToolResult:
    t3 = _require_t3()
    if not t3:
        return ToolResult(False, "T3 Code CLI is not installed on this machine.")
    if not thread.strip():
        return ToolResult(False, "Give me a T3 Code chat link or its title and project.")
    target = await _resolve_t3_thread(t3, thread.strip(), project.strip())
    if not target.ok:
        return target
    rc, out, err = await run(build_t3_read(t3, target.data["id"], messages), timeout=15.0)
    if rc != 0:
        msg = (err or out).strip().splitlines()
        return ToolResult(False, f"Could not read T3 Code thread: {msg[0] if msg else 'exit ' + str(rc)}")
    data = _parse_json(out)
    if isinstance(data, dict):
        title = data.get("title") or (data.get("thread") or {}).get("title") or thread
        status = data.get("status") or (data.get("thread") or {}).get("status") or ""
        msgs = data.get("messages") or data.get("items") or []
        lines = []
        for m in msgs[-_clamp(messages, 1, 20):]:
            role = m.get("role") or m.get("kind") or "msg"
            text = str(m.get("text") or m.get("content") or "").strip()
            if text:
                lines.append(f"{role}: {text[:500]}")
        body = "\n".join(lines) if lines else out.strip()[:2000]
        return ToolResult(True, f"Thread {title} ({status}):\n{body[-3000:]}", data)
    return ToolResult(True, out.strip()[-3000:] or "Empty thread.", {"raw": out})


async def t3_start(message: str, project: str = "", title: str = "") -> ToolResult:
    t3 = _require_t3()
    if not t3:
        return ToolResult(False, "T3 Code CLI is not installed on this machine.")
    if not message.strip():
        return ToolResult(False, "Provide a message for the T3 Code thread.")
    proj = project.strip() or str(Path.home() / ".t3/scratch")
    rc, out, err = await run(build_t3_start(t3, proj, message.strip(), title.strip()), timeout=20.0)
    if rc != 0:
        msg = (err or out).strip().splitlines()
        return ToolResult(False, f"Could not start T3 Code thread: {msg[0] if msg else 'exit ' + str(rc)}")
    data = _parse_json(out)
    tid = (data.get("threadId") or data.get("id") or "") if isinstance(data, dict) else ""
    label = (data.get("title") or title or tid[:8]) if isinstance(data, dict) else title
    if tid:
        remember_task(tid, label or message.strip()[:60])
    return ToolResult(True, f"Started a new T3 Code thread{f' ({label})' if label else ''}.",
                      data if isinstance(data, dict) else {"raw": out})


async def t3_send(thread: str, message: str, project: str = "") -> ToolResult:
    t3 = _require_t3()
    if not t3:
        return ToolResult(False, "T3 Code CLI is not installed on this machine.")
    if not thread.strip() or not message.strip():
        return ToolResult(False, "Give me the T3 Code chat and the message to send.")
    target = await _resolve_t3_thread(t3, thread.strip(), project.strip())
    if not target.ok:
        return target
    thread_id = target.data["id"]
    rc, out, err = await run(build_t3_send(t3, thread_id, message.strip()), timeout=20.0)
    if rc != 0:
        msg = (err or out).strip().splitlines()
        return ToolResult(False, f"Could not message T3 Code thread: {msg[0] if msg else 'exit ' + str(rc)}")
    data = _parse_json(out)
    title = target.data.get("title")
    return ToolResult(True, f"Sent your message to {title}." if title else "Sent your message to T3 Code.",
                      {**(data if isinstance(data, dict) else {"raw": out}), "threadId": thread_id})


async def _thread_link(t3: str, thread: str) -> tuple[str | None, str]:
    """(desktop deep link, title) for a thread id or link."""
    if link := t3_app_link(thread):
        return link, ""
    rc, out, err = await run(build_t3_read(t3, thread, 1), timeout=15.0)
    data = _parse_json(out) if rc == 0 else None
    info = (data.get("thread") or data) if isinstance(data, dict) else {}
    return t3_app_link(str(info.get("link", ""))), str(info.get("title", ""))


def _focus_t3_window() -> bool:
    clients = hyprland.hypr_query("clients") or []
    for c in clients:
        if "t3code" in (c.get("class") or c.get("initialClass") or "").lower():
            ok, _ = hyprland.send_first_ok(hyprland.build_focus_window(c["address"]))
            return ok
    return False


async def _open_link(url: str) -> bool:
    for argv in build_open_link(url):
        try:
            rc, _, _ = await run(argv, timeout=10.0)
        except (OSError, TimeoutError):
            continue
        if rc == 0:
            return True
    return False


async def t3_open(project: str = "", thread: str = "") -> ToolResult:
    """Show T3 Code on screen: a thread when given, else a project's newest
    thread, else just the app. Threads open through the desktop deep link, which works
    even when `t3 app` cannot reach the desktop app."""
    project, thread = project.strip(), thread.strip()
    if not project and not thread:
        return await hyprland.launch_or_focus("t3code")
    t3 = _require_t3()
    if not t3:
        return ToolResult(False, "T3 Code CLI is not installed on this machine.")
    title = ""
    if not thread:
        rc, out, err = await run(build_t3_open(t3, project), timeout=10.0)
        if rc == 0:
            _focus_t3_window()
            return ToolResult(True, f"Opened {Path(resolve_project(project)).name or project} in T3 Code.")
        listed = await t3_threads(project, 1)
        threads = (listed.data or {}).get("threads") or [] if listed.ok else []
        if not threads:
            msg = (err or out).strip().splitlines()
            return ToolResult(False, f"Could not open that project in T3 Code: {msg[0] if msg else 'no threads found'}")
        thread, title = threads[0]["link"] or threads[0]["id"], threads[0]["title"]
        target = await _resolve_t3_thread(t3, thread, "")
    else:
        target = await _resolve_t3_thread(t3, thread, project)
    if not target.ok:
        return target
    link, found_title = await _thread_link(t3, target.data.get("link") or target.data["id"])
    if not link:
        return ToolResult(False, "I couldn't find that T3 Code thread.")
    if not await _open_link(link):
        return ToolResult(False, "T3 Code didn't take the link. Is the desktop app installed?")
    _focus_t3_window()
    name = title or target.data.get("title") or found_title
    return ToolResult(True, f"Opened {name} in T3 Code." if name else "Opened the thread in T3 Code.", {"link": link})


# --- tool schemas ---


def _schema(props: dict[str, Any] | None = None, required: list[str] | None = None) -> dict[str, Any]:
    return {"type": "object", "properties": props or {}, "required": required or []}


def tools() -> list[Tool]:
    s = {"type": "string"}
    i = {"type": "integer"}
    return [
        Tool("terminal_list", "List open terminal panes in Herdr or tmux with their IDs and working directories.",
             _schema({"workspace": s}), "read", terminal_list),
        Tool("terminal_read", "Read recent text output from a Herdr or tmux terminal pane.",
             _schema({"pane": s, "lines": i}), "read", terminal_read),
        Tool("terminal_run", "Run a shell command inside a live Herdr or tmux terminal pane.",
             _schema({"command": s, "pane": s}, ["command"]), "reversible", terminal_run,
             terminal_run_question, terminal_command_safety),
        Tool("terminal_open", "Open or split a terminal pane (Herdr, tmux, or system terminal), optionally in a directory.",
             _schema({"directory": s, "command": s, "direction": {"type": "string", "enum": ["right", "down"]}}),
             "reversible", terminal_open, terminal_open_question, terminal_command_safety),
        Tool("t3_threads", "List T3 Code threads (id, title, status, link) for a project: a folder name like 'bne tower', a path, or an ID.",
             _schema({"project": s, "limit": i}), "read", t3_threads),
        Tool("t3_tasks", "Check on the tasks Omi handed to T3 Code in the last day: for each, whether it is "
             "done (and what it did), still running, may be stuck, waiting for an answer, or stopped. "
             "Use when asked how tasks or jobs are going, or whether something finished.",
             _schema({}), "read", t3_tasks),
        Tool("t3_read", "Read recent messages and status of a T3 Code chat. Use its link or ID, or pass its title and project.",
             _schema({"thread": s, "project": s, "messages": i}, ["thread"]), "read", t3_read),
        Tool("t3_start", "Start a new T3 Code thread with a prompt (optional project name/path/ID; defaults to scratch).",
             _schema({"project": s, "message": s, "title": s}, ["message"]), "reversible", t3_start),
        Tool("t3_send", "Send a follow-up to a T3 Code chat. Use its link or ID, or pass its title and project.",
             _schema({"thread": s, "project": s, "message": s}, ["thread", "message"]), "reversible", t3_send),
        Tool("t3_open", "Show a T3 Code chat by link, ID, or title and project. With only a project, open that project. "
             "With no arguments, show T3 Code.",
             _schema({"project": s, "thread": s}), "reversible", t3_open),
    ]
