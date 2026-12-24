"""D34 No-Pick Event Logger Service (Reza).

Async logger for no-pick / rejection events emitted by the priority queue.
Stores events in the ``no_pick_events`` SQLite table created by
``backend/migrations/005_no_pick_events.sql`` and provides query methods for
Gate 7 review and dashboard consumption.

All comments and docstrings are in English.
"""

from __future__ import annotations

import aiosqlite
import time
import uuid
from typing import Any


class NoPickLogger:
    """Async logger for no-pick / rejection events from the priority queue.

    The logger writes each rejected command to the ``no_pick_events`` table and
    exposes query methods for retrieving rejection statistics and recent events.
    It uses ``aiosqlite`` for non-blocking SQLite operations.
    """

    def __init__(self, db_path: str = "backend/tracesort.db") -> None:
        """Initialize the logger with a path to the SQLite database.

        Args:
            db_path: Path to the SQLite database file.
        """
        self.db_path = db_path

    async def log_rejection(
        self,
        track_id: int,
        rejection_reason: str,
        iou_value: float | None = None,
        grasp_score: float | None = None,
        target_bin: int | None = None,
        conveyor_x_mm: float | None = None,
    ) -> str:
        """Record a no-pick rejection event.

        Args:
            track_id: Track identifier of the rejected item.
            rejection_reason: Reason for rejection
                (TANGLED_CLUSTER, OUT_OF_REACH, NO_VALID_GRASP, DEADLINE_MISSED).
            iou_value: IoU overlap value if applicable.
            grasp_score: Best grasp score if available.
            target_bin: Intended bin if classified.
            conveyor_x_mm: Conveyor position when rejected.

        Returns:
            The event_id of the inserted record.
        """
        event_id = str(uuid.uuid4())
        timestamp_ms = int(time.time() * 1000)

        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                """
                INSERT INTO no_pick_events (
                    event_id, track_id, timestamp_ms, rejection_reason,
                    iou_value, grasp_score, target_bin, conveyor_x_mm
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event_id,
                    track_id,
                    timestamp_ms,
                    rejection_reason,
                    iou_value,
                    grasp_score,
                    target_bin,
                    conveyor_x_mm,
                ),
            )
            await db.commit()
        return event_id

    async def get_rejection_stats(
        self, start_time_ms: int, end_time_ms: int
    ) -> dict[str, int]:
        """Return rejection counts grouped by rejection_reason within a time window.

        Args:
            start_time_ms: Start timestamp in milliseconds (inclusive).
            end_time_ms: End timestamp in milliseconds (inclusive).

        Returns:
            Dictionary mapping rejection_reason to count.
        """
        async with aiosqlite.connect(self.db_path) as db:
            async with db.execute(
                """
                SELECT rejection_reason, COUNT(*) as cnt
                FROM no_pick_events
                WHERE timestamp_ms BETWEEN ? AND ?
                GROUP BY rejection_reason
                """,
                (start_time_ms, end_time_ms),
            ) as cursor:
                rows = await cursor.fetchall()
        return {row[0]: row[1] for row in rows}

    async def get_recent_rejections(
        self, limit: int = 100
    ) -> list[dict[str, Any]]:
        """Return the most recent no-pick rejection events.

        Args:
            limit: Maximum number of events to return.

        Returns:
            List of rejection event dictionaries, most recent first.
        """
        async with aiosqlite.connect(self.db_path) as db:
            async with db.execute(
                """
                SELECT event_id, track_id, timestamp_ms, rejection_reason,
                       iou_value, grasp_score, target_bin, conveyor_x_mm, created_at
                FROM no_pick_events
                ORDER BY timestamp_ms DESC
                LIMIT ?
                """,
                (limit,),
            ) as cursor:
                rows = await cursor.fetchall()
        columns = [
            "event_id",
            "track_id",
            "timestamp_ms",
            "rejection_reason",
            "iou_value",
            "grasp_score",
            "target_bin",
            "conveyor_x_mm",
            "created_at",
        ]
        return [dict(zip(columns, row)) for row in rows]
