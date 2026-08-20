from __future__ import annotations

from enum import Enum
from typing import ClassVar


class AgentState(str, Enum):
    OFFLINE = "offline"
    AVAILABLE = "available"
    RESERVED = "reserved"
    DIALING = "dialing"
    CONNECTED = "connected"
    WRAP_UP = "wrap_up"
    PAUSED = "paused"


class InvalidStateTransitionError(ValueError):
    """Raised when a state transition is not allowed."""


class AgentStateMachine:
    """A simple state machine for agent lifecycle transitions."""

    ALLOWED_TRANSITIONS: ClassVar[dict[AgentState, set[AgentState]]] = {
        AgentState.OFFLINE: {AgentState.AVAILABLE},
        AgentState.AVAILABLE: {AgentState.RESERVED, AgentState.PAUSED},
        AgentState.RESERVED: {AgentState.DIALING},
        AgentState.DIALING: {AgentState.CONNECTED},
        AgentState.CONNECTED: {AgentState.WRAP_UP},
        AgentState.WRAP_UP: {AgentState.AVAILABLE},
        AgentState.PAUSED: {AgentState.AVAILABLE},
    }

    def __init__(self, initial_state: AgentState = AgentState.OFFLINE):
        self.current_state = initial_state

    def transition(self, from_state: AgentState, to_state: AgentState) -> AgentState:
        """Move from one state to another if the transition is valid."""
        if from_state != self.current_state:
            raise InvalidStateTransitionError(
                f"Machine is currently in {self.current_state.value}, not {from_state.value}."
            )

        if to_state not in self.ALLOWED_TRANSITIONS.get(from_state, set()):
            raise InvalidStateTransitionError(
                f"Invalid transition: {from_state.value} -> {to_state.value}"
            )

        self.current_state = to_state
        return self.current_state

    def reset(self) -> None:
        self.current_state = AgentState.OFFLINE
