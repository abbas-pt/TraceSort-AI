"""D37 OEE Metrics Calculator Service (Reza).

Computes Overall Equipment Effectiveness (OEE) metrics from pick/downtime
records stored in SQLite. Implements the industrial standard:
OEE = Availability × Performance × Quality.

All comments and docstrings are in English.
"""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
from datetime import datetime, timedelta
from typing import Any


class OEECalculator:
    """OEE metrics engine consuming pick/downtime records from SQLite DB.

    Calculates Availability (A), Performance (P), Quality (Q), and composite
    OEE per the industrial standard (OEE = A × P × Q). Stores pick attempts,
    downtime events, and computed OEE snapshots in the ``oee_metrics`` table.
    Event type and extra details are carried in the ``notes`` column as JSON.
    """

    def __init__(self, db_path: str = "backend/tracesort.db") -> None:
        """Initialize the calculator with a path to the SQLite database.

        Args:
            db_path: Path to the SQLite database file.
        """
        self.db_path = db_path
        self.ideal_cycle_time_ms: float = 1000.0
        self.planned_production_time_ms: float = 8 * 60 * 60 * 1000.0  # 8 hours

    def record_pick_attempt(
        self,
        track_id: int,
        success: bool,
        cycle_time_ms: float,
        timestamp_ms: int,
    ) -> str:
        """Record a pick attempt event.

        Args:
            track_id: Track identifier of the item.
            success: Whether the pick was successful.
            cycle_time_ms: Time taken for the pick cycle in milliseconds.
            timestamp_ms: Timestamp of the attempt in milliseconds.

        Returns:
            The metric_id of the inserted record.
        """
        metric_id = str(uuid.uuid4())
        hour = time.localtime(timestamp_ms / 1000.0).tm_hour

        # Per-pick OEE components: a single pick attempt is fully available,
        # performance is ideal vs actual cycle time, quality is pass/fail.
        operating_time_ms = max(int(cycle_time_ms), 1)
        planned_time_ms = max(int(cycle_time_ms), 1)
        availability = 1.0
        performance = (
            self.ideal_cycle_time_ms / cycle_time_ms if cycle_time_ms > 0 else 0.0
        )
        quality = 1.0 if success else 0.0
        oee = availability * performance * quality

        notes = json.dumps(
            {
                "event_type": "pick_attempt",
                "track_id": track_id,
                "success": success,
                "cycle_time_ms": cycle_time_ms,
                "hour": hour,
            }
        )

        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO oee_metrics (
                    metric_id, start_time_ms, end_time_ms,
                    planned_time_ms, operating_time_ms, total_count,
                    good_count, ideal_cycle_ms, availability, performance,
                    quality, oee, notes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    metric_id,
                    timestamp_ms,
                    timestamp_ms + int(cycle_time_ms),
                    planned_time_ms,
                    operating_time_ms,
                    1,
                    1 if success else 0,
                    self.ideal_cycle_time_ms,
                    availability,
                    performance,
                    quality,
                    oee,
                    notes,
                ),
            )
            conn.commit()
        return metric_id

    def record_downtime(self, start_ms: int, end_ms: int, reason: str) -> str:
        """Record a downtime event.

        Args:
            start_ms: Start timestamp in milliseconds.
            end_ms: End timestamp in milliseconds.
            reason: Reason for the downtime.

        Returns:
            The metric_id of the inserted record.
        """
        metric_id = str(uuid.uuid4())
        hour = time.localtime(start_ms / 1000.0).tm_hour

        planned_time_ms = max(end_ms - start_ms, 1)
        operating_time_ms = 0
        total_count = 0
        good_count = 0

        # During downtime there is no production: availability, performance,
        # quality, and OEE are all zero.
        availability = 0.0
        performance = 0.0
        quality = 0.0
        oee = 0.0

        notes = json.dumps(
            {
                "event_type": "downtime",
                "reason": reason,
                "hour": hour,
            }
        )

        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO oee_metrics (
                    metric_id, start_time_ms, end_time_ms,
                    planned_time_ms, operating_time_ms, total_count,
                    good_count, ideal_cycle_ms, availability, performance,
                    quality, oee, notes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    metric_id,
                    start_ms,
                    end_ms,
                    planned_time_ms,
                    operating_time_ms,
                    total_count,
                    good_count,
                    self.ideal_cycle_time_ms,
                    availability,
                    performance,
                    quality,
                    oee,
                    notes,
                ),
            )
            conn.commit()
        return metric_id

    def calculate_oee(self, start_time_ms: int, end_time_ms: int) -> dict[str, float]:
        """Calculate OEE metrics for the given time window.

        Args:
            start_time_ms: Start timestamp in milliseconds (inclusive).
            end_time_ms: End timestamp in milliseconds (inclusive).

        Returns:
            Dictionary with keys: availability, performance, quality, oee.
        """
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.execute(
                """
                SELECT *
                FROM oee_metrics
                WHERE start_time_ms >= ? AND end_time_ms <= ?
                """,
                (start_time_ms, end_time_ms),
            )
            rows = [dict(row) for row in cursor.fetchall()]

        total_count = 0
        good_count = 0
        downtime_ms = 0

        for row in rows:
            try:
                notes = json.loads(row.get("notes", "{}") or "{}")
            except (json.JSONDecodeError, TypeError):
                notes = {}
            event_type = notes.get("event_type")

            # Skip previously stored OEE snapshots to avoid double counting.
            if event_type == "oee_snapshot":
                continue

            if event_type == "pick_attempt":
                total_count += row.get("total_count", 0) or 0
                good_count += row.get("good_count", 0) or 0
            elif event_type == "downtime":
                downtime_ms += (row.get("end_time_ms") or 0) - (
                    row.get("start_time_ms") or 0
                )

        planned_time_ms = end_time_ms - start_time_ms
        operating_time_ms = planned_time_ms - downtime_ms

        # Availability = Operating Time / Planned Production Time
        availability = (
            operating_time_ms / planned_time_ms if planned_time_ms > 0 else 0.0
        )

        # Performance = (Ideal Cycle Time × Total Count) / Operating Time
        performance = (
            (self.ideal_cycle_time_ms * total_count) / operating_time_ms
            if operating_time_ms > 0
            else 0.0
        )

        # Quality = Good Count / Total Count
        quality = good_count / total_count if total_count > 0 else 0.0

        # OEE = Availability × Performance × Quality
        oee = availability * performance * quality

        # Store the OEE snapshot
        snapshot_metric_id = str(uuid.uuid4())
        hour = time.localtime(end_time_ms / 1000.0).tm_hour
        snapshot_notes = json.dumps(
            {
                "event_type": "oee_snapshot",
                "start_time_ms": start_time_ms,
                "end_time_ms": end_time_ms,
                "hour": hour,
            }
        )

        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO oee_metrics (
                    metric_id, start_time_ms, end_time_ms,
                    planned_time_ms, operating_time_ms, total_count,
                    good_count, ideal_cycle_ms, availability, performance,
                    quality, oee, notes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    snapshot_metric_id,
                    start_time_ms,
                    end_time_ms,
                    planned_time_ms,
                    operating_time_ms,
                    total_count,
                    good_count,
                    self.ideal_cycle_time_ms,
                    availability,
                    performance,
                    quality,
                    oee,
                    snapshot_notes,
                ),
            )
            conn.commit()

        return {
            "availability": availability,
            "performance": performance,
            "quality": quality,
            "oee": oee,
        }

    def get_hourly_stats(self, date: Any) -> list[dict[str, Any]]:
        """Return hourly OEE values for the given date.

        Args:
            date: Date as a string (YYYY-MM-DD), datetime.date, or datetime.

        Returns:
            List of dictionaries with keys: hour, availability, performance,
            quality, oee. One entry per hour that has data.
        """
        # Normalize date to a date object
        if isinstance(date, datetime):
            date_obj = date.date()
        elif isinstance(date, str):
            date_obj = datetime.strptime(date, "%Y-%m-%d").date()
        else:
            date_obj = date

        start_of_day = int(
            datetime.combine(date_obj, datetime.min.time()).timestamp() * 1000
        )
        end_of_day = (
            int(
                datetime.combine(
                    date_obj + timedelta(days=1), datetime.min.time()
                ).timestamp()
                * 1000
            )
            - 1
        )

        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.execute(
                """
                SELECT *
                FROM oee_metrics
                WHERE start_time_ms >= ? AND end_time_ms <= ?
                ORDER BY start_time_ms
                """,
                (start_of_day, end_of_day),
            )
            rows = [dict(row) for row in cursor.fetchall()]

        # Group OEE snapshots by hour
        hourly: dict[int, list[dict[str, float]]] = {}
        for row in rows:
            try:
                notes = json.loads(row.get("notes", "{}") or "{}")
            except (json.JSONDecodeError, TypeError):
                continue
            if notes.get("event_type") != "oee_snapshot":
                continue

            ts = row.get("start_time_ms") or row.get("end_time_ms") or 0
            hour = time.localtime(ts / 1000.0).tm_hour
            hourly.setdefault(hour, []).append(
                {
                    "availability": row.get("availability", 0.0) or 0.0,
                    "performance": row.get("performance", 0.0) or 0.0,
                    "quality": row.get("quality", 0.0) or 0.0,
                    "oee": row.get("oee", 0.0) or 0.0,
                }
            )

        result: list[dict[str, Any]] = []
        for hour in sorted(hourly):
            entries = hourly[hour]
            count = len(entries)
            result.append(
                {
                    "hour": hour,
                    "availability": sum(e["availability"] for e in entries) / count,
                    "performance": sum(e["performance"] for e in entries) / count,
                    "quality": sum(e["quality"] for e in entries) / count,
                    "oee": sum(e["oee"] for e in entries) / count,
                }
            )

        return result
