import sqlite3

from app.database.database import initialize_database
from app.services.recovery_service import RecoveryService


OLD_TIMESTAMP = "2000-01-01 00:00:00"


def seed_database(tmp_path):
    connection = sqlite3.connect(str(tmp_path / "recovery.db"))
    initialize_database(connection)
    connection.execute(
        "INSERT INTO campaigns (id, name) VALUES ('campaign-1', 'Campaign')"
    )
    connection.execute(
        """
        INSERT INTO agents (id, name, current_state, reservation_started_at, updated_at)
        VALUES ('agent-1', 'Agent', 'reserved', ?, ?)
        """,
        (OLD_TIMESTAMP, OLD_TIMESTAMP),
    )
    connection.execute(
        """
        INSERT INTO borrowers (id, name, phone_number, campaign_id, status, reservation_started_at, updated_at)
        VALUES ('borrower-1', 'Borrower', '+100', 'campaign-1', 'reserved', ?, ?)
        """,
        (OLD_TIMESTAMP, OLD_TIMESTAMP),
    )
    connection.commit()
    return connection


def test_recovery_marks_call_failed_and_releases_resources(tmp_path):
    connection = seed_database(tmp_path)
    connection.execute(
        """
        INSERT INTO calls (
            id, agent_id, borrower_id, provider_name, current_state,
            created_at, updated_at, started_at
        ) VALUES ('call-1', 'agent-1', 'borrower-1', 'provider_a', 'initiated', ?, ?, ?)
        """,
        (OLD_TIMESTAMP, OLD_TIMESTAMP, OLD_TIMESTAMP),
    )
    connection.commit()

    result = RecoveryService(connection, reservation_timeout_seconds=1).recover()

    assert result.stale_calls_recovered == 1
    assert connection.execute("SELECT current_state FROM calls").fetchone()[0] == "failed"
    assert connection.execute("SELECT current_state FROM agents").fetchone()[0] == "available"
    assert connection.execute("SELECT status FROM borrowers").fetchone()[0] == "new"
    connection.close()


def test_recovery_releases_orphaned_stale_agent_and_borrower(tmp_path):
    connection = seed_database(tmp_path)

    result = RecoveryService(connection, reservation_timeout_seconds=1).recover()

    assert result.stale_calls_recovered == 0
    assert result.stale_agents_recovered == 1
    assert result.stale_borrowers_recovered == 1
    assert connection.execute("SELECT current_state FROM agents").fetchone()[0] == "available"
    assert connection.execute("SELECT status FROM borrowers").fetchone()[0] == "new"
    connection.close()


def test_recent_reservations_are_not_recovered(tmp_path):
    connection = seed_database(tmp_path)
    connection.execute(
        "UPDATE agents SET reservation_started_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP"
    )
    connection.execute(
        "UPDATE borrowers SET reservation_started_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP"
    )
    connection.commit()

    result = RecoveryService(connection, reservation_timeout_seconds=3600).recover()

    assert result == result.__class__(0, 0, 0)
    assert connection.execute("SELECT current_state FROM agents").fetchone()[0] == "reserved"
    assert connection.execute("SELECT status FROM borrowers").fetchone()[0] == "reserved"
    connection.close()
