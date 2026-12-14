"""The orchestrator: the only component that coordinates the others.

Providers and adapters never call each other; everything flows through here.

Concurrency model
-----------------
* Hotkey callbacks are synchronous and only drop an event on a queue.
* One *dispatcher* task consumes events in order (press, release, cancel).
* Each press starts one *session task* that runs record -> STT -> clean -> inject.
* A new press, Esc, or shutdown cancels the session task with native asyncio
  cancellation and waits for it to finish cleaning up before anything else starts.
  WHY wait: the old task's cleanup releases the microphone, and it must not run
  after the new session has already started recording.
* Every task is tracked, and every await on external work has a timeout.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Coroutine
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, TypeVar

from .config import AppConfig
from .errors import DictationError, ProviderTimeout
from .interfaces import (
    AppContext,
    AudioSource,
    Cleaner,
    ContextProvider,
    HotkeyListener,
    Notifier,
    STTProvider,
    TextInjector,
)
from .session import SessionId
from .state_machine import DictationState, StateMachine

logger = logging.getLogger(__name__)

T = TypeVar("T")

UNKNOWN_CONTEXT = AppContext(app_name="unknown", window_class="unknown")
StatusCallback = Callable[[DictationState], Awaitable[None]]


class _Event(Enum):
    PRESS = "press"
    RELEASE = "release"
    CANCEL = "cancel"


@dataclass
class _Run:
    """Book-keeping for one in-flight session."""

    session: SessionId
    pressed_at: float
    release: asyncio.Event = field(default_factory=asyncio.Event)
    task: asyncio.Task[None] | None = None


class Orchestrator:
    def __init__(
        self,
        config: AppConfig,
        stt: STTProvider,
        cleaner: Cleaner,
        injector: TextInjector,
        hotkey: HotkeyListener,
        context: ContextProvider,
        audio: AudioSource,
        notifier: Notifier,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._config = config
        self._stt = stt
        self._cleaner = cleaner
        self._injector = injector
        self._hotkey = hotkey
        self._context = context
        self._audio = audio
        self._notifier = notifier
        self._clock = clock

        self.state_machine = StateMachine()
        self.on_status_change: StatusCallback | None = None
        # Per-stage timings (ms) of the most recent session, for logs and benchmarks.
        self.last_timings: dict[str, int] = {}

        self._events: asyncio.Queue[_Event] = asyncio.Queue()
        self._tasks: set[asyncio.Task[Any]] = set()
        self._active: _Run | None = None
        self._running = False
        self._idle = asyncio.Event()
        self._idle.set()
        self._last_text: str | None = None

    # ------------------------------------------------------------------ lifecycle

    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._track(asyncio.create_task(self._dispatch_loop(), name="dictate-dispatch"))
        try:
            await self._hotkey.start(self.press, self.release, self.cancel)
        except BaseException:
            await self.stop()
            raise
        await self._emit_status(DictationState.IDLE)

    async def stop(self) -> None:
        """Clean shutdown: cancel work, release the mic, stop the hotkey listener."""
        if not self._running:
            return
        self._running = False
        timeout = self._config.timeouts.shutdown_s
        await self._cancel_active()
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        for name, cleanup in (("hotkey", self._hotkey.stop()), ("audio", self._audio.close())):
            try:
                await asyncio.wait_for(cleanup, timeout)
            except Exception:
                logger.warning("shutdown_cleanup_failed component=%s", name, exc_info=True)

    # ------------------------------------------------- hotkey callbacks (synchronous)

    def press(self) -> None:
        self._enqueue(_Event.PRESS)

    def release(self) -> None:
        self._enqueue(_Event.RELEASE)

    def cancel(self) -> None:
        self._enqueue(_Event.CANCEL)

    def _enqueue(self, event: _Event) -> None:
        if not self._running:
            return
        self._idle.clear()
        self._events.put_nowait(event)

    # ----------------------------------------------------------------- public state

    def get_last_text(self) -> str | None:
        """Text of the most recent dictation, kept even if injection failed ('dictate last')."""
        return self._last_text

    def is_active(self) -> bool:
        return self.state_machine.is_active()

    async def wait_idle(self, timeout: float = 5.0) -> None:  # noqa: ASYNC109
        """Wait until no event is queued and no session is running (used by tests/CLI)."""
        await asyncio.wait_for(self._idle.wait(), timeout)

    # ------------------------------------------------------------------- dispatcher

    def _track(self, task: asyncio.Task[T]) -> asyncio.Task[T]:
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    def _update_idle(self) -> None:
        if self._active is None and self._events.empty():
            self._idle.set()
        else:
            self._idle.clear()

    async def _dispatch_loop(self) -> None:
        while True:
            event = await self._events.get()
            try:
                if event is _Event.PRESS:
                    await self._handle_press()
                elif event is _Event.RELEASE:
                    await self._handle_release()
                else:
                    await self._handle_cancel()
            except Exception:
                # WHY: the daemon must never die because one event misbehaved.
                logger.exception("dispatch_failed event=%s", event.value)
            finally:
                self._update_idle()

    async def _handle_press(self) -> None:
        # New press cancels the old session (spec section 5) and waits for its cleanup.
        await self._cancel_active()
        session = self.state_machine.begin()
        run = _Run(session=session, pressed_at=self._clock())
        self._active = run
        run.task = self._track(
            asyncio.create_task(self._run_session(run), name=f"dictate-session-{session}")
        )
        logger.info("session_started session=%s", session)

    async def _handle_release(self) -> None:
        run = self._active
        if run is None or not self.state_machine.is_current(run.session):
            return
        if self.state_machine.state is not DictationState.RECORDING:
            return
        held_ms = (self._clock() - run.pressed_at) * 1000
        if held_ms < self._config.hotkey.min_hold_ms:
            logger.info("session_ignored_short_tap session=%s held_ms=%d", run.session, held_ms)
            await self._cancel_active()
            return
        run.release.set()

    async def _handle_cancel(self) -> None:
        if self._active is not None:
            logger.info("session_cancel_requested session=%s", self._active.session)
        await self._cancel_active()

    async def _cancel_active(self) -> None:
        run = self._active
        if run is None or run.task is None:
            return
        self.state_machine.cancel(run.session)
        if not run.task.done():
            run.task.cancel()
        await asyncio.gather(run.task, return_exceptions=True)
        if self._active is run:
            self._active = None

    # ---------------------------------------------------------------- session task

    async def _run_session(self, run: _Run) -> None:
        session = run.session
        timings: dict[str, int] = {}
        try:
            await self._emit_status(DictationState.RECORDING)
            context = await self._get_context()
            await self._bounded(
                self._audio.start(session), self._config.timeouts.audio_s, "audio.start"
            )
            await self._wait_for_release(run)
            await asyncio.sleep(self._config.audio.post_roll_ms / 1000)
            recorded_at = self._clock()
            pcm = await self._bounded(
                self._audio.stop(session), self._config.timeouts.audio_s, "audio.stop"
            )
            if not pcm:
                logger.info("session_no_speech session=%s", session)  # silent abort, no STT call
                self._finish_quietly(session)
                return

            self._advance(session, DictationState.TRANSCRIBING)
            await self._emit_status(DictationState.TRANSCRIBING)
            transcript = await self._bounded(
                self._stt.transcribe(session, pcm), self._config.timeouts.stt_s, "stt"
            )
            timings["stt"] = self._ms_since(recorded_at)
            if not transcript.text.strip():
                logger.info("session_empty_transcript session=%s", session)
                self._finish_quietly(session)
                return

            self._advance(session, DictationState.CLEANING)
            await self._emit_status(DictationState.CLEANING)
            cleaning_started = self._clock()
            cleaned = await self._bounded(
                self._cleaner.clean(session, transcript.text, context),
                self._config.timeouts.cleanup_s,
                "cleanup",
            )
            timings["cleanup"] = self._ms_since(cleaning_started)
            if not cleaned.text.strip():
                self._finish_quietly(session)
                return

            # WHY: remember the text before injecting so "the user's text is never lost"
            # even if injection fails; `dictate last` can re-paste it.
            self._last_text = cleaned.text
            self._advance(session, DictationState.INJECTING)
            await self._emit_status(DictationState.INJECTING)
            inject_started = self._clock()
            result = await self._bounded(
                self._injector.inject(session, cleaned.text, context),
                self._config.timeouts.inject_s,
                "inject",
            )
            timings["inject"] = self._ms_since(inject_started)
            timings["release_to_text"] = self._ms_since(recorded_at)
            if result.ok:
                self._advance(session, DictationState.IDLE)
            else:
                await self._report_failure(
                    session,
                    "Text not inserted",
                    f"Your text is on the clipboard. Reason: {result.reason or 'unknown'}",
                )
        except asyncio.CancelledError:
            self.state_machine.cancel(session)
            raise
        except DictationError as exc:
            await self._report_failure(session, "Dictation error", str(exc), code=exc.code)
        except Exception as exc:
            logger.exception("session_crashed session=%s", session)
            await self._report_failure(
                session, "Dictation error", f"Unexpected error ({type(exc).__name__})"
            )
        finally:
            await self._finish_session(run, timings)

    async def _wait_for_release(self, run: _Run) -> None:
        try:
            await asyncio.wait_for(run.release.wait(), self._config.audio.max_duration_s)
        except TimeoutError:
            logger.info("session_max_duration session=%s", run.session)  # auto-stop, still process

    async def _get_context(self) -> AppContext:
        try:
            return await self._bounded(
                self._context.get_active_window(), self._config.timeouts.context_s, "context"
            )
        except DictationError:
            # Capability degrades gracefully: no window info means the default profile.
            logger.warning("context_unavailable")
            return UNKNOWN_CONTEXT

    def _finish_quietly(self, session: SessionId) -> None:
        self._advance(session, DictationState.IDLE)

    def _advance(self, session: SessionId, target: DictationState) -> None:
        # WHY: a False result means this session was replaced or cancelled. Stop right here
        # (defence in depth; normally task.cancel() has already stopped us) so a stale
        # session can never reach the injector.
        if not self.state_machine.advance(session, target):
            raise asyncio.CancelledError

    async def _report_failure(
        self, session: SessionId, title: str, body: str, code: str | None = None
    ) -> None:
        if not self.state_machine.fail(session):
            return  # stale session (already cancelled or replaced): nothing to tell the user
        logger.warning("session_failed session=%s code=%s", session, code or "UNKNOWN")
        await self._emit_status(DictationState.FAILED)
        await self._notify(title, body, urgency="critical")

    async def _finish_session(self, run: _Run, timings: dict[str, int]) -> None:
        """Always runs: release the mic, settle the state machine, report timings."""
        try:
            await asyncio.wait_for(self._audio.abort(), self._config.timeouts.audio_s)
        except Exception:
            logger.warning("audio_abort_failed session=%s", run.session, exc_info=True)
        self.state_machine.settle(run.session)
        if timings:
            self.last_timings = timings
            logger.info(
                "session_timings session=%s %s",
                run.session,
                " ".join(f"{k}_ms={v}" for k, v in timings.items()),
            )
        if self._active is run:
            self._active = None
        self._update_idle()
        await self._emit_status(DictationState.IDLE)

    # --------------------------------------------------------------------- helpers

    def _ms_since(self, start: float) -> int:
        return int((self._clock() - start) * 1000)

    @staticmethod
    async def _bounded(awaitable: Coroutine[Any, Any, T], timeout_s: float, name: str) -> T:
        try:
            return await asyncio.wait_for(awaitable, timeout_s)
        except TimeoutError as exc:
            raise ProviderTimeout(name, timeout_s) from exc

    async def _notify(self, title: str, body: str, urgency: str = "normal") -> None:
        try:
            await asyncio.wait_for(
                self._notifier.notify(title, body, urgency), self._config.timeouts.notify_s
            )
        except Exception:
            logger.warning("notify_failed", exc_info=True)

    async def _emit_status(self, state: DictationState) -> None:
        callback = self.on_status_change
        if callback is None:
            return
        try:
            await callback(state)
        except Exception:
            logger.warning("status_callback_failed", exc_info=True)
