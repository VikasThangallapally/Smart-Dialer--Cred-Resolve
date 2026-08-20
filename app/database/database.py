from __future__ import annotations

import os
import sqlite3
from pathlib import Path

DEFAULT_DB_PATH = Path(__file__).resolve().parents[2] / "smart_dialer.db"


def get_db_path() -> Path:
    return Path(os.environ.get("SMART_DIALER_DB_PATH", str(DEFAULT_DB_PATH)))


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(get_db_path(), timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def initialize_database(connection: sqlite3.Connection | None = None) -> sqlite3.Connection:
    conn = connection or get_connection()

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS agents (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            current_state TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            current_call_id TEXT,
            reservation_started_at TEXT
        )
        """
    )

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS campaigns (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'active',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS borrowers (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            phone_number TEXT NOT NULL,
            campaign_id TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'new',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            reservation_started_at TEXT,
            FOREIGN KEY(campaign_id) REFERENCES campaigns(id)
        )
        """
    )

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS calls (
            id TEXT PRIMARY KEY,
            agent_id TEXT NOT NULL,
            borrower_id TEXT NOT NULL,
            provider_name TEXT NOT NULL,
            current_state TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            started_at TEXT,
            connected_at TEXT,
            ended_at TEXT,
            provider_call_id TEXT,
            event_id TEXT,
            event_version INTEGER NOT NULL DEFAULT 1,
            sequence_number INTEGER NOT NULL DEFAULT 0,
            FOREIGN KEY(agent_id) REFERENCES agents(id),
            FOREIGN KEY(borrower_id) REFERENCES borrowers(id)
        )
        """
    )

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS processed_provider_events (
            id TEXT PRIMARY KEY,
            provider_name TEXT NOT NULL,
            event_id TEXT NOT NULL,
            event_type TEXT NOT NULL,
            payload TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_processed_provider_events_event_id ON processed_provider_events(event_id)"
    )

    _ensure_column(conn, "agents", "reservation_started_at", "TEXT")
    _ensure_column(conn, "borrowers", "reservation_started_at", "TEXT")

    conn.commit()
    return conn


def _ensure_column(
    connection: sqlite3.Connection,
    table_name: str,
    column_name: str,
    column_type: str,
) -> None:
    columns = connection.execute(f"PRAGMA table_info({table_name})").fetchall()
    if column_name not in {column[1] for column in columns}:
        connection.execute(
            f"ALTER TABLE {table_name} ADD COLUMN {column_name} {column_type}"
        )
