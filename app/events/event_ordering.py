from __future__ import annotations

from enum import Enum


class EventState(str, Enum):
    RINGING = "ringing"
    ANSWERED = "answered"
    CONNECTED = "connected"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


_EVENT_ORDER = {
    EventState.RINGING: 1,
    EventState.ANSWERED: 2,
    EventState.CONNECTED: 3,
    EventState.COMPLETED: 4,
    EventState.FAILED: 4,
    EventState.CANCELLED: 4,
}

_TERMINAL_STATES = {
    EventState.COMPLETED.value,
    EventState.FAILED.value,
    EventState.CANCELLED.value,
}


def is_terminal(state: str) -> bool:
    return state in _TERMINAL_STATES


def is_stale_event(
    current_state: str,
    event_state: EventState,
    *,
    event_sequence: int | None = None,
    current_sequence: int = 0,
) -> bool:
    """Return True when an event cannot improve the call's known state."""
    if is_terminal(current_state):
        return True

    if event_sequence is not None and event_sequence <= current_sequence:
        return True

    current_order = _EVENT_ORDER.get(current_state, 0)
    return _EVENT_ORDER[event_state] < current_order
