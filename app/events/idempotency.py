from __future__ import annotations

import json
import sqlite3
from typing import Any


class EventIdempotencyStore:
    """Persists provider event IDs so retries are harmless."""

    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    def claim(
        self,
        event_id: str,
        provider_name: str,
        event_type: str,
        payload: dict[str, Any],
    ) -> bool:
        cursor = self.connection.execute(
            """
            INSERT OR IGNORE INTO processed_provider_events
                (id, provider_name, event_id, event_type, payload)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                event_id,
                provider_name,
                event_id,
                event_type,
                json.dumps(payload, sort_keys=True),
            ),
        )
        return cursor.rowcount == 1

    def is_processed(self, event_id: str) -> bool:
        row = self.connection.execute(
            "SELECT 1 FROM processed_provider_events WHERE event_id = ? LIMIT 1",
            (event_id,),
        ).fetchone()
        return row is not None
