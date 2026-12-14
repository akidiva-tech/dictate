"""X11 active-window context via xdotool and xprop."""

from __future__ import annotations

import logging
import re
import shutil
from pathlib import Path

from dictate.core.config import AppConfig
from dictate.core.errors import DictationError
from dictate.core.interfaces import AppContext, Capabilities

from ..subprocess_util import run_command

logger = logging.getLogger(__name__)

UNKNOWN = AppContext(app_name="unknown", window_class="unknown")
_QUOTED = re.compile(r'"((?:[^"\\]|\\.)*)"')


class X11ContextProvider:
    def __init__(self, config: AppConfig) -> None:
        self._timeout_s = config.timeouts.context_s

    async def get_active_window(self) -> AppContext:
        """Return the focused window, or an "unknown" context if it cannot be read.

        WHY never raise: no window info is a normal condition; the core then uses the
        default style profile and default injection method.
        """
        try:
            found = await run_command(["xdotool", "getactivewindow"], timeout_s=self._timeout_s)
            window_id = found.stdout.decode(errors="replace").strip()
            if not found.ok or not window_id:
                return UNKNOWN
            props = await run_command(
                ["xprop", "-id", window_id, "WM_CLASS", "_NET_WM_NAME", "WM_NAME", "_NET_WM_PID"],
                timeout_s=self._timeout_s,
            )
            if not props.ok:
                return AppContext("unknown", "unknown", window_id=window_id)
            return parse_xprop(props.stdout.decode(errors="replace"), window_id)
        except DictationError:
            logger.info("x11_context_unavailable")
            return UNKNOWN

    def capabilities(self) -> Capabilities:
        flags = {"get_window_class", "get_app_name", "get_window_title", "get_window_id"}
        flags.update(f"has_{tool}" for tool in ("xdotool", "xprop") if shutil.which(tool))
        return Capabilities("x11-context", frozenset(flags))


def parse_xprop(output: str, window_id: str) -> AppContext:
    """Parse ``xprop`` output. Pure function so it can be unit-tested without X11."""
    window_class = "unknown"
    title: str | None = None
    pid: int | None = None
    for line in output.splitlines():
        name, _, value = line.partition("=")
        name = name.split("(")[0].strip()
        if name == "WM_CLASS":
            quoted = _QUOTED.findall(value)
            if quoted:
                window_class = quoted[-1].lower()  # "instance", "Class": the class is last
        elif name in ("_NET_WM_NAME", "WM_NAME") and title is None:
            quoted = _QUOTED.findall(value)
            if quoted:
                title = quoted[0]
        elif name == "_NET_WM_PID":
            try:
                pid = int(value.strip())
            except ValueError:
                pid = None
    app_name = _process_name(pid) or window_class
    return AppContext(
        app_name=app_name.lower(),
        window_class=window_class,
        window_title=title,
        window_id=window_id,
    )


def _process_name(pid: int | None) -> str | None:
    if pid is None:
        return None
    try:
        return Path(f"/proc/{pid}/comm").read_text().strip() or None
    except OSError:
        return None
