"""Wayland hotkey listener (placeholder until M9)."""

from __future__ import annotations

from dictate.core.config import AppConfig
from dictate.core.errors import HotkeyError
from dictate.core.interfaces import Capabilities, PressCallback


class WaylandHotkeyListener:
    def __init__(self, config: AppConfig) -> None:
        self._config = config

    async def start(
        self, on_press: PressCallback, on_release: PressCallback, on_cancel: PressCallback
    ) -> None:
        raise HotkeyError("Wayland support is not implemented yet (planned for milestone M9)")

    async def stop(self) -> None:
        return None

    def capabilities(self) -> Capabilities:
        return Capabilities("wayland-hotkey", frozenset())
