from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Any

from app.database.database import get_connection, initialize_database
from app.events.event_ordering import EventState, is_stale_event
from app.events.idempotency import EventIdempotencyStore


@dataclass(frozen=True)
class EventHandleResult:
    processed: bool
    state_changed: bool
    call_id: str
    state: str | None
    reason: str


class ProviderEventHandler:
    """Apply provider events atomically and safely handle retries and stale events."""

    def __init__(self, connection: sqlite3.Connection | None = None):
        self.connection = connection or initialize_database(get_connection())

    def handle(self, event: Any) -> EventHandleResult:
        try:
            event_id, provider_name, event_type, payload = self._normalize_event(event)
            event_state = EventState(event_type.lower())
            call_id = str(payload.get("call_id", ""))
            sequence = payload.get("sequence")
            sequence = int(sequence) if sequence is not None else None
        except (KeyError, TypeError, ValueError) as exc:
            return EventHandleResult(
                False,
                False,
                "",
                None,
                f"Invalid provider event: {exc}",
            )

        if not call_id:
            return EventHandleResult(False, False, "", None, "Event has no call ID")

        conn = self.connection
        if getattr(conn, "row_factory", None) is None:
            conn.row_factory = sqlite3.Row

        try:
            conn.execute("BEGIN IMMEDIATE")
            call = conn.execute(
                "SELECT * FROM calls WHERE id = ? OR provider_call_id = ?",
                (call_id, call_id),
            ).fetchone()
            if call is None:
                conn.rollback()
                return EventHandleResult(False, False, call_id, None, "Call not found")

            resolved_call_id = call["id"] if not isinstance(call, tuple) else call[0]
            current_state = call["current_state"] if not isinstance(call, tuple) else call[4]
            current_sequence = call["sequence_number"] if not isinstance(call, tuple) else call[13]

            idempotency = EventIdempotencyStore(conn)
            if not idempotency.claim(event_id, provider_name, event_type, payload):
                conn.rollback()
                return EventHandleResult(False, False, resolved_call_id, current_state, "Duplicate event")

            if is_stale_event(
                current_state,
                event_state,
                event_sequence=sequence,
                current_sequence=current_sequence,
            ):
                conn.commit()
                return EventHandleResult(True, False, resolved_call_id, current_state, "Stale event ignored")

            next_state = event_state.value
            next_sequence = max(current_sequence, sequence or current_sequence)
            conn.execute(
                """
                UPDATE calls
                SET current_state = ?, event_id = ?, event_version = event_version + 1,
                    sequence_number = ?, updated_at = CURRENT_TIMESTAMP,
                    connected_at = CASE WHEN ? IN ('answered', 'connected') AND connected_at IS NULL
                                        THEN CURRENT_TIMESTAMP ELSE connected_at END,
                    ended_at = CASE WHEN ? IN ('completed', 'failed', 'cancelled') AND ended_at IS NULL
                                    THEN CURRENT_TIMESTAMP ELSE ended_at END
                WHERE id = ?
                """,
                (
                    next_state,
                    event_id,
                    next_sequence,
                    next_state,
                    next_state,
                    resolved_call_id,
                ),
            )

            agent_state = self._agent_state_for_event(event_state)
            if agent_state is None:
                conn.execute(
                    """
                    UPDATE agents
                    SET current_state = 'available', current_call_id = NULL, updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                    """,
                    (call["agent_id"] if not isinstance(call, tuple) else call[1],),
                )
                borrower_status = (
                    "completed"
                    if event_state == EventState.COMPLETED
                    else "new"
                )
                conn.execute(
                    """
                    UPDATE borrowers
                    SET status = ?, reservation_started_at = NULL,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                    """,
                    (
                        borrower_status,
                        call["borrower_id"] if not isinstance(call, tuple) else call[2],
                    ),
                )
            else:
                conn.execute(
                    """
                    UPDATE agents
                    SET current_state = ?, current_call_id = ?, updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                    """,
                    (
                        agent_state,
                        resolved_call_id,
                        call["agent_id"] if not isinstance(call, tuple) else call[1],
                    ),
                )

            conn.commit()
            return EventHandleResult(True, True, resolved_call_id, next_state, "Event applied")
        except (sqlite3.Error, ValueError) as exc:
            conn.rollback()
            return EventHandleResult(False, False, call_id, None, f"Event rejected: {exc}")

    @staticmethod
    def _agent_state_for_event(event_state: EventState) -> str | None:
        if event_state == EventState.RINGING:
            return "dialing"
        if event_state in {EventState.ANSWERED, EventState.CONNECTED}:
            return "connected"
        return None

    @staticmethod
    def _normalize_event(event: Any) -> tuple[str, str, str, dict[str, Any]]:
        if isinstance(event, dict):
            payload = dict(event.get("payload", {}))
            event_id = str(event["event_id"])
            provider_name = str(event.get("provider_name", "unknown"))
            event_type = str(event["event_type"]).upper()
            return event_id, provider_name, event_type, payload

        payload = dict(event.payload)
        return (
            str(event.event_id),
            str(event.provider_name),
            str(event.event_type).upper(),
            payload,
        )
