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
from app.providers.base_provider import BaseProvider, RetryPolicy
from app.safety.controller import SafetyController
from app.safety.safety_controller import SafetyDecision


@dataclass
class DialResult:
    success: bool
    agent_id: str | None = None
    borrower_id: str | None = None
    call_id: str | None = None
    provider_call_id: str | None = None
    message: str = ""


class ProgressiveDialer:
    """Start at most one active outbound call for each reserved agent."""

    def __init__(
        self,
        provider: BaseProvider,
        connection: sqlite3.Connection | None = None,
        safety_controller: SafetyController | None = None,
        retry_policy: RetryPolicy | None = None,
    ):
        self.provider = provider
        self.connection = connection or initialize_database(get_connection())
        self.safety_controller = safety_controller or SafetyController()
        self.retry_policy = retry_policy or RetryPolicy()

    def dial_next(self) -> DialResult:
        conn = self.connection
        if not self.provider.is_healthy:
            return DialResult(success=False, message="Provider is unhealthy")

        if not self.retry_policy.can_attempt(0):
            return DialResult(success=False, message="Provider retry limit reached")
        if getattr(conn, "row_factory", None) is None:
            conn.row_factory = sqlite3.Row

        safety_result = self.safety_controller.evaluate(1, conn, self.provider)
        if safety_result.decision == SafetyDecision.REJECT:
            return DialResult(success=False, message=safety_result.reason)

        agent_rows = conn.execute(
            "SELECT id FROM agents WHERE current_state = 'available' ORDER BY updated_at ASC"
        ).fetchall()
        if not agent_rows:
            return DialResult(success=False, message="No available agent")

        agent_id = None
        for agent_row in agent_rows:
            candidate_id = agent_row[0] if isinstance(agent_row, tuple) else agent_row["id"]
            if reserve_agent(candidate_id, conn):
                agent_id = candidate_id
                break

        if agent_id is None:
            return DialResult(success=False, message="No available agent")

        borrower_row = conn.execute(
            "SELECT id, phone_number FROM borrowers WHERE status IN ('new', 'contacted') ORDER BY updated_at ASC LIMIT 1"
        ).fetchone()
        if borrower_row is None:
            release_agent_reservation(agent_id, conn)
            return DialResult(success=False, message="No available borrower")
        borrower_id = borrower_row[0] if isinstance(borrower_row, tuple) else borrower_row["id"]
        phone_number = borrower_row[1] if isinstance(borrower_row, tuple) else borrower_row["phone_number"]

        if not reserve_borrower(borrower_id, conn):
            release_agent_reservation(agent_id, conn)
            return DialResult(success=False, agent_id=agent_id, borrower_id=borrower_id, message="Borrower unavailable")

        call_id = str(uuid.uuid4())
        try:
            if not self.safety_controller.can_start_call(conn, agent_id, borrower_id):
                raise RuntimeError("Safety Controller rejected call")

            agent_check = conn.execute(
                "SELECT current_state FROM agents WHERE id = ?",
                (agent_id,),
            ).fetchone()
            if agent_check is None:
                raise RuntimeError("Agent disappeared during call setup")

            current_agent_state = agent_check[0] if isinstance(agent_check, tuple) else agent_check["current_state"]
            if current_agent_state != "reserved":
                raise RuntimeError("Agent is no longer reserved")

            conn.execute(
                """
                INSERT INTO calls (
                    id, agent_id, borrower_id, provider_name, current_state,
                    created_at, updated_at, started_at, event_id, event_version, sequence_number
                )
                VALUES (?, ?, ?, ?, 'initiated', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, ?, 1, 1)
                """,
                (call_id, agent_id, borrower_id, self.provider.name, f"init-{call_id}"),
            )
            conn.commit()

            provider_call_id = self.provider.initiate_call(borrower_id, phone_number)
            self.provider.record_success()
            conn.execute(
                """
                UPDATE calls
                SET provider_call_id = ?, current_state = 'ringing', updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (provider_call_id, call_id),
            )
            conn.commit()
            return DialResult(
                success=True,
                agent_id=agent_id,
                borrower_id=borrower_id,
                call_id=call_id,
                provider_call_id=provider_call_id,
                message="Call initiated",
            )
        except (sqlite3.Error, RuntimeError, TimeoutError) as exc:
            self.provider.record_failure()
            conn.rollback()
            conn.execute(
                """
                UPDATE calls
                SET current_state = 'failed', ended_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (call_id,),
            )
            conn.commit()
            release_agent_reservation(agent_id, conn)
            release_borrower_reservation(borrower_id, conn)
            return DialResult(
                success=False,
                agent_id=agent_id,
                borrower_id=borrower_id,
                call_id=call_id,
                message=str(exc),
            )
