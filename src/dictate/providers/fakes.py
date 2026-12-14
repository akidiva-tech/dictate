"""Fake providers and adapters for tests and the ``dictate run --simulate`` demo.

WHY these live in ``src``: M1 requires a simulated session that runs end to end, and
the CLI uses the same fakes. No fake imports anything from ``platform_adapters``.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

from dictate.core.constants import pcm_duration_ms
from dictate.core.interfaces import (
    AppContext,
    Capabilities,
    CleanResult,
    InjectResult,
    PressCallback,
    TranscriptResult,
)
from dictate.core.session import SessionId


class FakeSTT:
    def __init__(self, transcript: str = "hello world", latency_ms: int = 10) -> None:
        self.transcript = transcript
        self.latency_ms = latency_ms
        self.error: Exception | None = None
        self.calls = 0

    async def transcribe(
        self, session: SessionId, audio_pcm: bytes, hints: list[str] | None = None
    ) -> TranscriptResult:
        self.calls += 1
        transcript = self.transcript  # WHY: captured at call time, like a real engine
        await asyncio.sleep(self.latency_ms / 1000)
        if self.error is not None:
            raise self.error
        return TranscriptResult(
            text=transcript,
            language="en",
            audio_ms=pcm_duration_ms(audio_pcm),
            latency_ms=self.latency_ms,
            engine_id="fake-stt",
        )

    async def transcribe_stream(
        self, session: SessionId, chunks: AsyncIterator[bytes]
    ) -> AsyncIterator[str]:
        async for _ in chunks:
            pass
        yield self.transcript

    async def health(self) -> bool:
        return self.error is None

    def capabilities(self) -> Capabilities:
        return Capabilities("fake-stt", frozenset({"transcribe", "stream"}))


class FakeRewrite:
    def __init__(self, prefix: str = "") -> None:
        self.prefix = prefix
        self.error: Exception | None = None

    async def rewrite(self, session: SessionId, text: str, context: AppContext) -> str:
        if self.error is not None:
            raise self.error
        return f"{self.prefix}{text}"

    async def health(self) -> bool:
        return self.error is None

    def capabilities(self) -> Capabilities:
        return Capabilities("fake-rewrite", frozenset({"rewrite"}))


@dataclass
class FakeInjector:
    injections: list[tuple[SessionId, str, AppContext]] = field(default_factory=list)
    delay_s: float = 0.0
    error: Exception | None = None
    result: InjectResult = field(default_factory=lambda: InjectResult(ok=True, method="fake-paste"))

    async def inject(self, session: SessionId, text: str, target: AppContext) -> InjectResult:
        if self.delay_s:
            await asyncio.sleep(self.delay_s)
        if self.error is not None:
            raise self.error
        if self.result.ok:
            self.injections.append((session, text, target))
        return self.result

    def get_last_text(self) -> str | None:
        return self.injections[-1][1] if self.injections else None

    def capabilities(self) -> Capabilities:
        return Capabilities("fake-injector", frozenset({"inject"}))


class FakeCleaner:
    """Returns the transcript unchanged (the real rules live in the pipeline package)."""

    async def clean(self, session: SessionId, text: str, context: AppContext) -> CleanResult:
        return CleanResult(text=text, stages_applied=(), used_llm=False, fell_back_to_raw=False)


class FakeAudio:
    """Pretends to record. ``stop`` returns ``pcm`` (empty means silence)."""

    def __init__(self, pcm: bytes = b"\x01\x00" * 16_000) -> None:
        self.pcm = pcm
        self.recording = False
        self.start_calls = 0
        self.abort_calls = 0
        self.closed = False

    async def start(self, session: SessionId) -> None:
        self.start_calls += 1
        self.recording = True

    async def stop(self, session: SessionId) -> bytes:
        self.recording = False
        return self.pcm

    async def abort(self) -> None:
        self.abort_calls += 1
        self.recording = False

    async def close(self) -> None:
        self.closed = True
        self.recording = False

    def capabilities(self) -> Capabilities:
        return Capabilities("fake-audio", frozenset({"capture"}))


class FakeContext:
    def __init__(self, context: AppContext | None = None) -> None:
        self.context = context or AppContext(app_name="fake-app", window_class="fake-class")

    async def get_active_window(self) -> AppContext:
        return self.context

    def capabilities(self) -> Capabilities:
        return Capabilities("fake-context", frozenset({"get_window_class"}))


class FakeNotifier:
    def __init__(self) -> None:
        self.messages: list[tuple[str, str, str]] = []

    async def notify(self, title: str, body: str, urgency: str = "normal") -> None:
        self.messages.append((title, body, urgency))

    def capabilities(self) -> Capabilities:
        return Capabilities("fake-notifier", frozenset({"notify"}))


class FakeHotkey:
    """Lets tests (or the simulate command) press keys by calling methods."""

    def __init__(self) -> None:
        self._on_press: PressCallback | None = None
        self._on_release: PressCallback | None = None
        self._on_cancel: PressCallback | None = None
        self.started = False

    async def start(
        self, on_press: PressCallback, on_release: PressCallback, on_cancel: PressCallback
    ) -> None:
        self._on_press, self._on_release, self._on_cancel = on_press, on_release, on_cancel
        self.started = True

    async def stop(self) -> None:
        self.started = False

    def press(self) -> None:
        assert self._on_press is not None
        self._on_press()

    def release(self) -> None:
        assert self._on_release is not None
        self._on_release()

    def esc(self) -> None:
        assert self._on_cancel is not None
        self._on_cancel()

    def capabilities(self) -> Capabilities:
        return Capabilities("fake-hotkey", frozenset({"hold_to_talk"}))
