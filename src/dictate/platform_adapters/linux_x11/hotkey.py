"""X11 global push-to-talk hotkey using evdev (the Linux input subsystem).

Input-permission rules (spec section 4): this module is the only code that reads
keyboards. It compares key codes and nothing else. It never stores or logs which keys
were pressed, and it does not grab the device, so every key still reaches the focused
application normally.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from dictate.core.config import AppConfig
from dictate.core.errors import HotkeyError
from dictate.core.interfaces import Capabilities, PressCallback

logger = logging.getLogger(__name__)

_KEY_RELEASE, _KEY_PRESS = 0, 1  # value 2 is auto-repeat, which we ignore


class X11HotkeyListener:
    def __init__(self, config: AppConfig) -> None:
        self._config = config
        self._tasks: set[asyncio.Task[None]] = set()

    async def start(
        self, on_press: PressCallback, on_release: PressCallback, on_cancel: PressCallback
    ) -> None:
        if self._tasks:
            return
        try:
            import evdev
        except ImportError as exc:
            raise HotkeyError("evdev is not installed (pip install 'dictate[x11]')") from exc

        codes = evdev.ecodes.ecodes
        talk, cancel = codes.get(self._config.hotkey.key), codes.get(self._config.hotkey.cancel_key)
        if talk is None or cancel is None:
            raise HotkeyError(
                "unknown key name in config: "
                f"{self._config.hotkey.key} / {self._config.hotkey.cancel_key}"
            )

        devices = _open_keyboards(evdev, talk)
        for device in devices:
            task = asyncio.create_task(
                self._read(device, evdev, talk, cancel, on_press, on_release, on_cancel),
                name=f"dictate-hotkey-{device.path}",
            )
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

    async def stop(self) -> None:
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    @staticmethod
    async def _read(
        device: Any,
        evdev: Any,
        talk: int,
        cancel: int,
        on_press: PressCallback,
        on_release: PressCallback,
        on_cancel: PressCallback,
    ) -> None:
        try:
            async for event in device.async_read_loop():
                if event.type != evdev.ecodes.EV_KEY:
                    continue
                if event.code == talk and event.value == _KEY_PRESS:
                    on_press()
                elif event.code == talk and event.value == _KEY_RELEASE:
                    on_release()
                elif event.code == cancel and event.value == _KEY_PRESS:
                    on_cancel()
        except OSError:
            # Keyboard unplugged. Other devices keep working; never log key data.
            logger.warning("keyboard_device_lost device=%s", device.path)
        finally:
            device.close()

    def capabilities(self) -> Capabilities:
        flags = {"hold_to_talk", "global_hotkey", "cancel_key"}
        try:
            import evdev

            flags.add("has_evdev")
            if _open_keyboards(
                evdev, evdev.ecodes.ecodes.get(self._config.hotkey.key, 0), probe=True
            ):
                flags.add("has_permission")
        except (ImportError, HotkeyError):
            pass
        return Capabilities("x11-evdev-hotkey", frozenset(flags))


def _open_keyboards(evdev: Any, key_code: int, probe: bool = False) -> list[Any]:
    """Open every input device that has our hotkey. Raises HotkeyError if none is usable."""
    candidates: list[Any] = []
    denied = False
    for path in evdev.list_devices():
        try:
            device = evdev.InputDevice(path)
        except PermissionError:
            denied = True
            continue
        except OSError:
            continue
        keys = device.capabilities().get(evdev.ecodes.EV_KEY, [])
        if key_code in keys:
            candidates.append(device)
        else:
            device.close()
    if probe:
        for device in candidates:
            device.close()
    if not candidates:
        if denied:
            raise HotkeyError(
                "permission denied reading /dev/input. Add yourself to the 'input' group: "
                "sudo usermod -aG input $USER, then log out and back in"
            )
        raise HotkeyError("no keyboard with the configured hotkey was found")
    return candidates
