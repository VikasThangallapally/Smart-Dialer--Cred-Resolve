from __future__ import annotations

import sqlite3

from app.database.database import get_connection, initialize_database


class AgentRepository:
    def __init__(self, connection: sqlite3.Connection | None = None):
        self.connection = connection or initialize_database(get_connection())

    def create(self, agent_id: str, name: str, current_state: str = "available") -> None:
        self.connection.execute(
            """
            INSERT OR REPLACE INTO agents (id, name, current_state, created_at, updated_at)
            VALUES (?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
            """,
            (agent_id, name, current_state),
        )
        self.connection.commit()

    def get_by_id(self, agent_id: str) -> sqlite3.Row | None:
        return self.connection.execute(
            "SELECT * FROM agents WHERE id = ?",
            (agent_id,),
        ).fetchone()

    def list_available(self) -> list[sqlite3.Row]:
        return self.connection.execute(
            "SELECT * FROM agents WHERE current_state = 'available' ORDER BY name"
        ).fetchall()

    def update_state(self, agent_id: str, current_state: str) -> None:
        self.connection.execute(
            """
            UPDATE agents
            SET current_state = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (current_state, agent_id),
        )
        self.connection.commit()


class CampaignRepository:
    def __init__(self, connection: sqlite3.Connection | None = None):
        self.connection = connection or initialize_database(get_connection())

    def create(self, campaign_id: str, name: str, status: str = "active") -> None:
        self.connection.execute(
            """
            INSERT OR REPLACE INTO campaigns (id, name, status, created_at, updated_at)
            VALUES (?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
            """,
            (campaign_id, name, status),
        )
        self.connection.commit()


class BorrowerRepository:
    def __init__(self, connection: sqlite3.Connection | None = None):
        self.connection = connection or initialize_database(get_connection())

    def create(
        self,
        borrower_id: str,
        name: str,
        phone_number: str,
        campaign_id: str,
        status: str = "new",
    ) -> None:
        self.connection.execute(
            """
            INSERT OR REPLACE INTO borrowers (id, name, phone_number, campaign_id, status, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
            """,
            (borrower_id, name, phone_number, campaign_id, status),
        )
        self.connection.commit()


class CallRepository:
    def __init__(self, connection: sqlite3.Connection | None = None):
        self.connection = connection or initialize_database(get_connection())

    def create(
        self,
        call_id: str,
        agent_id: str,
        borrower_id: str,
        provider_name: str,
        current_state: str = "queued",
        provider_call_id: str | None = None,
        event_id: str | None = None,
        event_version: int = 1,
        sequence_number: int = 0,
    ) -> None:
        self.connection.execute(
            """
            INSERT OR REPLACE INTO calls (
                id, agent_id, borrower_id, provider_name, current_state,
                created_at, updated_at, provider_call_id, event_id, event_version, sequence_number
            )
            VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, ?, ?, ?, ?)
            """,
            (
                call_id,
                agent_id,
                borrower_id,
                provider_name,
                current_state,
                provider_call_id,
                event_id,
                event_version,
                sequence_number,
            ),
        )
        self.connection.commit()


class ProcessedProviderEventRepository:
    def __init__(self, connection: sqlite3.Connection | None = None):
        self.connection = connection or initialize_database(get_connection())

    def create(self, event_id: str, provider_name: str, event_type: str, payload: str) -> None:
        self.connection.execute(
            """
            INSERT OR REPLACE INTO processed_provider_events (id, provider_name, event_id, event_type, payload, created_at)
            VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            """,
            (event_id, provider_name, event_id, event_type, payload),
        )
        self.connection.commit()

    def is_processed(self, event_id: str) -> bool:
        row = self.connection.execute(
            "SELECT 1 FROM processed_provider_events WHERE event_id = ? LIMIT 1",
            (event_id,),
        ).fetchone()
        return row is not None
