"""Typed exception hierarchy for the dictation app.

WHY: every error carries a stable ``code`` so logs, notifications and telemetry
can refer to it without ever including user content (transcripts, audio).
"""

from __future__ import annotations


class DictationError(Exception):
    """Base exception for all dictation errors."""

    def __init__(self, message: str, code: str = "DICTATION_ERROR") -> None:
        super().__init__(message)
        self.code = code


class ProviderTimeout(DictationError):
    """A provider (STT, LLM, adapter) timed out."""

    def __init__(self, provider: str, timeout_s: float) -> None:
        super().__init__(f"{provider} timed out after {timeout_s:g}s", "PROVIDER_TIMEOUT")
        self.provider = provider
        self.timeout_s = timeout_s


class ProviderUnavailable(DictationError):
    """A provider is not available (not installed, not running, ...)."""

    def __init__(self, provider: str, reason: str) -> None:
        super().__init__(f"{provider} unavailable: {reason}", "PROVIDER_UNAVAILABLE")
        self.provider = provider
        self.reason = reason


class BadAudio(DictationError):
    """Audio capture failed or produced invalid data."""

    def __init__(self, reason: str) -> None:
        super().__init__(f"Bad audio: {reason}", "BAD_AUDIO")
        self.reason = reason


class InjectionError(DictationError):
    """Text injection failed."""

    def __init__(self, method: str, reason: str) -> None:
        super().__init__(f"Injection via {method} failed: {reason}", "INJECTION_ERROR")
        self.method = method
        self.reason = reason


class ConfigError(DictationError):
    """Configuration is invalid."""

    def __init__(self, message: str) -> None:
        super().__init__(message, "CONFIG_ERROR")


class HotkeyError(DictationError):
    """Global hotkey registration or listening failed."""

    def __init__(self, reason: str) -> None:
        super().__init__(f"Hotkey error: {reason}", "HOTKEY_ERROR")
        self.reason = reason


class InvalidTransition(DictationError):
    """The state machine was asked to make a transition that is not allowed."""

    def __init__(self, source: str, target: str) -> None:
        super().__init__(f"Invalid transition {source} -> {target}", "INVALID_TRANSITION")
