from __future__ import annotations

import sqlite3

from app.database.database import initialize_database
from app.database.transactions import reserve_agent, reserve_borrower
from app.dialer.progressive_dialer import ProgressiveDialer
from app.events.event_handler import ProviderEventHandler
from app.events.event_ordering import EventState
from app.providers.base_provider import BaseProvider, ProviderEvent
from app.providers.provider_a import ProviderA
from app.providers.provider_b import ProviderB
from app.safety.safety_controller import SafetyController, SafetyDecision
from app.services.recovery_service import RecoveryService


OLD_TIMESTAMP = "2000-01-01 00:00:00"


def make_database(tmp_path, agents=1, borrowers=2):
    connection = sqlite3.connect(str(tmp_path / "failure-scenarios.db"))
    connection.row_factory = sqlite3.Row
    initialize_database(connection)
    connection.execute("INSERT INTO campaigns (id, name) VALUES ('campaign-1', 'Failure Campaign')")
    connection.executemany(
        "INSERT INTO agents (id, name, current_state) VALUES (?, ?, 'available')",
        [(f"agent-{index}", f"Agent {index}") for index in range(agents)],
    )
    connection.executemany(
        """
        INSERT INTO borrowers (id, name, phone_number, campaign_id, status)
        VALUES (?, ?, ?, 'campaign-1', 'new')
        """,
        [
            (f"borrower-{index}", f"Borrower {index}", f"+100{index}")
            for index in range(borrowers)
        ],
    )
    connection.commit()
    return connection


def assert_resources_released(connection):
    assert connection.execute(
        "SELECT COUNT(*) FROM agents WHERE current_state = 'reserved'"
    ).fetchone()[0] == 0
    assert connection.execute(
        "SELECT COUNT(*) FROM borrowers WHERE status = 'reserved'"
    ).fetchone()[0] == 0


def assert_safety_is_active(connection, provider, expected=SafetyDecision.APPROVE):
    result = SafetyController().evaluate(1, connection, provider)
    assert result.decision == expected
    assert result.reason
    return result


def insert_stale_call(connection, state="initiated"):
    connection.execute(
        """
        INSERT INTO calls (
            id, agent_id, borrower_id, provider_name, current_state,
            created_at, updated_at, started_at, provider_call_id
        ) VALUES ('call-stale', 'agent-0', 'borrower-0', 'provider_a', ?, ?, ?, ?, 'provider-call-stale')
        """,
        (state, OLD_TIMESTAMP, OLD_TIMESTAMP, OLD_TIMESTAMP),
    )
    connection.commit()


def test_worker_crash_after_agent_reservation(tmp_path):
    connection = make_database(tmp_path, agents=1, borrowers=2)
    assert reserve_agent("agent-0", connection) is True
    connection.execute(
        "UPDATE agents SET reservation_started_at = ?, updated_at = ? WHERE id = 'agent-0'",
        (OLD_TIMESTAMP, OLD_TIMESTAMP),
    )
    connection.commit()

    recovery = RecoveryService(connection, reservation_timeout_seconds=1).recover()

    assert recovery.stale_agents_recovered == 1
    assert connection.execute("SELECT COUNT(*) FROM calls").fetchone()[0] == 0
    assert_resources_released(connection)
    assert_safety_is_active(connection, ProviderA())

    follow_up = ProgressiveDialer(ProviderA(), connection).dial_next()
    assert follow_up.success is True
    connection.close()


def test_worker_crash_after_call_initiation(tmp_path):
    connection = make_database(tmp_path, agents=1, borrowers=2)
    assert reserve_agent("agent-0", connection) is True
    assert reserve_borrower("borrower-0", connection) is True
    insert_stale_call(connection)

    result = RecoveryService(connection, reservation_timeout_seconds=1).recover()

    assert result.stale_calls_recovered == 1
    assert connection.execute(
        "SELECT current_state FROM calls WHERE id = 'call-stale'"
    ).fetchone()[0] == "failed"
    assert_resources_released(connection)
    assert_safety_is_active(connection, ProviderA())

    follow_up = ProgressiveDialer(ProviderA(), connection).dial_next()
    assert follow_up.success is True
    assert connection.execute("SELECT COUNT(*) FROM calls").fetchone()[0] == 2
    connection.close()


