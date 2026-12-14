"""Session identifier for tracking dictation sessions."""

from __future__ import annotations

import uuid
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SessionId:
    """Unique identifier for one hold-speak-release dictation session."""

    value: str

    @staticmethod
    def new() -> SessionId:
        return SessionId(uuid.uuid4().hex)

    def __str__(self) -> str:
        return self.value
