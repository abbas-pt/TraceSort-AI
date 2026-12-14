"""Historical event API router (D08).

FastAPI GET endpoint querying sort_events by track_id and optional time range.
Uses sqlite3 directly against the DB path stored on ``app.state.db_path`` when
set; otherwise it falls back to the repository-local default. Track queries use
the composite ``idx_sort_events_track_time`` index and are always bounded.
"""

import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, ConfigDict

DB_PATH = Path(__file__).resolve().parents[1] / "tracesort.db"

COUNT_BY_TRACK_SQL = (
    "SELECT COUNT(*) FROM sort_events WHERE track_id = ? "
    "AND (? IS NULL OR trigger_timestamp_ms >= ?) "
    "AND (? IS NULL OR trigger_timestamp_ms <= ?)"
)
SELECT_BY_TRACK_SQL = (
    "SELECT * FROM sort_events WHERE track_id = ? "
    "AND (? IS NULL OR trigger_timestamp_ms >= ?) "
    "AND (? IS NULL OR trigger_timestamp_ms <= ?) "
    "ORDER BY trigger_timestamp_ms DESC LIMIT ? OFFSET ?"
)
COUNT_ALL_SQL = "SELECT COUNT(*) FROM sort_events"
SELECT_ALL_SQL = (
    "SELECT * FROM sort_events "
    "ORDER BY trigger_timestamp_ms DESC LIMIT ? OFFSET ?"
)


class SortEvent(BaseModel):
    """Sort event record from the database."""

    model_config = ConfigDict(from_attributes=True)

    event_id: str
    command_id: str
    track_id: int
    target_bin: int
    trigger_timestamp_ms: int
    ttg_ms: int
    execution_latency_ms: Optional[float] = None
    status: str
    failure_reason: Optional[str] = None
    simulation_mode: bool = True
    created_at: datetime


class EventListResponse(BaseModel):
    """Response for historical event API."""

    events: list[SortEvent]
    total: int
    limit: int
    offset: int


router = APIRouter(prefix="/events", tags=["events"])


def get_db_path(request: Request) -> Path:
    """Resolve the SQLite path from app state, with a repo-local fallback."""
    return Path(getattr(request.app.state, "db_path", DB_PATH))


def _get_connection(db_path: Path):
    """Get a SQLite connection with row factory."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


@router.get("", response_model=EventListResponse)
async def list_events(
    request: Request,
    track_id: int | None = Query(None, description="Filter by track ID"),
    start_ms: int | None = Query(None, description="Start timestamp (ms)"),
    end_ms: int | None = Query(None, description="End timestamp (ms)"),
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
) -> EventListResponse:
    """Query sort events with optional filters.

    Track-filtered reads use the composite track/time index; unfiltered reads
    remain bounded by the Week 2 pagination guard (LIMIT/OFFSET). All values are
    bound as SQL parameters in fixed statements.
    """
    db_path = get_db_path(request)

    with _get_connection(db_path) as conn:
        if track_id is None:
            total = conn.execute(COUNT_ALL_SQL).fetchone()[0]
            rows = conn.execute(SELECT_ALL_SQL, (limit, offset)).fetchall()
        else:
            params = [track_id, start_ms, start_ms, end_ms, end_ms]
            total = conn.execute(COUNT_BY_TRACK_SQL, params).fetchone()[0]
            rows = conn.execute(
                SELECT_BY_TRACK_SQL, [*params, limit, offset]
            ).fetchall()

    events = [
        SortEvent(
            event_id=row["event_id"],
            command_id=row["command_id"],
            track_id=row["track_id"],
            target_bin=row["target_bin"],
            trigger_timestamp_ms=row["trigger_timestamp_ms"],
            ttg_ms=row["ttg_ms"],
            execution_latency_ms=row["execution_latency_ms"],
            status=row["status"],
            failure_reason=row["failure_reason"],
            simulation_mode=bool(row["simulation_mode"]),
            created_at=row["created_at"],
        )
        for row in rows
    ]

    return EventListResponse(events=events, total=total, limit=limit, offset=offset)
