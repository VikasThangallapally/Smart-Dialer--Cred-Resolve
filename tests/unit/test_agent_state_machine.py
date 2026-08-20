import pytest

from app.state_machines.agent_state_machine import (
    AgentState,
    AgentStateMachine,
    InvalidStateTransitionError,
)


def test_valid_transitions():
    machine = AgentStateMachine()

    valid_pairs = [
        (AgentState.OFFLINE, AgentState.AVAILABLE),
        (AgentState.AVAILABLE, AgentState.RESERVED),
        (AgentState.RESERVED, AgentState.DIALING),
        (AgentState.DIALING, AgentState.CONNECTED),
        (AgentState.CONNECTED, AgentState.WRAP_UP),
        (AgentState.WRAP_UP, AgentState.AVAILABLE),
        (AgentState.AVAILABLE, AgentState.PAUSED),
        (AgentState.PAUSED, AgentState.AVAILABLE),
    ]

    for current, next_state in valid_pairs:
        machine.transition(current, next_state)


def test_invalid_transition_raises_error():
    machine = AgentStateMachine()

    invalid_pairs = [
        (AgentState.AVAILABLE, AgentState.DIALING),
        (AgentState.CONNECTED, AgentState.AVAILABLE),
        (AgentState.OFFLINE, AgentState.PAUSED),
        (AgentState.PAUSED, AgentState.DIALING),
    ]

    for current, next_state in invalid_pairs:
        with pytest.raises(InvalidStateTransitionError):
            machine.transition(current, next_state)


def test_machine_tracks_current_state():
    machine = AgentStateMachine(AgentState.OFFLINE)

    machine.transition(AgentState.OFFLINE, AgentState.AVAILABLE)
    assert machine.current_state == AgentState.AVAILABLE

    machine.transition(AgentState.AVAILABLE, AgentState.PAUSED)
    assert machine.current_state == AgentState.PAUSED
