"""Session-aware state machine for dictation.

IDLE -> RECORDING -> TRANSCRIBING -> CLEANING -> INJECTING -> IDLE
with CANCELLED and FAILED reachable from any active state.

WHY every transition takes a SessionId: a cancelled session's background task may
still try to report progress a moment later. Transitions from any session other
than the current one are ignored, so a stale task can never corrupt a newer session.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from .errors import InvalidTransition
from .session import SessionId


class DictationState(Enum):
    IDLE = "idle"
    RECORDING = "recording"
    TRANSCRIBING = "transcribing"
    CLEANING = "cleaning"
    INJECTING = "injecting"
    CANCELLED = "cancelled"
    FAILED = "failed"


_ACTIVE = (
    DictationState.RECORDING,
    DictationState.TRANSCRIBING,
    DictationState.CLEANING,
    DictationState.INJECTING,
)

_ALLOWED: dict[DictationState, frozenset[DictationState]] = {
    DictationState.IDLE: frozenset({DictationState.RECORDING}),
    # Early exits to IDLE: silence (no speech) and empty transcript abort quietly.
    DictationState.RECORDING: frozenset(
        {
            DictationState.TRANSCRIBING,
            DictationState.IDLE,
            DictationState.CANCELLED,
            DictationState.FAILED,
        }
    ),
    DictationState.TRANSCRIBING: frozenset(
        {
            DictationState.CLEANING,
            DictationState.IDLE,
            DictationState.CANCELLED,
            DictationState.FAILED,
        }
    ),
    DictationState.CLEANING: frozenset(
        {
            DictationState.INJECTING,
            DictationState.IDLE,
            DictationState.CANCELLED,
            DictationState.FAILED,
        }
    ),
    DictationState.INJECTING: frozenset(
        {DictationState.IDLE, DictationState.CANCELLED, DictationState.FAILED}
    ),
    DictationState.CANCELLED: frozenset({DictationState.IDLE}),
    DictationState.FAILED: frozenset({DictationState.IDLE}),
}


@dataclass
class StateMachine:
    state: DictationState = DictationState.IDLE
    current_session: SessionId | None = None
    # The session that the most recent begin() cancelled (None if it started from idle).
    last_cancelled: SessionId | None = field(default=None, init=False)

    def begin(self) -> SessionId:
        """Start a new session. Any session still in flight is cancelled first.

        This is the "new hotkey press cancels the old session" rule.
        """
        self.last_cancelled = None
        if self.state in _ACTIVE and self.current_session is not None:
            self.last_cancelled = self.current_session
            self.state = DictationState.CANCELLED
        # Any non-active leftover state (FAILED/CANCELLED) is settled by starting fresh.
        self.state = DictationState.RECORDING
        self.current_session = SessionId.new()
        return self.current_session

    def advance(self, session: SessionId, target: DictationState) -> bool:
        """Move ``session`` to ``target``.

        Returns False (and changes nothing) if ``session`` is stale. Raises
        InvalidTransition for a transition the diagram does not allow, because that
        is a programming error rather than a runtime condition.
        """
        if session != self.current_session:
            return False
        if target not in _ALLOWED[self.state]:
            raise InvalidTransition(self.state.value, target.value)
        self.state = target
        if target is DictationState.IDLE:
            self.current_session = None
        return True

    def cancel(self, session: SessionId | None = None) -> bool:
        """Cancel the given session (default: the current one). Esc uses this."""
        target = session or self.current_session
        if target is None or target != self.current_session or self.state not in _ACTIVE:
            return False
        self.state = DictationState.CANCELLED
        return True

    def fail(self, session: SessionId) -> bool:
        if session != self.current_session or self.state not in _ACTIVE:
            return False
        self.state = DictationState.FAILED
        return True

    def settle(self, session: SessionId) -> bool:
        """Return to IDLE after CANCELLED or FAILED has been fully handled."""
        if session != self.current_session:
            return False
        if self.state in (DictationState.CANCELLED, DictationState.FAILED):
            self.state = DictationState.IDLE
            self.current_session = None
            return True
        return False

    def is_active(self) -> bool:
        return self.state in _ACTIVE

    def is_current(self, session: SessionId) -> bool:
        return session == self.current_session and self.state in _ACTIVE
