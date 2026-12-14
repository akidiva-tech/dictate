"""Orchestrator tests: full flow, cancellation, timeouts, failure handling."""

from __future__ import annotations

import asyncio

import pytest

from dictate.core.errors import HotkeyError, ProviderUnavailable
from dictate.core.interfaces import InjectResult
from dictate.core.state_machine import DictationState
from tests.conftest import Rig, fast_config, make_rig


async def test_full_session_injects_text(rig: Rig) -> None:
    await rig.speak()
    await rig.orchestrator.wait_idle()
    assert [text for _, text, _ in rig.injector.injections] == ["hello world"]
    assert rig.orchestrator.get_last_text() == "hello world"
    assert rig.notifier.messages == []
    assert set(rig.orchestrator.last_timings) >= {"stt", "cleanup", "inject", "release_to_text"}
    assert rig.orchestrator.state_machine.state is DictationState.IDLE


async def test_microphone_released_after_every_session(rig: Rig) -> None:
    await rig.speak()
    await rig.orchestrator.wait_idle()
    assert rig.audio.abort_calls >= 1
    assert not rig.audio.recording


async def test_silence_makes_no_stt_call_and_no_noise(rig: Rig) -> None:
    rig.audio.pcm = b""
    await rig.speak()
    await rig.orchestrator.wait_idle()
    assert rig.stt.calls == 0
    assert rig.injector.injections == []
    assert rig.notifier.messages == []


async def test_empty_transcript_is_silent(rig: Rig) -> None:
    rig.stt.transcript = "   "
    await rig.speak()
    await rig.orchestrator.wait_idle()
    assert rig.injector.injections == []
    assert rig.notifier.messages == []


async def test_new_press_cancels_old_session_and_starts_new_one(rig: Rig) -> None:
    """The spec's headline rule: cancel the in-flight session, then run the new one."""
    rig.stt.latency_ms = 300
    rig.stt.transcript = "first"
    await rig.speak()
    await rig.wait_state(DictationState.TRANSCRIBING)
    first = rig.orchestrator.state_machine.current_session

    rig.stt.transcript = "second"
    rig.stt.latency_ms = 10
    await rig.speak()
    await rig.orchestrator.wait_idle()

    assert [text for _, text, _ in rig.injector.injections] == ["second"]
    assert rig.injector.injections[0][0] != first
    assert rig.notifier.messages == []  # cancelling is not an error


async def test_new_press_while_recording_restarts_cleanly(rig: Rig) -> None:
    rig.hotkey.press()
    await rig.wait_state(DictationState.RECORDING)
    rig.hotkey.press()  # second press before releasing the first
    await asyncio.sleep(0.05)
    rig.hotkey.release()
    await rig.orchestrator.wait_idle()
    assert rig.audio.start_calls == 2
    assert len(rig.injector.injections) == 1


async def test_esc_cancels_during_transcription(rig: Rig) -> None:
    rig.stt.latency_ms = 500
    await rig.speak()
    await rig.wait_state(DictationState.TRANSCRIBING)
    rig.hotkey.esc()
    await rig.orchestrator.wait_idle()
    assert rig.injector.injections == []
    assert rig.orchestrator.state_machine.state is DictationState.IDLE
    assert rig.notifier.messages == []


async def test_esc_cancels_during_recording_and_frees_mic(rig: Rig) -> None:
    rig.hotkey.press()
    await rig.wait_state(DictationState.RECORDING)
    await asyncio.sleep(0.01)
    rig.hotkey.esc()
    await rig.orchestrator.wait_idle()
    assert rig.stt.calls == 0
    assert rig.audio.abort_calls >= 1
    assert not rig.audio.recording


async def test_esc_while_idle_is_harmless(rig: Rig) -> None:
    rig.hotkey.esc()
    await rig.orchestrator.wait_idle()
    assert rig.orchestrator.state_machine.state is DictationState.IDLE


async def test_short_tap_is_ignored() -> None:
    config = fast_config()
    config.hotkey.min_hold_ms = 500
    rig = make_rig(config)
    await rig.orchestrator.start()
    try:
        rig.hotkey.press()
        await rig.wait_state(DictationState.RECORDING)
        rig.hotkey.release()
        await rig.orchestrator.wait_idle()
        assert rig.stt.calls == 0
    finally:
        await rig.orchestrator.stop()


