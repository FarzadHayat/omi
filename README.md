# Omi

[![Built for Omarchy: Plugin](https://raw.githubusercontent.com/tcballard/omarchy-badges/75975e5b5bf75e7ede3764bcd2950046f7abfe2c/badges/v1/omarchy-plugin.svg)](https://github.com/tcballard/omarchy-badges)

A local-first voice assistant and animated on-screen companion for Omarchy & Hyprland, with desktop, browser, terminal, and T3 Code control.

![Omi](docs/cover.jpg)

![Omi bar panel, live settings, and floating companion overlay](docs/screenshot.png)

## Features

- **Talks like a phone call**: Interrupt Omi mid-sentence just by talking, or say "mm-hm" and it lowers its voice for a moment and keeps going (PipeWire WebRTC echo cancellation keeps it from hearing itself or a video playing on the computer, no headphones needed), and replies stay short and conversational.
- **Never stuck on a limit**: The brain is a priority list (`brain.fallbacks`). If your preferred model hits its usage limit or fails before answering, the next one (for example a free OpenCode model, then a local model) takes the same turn, and the preferred one is retried after 15 minutes.
- **Fast voice loop + smart wake word**: Always-on **"Hey Omi"** / **"Okay Omi"** wake word (`sherpa-onnx` 3.3M streaming keyword spotter + Silero VAD, ~1.7% CPU, toggleable live) with **Smart (`auto`)**, **Continuous**, and **Single-turn** call modes, plus soft procedural sound effects.
- **Look to talk** (optional): Turn it on and just talk while facing your screen, no wake word. The webcam checks which way your head points and that your lips are moving, so turning to talk to someone in the room is ignored, a video talking while you watch doesn't count, and turning away mid-sentence drops the request. Press **Tune** in Settings or just ask Omi to "tune look to talk": Omi talks you through a 20-second setup out loud (stay quiet, read two sentences, look away), fits it to your face, camera and desk, checks the mic hears you, and asks by voice whether to only answer you. (`omi look-tune` does the same, or runs in the terminal when Omi isn't running.) `omi look-test` shows live what it sees. The camera only switches on when the mic hears a voice and turns off after 15 seconds of quiet, and it rests entirely while a call or dictation app is using the mic, so video calls always get the camera. Runs locally (OpenCV YuNet, a few ms per frame), frames are never saved.
- **Only my voice** (optional): Save your voice during `omi look-tune` and Omi ignores everyone else, including the TV and videos. Add housemates with `omi voice add NAME`. Voiceprints stay on your PC (readable only by you) and are deleted when you turn it off; short words like "stop" always work.
- **Best local & cloud STT and TTS**:
  - **Local STT**: **NVIDIA Parakeet TDT 0.6B v3** (default: 10x faster than streaming, native punctuation & capitalization, 25 languages), **Nemotron Streaming 160ms**, or **Moonshine**.
  - **Cloud STT**: **Groq Whisper Large v3 Turbo** (`GROQ_API_KEY`), **Deepgram Nova-3** (`DEEPGRAM_API_KEY`), **OpenAI `gpt-4o-mini-transcribe`** (`OPENAI_API_KEY`), or **ElevenLabs Scribe v3** (`ELEVENLABS_API_KEY`).
  - **Local & Cloud TTS**: **Kokoro v1.0** (default local neural), **Piper**, **OpenAI `gpt-4o-mini-tts`** (`OPENAI_API_KEY`), or **ElevenLabs `eleven_flash_v2_5`** (`ELEVENLABS_API_KEY`). Switch live from the bar Settings drawer or `omi engines`.
- **Animated companion mascot, eight looks**: Lives in the Omarchy bar and pops up as a click-through floating overlay with speech bubbles, pointing/highlighting (`point_at`, `highlight_window`), and cursor-following eyes. Pick its look in Settings (live animated previews), by voice ("be the owl"), or with `omi set ui.mascot cat`: the original **Omi**, a wise **Owl**, a retro **Terminal**, an invisible **Butler**, an eager **Sticky** note, a slow-blinking **Cat**, a friendly **Ghost**, or a loyal **Dog**. Each has its own way of listening, thinking, talking, working and asking before risky steps.
- **Follows your Omarchy theme live**: Bar icon, floating companion, conversation panel, and mobile web PWA automatically adapt to your active Omarchy theme (`Commons.Color` / `~/.local/state/omarchy/current/theme/colors.toml`).
- **Desktop, browser, terminal & T3 Code control**:
  - **Hyprland & Omarchy**: Switch/focus/close windows and workspaces, control media/volume, clipboard, screenshots, notifications, and vetted `omarchy-*` commands.
  - **GUI & vision**: AT-SPI accessibility inspection and actions (`ui_inspect`, `ui_action`), screen capture (`capture_screen`), and pointer/keyboard control (`ydotool` + `wtype`).
  - **Browser**: Say “open a new tab,” “next tab,” “refresh this page,” or “go back” in the focused browser. These controls work with the background worker off. Claude in Chrome lets the worker read pages, click links, and fill forms.
  - **Terminal & T3 Code**: Inspect and run commands in live **Herdr** or **tmux** panes. List and start **T3 Code** chats, or read, message, and open an existing chat by title and project. Try "read the latest messages from Fix Login in BNE Tower."
- **Safety guardrails**: Hard-blocks reading secrets/keys/tokens and asks for spoken or on-screen confirmation before destructive commands, terminal mutations, or sensitive actions. The background worker's mode is yours to pick in Settings or with `omi set brain.worker_mode`: **auto** (default, asks before risky steps) or **unrestricted** (never asks); secrets stay blocked in both.
- **Model-agnostic & subscription-first**: Works with your existing AI CLI subscriptions (no API keys needed): **Claude Code** (`claude`), **OpenCode** (`opencode`, free models / Copilot / multi-provider subs), **Codex** (`codex`, ChatGPT Plus/Pro), **Antigravity** (`agy`, Google AI Pro/Ultra), **Gemini CLI** (`gemini`), or any **local / OpenAI-compatible** endpoint (`llama-server`, Ollama, LM Studio, OpenRouter, xAI/Grok). Switch providers or models live from the bar Settings drawer (dropdowns labelled "on this PC" or "cloud", with a "best for this PC" pick among your downloaded local models) or with `omi set brain.talker <provider>`, `omi set brain.model <model>`, `omi set brain.local_model <file.gguf>` and `omi set brain.fallbacks "opencode,local"`.
- **Persistent compacting memory**: Markdown facts + rolling session digests + SQLite FTS5 search, with optional read-only shared memory directory (e.g. an Obsidian/Syncthing folder).
- **Private mobile/tablet web UI**: Optional local web PWA served on `127.0.0.1:47911` for private access via `tailscale serve`. It is locked with a passkey (the phone's fingerprint): pair a phone with a one-time code shown on the PC (`omi phone pair`), and manage paired phones with `omi phone list` and `omi phone remove`. Everything runs on the PC: talk hands-free in Voice mode, and if the phone drops off, Omi keeps working and the phone catches up on what it missed when it reconnects.

## Keybindings

`omi install` appends one marked block to `~/.config/hypr/bindings.lua` using keys that do not conflict with Omarchy defaults:

| Shortcut | Action |
| --- | --- |
| `Super + Alt + V` (hold) | Push-to-talk with Omi (hold to speak, release to send) |
| `Super + Alt + I` | Toggle the Omi panel in the Omarchy bar |
| `Super + Alt + Escape` | Stop speaking / cancel current turn or job |

## Requirements

- Arch Linux / [Omarchy](https://omarchy.org) with Hyprland, `omarchy-shell` (Quickshell), PipeWire, `wtype`, `wl-clipboard`, `grim`
- Python 3.12+ and [`uv`](https://docs.astral.sh/uv/)
- At least one AI backend (subscription CLI or local/OpenAI-compatible):
  - **Claude Code** (`claude`, Claude Pro/Max), **OpenCode** (`opencode`, free / Copilot / subs), **Codex** (`codex`, ChatGPT Plus/Pro), **Antigravity** (`agy`, Google AI Pro/Ultra), **Gemini CLI** (`gemini`), **or** `llama-server` / Ollama / any OpenAI-compatible endpoint (`brain.talker = "local"`)
- Optional:
  - `ydotool` (enabled as a user service) for visual mouse clicks/scrolls
  - `python-gobject` + `at-spi2-core` for AT-SPI UI inspection
  - `herdr` or `tmux` for live terminal pane control
  - `t3` (T3 Code) for thread control
  - `tailscale` for the private mobile web UI

## Quickstart

```bash
git clone https://github.com/FarzadHayat/omi.git
cd omi
uv sync
```

Download speech models into `~/.local/share/omi/models/` (default locations):

- **Parakeet TDT v3 STT (default)** (`~/.local/share/omi/models/parakeet-tdt-0.6b-v3-int8/`): `sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8` from `sherpa-onnx` releases (or **Nemotron Streaming** in `nemotron-streaming-160ms/`)
- **Kokoro TTS (default)** (`~/.local/share/omi/models/kokoro/`): `kokoro-v1.0.onnx` and `voices-v1.0.bin` (from `kokoro-onnx` releases)
- **Wake word & VAD** (`kws-gigaspeech-3.3M` + `silero_vad.onnx`): downloaded automatically on first start when `[wake].enabled = true`
- **Cloud STT/TTS (optional)**: export `GROQ_API_KEY`, `DEEPGRAM_API_KEY`, `OPENAI_API_KEY`, or `ELEVENLABS_API_KEY` and switch live with `omi engines` / `omi set` or the bar Settings drawer.

Install the Omarchy bar plugin, systemd user service, and Hyprland keybindings:

```bash
uv run omi install
omi status
```

## Configuration

Copy [`config.example.toml`](config.example.toml) to `~/.config/omi/config.toml` and edit only what you want to override. All settings have sensible XDG defaults:

- Config: `~/.config/omi/config.toml`
- Models & memory: `~/.local/share/omi/`
- Runtime socket: `$XDG_RUNTIME_DIR/omi/omi.sock`
- State & backups: `~/.local/state/omi/`

Live runtime tweaks (or just ask Omi: "stop listening for your name", "talk a bit faster", "switch to the local brain"; it saves the change, and turning off its own listening waits until it has finished replying):

```bash
omi providers                  # see all supported AI providers & installed CLIs
omi engines                    # see local & cloud STT/TTS engines and readiness
omi set brain.talker opencode  # switch provider live (claude|opencode|codex|agy|gemini|local|auto)
omi set stt.engine parakeet    # switch STT live (parakeet|nemotron|moonshine|groq|deepgram|openai|elevenlabs)
omi set tts.engine kokoro      # switch TTS live (kokoro|piper|openai|elevenlabs)
omi set tts.voice bm_george    # switch active voice live
omi set wake.enabled off       # pause/resume always-on wake word live
omi set wake.look_to_talk on   # talk while facing the screen, no wake word (uses the webcam)
omi set wake.camera auto       # which webcam look to talk uses (a wrong name lists your cameras)
omi say "what's running in my terminal?"
```

### ElevenLabs as Omi’s talker

Choose **ElevenLabs** under **Who answers**, or run `omi set brain.talker elevenlabs --save`. Omi uses Eleven Realtime to answer regular spoken and typed requests. Omi still handles wake, interruptions, memory, desktop tools, confirmations and background work. The **Model** picker offers Realtime Max and Mini. Tasks that need to inspect screenshots go through Omi’s background worker.

Sign in with the [ElevenLabs CLI](https://elevenlabs.io/docs/eleven-agents/operate/cli) or set `ELEVENLABS_API_KEY` in Omi’s environment. Choose ElevenLabs under **Speaking** to hear an ElevenLabs voice. **Hearing** controls transcription and needs `ELEVENLABS_API_KEY` when set to ElevenLabs.

### Calls with a hosted ElevenLabs agent

Create a voice-enabled agent in [ElevenAgents](https://elevenlabs.io/docs/eleven-agents/quickstart). Set its microphone format to 16 kHz PCM and its reply format to PCM. Install the [ElevenLabs CLI](https://elevenlabs.io/docs/eleven-agents/operate/cli) and run `elevenlabs auth login`, or give the Omi daemon `ELEVENLABS_API_KEY` with ElevenAgents access. Save the agent ID with `omi set elevenlabs.agent_id AGENT_ID --save` and verify access with `omi call check`.

Keep the agent private and run `omi call setup` once to attach Omi’s desktop tool. Run `omi call start` to start a call, or choose **ElevenLabs** under **Who answers** and run `omi set elevenlabs.live_calls on --save`. With that setting, push-to-talk, Wake, and Look to Talk send your first request into a live call.

Talk naturally and interrupt by speaking. Say “hang up”, use **Stop** in the desktop panel, or press **Super+Alt+Esc** to end the call. `omi call status` shows connection errors.

The hosted agent streams its own voice and can call Omi’s desktop tools, memory, and background worker. Approve sensitive actions in Omi’s panel or with `omi yes`. Omi saves call transcripts through its usual local memory. The microphone streams to ElevenLabs while the call is open and the agent’s retention settings apply. Only My Voice and Look to Talk control entry into the call.

Use **Settings → Speech speed** to change playback pace during a live call. This preserves the voice’s pitch and requires `libsonic` for speeds other than 1x. A call from the phone speaks at the same speed from its start, within the 0.7x to 1.2x ElevenLabs allows; a change applies from the next call.

While you talk to Omi on the phone (a call, or Voice mode), the desktop stays quiet: Wake and Look to Talk pause, the on-screen companion stays hidden, and the PC plays no sounds or speech for it. They come back when you hang up or turn Voice mode off. Using Omi at the PC still works as usual.

## Testing speech and Look to Talk

Run the voice lab to speak to Omi and check what comes out of its speakers. It runs a private copy of Omi with a virtual mic and speakers, separate from your desktop session. It uses the installed speech models and a predictable reply by default.

```bash
uv run python scripts/voice_lab.py ptt
uv run python scripts/voice_lab.py wake
uv run python scripts/voice_lab.py interrupt
uv run python scripts/voice_lab.py look
uv run python scripts/voice_lab.py look-still
```

`look` plays a short [public-domain White House clip](https://commons.wikimedia.org/wiki/File:2016-03-12_President_Obama%27s_Weekly_Address.webm) through the mic and camera. `look-still` plays the same audio with the camera frozen on the first frame and checks that Omi stays silent. These checks exercise face direction and lip motion on recorded frames. They require FFmpeg to extract the clip's audio.

Use `--say` to generate a different prompt, `--wav` to play a recording, or `--video` to supply another camera clip. Use `--local-model /path/to/model.gguf` with a local llama-server installation to test generated replies, and `--expect-reply` to check a phrase in the recorded sound. Each run prints the artifact folder with `microphone.wav`, `reply.wav`, a transcript and timing trace, and logs.

The lab defaults to a clean virtual microphone for repeatable interruption tests. Add `--echo-cancel` to check how Omi's echo canceller treats that input. Physical room acoustics, your webcam, and hosted ElevenLabs calls require separate checks.

## Uninstall

Remove the systemd user service, Omarchy bar plugin, and keybinding block in one command:

```bash
omi uninstall
```

Your models, memory files, config (`~/.config/omi/config.toml`), and automatic config backups (`~/.local/state/omi/backups/`) are left untouched so you do not lose data; delete `~/.local/share/omi`, `~/.config/omi`, and `~/.local/state/omi` if you want a full wipe.

## More for Omarchy

See everything else I've built for Omarchy, each with a one-line install, at **[omarchy.farzadhayat.dev](https://omarchy.farzadhayat.dev)**.

## Support

If this saves you time, please [sponsor me on GitHub](https://github.com/sponsors/FarzadHayat). It keeps these projects maintained and free.

## License

[MIT](LICENSE)
