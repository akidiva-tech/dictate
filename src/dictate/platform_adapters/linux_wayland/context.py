"""Wayland active-window provider (placeholder until M9: default style profile)."""

from __future__ import annotations

from dictate.core.config import AppConfig
from dictate.core.interfaces import AppContext, Capabilities


class WaylandContextProvider:
    def __init__(self, config: AppConfig) -> None:
        self._config = config

    async def get_active_window(self) -> AppContext:
        return AppContext(app_name="unknown", window_class="unknown")

    def capabilities(self) -> Capabilities:
        return Capabilities("wayland-context", frozenset())
