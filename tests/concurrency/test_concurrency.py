from __future__ import annotations

import sqlite3
import threading

from app.database.database import initialize_database
from app.database.transactions import reserve_agent, reserve_borrower
from app.dialer.call_allocator import CallAllocator


def _create_database(tmp_path, agent_count: int, borrower_count: int) -> str:
    db_path = str(tmp_path / "concurrency.db")
    connection = sqlite3.connect(db_path, timeout=30)
    initialize_database(connection)
    connection.execute("INSERT INTO campaigns (id, name) VALUES ('campaign-1', 'Concurrency')")
    connection.executemany(
        "INSERT INTO agents (id, name, current_state) VALUES (?, ?, 'available')",
        [(f"agent-{index}", f"Agent {index}") for index in range(agent_count)],
    )
    connection.executemany(
        """
        INSERT INTO borrowers (id, name, phone_number, campaign_id, status)
        VALUES (?, ?, ?, 'campaign-1', 'new')
        """,
        [
            (f"borrower-{index}", f"Borrower {index}", f"+100{index:04d}")
            for index in range(borrower_count)
        ],
    )
    connection.commit()
    connection.close()
    return db_path


def _run_workers(worker_count: int, worker_function):
    barrier = threading.Barrier(worker_count)
    results = []
    errors = []
    results_lock = threading.Lock()

    def worker(index: int):
        try:
            barrier.wait(timeout=10)
            result = worker_function(index)
            with results_lock:
                results.append(result)
        except Exception as exc:  # pragma: no cover - turns thread failures into test failures
            with results_lock:
                errors.append(exc)

    threads = [threading.Thread(target=worker, args=(index,)) for index in range(worker_count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert all(not thread.is_alive() for thread in threads)
    assert not errors, errors
    return results


def _reserve_agent_worker(db_path: str, agent_id: str, index: int) -> bool:
    connection = sqlite3.connect(db_path, timeout=30)
    try:
        return reserve_agent(agent_id, connection)
    finally:
        connection.close()


def _reserve_borrower_worker(db_path: str, borrower_id: str, index: int) -> bool:
    connection = sqlite3.connect(db_path, timeout=30)
    try:
        return reserve_borrower(borrower_id, connection)
    finally:
        connection.close()


def test_two_workers_reserve_same_agent_simultaneously(tmp_path):
    db_path = _create_database(tmp_path, agent_count=1, borrower_count=1)

    results = _run_workers(
        2,
        lambda index: _reserve_agent_worker(db_path, "agent-0", index),
    )

    assert results.count(True) == 1
    assert results.count(False) == 1
    connection = sqlite3.connect(db_path)
    assert connection.execute(
        "SELECT COUNT(*) FROM agents WHERE current_state = 'reserved'"
    ).fetchone()[0] == 1
    connection.close()


def test_ten_workers_reserve_same_agent_simultaneously(tmp_path):
    db_path = _create_database(tmp_path, agent_count=1, borrower_count=1)

    results = _run_workers(
        10,
        lambda index: _reserve_agent_worker(db_path, "agent-0", index),
    )

    assert results.count(True) == 1
    assert results.count(False) == 9
    connection = sqlite3.connect(db_path)
    assert connection.execute(
        "SELECT current_state FROM agents WHERE id = 'agent-0'"
    ).fetchone()[0] == "reserved"
    connection.close()


def test_workers_reserve_different_agents_simultaneously(tmp_path):
    worker_count = 10
    db_path = _create_database(tmp_path, agent_count=worker_count, borrower_count=1)

    results = _run_workers(
        worker_count,
        lambda index: _reserve_agent_worker(db_path, f"agent-{index}", index),
    )

    assert results == [True] * worker_count
    connection = sqlite3.connect(db_path)
    assert connection.execute(
        "SELECT COUNT(*) FROM agents WHERE current_state = 'reserved'"
    ).fetchone()[0] == worker_count
    connection.close()


def test_workers_reserve_same_borrower_simultaneously(tmp_path):
    db_path = _create_database(tmp_path, agent_count=10, borrower_count=1)

    results = _run_workers(
        10,
        lambda index: _reserve_borrower_worker(db_path, "borrower-0", index),
    )

    assert results.count(True) == 1
    assert results.count(False) == 9
    connection = sqlite3.connect(db_path)
    assert connection.execute(
        "SELECT COUNT(*) FROM borrowers WHERE status = 'reserved'"
    ).fetchone()[0] == 1
    connection.close()


def test_workers_create_calls_without_duplicate_active_calls(tmp_path):
    worker_count = 10
    db_path = _create_database(tmp_path, agent_count=worker_count, borrower_count=worker_count)

    def allocate_worker(index: int):
        connection = sqlite3.connect(db_path, timeout=30)
        try:
            return CallAllocator(connection).allocate("test-provider", "campaign-1")
        finally:
            connection.close()

    results = _run_workers(worker_count, allocate_worker)
    successful = [result for result in results if result.success]

    assert len(successful) >= 1
    assert len({result.call_id for result in successful}) == len(successful)
    assert len({result.agent_id for result in successful}) == len(successful)
    assert len({result.borrower_id for result in successful}) == len(successful)

    connection = sqlite3.connect(db_path)
    active_calls = connection.execute(
        """
        SELECT agent_id, borrower_id, COUNT(*)
        FROM calls
        WHERE current_state IN ('reserved', 'initiated', 'ringing', 'answered', 'connected')
        GROUP BY agent_id, borrower_id
        """
    ).fetchall()
    assert all(row[2] == 1 for row in active_calls)
    assert connection.execute("SELECT COUNT(*) FROM calls").fetchone()[0] == len(successful)

    reserved_agents = connection.execute(
        "SELECT COUNT(*) FROM agents WHERE current_state = 'reserved'"
    ).fetchone()[0]
    reserved_borrowers = connection.execute(
        "SELECT COUNT(*) FROM borrowers WHERE status = 'reserved'"
    ).fetchone()[0]
    assert reserved_agents == len(successful)
    assert reserved_borrowers == len(successful)
    connection.close()
