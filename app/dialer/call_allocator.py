from __future__ import annotations

import sqlite3
import uuid
from dataclasses import dataclass

from app.database.database import get_connection, initialize_database
from app.database.transactions import (
    release_agent_reservation,
    release_borrower_reservation,
    reserve_agent,
    reserve_borrower,
)


@dataclass
class AllocationResult:
    success: bool
    agent_id: str | None = None
    borrower_id: str | None = None
    call_id: str | None = None
    message: str = ""


class CallAllocator:
    """Create a simple call allocation while preserving atomic reservations."""

    def __init__(self, connection: sqlite3.Connection | None = None):
        self.connection = connection or initialize_database(get_connection())

    def allocate(
        self,
        provider_name: str = "demo_provider",
        campaign_id: str | None = None,
    ) -> AllocationResult:
        conn = self.connection
        if getattr(conn, "row_factory", None) is None:
            conn.row_factory = sqlite3.Row

        agent_row = conn.execute(
            "SELECT id FROM agents WHERE current_state = 'available' ORDER BY updated_at ASC LIMIT 1"
        ).fetchone()
        if agent_row is None:
            return AllocationResult(success=False, message="No available agent")

        agent_id = agent_row[0] if isinstance(agent_row, tuple) else agent_row["id"]

        if campaign_id is None:
            borrower_row = conn.execute(
                "SELECT id FROM borrowers WHERE status IN ('new', 'contacted') "
                "ORDER BY updated_at ASC LIMIT 1"
            ).fetchone()
        else:
            borrower_row = conn.execute(
                "SELECT id FROM borrowers WHERE campaign_id = ? "
                "AND status IN ('new', 'contacted') ORDER BY updated_at ASC LIMIT 1",
                (campaign_id,),
            ).fetchone()
        if borrower_row is None:
            return AllocationResult(success=False, message="No available borrower")

        borrower_id = borrower_row[0] if isinstance(borrower_row, tuple) else borrower_row["id"]

        if not reserve_agent(agent_id, conn):
            return AllocationResult(success=False, agent_id=agent_id, message="Agent already reserved")

        if not reserve_borrower(borrower_id, conn):
            release_agent_reservation(agent_id, conn)
            return AllocationResult(success=False, agent_id=agent_id, borrower_id=borrower_id, message="Borrower already reserved")

        call_id = str(uuid.uuid4())
        provider_call_id = f"{provider_name}-{uuid.uuid4()}"

        try:
            conn.execute(
                """
                INSERT INTO calls (
                    id, agent_id, borrower_id, provider_name, current_state,
                    created_at, updated_at, started_at, provider_call_id, event_id, event_version, sequence_number
                )
                VALUES (?, ?, ?, ?, 'reserved', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, ?, ?, 1, 1)
                """,
                (call_id, agent_id, borrower_id, provider_name, provider_call_id, f"alloc-{call_id}"),
            )

            conn.execute(
                "UPDATE agents SET current_state = 'reserved', updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (agent_id,),
            )

            conn.execute(
                "UPDATE borrowers SET status = 'reserved', updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (borrower_id,),
            )

            conn.commit()
            return AllocationResult(
                success=True,
                agent_id=agent_id,
                borrower_id=borrower_id,
                call_id=call_id,
                message="Allocation created",
            )
        except sqlite3.Error:
            conn.rollback()
            release_agent_reservation(agent_id, conn)
            release_borrower_reservation(borrower_id, conn)
            return AllocationResult(success=False, agent_id=agent_id, borrower_id=borrower_id, message="Allocation failed")
