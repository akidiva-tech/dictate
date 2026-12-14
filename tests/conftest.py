"""Shared fixtures."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass

import pytest

from dictate.core.config import AppConfig, AudioConfig, HotkeyConfig, TimeoutConfig
from dictate.core.interfaces import AppContext
from dictate.core.orchestrator import Orchestrator
from dictate.core.state_machine import DictationState
from dictate.providers.fakes import (
    FakeAudio,
    FakeCleaner,
    FakeContext,
    FakeHotkey,
    FakeInjector,
    FakeNotifier,
    FakeSTT,
)


@pytest.fixture
def context() -> AppContext:
    return AppContext(app_name="test", window_class="test")


def fast_config(**timeouts: float) -> AppConfig:
    """Config with no post-roll and no tap filter so tests run in milliseconds."""
    return AppConfig(
        audio=AudioConfig(post_roll_ms=0),
        hotkey=HotkeyConfig(min_hold_ms=0),
        timeouts=TimeoutConfig(**timeouts),
    )


@dataclass
class Rig:
    orchestrator: Orchestrator
    hotkey: FakeHotkey
    stt: FakeSTT
    audio: FakeAudio
    injector: FakeInjector
    notifier: FakeNotifier

    async def wait_state(self, state: DictationState, timeout: float = 2.0) -> None:
        async def poll() -> None:
            while self.orchestrator.state_machine.state is not state:
                await asyncio.sleep(0.005)

        await asyncio.wait_for(poll(), timeout)

    async def speak(self) -> None:
        """Press, then release once recording has really started."""
        self.hotkey.press()
        await self.wait_state(DictationState.RECORDING)
        await asyncio.sleep(0.01)
        self.hotkey.release()


def make_rig(config: AppConfig | None = None) -> Rig:
    config = config or fast_config()
    hotkey, stt, audio = FakeHotkey(), FakeSTT("hello world"), FakeAudio()
    injector, notifier = FakeInjector(), FakeNotifier()
    orchestrator = Orchestrator(
        config, stt, FakeCleaner(), injector, hotkey, FakeContext(), audio, notifier
    )
    return Rig(orchestrator, hotkey, stt, audio, injector, notifier)


@pytest.fixture
async def rig() -> AsyncIterator[Rig]:
    rig = make_rig()
    await rig.orchestrator.start()
    yield rig
    await rig.orchestrator.stop()
