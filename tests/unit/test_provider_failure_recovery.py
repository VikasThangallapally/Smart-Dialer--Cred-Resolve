import sqlite3

from app.database.database import initialize_database
from app.dialer.predictive_pacing import PacingInput, PredictivePacingEngine
from app.dialer.progressive_dialer import ProgressiveDialer
from app.providers.provider_a import ProviderA
from app.providers.provider_b import ProviderB
from app.safety.safety_controller import SafetyController, SafetyDecision


def seed_database(tmp_path, borrowers=2):
    connection = sqlite3.connect(str(tmp_path / "provider.db"))
    initialize_database(connection)
    connection.execute("INSERT INTO campaigns (id, name) VALUES ('campaign-1', 'Campaign')")
    connection.execute("INSERT INTO agents (id, name, current_state) VALUES ('agent-1', 'Agent', 'available')")
    connection.executemany(
        "INSERT INTO borrowers (id, name, phone_number, campaign_id, status) VALUES (?, ?, ?, 'campaign-1', 'new')",
        [(f"borrower-{index}", f"Borrower {index}", f"+100{index}") for index in range(borrowers)],
    )
    connection.commit()
    return connection


def test_provider_outage_rejects_new_calls_without_touching_existing_call(tmp_path):
    connection = seed_database(tmp_path)
    provider = ProviderB(fail_on_call=True)
    existing_call = connection.execute(
        """
        INSERT INTO calls (id, agent_id, borrower_id, provider_name, current_state)
        VALUES ('existing', 'agent-1', 'borrower-0', 'provider_b', 'connected')
        """
    )
    connection.commit()

    result = ProgressiveDialer(provider, connection).dial_next()

    assert result.success is False
    assert result.message == "Provider is unhealthy"
    assert connection.execute("SELECT COUNT(*) FROM calls").fetchone()[0] == 1
    assert connection.execute("SELECT current_state FROM calls WHERE id = 'existing'").fetchone()[0] == "connected"
    connection.close()


def test_provider_failure_is_bounded_and_recovery_allows_new_call(tmp_path):
    connection = seed_database(tmp_path)
    provider = ProviderB(fail_on_call=False)
    provider.record_failure()

    blocked = ProgressiveDialer(provider, connection).dial_next()
    assert blocked.success is False
    assert connection.execute("SELECT COUNT(*) FROM calls").fetchone()[0] == 0

    provider.reset_health()
    recovered = ProgressiveDialer(provider, connection).dial_next()
    assert recovered.success is True
    assert connection.execute("SELECT COUNT(*) FROM calls").fetchone()[0] == 1
    connection.close()


def test_pacing_becomes_more_conservative_during_provider_failures():
    engine = PredictivePacingEngine()
    healthy = engine.recommend(PacingInput(10, 0, 0, 0.5, 90, 30))
    degraded = engine.recommend(PacingInput(10, 0, 0, 0.5, 90, 30, recent_failure_rate=0.5))

    assert degraded["recommended_calls"] < healthy["recommended_calls"]
    assert "failure rate" in degraded["reason"]


def test_safety_rejects_unhealthy_predictive_request(tmp_path):
    connection = seed_database(tmp_path)
    result = SafetyController().evaluate(10, connection, ProviderB(fail_on_call=True))

    assert result.decision == SafetyDecision.REJECT
    assert result.recommended_calls == 0
    connection.close()
