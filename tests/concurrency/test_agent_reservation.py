import sqlite3
import threading

from app.database.database import get_db_path, initialize_database
from app.database.transactions import reserve_agent


def _seed_agent(agent_id: str, db_path: str) -> None:
    conn = sqlite3.connect(db_path, timeout=30)
    try:
        initialize_database(conn)
        conn.execute(
            "INSERT OR REPLACE INTO agents (id, name, current_state, created_at, updated_at) VALUES (?, ?, 'available', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
            (agent_id, "Agent 1"),
        )
        conn.commit()
    finally:
        conn.close()


def test_concurrent_agent_reservation_only_one_success(tmp_path):
    db_path = str(tmp_path / "smart_dialer.db")
    _seed_agent("agent-123", db_path)

    import os
    os.environ["SMART_DIALER_DB_PATH"] = db_path

    results = []
    barrier = threading.Barrier(2)

    def worker():
        barrier.wait()
        conn = sqlite3.connect(db_path, timeout=30)
        try:
            results.append(reserve_agent("agent-123", conn))
        finally:
            conn.close()

    t1 = threading.Thread(target=worker)
    t2 = threading.Thread(target=worker)

    t1.start()
    t2.start()
    t1.join()
    t2.join()

    assert results.count(True) == 1
    assert results.count(False) == 1

    final_conn = sqlite3.connect(db_path, timeout=30)
    try:
        row = final_conn.execute(
            "SELECT current_state FROM agents WHERE id = ?",
            ("agent-123",),
        ).fetchone()
        assert row is not None
        assert row[0] == "reserved"
    finally:
        final_conn.close()

    del os.environ["SMART_DIALER_DB_PATH"]
