"""Shared contract suites: every implementation of an interface must pass the same tests."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from dictate.core.config import AppConfig
from dictate.core.interfaces import AppContext, Capabilities
from dictate.core.session import SessionId
from dictate.platform_adapters.linux_notifier import LinuxNotifier
from dictate.platform_adapters.linux_wayland.context import WaylandContextProvider
from dictate.platform_adapters.linux_wayland.injector import WaylandTextInjector
from dictate.providers.fakes import (
    FakeAudio,
    FakeContext,
    FakeInjector,
    FakeNotifier,
    FakeRewrite,
    FakeSTT,
)

CONFIG = AppConfig()
CTX = AppContext("app", "app")
Factory = Callable[[], Any]

STT: list[Factory] = [FakeSTT]
REWRITE: list[Factory] = [FakeRewrite]
INJECTORS: list[Factory] = [FakeInjector, lambda: WaylandTextInjector(CONFIG)]
CONTEXTS: list[Factory] = [FakeContext, lambda: WaylandContextProvider(CONFIG)]
AUDIO: list[Factory] = [FakeAudio]
NOTIFIERS: list[Factory] = [FakeNotifier, lambda: LinuxNotifier(CONFIG)]


def assert_capabilities(obj: Any) -> None:
    caps = obj.capabilities()
    assert isinstance(caps, Capabilities)
    assert caps.name
    assert isinstance(caps.flags, frozenset)


@pytest.mark.parametrize("make", STT)
async def test_stt_contract(make: Factory) -> None:
    stt = make()
    assert_capabilities(stt)
    assert isinstance(await stt.health(), bool)
    result = await stt.transcribe(SessionId.new(), b"\x00\x00" * 1600)
    assert isinstance(result.text, str)
    assert result.audio_ms == 100
    assert result.engine_id


@pytest.mark.parametrize("make", REWRITE)
async def test_rewrite_contract(make: Factory) -> None:
    rewrite = make()
    assert_capabilities(rewrite)
    assert isinstance(await rewrite.health(), bool)
    assert isinstance(await rewrite.rewrite(SessionId.new(), "text", CTX), str)


@pytest.mark.parametrize("make", INJECTORS)
async def test_injector_returns_a_result_and_never_raises(make: Factory) -> None:
    injector = make()
    assert_capabilities(injector)
    result = await injector.inject(SessionId.new(), "text", CTX)
    assert isinstance(result.ok, bool)
    assert result.method
    if not result.ok:
        assert result.reason  # a failure always explains itself


@pytest.mark.parametrize("make", CONTEXTS)
async def test_context_provider_always_returns_a_context(make: Factory) -> None:
    provider = make()
    assert_capabilities(provider)
    ctx = await provider.get_active_window()
    assert ctx.app_name and ctx.window_class


@pytest.mark.parametrize("make", AUDIO)
async def test_audio_source_contract(make: Factory) -> None:
    audio = make()
    assert_capabilities(audio)
    session = SessionId.new()
    await audio.start(session)
    assert isinstance(await audio.stop(session), bytes)
    await audio.abort()
    await audio.abort()  # abort must be safe to repeat
    await audio.close()


@pytest.mark.parametrize("make", NOTIFIERS)
async def test_notifier_never_raises(make: Factory) -> None:
    notifier = make()
    assert_capabilities(notifier)
    await notifier.notify("title", "body", "critical")
    await notifier.notify("title", "body", "not-a-real-urgency")
