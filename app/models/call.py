from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum


class CallState(str, Enum):
    """Lifecycle states for a call attempt."""

    QUEUED = "queued"
    DIALING = "dialing"
    RINGING = "ringing"
    CONNECTED = "connected"
    COMPLETED = "completed"
    FAILED = "failed"
    BUSY = "busy"
    NO_ANSWER = "no_answer"
    CANCELLED = "cancelled"


@dataclass
class Call:
    """Represents one outbound call attempt for an agent and borrower."""

    id: str
    agent_id: str
    borrower_id: str
    provider_name: str
    current_state: CallState = CallState.QUEUED
    created_at: datetime = field(default_factory=datetime.utcnow)
    updated_at: datetime = field(default_factory=datetime.utcnow)
    started_at: datetime | None = None
    connected_at: datetime | None = None
    ended_at: datetime | None = None
    provider_call_id: str | None = None
    event_id: str = ""
    event_version: int = 1
    sequence_number: int = 0

    def mark_state(self, state: CallState) -> None:
        self.current_state = state
        self.updated_at = datetime.utcnow()

        if state == CallState.DIALING and self.started_at is None:
            self.started_at = self.updated_at
        elif state == CallState.CONNECTED and self.connected_at is None:
            self.connected_at = self.updated_at
        elif state in {CallState.COMPLETED, CallState.FAILED, CallState.BUSY, CallState.NO_ANSWER, CallState.CANCELLED} and self.ended_at is None:
            self.ended_at = self.updated_at
