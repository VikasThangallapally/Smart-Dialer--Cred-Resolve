import pytest

from app.state_machines.call_state_machine import (
    CallState,
    CallStateMachine,
    InvalidCallStateTransitionError,
)


def test_normal_call_lifecycle():
    machine = CallStateMachine()

    assert machine.transition(CallState.RESERVED, event_id="e1", sequence_number=1) is True
    assert machine.current_state == CallState.RESERVED

    assert machine.transition(CallState.INITIATED, event_id="e2", sequence_number=2) is True
    assert machine.transition(CallState.RINGING, event_id="e3", sequence_number=3) is True
    assert machine.transition(CallState.ANSWERED, event_id="e4", sequence_number=4) is True
    assert machine.transition(CallState.CONNECTED, event_id="e5", sequence_number=5) is True
    assert machine.transition(CallState.COMPLETED, event_id="e6", sequence_number=6) is True

    assert machine.current_state == CallState.COMPLETED


def test_failed_call():
    machine = CallStateMachine()

    machine.transition(CallState.RESERVED, event_id="e1", sequence_number=1)
    machine.transition(CallState.INITIATED, event_id="e2", sequence_number=2)
    machine.transition(CallState.FAILED, event_id="e3", sequence_number=3)

    assert machine.current_state == CallState.FAILED


def test_cancelled_call():
    machine = CallStateMachine()

    machine.transition(CallState.RESERVED, event_id="e1", sequence_number=1)
    machine.transition(CallState.CANCELLED, event_id="e2", sequence_number=2)

    assert machine.current_state == CallState.CANCELLED


def test_duplicate_state_event():
    machine = CallStateMachine()

    assert machine.transition(CallState.RESERVED, event_id="dup", sequence_number=1) is True
    assert machine.transition(CallState.RESERVED, event_id="dup", sequence_number=2) is False
    assert machine.current_state == CallState.RESERVED


def test_invalid_transition():
    machine = CallStateMachine()

    with pytest.raises(InvalidCallStateTransitionError):
        machine.transition(CallState.CONNECTED, event_id="bad", sequence_number=1)


def test_out_of_order_event():
    machine = CallStateMachine()

    assert machine.transition(CallState.RESERVED, event_id="e1", sequence_number=2) is True
    assert machine.transition(CallState.INITIATED, event_id="e2", sequence_number=1) is False
    assert machine.current_state == CallState.RESERVED
