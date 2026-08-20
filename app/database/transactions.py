from __future__ import annotations

import sqlite3

from app.database.database import get_connection, initialize_database


def reserve_agent(agent_id: str, connection: sqlite3.Connection | None = None) -> bool:
    """Reserve an agent atomically if it is currently available.

    Returns True when the reservation succeeds, False when the agent is already reserved or unavailable.
    """
    conn = connection or initialize_database(get_connection())
    if conn.row_factory is None:
        conn.row_factory = sqlite3.Row

    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT current_state FROM agents WHERE id = ?",
            (agent_id,),
        ).fetchone()

        if row is None:
            conn.rollback()
            return False

        current_state = row[0] if isinstance(row, tuple) else row["current_state"]
        if current_state != "available":
            conn.rollback()
            return False

        cursor = conn.execute(
            """
            UPDATE agents
            SET current_state = 'reserved', reservation_started_at = CURRENT_TIMESTAMP,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = ? AND current_state = 'available'
            """,
            (agent_id,),
        )

        if cursor.rowcount != 1:
            conn.rollback()
            return False

        conn.commit()
        return True
    except sqlite3.Error:
        conn.rollback()
        return False


def reserve_borrower(borrower_id: str, connection: sqlite3.Connection | None = None) -> bool:
    """Reserve a borrower if it is still eligible for calling."""
    conn = connection or initialize_database(get_connection())
    if conn.row_factory is None:
        conn.row_factory = sqlite3.Row

    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT status FROM borrowers WHERE id = ?",
            (borrower_id,),
        ).fetchone()

        if row is None:
            conn.rollback()
            return False

        current_status = row[0] if isinstance(row, tuple) else row["status"]
        if current_status not in {"new", "contacted"}:
            conn.rollback()
            return False

        cursor = conn.execute(
            """
            UPDATE borrowers
            SET status = 'reserved', reservation_started_at = CURRENT_TIMESTAMP,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = ? AND status IN ('new', 'contacted')
            """,
            (borrower_id,),
        )

        if cursor.rowcount != 1:
            conn.rollback()
            return False

        conn.commit()
        return True
    except sqlite3.Error:
        conn.rollback()
        return False


def release_agent_reservation(agent_id: str, connection: sqlite3.Connection | None = None) -> bool:
    conn = connection or initialize_database(get_connection())
    try:
        cursor = conn.execute(
            "UPDATE agents SET current_state = 'available', reservation_started_at = NULL, "
            "current_call_id = NULL, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (agent_id,),
        )
        conn.commit()
        return cursor.rowcount == 1
    except sqlite3.Error:
        conn.rollback()
        return False


def release_borrower_reservation(borrower_id: str, connection: sqlite3.Connection | None = None) -> bool:
    conn = connection or initialize_database(get_connection())
    try:
        cursor = conn.execute(
            "UPDATE borrowers SET status = 'new', reservation_started_at = NULL, "
            "updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (borrower_id,),
        )
        conn.commit()
        return cursor.rowcount == 1
    except sqlite3.Error:
        conn.rollback()
        return False
