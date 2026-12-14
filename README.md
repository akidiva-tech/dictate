# Local-First Dictation App

A private, local-first voice dictation tool in the style of Wispr Flow. 
Everything runs on your own machine by default.

## What this is

`dictate` is a local-first voice dictation daemon that lets you hold a hotkey, speak, 
and have cleaned-up text appear at your cursor within about 1 to 2 seconds. 
All processing happens locally on your machine - no cloud dependency by default.

## Key Decisions

See [DECISIONS.md](DECISIONS.md) for the full design rationale. Key decisions:

- **English only** - smaller, faster, more accurate models
- **CPU-only first** - runs on any machine
- **Rule-based cleanup is the default**; the optional LLM rewrite is off by default
- **X11 first** - cursor typing is simpler on X11
- **faster-whisper** - fast, accurate, private STT

## Known Limitations and Risks

- Only the X11 path is real; Wayland adapters are placeholders (milestone M9)
- Not yet verified on real hardware: microphone, evdev hotkey, xdotool/xclip injection (see CHANGELOG)
- `dictate status` and `dictate last` need the daemon socket (milestone M7)
- The hotkey is not swallowed: the key also reaches the focused app, so choose one apps ignore (F9)
- Cleanup rules are conservative: some fillers are left in on purpose. "period", "comma" and similar are always treated as commands
- Clipboard restore works for text only (an image on the clipboard cannot be restored)
- The first run downloads the speech model, which needs internet once
- English only (multilingual planned later)
- No meeting transcription or long-form recording
- Command mode (voice-editing selected text) out of MVP

## Requirements

- Python 3.11+
- Microphone input
- X11 display server (or Wayland with limitations)
- Optional: Ollama or llama.cpp for LLM rewrite

## Install

```bash
# Clone and install
git clone <repo>
cd dictate
pip install -e '.[all]'      # microphone, speech model and hotkey support
# system tools (Debian/Ubuntu): sudo apt install xdotool xclip x11-utils libnotify-bin libportaudio2
```

## Run

```bash
# Start the daemon
dictate run

# Try one fake session with no mic or keyboard
dictate run --simulate

# Run diagnostics
dictate doctor

# Start at login (systemd user service)
dictate service install && systemctl --user start dictate.service

# Show config
dictate config --show
```

## Permissions Explained

The app needs these permissions to function:

- **Microphone** - only while the hotkey is held
- **Global hotkey** - configurable key (default: F9)
- **Paste into active window** - Ctrl+V or Ctrl+Shift+V
- **Window information** - app name and class for target selection
- **Clipboard** - briefly borrow and restore

The app **never** needs:
- Root rights
- Network access by default
- Screen capture
- File reading outside its own folders
- Persistent audio or transcript storage

## Troubleshooting

Run `dictate doctor` to check your setup and find fixes.

Common issues:
- Hotkey not working: ensure you're in the `input` group (`sudo usermod -a -G input $USER`)
- Text not appearing: check target app supports paste
- Words wrongly replaced: edit `dictionary.toml` in your config folder (`[vocabulary]` and `[snippets]` sections)

## How to Add a New OS Adapter

1. Create adapter files in `src/dictate/platform_adapters/` following the existing patterns
2. Implement the required interfaces: `HotkeyListener`, `ContextProvider`, `TextInjector`, `AudioSource`, `Notifier`, `ServiceInstaller`
3. Register the adapter in `src/dictate/platform_adapters/factory.py`
4. Add capability detection and graceful degradation

## Privacy

- No audio or transcripts persisted by default
- Logs never contain transcript, audio, or keystroke content
- Telemetry is local SQLite with stage timings and error codes only
- Per-app deny list forces local-only (password managers, banking)

## Roadmap

See [CHANGELOG.md](CHANGELOG.md) for what is built, and [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for how it fits together.

## Development

`make check` runs ruff, mypy --strict, the import-linter architecture rules and the tests.
