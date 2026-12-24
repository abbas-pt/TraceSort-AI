"""Automated trial logger service.

Records automated trial runs (100-item test suite) to SQLite.
Tracks trial configuration, individual pick events, timing data,
and final trial summary statistics.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Optional

# Fixed set of event types accepted by the trial logger.
EVENT_TYPES = frozenset(
    {
        "PICK_SUCCESS",
        "PICK_FAILURE",
        "REJECTION",
        "EVACUATION",
        "ERROR",
    }
)


class TrialLogger:
    """SQLite-backed logger for automated trial runs.

    Stores trial configuration, individual pick/timing events, and final
    trial summary statistics in the ``trials`` and ``trial_events`` tables
    created by migration ``008_trials.sql``.
    """

    def __init__(self, db_path: str = "backend/tracesort.db") -> None:
        """Initialize the logger with the path to the SQLite database.

        Args:
            db_path: Filesystem path to the SQLite database file.
        """
        self.db_path = db_path

    def _connect(self) -> sqlite3.Connection:
        """Open a SQLite connection with row factory enabled."""
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _now_iso(self) -> str:
        """Return the current UTC time as an ISO 8601 string."""
        return datetime.now(timezone.utc).isoformat()

    def start_trial(self, trial_name: str, config: dict) -> str:
        """Start a new automated trial run.

        Inserts a ``trials`` row with status ``PENDING`` and stores the
        trial configuration as JSON. Returns the generated ``trial_id``.

        Args:
            trial_name: Human-readable name for the trial.
            config: Trial configuration dictionary (stored as JSON).

        Returns:
            The generated trial identifier (UUID4 string).
        """
        trial_id = str(uuid.uuid4())
        config_json = json.dumps(config)
        started_at = self._now_iso()

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO trials
                    (trial_id, trial_name, config_json, status,
                     total_items, picked_items, started_at, created_at)
                VALUES (?, ?, ?, 'PENDING', 0, 0, ?, ?)
                """,
                (trial_id, trial_name, config_json, started_at, started_at),
            )
            conn.commit()

        return trial_id

    def log_event(
        self,
        trial_id: str,
        event_type: str,
        track_id: Optional[int],
        data: dict,
    ) -> str:
        """Log a single event for an existing trial.

        Inserts a ``trial_events`` row with the given event type, optional
        track id, timestamp, and event payload stored as JSON.

        Args:
            trial_id: Identifier of the trial the event belongs to.
            event_type: One of ``PICK_SUCCESS``, ``PICK_FAILURE``,
                ``REJECTION``, ``EVACUATION``, ``ERROR``.
            track_id: Optional track identifier associated with the event.
            data: Event payload dictionary (stored as JSON).

        Returns:
            The generated event identifier (UUID4 string).

        Raises:
            ValueError: If ``event_type`` is not a recognised event type.
        """
        if event_type not in EVENT_TYPES:
            raise ValueError(
                f"Unknown event_type '{event_type}'. "
                f"Allowed types: {sorted(EVENT_TYPES)}"
            )

        event_id = str(uuid.uuid4())
        timestamp_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
        data_json = json.dumps(data)

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO trial_events
                    (event_id, trial_id, event_type, track_id,
                     timestamp_ms, data_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event_id,
                    trial_id,
                    event_type,
                    track_id,
                    timestamp_ms,
                    data_json,
                    self._now_iso(),
                ),
            )
            conn.commit()

        return event_id

    def end_trial(self, trial_id: str, summary: dict) -> None:
        """Mark a trial as completed and persist its summary statistics.

        Updates the ``trials`` row setting status to ``COMPLETED`` and
        writing the summary fields (total items, picked items, success
        rate, average latency) plus the completion timestamp.

        Args:
            trial_id: Identifier of the trial to finalize.
            summary: Dictionary with trial summary statistics. Expected
                keys include ``total_items``, ``picked_items``,
                ``success_rate``, and ``avg_latency_ms``; missing keys are
                stored as NULL.
        """
        completed_at = self._now_iso()

        with self._connect() as conn:
            conn.execute(
                """
                UPDATE trials
                SET status = 'COMPLETED',
                    total_items = ?,
                    picked_items = ?,
                    success_rate = ?,
                    avg_latency_ms = ?,
                    completed_at = ?
                WHERE trial_id = ?
                """,
                (
                    summary.get("total_items"),
                    summary.get("picked_items"),
                    summary.get("success_rate"),
                    summary.get("avg_latency_ms"),
                    completed_at,
                    trial_id,
                ),
            )
            conn.commit()

    def get_trial(self, trial_id: str) -> Optional[dict]:
        """Retrieve a single trial by its identifier.

        Args:
            trial_id: Identifier of the trial to retrieve.

        Returns:
            A dictionary representing the trial row, or ``None`` if no
            trial with the given identifier exists.
        """
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM trials WHERE trial_id = ?", (trial_id,)
            ).fetchone()

        if row is None:
            return None
        return dict(row)

    def list_trials(self, limit: int = 100) -> list[dict]:
        """List recent trials, most recently created first.

        Args:
            limit: Maximum number of trials to return.

        Returns:
            A list of trial dictionaries, ordered by ``created_at`` desc.
        """
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM trials ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()

        return [dict(row) for row in rows]

