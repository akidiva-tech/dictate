# Decisions Log

Each entry: **ID**, **Date**, **Decision**, **Reason**, **Rejected alternatives**, **Milestone**.

---

## D1 — Language and Runtime
- **Date:** 2026-12-12
- **Decision:** Python 3.11+ with asyncio
- **Reason:** Best speech and AI ecosystem, easy to maintain
- **Rejected alternatives:** Rust, Go (slower to build, weaker ML libraries)
- **Milestone:** M1

## D2 — Speech Languages
- **Date:** 2026-12-12
- **Decision:** English only
- **Reason:** Smaller, faster, more accurate models
- **Rejected alternatives:** Multilingual models (slower, less accurate on CPU)
- **Milestone:** M1

## D3 — Hardware
- **Date:** 2026-12-12
- **Decision:** CPU-only must work; GPU optional
- **Reason:** Runs on any machine
- **Rejected alternatives:** GPU-required design
- **Milestone:** M1

## D4 — LLM Rewrite
- **Date:** 2026-12-12
- **Decision:** Off by default; rule-based cleanup is the default path
- **Reason:** A 3B LLM on CPU takes seconds, which breaks the latency goal
- **Rejected alternatives:** LLM on by default
- **Milestone:** M1

## D5 — Command Mode
- **Date:** 2026-12-12
- **Decision:** Out of MVP
- **Reason:** Adds risk, not needed to replace typing
- **Rejected alternatives:** Include in MVP
- **Milestone:** M1

## D6 — Linux Target
- **Date:** 2026-12-12
- **Decision:** X11 first, Wayland second
- **Reason:** Cursor typing is simple on X11, hard on Wayland
- **Rejected alternatives:** Wayland first
- **Milestone:** M1

## D7 — Speech Engine
- **Date:** 2026-12-12
- **Decision:** faster-whisper, local
- **Reason:** Fast, accurate, private
- **Rejected alternatives:** whisper.cpp, cloud STT
- **Milestone:** M1

## D8 — Telemetry
- **Date:** 2026-12-12
- **Decision:** Local SQLite, timings only; no audio or transcript stored by default
- **Reason:** Privacy
- **Rejected alternatives:** Cloud analytics
- **Milestone:** M1

## D9 — Orchestrator Location
- **Date:** 2026-12-12
- **Decision:** Always runs on the user's machine; only providers may be remote later
- **Reason:** Keeps topology stable when scaling
- **Rejected alternatives:** Remote orchestrator
- **Milestone:** M1

## D10 — Remote Protocol (later)
- **Date:** 2026-12-12
- **Decision:** OpenAI-compatible HTTP
- **Reason:** Swap in Ollama, vLLM, or cloud APIs without custom adapters
- **Rejected alternatives:** Custom gRPC
- **Milestone:** M1

## D11 — Cross-Platform Strategy
- **Date:** 2026-12-12
- **Decision:** Platform abstraction layer; only Linux adapters implemented
- **Reason:** Allows macOS and Windows later with no core changes
- **Rejected alternatives:** Linux code mixed into core
- **Milestone:** M1

## D12 — Tooling
- **Date:** 2026-12-12
- **Decision:** `uv`, `ruff`, `mypy --strict`, `pytest`, `pydantic`, `platformdirs`
- **Reason:** Reproducible, strict, fail-fast
- **Rejected alternatives:** Unpinned pip, loose typing
- **Milestone:** M1


---

# Decisions added during the review (2026-12-13)

## D13 — Microphone is open only while the hotkey is held (spec contradiction)
- **Date:** 2026-12-13
- **Decision:** The mic stream opens on key press and closes on release. Pre-roll (300 ms before the press) only exists if the user sets `audio.keep_mic_open = true`.
- **Reason:** Spec section 4 says the mic is used only while the hotkey is held, but section 6.1 asks for audio from before the press, which needs an always-open mic. Privacy wins by default; the opt-in keeps the pre-roll feature available.
- **Rejected alternatives:** Always-open mic by default.
- **Milestone:** M2

## D14 — Default LLM is a ~3B model
- **Date:** 2026-12-13
- **Decision:** `llm.model` defaults to `llama3.2:3b` (was an 8B model). Unverified until M5.
- **Reason:** D4 is justified by a 3B model's speed; an 8B default contradicted it.
- **Rejected alternatives:** Keep 8B.
- **Milestone:** M5 (verify the tag then)

## D15 — Validator applies only to LLM output; thresholds
- **Date:** 2026-12-13
- **Decision:** The validator checks LLM output only. Word-overlap threshold is 0.5. A preamble such as "okay" only counts if the speaker did not begin with it. LLM timeout default is 0.5 s (spec 6.6).
- **Reason:** The old code ran it on rules output too, which reverted to raw text whenever fillers were removed. Thresholds were unspecified ("configured"), so these are assumptions.
- **Rejected alternatives:** Validate every stage.
- **Milestone:** M1/M5

## D16 — Cleanup stages are conservative
- **Date:** 2026-12-13
- **Decision:** "like" and "you know" are removed only between commas or when the neighbouring words show it is a hedge. "I mean" corrects only when the clause restarts with the same word. Leading "no,"/"wait," are not stripped. "actually make it X" replaces the last word. Default snippets are empty.
- **Reason:** Wrongly deleting a real word is worse than leaving a filler. The old defaults rewrote ordinary words ("email" became user@example.com).
- **Rejected alternatives:** Aggressive rules.
- **Milestone:** M4

## D17 — Audio library: sounddevice
- **Date:** 2026-12-13
- **Decision:** `sounddevice` + `webrtcvad` instead of PyAudio.
- **Reason:** PyAudio needs a compiler and PortAudio headers to install; sounddevice ships wheels. Not named in the spec.
- **Rejected alternatives:** PyAudio.
- **Milestone:** M2

## D18 — Hotkey listener does not grab the keyboard
- **Date:** 2026-12-13
- **Decision:** evdev devices are read, never grabbed. The hotkey key also reaches the focused app.
- **Reason:** A grab blocks every keystroke system-wide while the daemon runs. Pick a key apps ignore (F9 by default).
- **Rejected alternatives:** Exclusive grab.
- **Milestone:** M7

## D19 — `dictate run --simulate`
- **Date:** 2026-12-13
- **Decision:** Added a flag that runs one fake session end to end.
- **Reason:** M1 requires a simulated session; this lets the user see it without hardware. Small addition beyond the spec's CLI list.
- **Rejected alternatives:** Tests only.
- **Milestone:** M1

## D20 — Other review changes
- Config sections reject unknown keys (typos fail at startup); added `audio` and `timeouts` sections so no magic numbers remain.
- Added `window_id` to `AppContext` so the injector can re-verify focus.
- `AudioSource` is now `start / stop / abort / close`; hotkey adds an `on_cancel` callback for Esc.
- systemd unit targets `graphical-session.target` (needs the display), not `default.target`.
