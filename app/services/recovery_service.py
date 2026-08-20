from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from app.database.database import get_connection, initialize_database


@dataclass(frozen=True)
class RecoveryResult:
    stale_calls_recovered: int
    stale_agents_recovered: int
    stale_borrowers_recovered: int


class RecoveryService:
    """Recover reservations left behind by an interrupted worker."""

    def __init__(
        self,
        connection: sqlite3.Connection | None = None,
        reservation_timeout_seconds: int = 300,
    ):
        self.connection = connection or initialize_database(get_connection())
        self.reservation_timeout_seconds = reservation_timeout_seconds

    def recover(self) -> RecoveryResult:
        conn = self.connection
        if getattr(conn, "row_factory", None) is None:
            conn.row_factory = sqlite3.Row

        try:
            conn.execute("BEGIN IMMEDIATE")
            stale_calls = conn.execute(
                """
                SELECT id, agent_id, borrower_id
                FROM calls
                WHERE current_state IN ('reserved', 'initiated')
                  AND (julianday('now') - julianday(updated_at)) * 86400 >= ?
                """,
                (self.reservation_timeout_seconds,),
            ).fetchall()

            for call in stale_calls:
                conn.execute(
                    """
                    UPDATE calls
                    SET current_state = 'failed', ended_at = CURRENT_TIMESTAMP,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                    """,
                    (call["id"],),
                )
                conn.execute(
                    """
                    UPDATE agents
                    SET current_state = 'available', current_call_id = NULL,
                        reservation_started_at = NULL, updated_at = CURRENT_TIMESTAMP
                    WHERE id = ? AND current_state = 'reserved'
                    """,
                    (call["agent_id"],),
                )
                conn.execute(
                    """
                    UPDATE borrowers
                    SET status = 'new', reservation_started_at = NULL,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE id = ? AND status = 'reserved'
                    """,
                    (call["borrower_id"],),
                )

            stale_agents = conn.execute(
                """
                UPDATE agents
                SET current_state = 'available', current_call_id = NULL,
                    reservation_started_at = NULL, updated_at = CURRENT_TIMESTAMP
                WHERE current_state = 'reserved'
                  AND (julianday('now') - julianday(
                      COALESCE(reservation_started_at, updated_at)
                  )) * 86400 >= ?
                  AND id NOT IN (
                      SELECT agent_id FROM calls
                      WHERE current_state IN ('reserved', 'initiated')
                  )
                """,
                (self.reservation_timeout_seconds,),
            ).rowcount

            stale_borrowers = conn.execute(
                """
                UPDATE borrowers
                SET status = 'new', reservation_started_at = NULL,
                    updated_at = CURRENT_TIMESTAMP
                WHERE status = 'reserved'
                  AND (julianday('now') - julianday(
                      COALESCE(reservation_started_at, updated_at)
                  )) * 86400 >= ?
                  AND id NOT IN (
                      SELECT borrower_id FROM calls
                      WHERE current_state IN ('reserved', 'initiated')
                  )
                """,
                (self.reservation_timeout_seconds,),
            ).rowcount

            conn.commit()
            return RecoveryResult(len(stale_calls), stale_agents, stale_borrowers)
        except sqlite3.Error:
            conn.rollback()
            raise
