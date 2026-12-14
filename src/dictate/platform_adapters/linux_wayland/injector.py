"""Wayland text injector (placeholder until M9)."""

from __future__ import annotations

from dictate.core.config import AppConfig
from dictate.core.interfaces import AppContext, Capabilities, InjectResult
from dictate.core.session import SessionId


class WaylandTextInjector:
    def __init__(self, config: AppConfig) -> None:
        self._config = config

    async def inject(self, session: SessionId, text: str, target: AppContext) -> InjectResult:
        return InjectResult(
            ok=False, method="none", reason="Wayland injection not implemented (M9)"
        )

    def capabilities(self) -> Capabilities:
        return Capabilities("wayland-injector", frozenset())