def test_provider_outage_rejects_new_work_and_preserves_existing_call(tmp_path):
    connection = make_database(tmp_path, agents=1, borrowers=2)
    assert reserve_agent("agent-0", connection) is True
    assert reserve_borrower("borrower-0", connection) is True
    connection.execute(
        """
        INSERT INTO calls (id, agent_id, borrower_id, provider_name, current_state)
        VALUES ('existing-call', 'agent-0', 'borrower-0', 'provider_b', 'connected')
        """
    )
    connection.commit()
    provider = ProviderB(fail_on_call=True)

    result = ProgressiveDialer(provider, connection).dial_next()

    assert result.success is False
    assert result.message == "Provider is unhealthy"
    assert connection.execute(
        "SELECT current_state FROM calls WHERE id = 'existing-call'"
    ).fetchone()[0] == "connected"
    assert connection.execute("SELECT COUNT(*) FROM calls").fetchone()[0] == 1
    assert_safety_is_active(connection, provider, SafetyDecision.REJECT)
    connection.close()


def test_provider_recovery_allows_new_work_without_duplicates(tmp_path):
    connection = make_database(tmp_path, agents=1, borrowers=2)
    provider = ProviderB(fail_on_call=False)
    provider.record_failure()

    blocked = ProgressiveDialer(provider, connection).dial_next()
    assert blocked.success is False
    assert connection.execute("SELECT COUNT(*) FROM calls").fetchone()[0] == 0

    provider.reset_health()
    recovered = ProgressiveDialer(provider, connection).dial_next()

    assert recovered.success is True
    assert connection.execute("SELECT COUNT(*) FROM calls").fetchone()[0] == 1
    assert_safety_is_active(connection, provider, SafetyDecision.REJECT)
    connection.close()


def test_sudden_agent_availability_drop_falls_back_safely(tmp_path):
    connection = make_database(tmp_path, agents=3, borrowers=3)
    connection.execute(
        "UPDATE agents SET current_state = 'offline' WHERE id IN ('agent-1', 'agent-2')"
    )
    connection.commit()

    result = SafetyController().evaluate(
        10,
        connection,
        ProviderA(),
        previous_available_agents=3,
    )

    assert result.decision == SafetyDecision.FALLBACK_TO_PROGRESSIVE
    assert result.recommended_calls == 1
    assert connection.execute(
        "SELECT COUNT(*) FROM calls"
    ).fetchone()[0] == 0
    assert_resources_released(connection)
    connection.close()


def test_duplicate_provider_events_do_not_duplicate_transitions(tmp_path):
    connection = make_database(tmp_path, agents=1, borrowers=1)
    assert reserve_agent("agent-0", connection) is True
    assert reserve_borrower("borrower-0", connection) is True
    insert_stale_call(connection, state="connected")
    handler = ProviderEventHandler(connection)
    event = ProviderEvent(
        "completed-once",
        "COMPLETED",
        "provider_a",
        {"call_id": "call-stale", "sequence": 4},
    )

    first = handler.handle(event)
    duplicate = handler.handle(event)

    assert first.state_changed is True
    assert duplicate.state_changed is False
    assert connection.execute(
        "SELECT current_state FROM calls WHERE id = 'call-stale'"
    ).fetchone()[0] == "completed"
    assert connection.execute(
        "SELECT COUNT(*) FROM processed_provider_events"
    ).fetchone()[0] == 1
    assert_resources_released(connection)
    assert_safety_is_active(connection, ProviderA())
    connection.close()


def test_out_of_order_provider_events_cannot_reopen_completed_call(tmp_path):
    connection = make_database(tmp_path, agents=1, borrowers=1)
    assert reserve_agent("agent-0", connection) is True
    assert reserve_borrower("borrower-0", connection) is True
    insert_stale_call(connection, state="initiated")
    handler = ProviderEventHandler(connection)

    completed = handler.handle(
        ProviderEvent(
            "completed-first",
            "COMPLETED",
            "provider_a",
            {"call_id": "call-stale", "sequence": 5},
        )
    )
    answered_late = handler.handle(
        ProviderEvent(
            "answered-late",
            "ANSWERED",
            "provider_a",
            {"call_id": "call-stale", "sequence": 3},
        )
    )

    assert completed.state == "completed"
    assert answered_late.reason == "Stale event ignored"
    assert connection.execute(
        "SELECT current_state FROM calls WHERE id = 'call-stale'"
    ).fetchone()[0] == "completed"
    assert_resources_released(connection)
    assert_safety_is_active(connection, ProviderA())
    connection.close()


