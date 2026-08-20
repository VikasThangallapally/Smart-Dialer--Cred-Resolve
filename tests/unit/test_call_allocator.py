import sqlite3

from app.database.database import initialize_database
from app.dialer.call_allocator import CallAllocator


def _seed_agent_and_borrower(db_path: str, agent_id: str = "agent-1", borrower_id: str = "borrower-1"):
    conn = sqlite3.connect(db_path, timeout=30)
    try:
        initialize_database(conn)
        conn.execute(
            "INSERT OR REPLACE INTO agents (id, name, current_state, created_at, updated_at) VALUES (?, ?, 'available', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
            (agent_id, "Agent One"),
        )
        conn.execute(
            "INSERT OR REPLACE INTO campaigns (id, name, status, created_at, updated_at) VALUES (?, ?, 'active', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
            ("campaign-1", "Campaign One"),
        )
        conn.execute(
            "INSERT OR REPLACE INTO borrowers (id, name, phone_number, campaign_id, status, created_at, updated_at) VALUES (?, ?, ?, ?, 'new', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
            (borrower_id, "Borrower One", "+123456789", "campaign-1"),
        )
        conn.commit()
    finally:
        conn.close()


def test_successful_allocation(tmp_path):
    db_path = str(tmp_path / "smart_dialer.db")
    _seed_agent_and_borrower(db_path)

    conn = sqlite3.connect(db_path, timeout=30)
    allocator = CallAllocator(conn)

    result = allocator.allocate("demo_provider")

    assert result.success is True
    assert result.agent_id == "agent-1"
    assert result.borrower_id == "borrower-1"
    assert result.call_id is not None

    agent_row = conn.execute("SELECT current_state FROM agents WHERE id = ?", ("agent-1",)).fetchone()
    borrower_row = conn.execute("SELECT status FROM borrowers WHERE id = ?", ("borrower-1",)).fetchone()
    call_row = conn.execute("SELECT current_state, provider_name FROM calls WHERE id = ?", (result.call_id,)).fetchone()

    assert agent_row[0] == "reserved"
    assert borrower_row[0] == "reserved"
    assert call_row[0] == "reserved"
    assert call_row[1] == "demo_provider"

    conn.close()


def test_no_available_agent(tmp_path):
    db_path = str(tmp_path / "smart_dialer.db")
    _seed_agent_and_borrower(db_path, agent_id="agent-2")

    conn = sqlite3.connect(db_path, timeout=30)
    initialize_database(conn)
    conn.execute("UPDATE agents SET current_state = 'offline' WHERE id = 'agent-2'")
    conn.commit()

    allocator = CallAllocator(conn)
    result = allocator.allocate("demo_provider")

    assert result.success is False
    assert result.message == "No available agent"
    conn.close()


def test_no_available_borrower(tmp_path):
    db_path = str(tmp_path / "smart_dialer.db")
    _seed_agent_and_borrower(db_path)

    conn = sqlite3.connect(db_path, timeout=30)
    initialize_database(conn)
    conn.execute("UPDATE borrowers SET status = 'completed' WHERE id = 'borrower-1'")
    conn.commit()

    allocator = CallAllocator(conn)
    result = allocator.allocate("demo_provider")

    assert result.success is False
    assert result.message == "No available borrower"
    conn.close()


def test_failed_allocation_releases_reservations(tmp_path):
    db_path = str(tmp_path / "smart_dialer.db")
    _seed_agent_and_borrower(db_path)

    base_conn = sqlite3.connect(db_path, timeout=30)
    initialize_database(base_conn)

    base_conn.execute("UPDATE agents SET current_state = 'available' WHERE id = 'agent-1'")
    base_conn.execute("UPDATE borrowers SET status = 'new' WHERE id = 'borrower-1'")
    base_conn.commit()

    class FailingConnection:
        def __init__(self, connection):
            self._connection = connection
            self.row_factory = sqlite3.Row

        def execute(self, query, params=()):
            if "INSERT INTO calls" in query:
                raise sqlite3.Error("simulated insert failure")
            return self._connection.execute(query, params)

        def commit(self):
            return self._connection.commit()

        def rollback(self):
            return self._connection.rollback()

        def close(self):
            return self._connection.close()

        def __getattr__(self, name):
            return getattr(self._connection, name)

    conn = FailingConnection(base_conn)
    allocator = CallAllocator(conn)

    result = allocator.allocate("demo_provider")

    assert result.success is False
    assert result.message == "Allocation failed"

    agent_state = base_conn.execute("SELECT current_state FROM agents WHERE id = 'agent-1'").fetchone()[0]
    borrower_status = base_conn.execute("SELECT status FROM borrowers WHERE id = 'borrower-1'").fetchone()[0]
    assert agent_state == "available"
    assert borrower_status == "new"

    base_conn.close()


def test_duplicate_allocation_prevention(tmp_path):
    db_path = str(tmp_path / "smart_dialer.db")
    _seed_agent_and_borrower(db_path)

    conn1 = sqlite3.connect(db_path, timeout=30)
    conn2 = sqlite3.connect(db_path, timeout=30)

    allocator1 = CallAllocator(conn1)
    allocator2 = CallAllocator(conn2)

    result1 = allocator1.allocate("provider-a")
    result2 = allocator2.allocate("provider-b")

    assert result1.success is True
    assert result2.success is False
    assert result2.message in {"No available agent", "Agent already reserved", "Borrower already reserved"}

    conn1.close()
    conn2.close()


def test_concurrent_workers(tmp_path):
    db_path = str(tmp_path / "smart_dialer.db")
    _seed_agent_and_borrower(db_path)

    import threading

    results = []
    errors = []

    def worker(prefix: str):
        try:
            conn = sqlite3.connect(db_path, timeout=30)
            result = CallAllocator(conn).allocate(prefix)
            results.append(result.success)
            conn.close()
        except Exception as exc:  # pragma: no cover
            errors.append(str(exc))

    threads = [threading.Thread(target=worker, args=(f"provider-{i}",)) for i in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sum(results) == 1, results
    assert not errors
