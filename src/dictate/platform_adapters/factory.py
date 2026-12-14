"""Capability-based adapter selection.

The session type (X11 or Wayland) is detected once; each ``create_*`` function then picks
the matching adapter family from a table. Adding macOS or Windows means adding a table
entry, never editing the core.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from dictate.core.config import AppConfig
from dictate.core.errors import ProviderUnavailable
from dictate.core.interfaces import (
    AudioSource,
    Capabilities,
    ContextProvider,
    HotkeyListener,
    Notifier,
    ServiceInstaller,
    TextInjector,
)


@dataclass(frozen=True)
class Platform:
    os_name: str  # "linux", "darwin", "win32", ...
    session_type: str  # "x11", "wayland", "unknown"

    @property
    def key(self) -> str:
        return f"{self.os_name}-{self.session_type}"


def detect_platform(env: Mapping[str, str] | None = None, os_name: str | None = None) -> Platform:
    environ = os.environ if env is None else env
    name = os_name or ("linux" if sys.platform.startswith("linux") else sys.platform)
    session = environ.get("XDG_SESSION_TYPE", "").lower()
    if session not in {"x11", "wayland"}:
        # WHY fall back to display variables: XDG_SESSION_TYPE is "tty" or unset in some setups.
        if environ.get("WAYLAND_DISPLAY"):
            session = "wayland"
        elif environ.get("DISPLAY"):
            session = "x11"
        else:
            session = "unknown"
    return Platform(name, session)


def _x11_hotkey(config: AppConfig) -> HotkeyListener:
    from .linux_x11.hotkey import X11HotkeyListener

    return X11HotkeyListener(config)


def _x11_context(config: AppConfig) -> ContextProvider:
    from .linux_x11.context import X11ContextProvider

    return X11ContextProvider(config)


def _x11_injector(config: AppConfig) -> TextInjector:
    from .linux_x11.injector import X11TextInjector

    return X11TextInjector(config)


def _wayland_hotkey(config: AppConfig) -> HotkeyListener:
    from .linux_wayland.hotkey import WaylandHotkeyListener

    return WaylandHotkeyListener(config)


def _wayland_context(config: AppConfig) -> ContextProvider:
    from .linux_wayland.context import WaylandContextProvider

    return WaylandContextProvider(config)


def _wayland_injector(config: AppConfig) -> TextInjector:
    from .linux_wayland.injector import WaylandTextInjector

    return WaylandTextInjector(config)


Builder = Callable[[AppConfig], Any]
_HOTKEY: dict[str, Builder] = {"linux-x11": _x11_hotkey, "linux-wayland": _wayland_hotkey}
_CONTEXT: dict[str, Builder] = {"linux-x11": _x11_context, "linux-wayland": _wayland_context}
_INJECTOR: dict[str, Builder] = {"linux-x11": _x11_injector, "linux-wayland": _wayland_injector}


def _select(table: dict[str, Builder], what: str, platform: Platform) -> Builder:
    # WHY "unknown" sessions use the X11 family: it is the only fully working one today,
    # and its capability checks report any missing tool through `dictate doctor`.
    key = (
        "linux-x11"
        if platform.os_name == "linux" and platform.session_type == "unknown"
        else platform.key
    )
    try:
        return table[key]
    except KeyError:
        raise ProviderUnavailable(what, f"no adapter for platform {platform.key}") from None


def create_hotkey_listener(config: AppConfig, platform: Platform | None = None) -> HotkeyListener:
    result: HotkeyListener = _select(_HOTKEY, "hotkey", platform or detect_platform())(config)
    return result


def create_context_provider(config: AppConfig, platform: Platform | None = None) -> ContextProvider:
    result: ContextProvider = _select(_CONTEXT, "context", platform or detect_platform())(config)
    return result


def create_text_injector(config: AppConfig, platform: Platform | None = None) -> TextInjector:
    result: TextInjector = _select(_INJECTOR, "injector", platform or detect_platform())(config)
    return result


def create_audio_source(config: AppConfig) -> AudioSource:
    # Audio capture is OS-independent here (PortAudio), so there is a single implementation.
    from .audio import SoundDeviceAudioSource

    return SoundDeviceAudioSource(config.audio)


def create_notifier(config: AppConfig, platform: Platform | None = None) -> Notifier:
    if (platform or detect_platform()).os_name != "linux":
        raise ProviderUnavailable("notifier", "only Linux is implemented")
    from .linux_notifier import LinuxNotifier

    return LinuxNotifier(config)


def create_service_installer(
    config: AppConfig, platform: Platform | None = None
) -> ServiceInstaller:
    if (platform or detect_platform()).os_name != "linux":
        raise ProviderUnavailable("service", "only Linux is implemented")
    from .linux_service import LinuxServiceInstaller

    return LinuxServiceInstaller(config)


def get_adapter_capabilities(
    config: AppConfig, platform: Platform | None = None
) -> dict[str, Capabilities]:
    """Capabilities of every adapter for `dictate doctor`. Never raises for a missing adapter."""
    chosen = platform or detect_platform()
    report: dict[str, Capabilities] = {}
    builders: dict[str, Callable[[], Any]] = {
        "hotkey": lambda: create_hotkey_listener(config, chosen),
        "context": lambda: create_context_provider(config, chosen),
        "injector": lambda: create_text_injector(config, chosen),
        "audio": lambda: create_audio_source(config),
        "notifier": lambda: create_notifier(config, chosen),
        "service": lambda: create_service_installer(config, chosen),
    }
    for name, build in builders.items():
        try:
            report[name] = build().capabilities()
        except ProviderUnavailable as exc:
            report[name] = Capabilities(f"unavailable: {exc.reason}", frozenset())
    return report
