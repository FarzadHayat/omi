# Omi

## When Farzad reports a problem with Omi

He opens a fresh chat and describes what Omi just did ("it won't point", "it keeps saying X"). Read what actually happened before asking him anything:

1. The conversation: newest file in `~/Sync/Obsidian/Agent-Memory/voice/sessions/` (`ls -t | head -3`). Each file is one session's transcript, user and assistant lines.
2. What Omi did: `journalctl --user -u omi.service --since "-1h" --no-pager`. Lines like `call tool <name> ok|failed: ...` show each tool call and its result; restarts, Look to Talk and wake events are there too.
3. Timing per turn: `~/.local/state/omi/turns.jsonl`.
4. Settings in effect: `~/.config/omi/config.toml`.

Match the session's timestamps to the journal, then explain the cause in plain terms before changing code.

## Notes

- Live ElevenLabs calls cannot see screenshots: `capture_screen` is hidden from the call. To point at something, calls use `point_to`, which finds it in a screenshot with a one-shot Claude CLI call. `screenshot` only saves a file.
- Chrome and Electron apps show no buttons or fields to `ui_inspect` unless launched with `--force-renderer-accessibility`; only the window frame appears. That flag is in `~/.config/chrome-flags.conf` and `~/.config/t3code-flags.conf` (both in the dotfiles) and takes effect after the app restarts.
