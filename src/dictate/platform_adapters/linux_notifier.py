"""Linux desktop notifications through notify-send."""

from __future__ import annotations

import logging
import shutil

from dictate.core.config import AppConfig
from dictate.core.errors import DictationError
from dictate.core.interfaces import Capabilities

from .subprocess_util import run_command

logger = logging.getLogger(__name__)
_URGENCIES = frozenset({"low", "normal", "critical"})


class LinuxNotifier:
    def __init__(self, config: AppConfig) -> None:
        self._timeout_s = config.timeouts.notify_s

    async def notify(self, title: str, body: str, urgency: str = "normal") -> None:
        """Best effort: a missing notification daemon must never break dictation."""
        level = urgency if urgency in _URGENCIES else "normal"
        try:
            await run_command(
                ["notify-send", "-u", level, "-a", "Dictate", "--", title, body],
                timeout_s=self._timeout_s,
            )
        except DictationError:
            logger.warning("notification_failed")

    def capabilities(self) -> Capabilities:
        flags = {"notify"}
        if shutil.which("notify-send"):
            flags.add("has_notify_send")
        return Capabilities("linux-notifier", frozenset(flags))
