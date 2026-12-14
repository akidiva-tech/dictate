"""State machine tests (session-aware API)."""

from __future__ import annotations

import pytest

from dictate.core.errors import InvalidTransition
from dictate.core.session import SessionId
from dictate.core.state_machine import DictationState as S
from dictate.core.state_machine import StateMachine


def walk_to(sm: StateMachine, *states: S) -> SessionId:
    session = sm.begin()
    for state in states:
        assert sm.advance(session, state)
    return session


def test_initial_state() -> None:
    sm = StateMachine()
    assert sm.state is S.IDLE
    assert sm.current_session is None
    assert not sm.is_active()


def test_begin_from_idle_starts_recording() -> None:
    sm = StateMachine()
    session = sm.begin()
    assert isinstance(session, SessionId)
    assert sm.state is S.RECORDING
    assert sm.current_session == session
    assert sm.last_cancelled is None
    assert sm.is_active()


def test_full_cycle_returns_to_idle() -> None:
    sm = StateMachine()
    walk_to(sm, S.TRANSCRIBING, S.CLEANING, S.INJECTING, S.IDLE)
    assert sm.state is S.IDLE
    assert sm.current_session is None
    assert not sm.is_active()


@pytest.mark.parametrize(
    "path",
    [
        (),
        (S.TRANSCRIBING,),
        (S.TRANSCRIBING, S.CLEANING),
        (S.TRANSCRIBING, S.CLEANING, S.INJECTING),
    ],
)
def test_new_press_cancels_session_in_any_active_state(path: tuple[S, ...]) -> None:
    """Spec rule: a new hotkey press cancels the old session and starts a new one."""
    sm = StateMachine()
    old = walk_to(sm, *path)
    new = sm.begin()
    assert new != old
    assert sm.last_cancelled == old
    assert sm.state is S.RECORDING
    assert sm.current_session == new


def test_stale_session_cannot_change_state() -> None:
    sm = StateMachine()
    old = walk_to(sm, S.TRANSCRIBING)
    new = sm.begin()
    assert sm.advance(old, S.CLEANING) is False  # ignored, not an error
    assert sm.fail(old) is False
    assert sm.cancel(old) is False
    assert sm.state is S.RECORDING
    assert sm.current_session == new


@pytest.mark.parametrize("path", [(), (S.TRANSCRIBING,), (S.TRANSCRIBING, S.CLEANING)])
def test_cancel_then_settle(path: tuple[S, ...]) -> None:
    sm = StateMachine()
    session = walk_to(sm, *path)
    assert sm.cancel()
    assert sm.state is S.CANCELLED
    assert not sm.is_active()
    assert sm.settle(session)
    assert sm.state is S.IDLE
    assert sm.current_session is None


def test_fail_then_settle() -> None:
    sm = StateMachine()
    session = walk_to(sm, S.TRANSCRIBING)
    assert sm.fail(session)
    assert sm.state is S.FAILED
    assert sm.settle(session)
    assert sm.state is S.IDLE


def test_cancel_when_idle_does_nothing() -> None:
    sm = StateMachine()
    assert sm.cancel() is False
    assert sm.state is S.IDLE


def test_illegal_transition_raises() -> None:
    sm = StateMachine()
    session = sm.begin()
    with pytest.raises(InvalidTransition):
        sm.advance(session, S.INJECTING)  # cannot skip transcribing and cleaning


def test_silence_abort_goes_back_to_idle() -> None:
    sm = StateMachine()
    session = sm.begin()
    assert sm.advance(session, S.IDLE)
    assert sm.current_session is None
