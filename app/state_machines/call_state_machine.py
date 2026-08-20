from __future__ import annotations

from enum import Enum
from typing import ClassVar


class CallState(str, Enum):
    QUEUED = "queued"
    RESERVED = "reserved"
    INITIATED = "initiated"
    RINGING = "ringing"
    ANSWERED = "answered"
    CONNECTED = "connected"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class InvalidCallStateTransitionError(ValueError):
    """Raised when a call moves to an invalid state."""


class CallStateMachine:
    """A small, defensive state machine for call lifecycle events."""

    ALLOWED_TRANSITIONS: ClassVar[dict[CallState, set[CallState]]] = {
        CallState.QUEUED: {CallState.RESERVED, CallState.CANCELLED, CallState.FAILED},
        CallState.RESERVED: {CallState.INITIATED, CallState.CANCELLED, CallState.FAILED},
        CallState.INITIATED: {CallState.RINGING, CallState.CANCELLED, CallState.FAILED},
        CallState.RINGING: {CallState.ANSWERED, CallState.CANCELLED, CallState.FAILED},
        CallState.ANSWERED: {CallState.CONNECTED, CallState.CANCELLED, CallState.FAILED},
        CallState.CONNECTED: {CallState.COMPLETED, CallState.CANCELLED, CallState.FAILED},
        CallState.COMPLETED: set(),
        CallState.FAILED: set(),
        CallState.CANCELLED: set(),
    }

    def __init__(self, initial_state: CallState = CallState.QUEUED):
        self.current_state = initial_state
        self._seen_event_ids = set()
        self._last_sequence = 0

    def transition(
        self,
        next_state: CallState,
        *,
        event_id: str | None = None,
        sequence_number: int | None = None,
    ) -> bool:
        """Apply a provider event if it is valid and not stale."""
        if event_id is not None and event_id in self._seen_event_ids:
            return False

        if sequence_number is not None and sequence_number < self._last_sequence:
            return False

        if next_state == self.current_state:
            if event_id is not None:
                self._seen_event_ids.add(event_id)
            return False

        if next_state not in self.ALLOWED_TRANSITIONS.get(self.current_state, set()):
            raise InvalidCallStateTransitionError(
                f"Invalid transition: {self.current_state.value} -> {next_state.value}"
            )

        self.current_state = next_state

        if event_id is not None:
            self._seen_event_ids.add(event_id)
        if sequence_number is not None:
            self._last_sequence = max(self._last_sequence, sequence_number)

        return True

    def apply_event(
        self,
        next_state: CallState,
        *,
        event_id: str | None = None,
        sequence_number: int | None = None,
    ) -> bool:
        """Compatibility wrapper for provider-driven events."""
        return self.transition(next_state, event_id=event_id, sequence_number=sequence_number)
