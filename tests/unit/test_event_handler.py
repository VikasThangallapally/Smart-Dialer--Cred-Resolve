import sqlite3

from app.database.database import initialize_database
from app.events.event_handler import ProviderEventHandler
from app.providers.base_provider import ProviderEvent


def make_call(tmp_path, state="initiated"):
    connection = sqlite3.connect(str(tmp_path / "events.db"))
    initialize_database(connection)
    connection.execute(
        "INSERT INTO agents (id, name, current_state, current_call_id) VALUES ('agent-1', 'Agent', 'reserved', 'call-1')"
    )
    connection.execute(
        "INSERT INTO campaigns (id, name) VALUES ('campaign-1', 'Campaign')"
    )
    connection.execute(
        "INSERT INTO borrowers (id, name, phone_number, campaign_id, status) VALUES ('borrower-1', 'Borrower', '+100', 'campaign-1', 'reserved')"
    )
    connection.execute(
        """
        INSERT INTO calls (
            id, agent_id, borrower_id, provider_name, current_state,
            provider_call_id, sequence_number
        ) VALUES ('call-1', 'agent-1', 'borrower-1', 'provider_a', ?, 'provider-call-1', 1)
        """,
        (state,),
    )
    connection.commit()
    return connection


def event(event_id, event_type, sequence):
    return ProviderEvent(
        event_id=event_id,
        event_type=event_type,
        provider_name="provider_a",
        payload={"call_id": "call-1", "sequence": sequence},
    )


def state(connection):
    return connection.execute("SELECT current_state FROM calls WHERE id = 'call-1'").fetchone()[0]


def test_duplicate_answered_is_idempotent(tmp_path):
    connection = make_call(tmp_path, "ringing")
    handler = ProviderEventHandler(connection)

    first = handler.handle(event("answered-1", "ANSWERED", 2))
    duplicate = handler.handle(event("answered-1", "ANSWERED", 2))

    assert first.state_changed is True
    assert duplicate.state_changed is False
    assert duplicate.reason == "Duplicate event"
    assert state(connection) == "answered"
    assert connection.execute("SELECT COUNT(*) FROM processed_provider_events").fetchone()[0] == 1
    connection.close()


def test_duplicate_completed_is_idempotent(tmp_path):
    connection = make_call(tmp_path, "connected")
    handler = ProviderEventHandler(connection)

    handler.handle(event("completed-1", "COMPLETED", 4))
    duplicate = handler.handle(event("completed-1", "COMPLETED", 4))

    assert duplicate.state_changed is False
    assert state(connection) == "completed"
    assert connection.execute("SELECT current_state FROM agents").fetchone()[0] == "available"
    connection.close()


def test_completed_before_answered_keeps_terminal_state(tmp_path):
    connection = make_call(tmp_path, "initiated")
    handler = ProviderEventHandler(connection)

    completed = handler.handle(event("completed-1", "COMPLETED", 4))
    answered = handler.handle(event("answered-1", "ANSWERED", 2))

    assert completed.state_changed is True
    assert answered.state_changed is False
    assert answered.reason == "Stale event ignored"
    assert state(connection) == "completed"
    connection.close()


def test_answered_after_completed_is_ignored(tmp_path):
    connection = make_call(tmp_path, "connected")
    handler = ProviderEventHandler(connection)

    handler.handle(event("completed-1", "COMPLETED", 4))
    result = handler.handle(event("answered-1", "ANSWERED", 3))

    assert result.state_changed is False
    assert state(connection) == "completed"
    connection.close()


def test_normal_event_sequence_updates_agent(tmp_path):
    connection = make_call(tmp_path, "initiated")
    handler = ProviderEventHandler(connection)

    assert handler.handle(event("ringing-1", "RINGING", 2)).state == "ringing"
    assert connection.execute("SELECT current_state FROM agents").fetchone()[0] == "dialing"

    assert handler.handle(event("answered-1", "ANSWERED", 3)).state == "answered"
    assert connection.execute("SELECT current_state FROM agents").fetchone()[0] == "connected"

    assert handler.handle(event("connected-1", "CONNECTED", 4)).state == "connected"
    assert handler.handle(event("completed-1", "COMPLETED", 5)).state == "completed"
    agent = connection.execute("SELECT current_state, current_call_id FROM agents").fetchone()
    assert (agent[0], agent[1]) == ("available", None)
    connection.close()


def test_worker_crash_before_commit_does_not_claim_event(tmp_path):
    base_connection = make_call(tmp_path, "ringing")

    class CrashingConnection:
        row_factory = sqlite3.Row

        def __init__(self, connection):
            self.connection = connection

        def execute(self, query, parameters=()):
            return self.connection.execute(query, parameters)

        def commit(self):
            self.connection.rollback()
            raise sqlite3.Error("simulated worker crash")

        def rollback(self):
            return self.connection.rollback()

    connection = CrashingConnection(base_connection)
    handler = ProviderEventHandler(connection)
    result = handler.handle(event("answered-crash", "ANSWERED", 2))

    assert result.processed is False
    assert state(base_connection) == "ringing"
    assert base_connection.execute("SELECT COUNT(*) FROM processed_provider_events").fetchone()[0] == 0
    base_connection.close()


def test_unknown_provider_event_is_rejected_safely(tmp_path):
    connection = make_call(tmp_path, "ringing")

    result = ProviderEventHandler(connection).handle(
        {
            "event_id": "unknown-1",
            "event_type": "PROVIDER_MYSTERY_EVENT",
            "payload": {"call_id": "call-1", "sequence": 2},
        }
    )

    assert result.processed is False
    assert "Invalid provider event" in result.reason
    assert state(connection) == "ringing"
    connection.close()


def test_malformed_sequence_is_rejected_safely(tmp_path):
    connection = make_call(tmp_path, "ringing")

    result = ProviderEventHandler(connection).handle(
        {
            "event_id": "bad-sequence-1",
            "event_type": "ANSWERED",
            "payload": {"call_id": "call-1", "sequence": "not-a-number"},
        }
    )

    assert result.processed is False
    assert "Invalid provider event" in result.reason
    assert state(connection) == "ringing"
    connection.close()
