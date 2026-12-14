from __future__ import annotations

import pytest

from dictate.core.config import AppConfig
from dictate.core.errors import ProviderTimeout, ProviderUnavailable
from dictate.platform_adapters import factory
from dictate.platform_adapters.subprocess_util import run_command


async def test_run_command_captures_output_and_exit_code() -> None:
    result = await run_command(["sh", "-c", "echo hi; exit 3"], timeout_s=2)
    assert result.stdout.strip() == b"hi"
    assert result.returncode == 3
    assert not result.ok


async def test_run_command_times_out_and_kills_the_process() -> None:
    with pytest.raises(ProviderTimeout):
        await run_command(["sleep", "10"], timeout_s=0.1)


async def test_run_command_missing_program_is_a_typed_error() -> None:
    with pytest.raises(ProviderUnavailable):
        await run_command(["definitely-not-a-real-program"], timeout_s=1)


async def test_run_command_passes_stdin() -> None:
    result = await run_command(["cat"], timeout_s=2, stdin=b"abc")
    assert result.stdout == b"abc"


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        ({"XDG_SESSION_TYPE": "x11"}, "x11"),
        ({"XDG_SESSION_TYPE": "Wayland"}, "wayland"),
        ({"XDG_SESSION_TYPE": "tty", "WAYLAND_DISPLAY": "wayland-0"}, "wayland"),
        ({"DISPLAY": ":0"}, "x11"),
        ({}, "unknown"),
    ],
)
def test_detect_session_type(env: dict[str, str], expected: str) -> None:
    assert factory.detect_platform(env, "linux").session_type == expected


def test_factory_selects_adapters_by_session_type() -> None:
    config = AppConfig()
    x11 = factory.Platform("linux", "x11")
    wayland = factory.Platform("linux", "wayland")
    assert factory.create_text_injector(config, x11).capabilities().name == "x11-injector"
    assert factory.create_text_injector(config, wayland).capabilities().name == "wayland-injector"


def test_unsupported_os_is_a_typed_error_not_a_crash() -> None:
    with pytest.raises(ProviderUnavailable):
        factory.create_text_injector(AppConfig(), factory.Platform("darwin", "aqua"))


def test_capability_report_never_raises_even_on_unsupported_os() -> None:
    report = factory.get_adapter_capabilities(AppConfig(), factory.Platform("darwin", "aqua"))
    assert report["injector"].flags == frozenset()
    assert report["injector"].name.startswith("unavailable")
