"""X11 text injection: clipboard + paste keystroke, or synthetic typing as a fallback.

Safety rules (spec 6.5): re-verify the focused window right before injecting; never
lose the user's text; restore the clipboard only if it still holds our text.
"""

from __future__ import annotations

import asyncio
import logging
import shutil

from dictate.core.config import AppConfig
from dictate.core.errors import DictationError
from dictate.core.interfaces import AppContext, Capabilities, InjectResult
from dictate.core.session import SessionId

from ..subprocess_util import run_command

logger = logging.getLogger(__name__)

_CLIPBOARD = ["-selection", "clipboard"]
_SETTLE_S = 0.05  # WHY: give the X server a moment to publish the new clipboard owner


class X11TextInjector:
    def __init__(self, config: AppConfig) -> None:
        self._config = config
        self._timeout_s = config.injection.command_timeout_s

    async def inject(self, session: SessionId, text: str, target: AppContext) -> InjectResult:
        method = self._method_for(target)
        try:
            if not await self._focus_unchanged(target):
                await self._set_clipboard(text)
                return InjectResult(False, "clipboard_fallback", "focus changed before injection")
            if method == "type":
                return await self._type(text)
            return await self._paste(
                text, "ctrl+shift+v" if method == "paste_shift" else "ctrl+v", method
            )
        except DictationError as exc:
            return await self._fallback_to_clipboard(text, method, str(exc))

    def _method_for(self, target: AppContext) -> str:
        for pattern, method in self._config.injection.per_app_strategies.items():
            if pattern in target.app_name or pattern in target.window_class:
                return method
        return self._config.injection.default_method

    async def _focus_unchanged(self, target: AppContext) -> bool:
        """True if the window that was focused at hotkey time is still focused.

        If we never learned the window id (no context capability) we cannot verify, so we
        proceed: the core degrades gracefully instead of refusing to work.
        """
        if target.window_id is None:
            return True
        result = await run_command(["xdotool", "getactivewindow"], timeout_s=self._timeout_s)
        return result.ok and result.stdout.decode(errors="replace").strip() == target.window_id

    async def _paste(self, text: str, keys: str, method: str) -> InjectResult:
        backup = await self._read_clipboard()
        await self._set_clipboard(text)
        await asyncio.sleep(_SETTLE_S)
        sent = await run_command(
            ["xdotool", "key", "--clearmodifiers", keys], timeout_s=self._timeout_s
        )
        if not sent.ok:
            # Text stays on the clipboard so the user can paste it by hand.
            return InjectResult(False, method, f"xdotool key failed (exit {sent.returncode})")
        await asyncio.sleep(self._config.injection.clipboard_restore_delay_ms / 1000)
        await self._restore_clipboard(backup, ours=text)
        return InjectResult(True, method)

    async def _type(self, text: str) -> InjectResult:
        # WHY "--" and an argument list: no shell is involved, so the text needs no escaping,
        # and a transcript starting with "-" is not mistaken for an option.
        typed = await run_command(
            ["xdotool", "type", "--clearmodifiers", "--delay", "10", "--", text],
            timeout_s=max(self._timeout_s, len(text) * 0.05),
        )
        if typed.ok:
            return InjectResult(True, "type")
        return await self._fallback_to_clipboard(
            text, "type", f"xdotool type failed (exit {typed.returncode})"
        )

    async def _fallback_to_clipboard(self, text: str, method: str, reason: str) -> InjectResult:
        try:
            await self._set_clipboard(text)
        except DictationError:
            logger.error("clipboard_fallback_failed")
            return InjectResult(False, method, f"{reason}; clipboard also unavailable")
        return InjectResult(False, method, reason)

    async def _read_clipboard(self) -> str | None:
        """Current text clipboard, or None if empty or not text (images cannot be restored)."""
        try:
            result = await run_command(["xclip", "-o", *_CLIPBOARD], timeout_s=self._timeout_s)
        except DictationError:
            return None
        return result.stdout.decode(errors="replace") if result.ok else None

    async def _set_clipboard(self, text: str) -> None:
        # WHY: xclip offers no "sensitive" hint; documented limitation in README.
        result = await run_command(
            ["xclip", "-i", *_CLIPBOARD],
            timeout_s=self._timeout_s,
            stdin=text.encode(),
            capture=False,
        )
        if not result.ok:
            raise DictationError(f"xclip failed (exit {result.returncode})", "CLIPBOARD_ERROR")

    async def _restore_clipboard(self, backup: str | None, ours: str) -> None:
        """Put the old clipboard back, but only if nobody copied something since."""
        if backup is None:
            return
        if await self._read_clipboard() != ours:
            return  # the user copied something new in the meantime: leave it alone
        try:
            await self._set_clipboard(backup)
        except DictationError:
            logger.warning("clipboard_restore_failed")

    def capabilities(self) -> Capabilities:
        flags = {"paste", "paste_shift", "type", "clipboard_restore", "verify_focus"}
        flags.update(f"has_{tool}" for tool in ("xdotool", "xclip") if shutil.which(tool))
        return Capabilities("x11-injector", frozenset(flags))
