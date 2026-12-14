# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelang.com/),
and this project adheres to [Semantic Versioning](https://semver.org/).

## Unreleased

### Review pass (2026-12-13): bringing the scaffold in line with the spec

Built so far: M1 (skeleton, fakes, state machine, orchestrator, config, timings) is complete
and tested. Code for M2 to M4 and M6/M7 exists but only the parts testable without hardware
are verified; the rest is untested on real devices. M5, M8 to M10 are not started.

**Fixed (the project did not run before):**
- Tests could not import (`src.dictate...`); package had no `dictate` console script, no dependency list.
- Relative imports in `audio.py`, `stt_faster_whisper.py` and Wayland files climbed too many levels; `CleanupPipeline`, `os`, `time` were undefined; the STT file contained `...` placeholders.
- Orchestrator never really cancelled anything: a new press did not cancel the old session. Rewritten with tracked tasks, session ids and per-stage timeouts.
- `new line` was flattened to a space by the filler stage; "like"/"you know" were never removed; the validator reverted rules-only output to raw text; snippets did not match at sentence start and default snippets rewrote words like "email".
- X11: the hotkey grabbed the whole keyboard; `xdotool type` text was shell-escaped for no shell; clipboard code was defined twice; focus check searched by class instead of window id; `xclip` could hang on inherited pipes.
- CLI: `doctor` used shell strings, `service` and `config` crashed, exit codes were dropped, no SIGTERM handling.

**Added:** `uv.lock`, import-linter contracts, `docs/ARCHITECTURE.md`, shared contract tests, 178 tests, `dictate run --simulate`, `make imports`.

**Deliberately skipped:** `dictate status` / `dictate last` (need the M7 IPC socket), telemetry SQLite, Ollama provider (M5), real Wayland adapters (M9), audio chunking above 30 s (M3), earcons.

**Deviations from the spec:** see D13 to D20 in DECISIONS.md.
