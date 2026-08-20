import sqlite3
import threading

from app.database.database import initialize_database
from app.dialer.progressive_dialer import ProgressiveDialer
from app.providers.base_provider import BaseProvider, ProviderEvent
from app.providers.provider_a import ProviderA
from app.safety.safety_controller import SafetyController


def seed_database(db_path, agents=1, borrowers=1):
    conn = sqlite3.connect(db_path, timeout=30)
    initialize_database(conn)
    conn.executemany(
        "INSERT INTO agents (id, name, current_state) VALUES (?, ?, 'available')",
        [(f"agent-{index}", f"Agent {index}") for index in range(agents)],
    )
    conn.execute("INSERT INTO campaigns (id, name) VALUES ('campaign-1', 'Campaign')")
    conn.executemany(
        "INSERT INTO borrowers (id, name, phone_number, campaign_id, status) VALUES (?, ?, ?, 'campaign-1', 'new')",
        [(f"borrower-{index}", f"Borrower {index}", f"+100000{index}") for index in range(borrowers)],
    )
    conn.commit()
    conn.close()


def test_five_agents_limit_active_calls(tmp_path):
    db_path = str(tmp_path / "dialer.db")
    seed_database(db_path, agents=5, borrowers=6)

    results = []
    for index in range(6):
        conn = sqlite3.connect(db_path, timeout=30)
        results.append(ProgressiveDialer(ProviderA(), conn).dial_next())
        conn.close()

    assert sum(result.success for result in results) == 5
    conn = sqlite3.connect(db_path)
    assert conn.execute("SELECT COUNT(*) FROM calls WHERE current_state = 'ringing'").fetchone()[0] == 5
    conn.close()


def test_no_agents(tmp_path):
    db_path = str(tmp_path / "dialer.db")
    seed_database(db_path, agents=0, borrowers=1)
    conn = sqlite3.connect(db_path)
    result = ProgressiveDialer(ProviderA(), conn).dial_next()
    assert result.success is False
    assert result.message == "No available agent"
    conn.close()


def test_no_borrowers(tmp_path):
    db_path = str(tmp_path / "dialer.db")
    seed_database(db_path, agents=1, borrowers=0)
    conn = sqlite3.connect(db_path)
    result = ProgressiveDialer(ProviderA(), conn).dial_next()
    assert result.success is False
    assert result.message == "No available borrower"
    assert conn.execute("SELECT current_state FROM agents").fetchone()[0] == "available"
    conn.close()


def test_provider_failure_releases_reservations(tmp_path):
    db_path = str(tmp_path / "dialer.db")
    seed_database(db_path)
    conn = sqlite3.connect(db_path)
    result = ProgressiveDialer(FailingProvider(), conn).dial_next()
    assert result.success is False
    assert conn.execute("SELECT current_state FROM agents").fetchone()[0] == "available"
    assert conn.execute("SELECT status FROM borrowers").fetchone()[0] == "new"
    conn.close()


def test_agent_disappears_during_setup(tmp_path):
    db_path = str(tmp_path / "dialer.db")
    seed_database(db_path)
    conn = sqlite3.connect(db_path)
    result = ProgressiveDialer(ProviderA(), conn, DisappearingSafetyController(conn)).dial_next()
    assert result.success is False
    assert "disappeared" in result.message
    assert conn.execute("SELECT status FROM borrowers").fetchone()[0] == "new"
    conn.close()


def test_concurrent_workers(tmp_path):
    db_path = str(tmp_path / "dialer.db")
    seed_database(db_path, agents=2, borrowers=2)
    results = []

    def worker():
        conn = sqlite3.connect(db_path, timeout=30)
        results.append(ProgressiveDialer(ProviderA(), conn).dial_next().success)
        conn.close()

    threads = [threading.Thread(target=worker) for _ in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sum(results) == 2


class FailingProvider(BaseProvider):
    name = "failing_provider"

    @property
    def is_healthy(self):
        return False

    def initiate_call(self, borrower_id, phone_number):
        raise TimeoutError("provider failure")

    def cancel_call(self, provider_call_id):
        return True

    def fetch_events(self):
        return []


class DisappearingSafetyController:
    def __init__(self, connection):
        self.connection = connection
        self.disappeared = False

    def can_start_call(self, connection, agent_id, borrower_id):
        connection.execute("DELETE FROM agents WHERE id = ?", (agent_id,))
        connection.commit()
        return True

    def evaluate(self, requested_calls, connection, provider, **kwargs):
        return SafetyController().evaluate(
            requested_calls,
            connection,
            provider,
            **kwargs,
        )
