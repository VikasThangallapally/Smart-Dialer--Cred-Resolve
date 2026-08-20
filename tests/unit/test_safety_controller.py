import sqlite3

from app.database.database import initialize_database
from app.providers.provider_a import ProviderA
from app.safety.safety_controller import (
    SafetyController,
    SafetyDecision,
    SafetyLimits,
)


def make_connection(tmp_path, available_agents=5):
    connection = sqlite3.connect(str(tmp_path / "safety.db"))
    initialize_database(connection)
    connection.executemany(
        "INSERT INTO agents (id, name, current_state) VALUES (?, ?, 'available')",
        [(f"agent-{index}", f"Agent {index}") for index in range(available_agents)],
    )
    connection.commit()
    return connection


def test_prediction_within_safe_capacity_is_approved(tmp_path):
    connection = make_connection(tmp_path, available_agents=5)

    result = SafetyController().evaluate(5, connection, ProviderA())

    assert result.decision == SafetyDecision.APPROVE
    assert result.recommended_calls == 5
    assert result.safe_capacity == 5
    connection.close()


def test_prediction_above_safe_capacity_is_reduced(tmp_path):
    connection = make_connection(tmp_path, available_agents=7)

    result = SafetyController().evaluate(15, connection, ProviderA())

    assert result.decision == SafetyDecision.REDUCE
    assert result.recommended_calls == 7
    assert result.safe_capacity == 7
    connection.close()


def test_zero_available_agents_rejects(tmp_path):
    connection = make_connection(tmp_path, available_agents=0)

    result = SafetyController().evaluate(3, connection, ProviderA())

    assert result.decision == SafetyDecision.REJECT
    assert result.recommended_calls == 0
    connection.close()


def test_unhealthy_provider_rejects(tmp_path):
    connection = make_connection(tmp_path)

    result = SafetyController().evaluate(3, connection, False)

    assert result.decision == SafetyDecision.REJECT
    assert "unhealthy" in result.reason
    connection.close()


def test_sudden_agent_availability_drop_uses_progressive_fallback(tmp_path):
    connection = make_connection(tmp_path, available_agents=3)

    result = SafetyController().evaluate(
        10,
        connection,
        ProviderA(),
        previous_available_agents=6,
    )

    assert result.decision == SafetyDecision.FALLBACK_TO_PROGRESSIVE
    assert result.recommended_calls == 1
    connection.close()


def test_high_failure_rate_uses_progressive_fallback(tmp_path):
    connection = make_connection(tmp_path)
    controller = SafetyController(SafetyLimits(max_failure_rate=0.25))

    result = controller.evaluate(
        4,
        connection,
        ProviderA(),
        recent_failures=4,
        recent_attempts=5,
    )

    assert result.decision == SafetyDecision.FALLBACK_TO_PROGRESSIVE
    assert result.recommended_calls == 1
    assert "failure rate" in result.reason
    connection.close()


def test_counts_active_call_states_independently(tmp_path):
    connection = make_connection(tmp_path, available_agents=5)
    connection.execute(
        "INSERT INTO calls (id, agent_id, borrower_id, provider_name, current_state) VALUES (?, ?, ?, ?, ?)",
        ("call-1", "agent-0", "borrower-0", "provider_a", "connected"),
    )
    connection.execute(
        "UPDATE agents SET current_state = 'reserved' WHERE id = 'agent-1'"
    )
    connection.commit()

    result = SafetyController().evaluate(10, connection, ProviderA())

    assert result.available_agents == 4
    assert result.reserved_agents == 1
    assert result.connected_calls == 1
    assert result.safe_capacity == 3
    assert result.decision == SafetyDecision.REDUCE
    connection.close()
