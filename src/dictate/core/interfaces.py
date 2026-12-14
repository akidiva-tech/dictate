"""Core interfaces (Protocols) for providers and the platform abstraction layer.

The core only ever talks to these Protocols. Concrete adapters live in
``platform_adapters`` and are wired together at startup by the CLI.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from typing import Protocol

from .session import SessionId


@dataclass(frozen=True, slots=True)
class Capabilities:
    """Capability flags reported by adapters and providers."""

    name: str
    flags: frozenset[str]

    def has(self, flag: str) -> bool:
        return flag in self.flags


@dataclass(frozen=True, slots=True)
class AppContext:
    """The window that had focus when the hotkey was pressed."""

    app_name: str
    window_class: str
    window_title: str | None = None  # WHY: redact before any remote call
    window_id: str | None = None  # WHY: lets the injector re-verify focus


@dataclass(frozen=True, slots=True)
class TranscriptResult:
    text: str
    language: str
    audio_ms: int
    latency_ms: int
    engine_id: str


@dataclass(frozen=True, slots=True)
class CleanResult:
    text: str
    stages_applied: tuple[str, ...]
    used_llm: bool
    fell_back_to_raw: bool


@dataclass(frozen=True, slots=True)
class InjectResult:
    ok: bool
    method: str
    reason: str | None = None


class STTProvider(Protocol):
    async def transcribe(
        self,
        session: SessionId,
        audio_pcm: bytes,
        hints: list[str] | None = None,
    ) -> TranscriptResult: ...

    # Streaming-ready from day one; the local implementation may buffer.
    def transcribe_stream(
        self,
        session: SessionId,
        chunks: AsyncIterator[bytes],
    ) -> AsyncIterator[str]: ...

    async def health(self) -> bool: ...

    def capabilities(self) -> Capabilities: ...


class RewriteProvider(Protocol):
    async def rewrite(self, session: SessionId, text: str, context: AppContext) -> str: ...

    async def health(self) -> bool: ...

    def capabilities(self) -> Capabilities: ...


class Cleaner(Protocol):
    """Turns a raw transcript into text ready to insert (rules, optional LLM, validator)."""

    async def clean(self, session: SessionId, text: str, context: AppContext) -> CleanResult: ...


class TextInjector(Protocol):
    async def inject(self, session: SessionId, text: str, target: AppContext) -> InjectResult: ...

    def capabilities(self) -> Capabilities: ...


PressCallback = Callable[[], None]


class HotkeyListener(Protocol):
    """Reports push-to-talk press/release and the cancel key.

    Callbacks are plain synchronous functions that must return immediately;
    they are always invoked on the event loop thread.
    """

    async def start(
        self,
        on_press: PressCallback,
        on_release: PressCallback,
        on_cancel: PressCallback,
    ) -> None: ...

    async def stop(self) -> None: ...

    def capabilities(self) -> Capabilities: ...


class ContextProvider(Protocol):
    async def get_active_window(self) -> AppContext: ...

    def capabilities(self) -> Capabilities: ...


class AudioSource(Protocol):
    """Records one utterance at a time."""

    async def start(self, session: SessionId) -> None:
        """Begin capturing (returns as soon as the microphone is recording)."""
        ...

    async def stop(self, session: SessionId) -> bytes:
        """Stop and return trimmed 16 kHz mono PCM. Empty bytes means no speech."""
        ...

    async def abort(self) -> None:
        """Discard the current recording. Must be safe to call at any time, repeatedly."""
        ...

    async def close(self) -> None:
        """Release the microphone for good (daemon shutdown)."""
        ...

    def capabilities(self) -> Capabilities: ...


class Notifier(Protocol):
    async def notify(self, title: str, body: str, urgency: str = "normal") -> None: ...

    def capabilities(self) -> Capabilities: ...


class ServiceInstaller(Protocol):
    def install(self) -> bool: ...

    def uninstall(self) -> bool: ...

    def is_installed(self) -> bool: ...

    def capabilities(self) -> Capabilities: ...
