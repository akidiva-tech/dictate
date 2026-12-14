"""X11 adapter logic tested with a fake X server (no display, no xdotool required)."""

from __future__ import annotations

from collections.abc import Sequence

import pytest

from dictate.core.config import AppConfig
from dictate.core.interfaces import AppContext
from dictate.core.session import SessionId
from dictate.platform_adapters.linux_x11 import injector as injector_module
from dictate.platform_adapters.linux_x11.context import parse_xprop
from dictate.platform_adapters.linux_x11.injector import X11TextInjector
from dictate.platform_adapters.subprocess_util import CommandResult

XPROP = """WM_CLASS(STRING) = "gnome-terminal-server", "Gnome-terminal"
_NET_WM_NAME(UTF8_STRING) = "me@host: ~/src"
WM_NAME(STRING) = "old title"
_NET_WM_PID(CARDINAL) = 999999999
"""


def test_parse_xprop() -> None:
    ctx = parse_xprop(XPROP, "0x123")
    assert ctx.window_class == "gnome-terminal"
    assert ctx.window_title == "me@host: ~/src"
    assert ctx.window_id == "0x123"
    assert ctx.app_name == "gnome-terminal"  # pid does not exist, so it falls back to the class


def test_parse_xprop_with_nothing_useful() -> None:
    ctx = parse_xprop("WM_CLASS:  not found.\n", "0x1")
    assert ctx.window_class == "unknown"
    assert ctx.window_title is None


class FakeX:
    """Pretends to be xdotool + xclip and records every call."""

    def __init__(self, active: str = "0x1") -> None:
        self.clipboard: str | None = "user's old clipboard"
        self.active = active
        self.keys: list[str] = []
        self.typed: list[str] = []
        self.fail_keys = False
        self.user_copies_during_paste: str | None = None

    async def __call__(
        self,
        args: Sequence[str],
        *,
        timeout_s: float,
        stdin: bytes | None = None,
        capture: bool = True,
    ) -> CommandResult:
        assert timeout_s > 0  # the spec requires a timeout on every shell-out
        program, rest = args[0], list(args[1:])
        if program == "xdotool" and rest[0] == "getactivewindow":
            return CommandResult(0, self.active.encode(), b"")
        if program == "xdotool" and rest[0] == "key":
            self.keys.append(rest[-1])
            if self.user_copies_during_paste is not None:
                self.clipboard = self.user_copies_during_paste
            return CommandResult(1 if self.fail_keys else 0, b"", b"")
        if program == "xdotool" and rest[0] == "type":
            self.typed.append(rest[-1])
            return CommandResult(0, b"", b"")
        if program == "xclip" and "-o" in rest:
            if self.clipboard is None:
                return CommandResult(1, b"", b"no target")
            return CommandResult(0, self.clipboard.encode(), b"")
        if program == "xclip" and "-i" in rest:
            assert stdin is not None
            self.clipboard = stdin.decode()
            return CommandResult(0, b"", b"")
        raise AssertionError(f"unexpected command {args}")


@pytest.fixture
def x(monkeypatch: pytest.MonkeyPatch) -> FakeX:
    fake = FakeX()
    monkeypatch.setattr(injector_module, "run_command", fake)
    return fake


def make_injector() -> X11TextInjector:
    config = AppConfig()
    config.injection.clipboard_restore_delay_ms = 50
    return X11TextInjector(config)


def target(app: str = "firefox", window_id: str | None = "0x1") -> AppContext:
    return AppContext(app_name=app, window_class=app, window_id=window_id)


async def test_paste_restores_the_users_clipboard(x: FakeX) -> None:
    result = await make_injector().inject(SessionId.new(), "dictated text", target())
    assert result.ok and result.method == "paste"
    assert x.keys == ["ctrl+v"]
    assert x.clipboard == "user's old clipboard"


async def test_terminals_use_ctrl_shift_v(x: FakeX) -> None:
    result = await make_injector().inject(SessionId.new(), "ls -la", target("gnome-terminal"))
    assert result.ok and result.method == "paste_shift"
    assert x.keys == ["ctrl+shift+v"]


async def test_clipboard_not_restored_if_user_copied_something_new(x: FakeX) -> None:
    x.user_copies_during_paste = "something the user just copied"
    await make_injector().inject(SessionId.new(), "dictated text", target())
    assert x.clipboard == "something the user just copied"


async def test_focus_change_puts_text_on_clipboard_and_does_not_paste(x: FakeX) -> None:
    x.active = "0x999"  # user switched windows
    result = await make_injector().inject(SessionId.new(), "dictated text", target(window_id="0x1"))
    assert not result.ok
    assert "focus" in (result.reason or "")
    assert x.keys == []
    assert x.clipboard == "dictated text"


async def test_unknown_window_id_degrades_gracefully(x: FakeX) -> None:
    result = await make_injector().inject(SessionId.new(), "text", target(window_id=None))
    assert result.ok


async def test_paste_failure_keeps_text_on_clipboard(x: FakeX) -> None:
    x.fail_keys = True
    result = await make_injector().inject(SessionId.new(), "dictated text", target())
    assert not result.ok
    assert x.clipboard == "dictated text"  # the user's text is never lost


async def test_typing_passes_text_as_an_argument_not_through_a_shell(x: FakeX) -> None:
    injector = make_injector()
    injector._config.injection.per_app_strategies["weirdapp"] = "type"
    nasty = 'it\'s $(rm -rf ~) --delay; "quoted"'
    result = await injector.inject(SessionId.new(), nasty, target("weirdapp"))
    assert result.ok
    assert x.typed == [nasty]  # exactly as spoken, no escaping applied
