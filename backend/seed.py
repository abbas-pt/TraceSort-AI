#!/usr/bin/env python3
"""DB telemetry seed helpers (D07).

Explicit functions over a caller-provided SQLite file. No connection pool, no
global database state, no settings, and no pydantic event models.
"""

import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

MIGRATION_PATH = (
    Path(__file__).resolve().parents[0] / "migrations" / "003_detections.sql"
)

SAMPLE_SORT_EVENTS: list[dict[str, Any]] = [
    {
        "event_id": str(uuid.uuid4()),
        "command_id": str(uuid.uuid4()),
        "track_id": 42,
        "target_bin": 1,
        "trigger_timestamp_ms": 1733050000000,
        "ttg_ms": 320,
        "execution_latency_ms": 12.5,
        "status": "EXECUTED",
        "failure_reason": None,
        "simulation_mode": True,
        "created_at": datetime.now(timezone.utc).isoformat(),
    },
    {
        "event_id": str(uuid.uuid4()),
        "command_id": str(uuid.uuid4()),
        "track_id": 42,
        "target_bin": 1,
        "trigger_timestamp_ms": 1733050001000,
        "ttg_ms": 280,
        "execution_latency_ms": 11.2,
        "status": "EXECUTED",
        "failure_reason": None,
        "simulation_mode": True,
        "created_at": datetime.now(timezone.utc).isoformat(),
    },
    {
        "event_id": str(uuid.uuid4()),
        "command_id": str(uuid.uuid4()),
        "track_id": 2,
        "target_bin": 2,
        "trigger_timestamp_ms": 1733050002000,
        "ttg_ms": 350,
        "execution_latency_ms": 13.1,
        "status": "EXECUTED",
        "failure_reason": None,
        "simulation_mode": True,
        "created_at": datetime.now(timezone.utc).isoformat(),
    },
]

SAMPLE_BIN_STATUS: list[dict[str, Any]] = [
    {
        "bin_id": 1,
        "operational_stream": "RIGID_PLASTICS",
        "item_count": 2,
        "max_capacity": 25,
        "last_evacuated_ms": None,
        "evacuation_status": "IDLE",
    },
    {
        "bin_id": 2,
        "operational_stream": "SOFT_PLASTICS",
        "item_count": 1,
        "max_capacity": 25,
        "last_evacuated_ms": None,
        "evacuation_status": "IDLE",
    },
]


def init_db(db_path: Path) -> None:
    """Create the Week 2 schema from the on-disk Appendix A migration.

    Assumes ``db_path`` points to a writable SQLite file. Adds the D07 lookup
    indexes after executing the migration, then closes the connection.
    """
    sql = MIGRATION_PATH.read_text(encoding="utf-8")
    with sqlite3.connect(db_path) as conn:
        conn.executescript(sql)
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_sort_events_track_time "
            "ON sort_events(track_id, trigger_timestamp_ms)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_sort_events_command_id "
            "ON sort_events(command_id)"
        )
        conn.commit()


def seed_sample_events(db_path: Path) -> None:
    """Insert a small deterministic sample of sort_events and bin_status rows."""
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        for event in SAMPLE_SORT_EVENTS:
            conn.execute(
                """
                INSERT INTO sort_events
                (event_id, command_id, track_id, target_bin, trigger_timestamp_ms,
                 ttg_ms, execution_latency_ms, status, failure_reason,
                 simulation_mode, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event["event_id"],
                    event["command_id"],
                    event["track_id"],
                    event["target_bin"],
                    event["trigger_timestamp_ms"],
                    event["ttg_ms"],
                    event["execution_latency_ms"],
                    event["status"],
                    event["failure_reason"],
                    event["simulation_mode"],
                    event["created_at"],
                ),
            )
        for bin_status in SAMPLE_BIN_STATUS:
            conn.execute(
                """
                INSERT INTO bin_status
                (bin_id, operational_stream, item_count, max_capacity,
                 last_evacuated_ms, evacuation_status)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    bin_status["bin_id"],
                    bin_status["operational_stream"],
                    bin_status["item_count"],
                    bin_status["max_capacity"],
                    bin_status["last_evacuated_ms"],
                    bin_status["evacuation_status"],
                ),
            )
        conn.commit()


def query_sort_events(
    db_path: Path, track_id: int, since_ms: int | None = None
) -> list[dict[str, Any]]:
    """Return indexed sort_events for ``track_id`` as plain dicts.

    ``since_ms`` is optional; the SQL stays fixed and all values are bound.
    """
    query = (
        "SELECT * FROM sort_events WHERE track_id = ? "
        "AND (? IS NULL OR trigger_timestamp_ms >= ?) "
        "ORDER BY trigger_timestamp_ms DESC LIMIT 100"
    )
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(query, (track_id, since_ms, since_ms)).fetchall()
    return [dict(row) for row in rows]