def test_provider_timeout_marks_setup_failed_and_allows_next_call(tmp_path):
    connection = make_database(tmp_path, agents=1, borrowers=2)
    provider = RecoveringTimeoutProvider()

    result = ProgressiveDialer(provider, connection).dial_next()

    assert result.success is False
    failed_call = connection.execute(
        "SELECT current_state FROM calls WHERE id = ?", (result.call_id,)
    ).fetchone()
    assert failed_call[0] == "failed"
    assert_resources_released(connection)
    assert_safety_is_active(connection, provider, SafetyDecision.REJECT)

    provider.reset_health()
    follow_up = ProgressiveDialer(provider, connection).dial_next()
    assert follow_up.success is True
    assert connection.execute("SELECT COUNT(*) FROM calls").fetchone()[0] == 2
    connection.close()


def test_call_initiation_failure_is_recorded_once(tmp_path):
    connection = make_database(tmp_path, agents=1, borrowers=2)
    provider = FailingProvider()

    result = ProgressiveDialer(provider, connection).dial_next()

    assert result.success is False
    assert result.call_id is not None
    assert connection.execute(
        "SELECT current_state FROM calls WHERE id = ?", (result.call_id,)
    ).fetchone()[0] == "failed"
    assert connection.execute("SELECT COUNT(*) FROM calls").fetchone()[0] == 1
    assert_resources_released(connection)
    assert_safety_is_active(connection, provider, SafetyDecision.REJECT)
    connection.close()


def test_stale_reservation_recovery_prevents_permanent_borrower_lock(tmp_path):
    connection = make_database(tmp_path, agents=1, borrowers=2)
    assert reserve_agent("agent-0", connection) is True
    assert reserve_borrower("borrower-0", connection) is True
    connection.execute(
        """
        UPDATE agents
        SET reservation_started_at = ?, updated_at = ?
        WHERE id = 'agent-0'
        """
        ,
        (OLD_TIMESTAMP, OLD_TIMESTAMP),
    )
    connection.execute(
        """
        UPDATE borrowers
        SET reservation_started_at = ?, updated_at = ?
        WHERE id = 'borrower-0'
        """
        ,
        (OLD_TIMESTAMP, OLD_TIMESTAMP),
    )
    connection.commit()

    RecoveryService(connection, reservation_timeout_seconds=1).recover()

    assert_resources_released(connection)
    assert connection.execute(
        "SELECT COUNT(*) FROM calls"
    ).fetchone()[0] == 0
    assert_safety_is_active(connection, ProviderA())

    follow_up = ProgressiveDialer(ProviderA(), connection).dial_next()
    assert follow_up.success is True
    connection.close()


class TimeoutProvider(BaseProvider):
    name = "timeout_provider"

    def initiate_call(self, borrower_id, phone_number):
        raise TimeoutError("provider timed out")

    def cancel_call(self, provider_call_id):
        return True

    def fetch_events(self):
        return []

    @property
    def is_healthy(self):
        return self._healthy


class RecoveringTimeoutProvider(TimeoutProvider):
    def __init__(self):
        super().__init__()
        self.fail_next = True

    def initiate_call(self, borrower_id, phone_number):
        if self.fail_next:
            self.fail_next = False
            raise TimeoutError("provider timed out")
        return f"recovered-call-{borrower_id}"


class FailingProvider(BaseProvider):
    name = "failing_provider"

    def initiate_call(self, borrower_id, phone_number):
        raise RuntimeError("call initiation failed")

    def cancel_call(self, provider_call_id):
        return True

    def fetch_events(self):
        return []

    @property
    def is_healthy(self):
        return self._healthy
