# Architecture

Short and current. Update it whenever the structure changes.

## Data flow

```
[Hotkey (evdev)] -> events -> [Orchestrator] -> one session task per press:
   context -> audio.start -> (wait for release) -> audio.stop (VAD-trimmed PCM)
   -> STTProvider -> Cleaner (rules -> optional LLM -> validator) -> TextInjector
```

States: `IDLE -> RECORDING -> TRANSCRIBING -> CLEANING -> INJECTING -> IDLE`, with
`CANCELLED` and `FAILED` reachable from any active state. Silence and empty transcripts
return quietly to `IDLE`.

## Modules (`src/dictate/`)

| Package | Role | May import |
| --- | --- | --- |
| `core/` | state machine, orchestrator, Protocol interfaces, errors, config models | itself only |
| `pipeline/` | cleanup stages (pure functions), vocabulary, snippets, validator, `CleanupPipeline` | `core` |
| `providers/` | faster-whisper STT, fakes (Ollama rewrite arrives in M5) | `core` |
| `platform_adapters/` | everything OS-specific: X11 hotkey/context/injector, audio, notifier, systemd, Wayland placeholders, `factory.py` | `core` |
| `cli/` | wires concrete pieces together: `run`, `doctor`, `config`, `service` | everything |

`import-linter` (run by `make check`) fails the build if `core` imports `platform_adapters`,
`providers`, `pipeline` or `cli`, if `pipeline`/`providers` import adapters, or if the X11 and
Wayland packages import each other.

## Concurrency rules

- Hotkey callbacks are synchronous and only put an event on a queue.
- One dispatcher task handles events in order. Each press starts one session task.
- A new press, Esc, or shutdown cancels the session task (native `asyncio` cancellation) and
  **waits for its cleanup** before anything new starts, because that cleanup releases the mic.
- Every state transition carries a `SessionId`; a stale session cannot change state and
  stops itself.
- Every external `await` is wrapped in a timeout from `TimeoutConfig`. Inference and
  subprocesses never run on the event loop. All tasks are tracked and cancelled on stop.

## Failure handling

STT fails or times out: notify, return to idle. Injection fails: the text is on the clipboard,
the user is notified, and `Orchestrator.get_last_text()` still holds it. An unexpected
exception is logged with a traceback and shown to the user as only its type name, so
transcript content cannot leak into notifications.

## Privacy notes

The mic stream is opened on key press and closed afterwards (`audio.keep_mic_open` is the
opt-in for pre-roll). Logs are key=value lines with session ids, stage names and timings only.
The evdev listener does not grab the keyboard and compares key codes only.