async def test_max_duration_stops_recording_automatically() -> None:
    config = fast_config()
    config.audio = config.audio.model_copy(update={"max_duration_s": 0.05})  # skips the 5s minimum
    rig = make_rig(config)
    await rig.orchestrator.start()
    try:
        rig.hotkey.press()  # never released
        await rig.orchestrator.wait_idle(timeout=2)
        assert [text for _, text, _ in rig.injector.injections] == ["hello world"]
    finally:
        await rig.orchestrator.stop()


async def test_stt_timeout_notifies_and_daemon_survives() -> None:
    rig = make_rig(fast_config(stt_s=0.05))
    await rig.orchestrator.start()
    try:
        rig.stt.latency_ms = 1000
        await rig.speak()
        await rig.orchestrator.wait_idle()
        assert rig.injector.injections == []
        assert len(rig.notifier.messages) == 1
        assert rig.notifier.messages[0][2] == "critical"
        assert "timed out" in rig.notifier.messages[0][1]

        rig.stt.latency_ms = 1  # the next session still works
        await rig.speak()
        await rig.orchestrator.wait_idle()
        assert len(rig.injector.injections) == 1
    finally:
        await rig.orchestrator.stop()


async def test_stt_error_notifies_without_crashing(rig: Rig) -> None:
    rig.stt.error = ProviderUnavailable("fake-stt", "model missing")
    await rig.speak()
    await rig.orchestrator.wait_idle()
    assert rig.injector.injections == []
    assert "model missing" in rig.notifier.messages[0][1]
    assert rig.orchestrator.state_machine.state is DictationState.IDLE


async def test_unexpected_error_does_not_leak_message_text(rig: Rig) -> None:
    rig.stt.error = RuntimeError("secret transcript words")
    await rig.speak()
    await rig.orchestrator.wait_idle()
    title, body, _ = rig.notifier.messages[0]
    assert "secret transcript words" not in body
    assert "RuntimeError" in body


async def test_injection_failure_notifies_and_keeps_text(rig: Rig) -> None:
    rig.injector.result = InjectResult(False, "clipboard_fallback", "focus changed")
    await rig.speak()
    await rig.orchestrator.wait_idle()
    assert "clipboard" in rig.notifier.messages[0][1]
    assert "focus changed" in rig.notifier.messages[0][1]
    assert rig.orchestrator.get_last_text() == "hello world"  # never lost


async def test_injector_exception_is_handled(rig: Rig) -> None:
    rig.injector.error = OSError("boom")
    await rig.speak()
    await rig.orchestrator.wait_idle()
    assert len(rig.notifier.messages) == 1
    assert rig.orchestrator.get_last_text() == "hello world"


async def test_injection_timeout(rig: Rig) -> None:
    await rig.orchestrator.stop()
    rig = make_rig(fast_config(inject_s=0.05))
    rig.injector.delay_s = 1
    await rig.orchestrator.start()
    try:
        await rig.speak()
        await rig.orchestrator.wait_idle()
        assert "timed out" in rig.notifier.messages[0][1]
    finally:
        await rig.orchestrator.stop()


async def test_stop_cancels_everything_and_releases_mic() -> None:
    rig = make_rig()
    rig.stt.latency_ms = 5000
    await rig.orchestrator.start()
    await rig.speak()
    await rig.wait_state(DictationState.TRANSCRIBING)
    await rig.orchestrator.stop()
    assert rig.audio.closed
    assert not rig.hotkey.started
    assert rig.injector.injections == []
    leftovers = [t for t in asyncio.all_tasks() if t.get_name().startswith("dictate-")]
    assert leftovers == []


async def test_hotkey_failure_propagates_and_leaves_no_tasks() -> None:
    rig = make_rig()

    async def failing_start(*args: object) -> None:
        raise HotkeyError("no keyboard")

    rig.hotkey.start = failing_start  # type: ignore[method-assign,assignment]
    with pytest.raises(HotkeyError):
        await rig.orchestrator.start()
    leftovers = [t for t in asyncio.all_tasks() if t.get_name().startswith("dictate-")]
    assert leftovers == []
