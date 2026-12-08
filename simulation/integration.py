"""Small synthetic pipeline and local persistence for Gate 1 handoff checks."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from .contracts import PickAndPlaceCommand, Point3, GraspNormal
from .taxonomy import (
    OperationalStream,
    STREAM_NAMES,
    TARGET_BINS,
    classify_label,
)


SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS detections (
    detection_id TEXT PRIMARY KEY,
    label TEXT NOT NULL,
    operational_class TEXT NOT NULL,
    confidence REAL NOT NULL,
    x_mm REAL NOT NULL,
    y_mm REAL NOT NULL,
    z_mm REAL NOT NULL,
    created_at_ms INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS sort_events (
    command_id TEXT PRIMARY KEY,
    detection_id TEXT NOT NULL REFERENCES detections(detection_id),
    target_bin INTEGER NOT NULL,
    outcome TEXT NOT NULL,
    command_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bin_status (
    bin_id INTEGER PRIMARY KEY CHECK(bin_id BETWEEN 1 AND 4),
    item_count INTEGER NOT NULL DEFAULT 0 CHECK(item_count >= 0)
);
"""


def route_detection(
    label: str, confidence: float
) -> tuple[OperationalStream, int] | None:
    """Return a pickable stream/bin pair, or ``None`` for residue/bypass."""
    stream = classify_label(label, confidence)
    if stream is None:
        return None
    target_bin = TARGET_BINS[stream]
    if target_bin is None:
        return None
    return stream, target_bin


def run_synthetic_pipeline(database: Path) -> dict[str, object]:
    """Route one synthetic bottle through the v3.1 contract and local mock."""
    route = route_detection("Bottle", 0.91)
    if route is None:
        raise RuntimeError("synthetic bottle did not route to a physical sorting bin")
    stream, target_bin = route
    command = PickAndPlaceCommand(
        command_id="synthetic-pick-001",
        track_id=1,
        target_bin=target_bin,
        operational_stream=STREAM_NAMES[stream],
        grasp_position_mm=Point3(420.5, 180.2, 45.0),
        grasp_normal=GraspNormal(0.02, -0.04, 0.999),
        obb_theta_rad=0.42,
        grasp_score=0.91,
        contact_coverage=0.88,
        surface_flatness=0.94,
        edge_distance_mm=18.5,
        depth_confidence=0.96,
        trigger_timestamp_ms=1733050000250,
        ttg_ms=380,
        confidence=0.91,
    )
    payload = command.to_payload()
    with sqlite3.connect(database) as connection:
        connection.executescript(SCHEMA)
        connection.execute(
            "INSERT OR REPLACE INTO detections VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "synthetic-detection-001",
                "Bottle",
                STREAM_NAMES[stream],
                0.91,
                420.5,
                180.2,
                45.0,
                1733050000250,
            ),
        )
        connection.execute(
            "INSERT OR REPLACE INTO sort_events VALUES (?, ?, ?, ?, ?)",
            (command.command_id, "synthetic-detection-001", command.target_bin, "queued", json.dumps(payload)),
        )
        connection.execute("INSERT OR IGNORE INTO bin_status(bin_id) VALUES (1)")
        persisted = connection.execute(
            "SELECT count(*) FROM sort_events WHERE command_id=?", (command.command_id,)
        ).fetchone()[0]
    if persisted != 1:
        raise RuntimeError("synthetic command was not persisted")
    return payload
