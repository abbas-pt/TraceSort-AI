"""Batch evaluation API router (D39).

Provides REST endpoints for starting, monitoring, and retrieving results of
asynchronous batch evaluation runs. Each run simulates sorting a configurable
number of items with controllable belt speed, clutter density, and random seed.
Results (pick success rate, average cycle time, rejection breakdown, OEE
metrics) are persisted in the ``batch_evaluations`` SQLite table.

All comments and docstrings are in English.
CORS-safe: no wildcard origins.
"""

from __future__ import annotations

import asyncio
import json
import logging
import random
import sqlite3
import time
import uuid
from enum import Enum
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

logger = logging.getLogger(__name__)

DB_PATH = Path(__file__).resolve().parents[1] / "tracesort.db"

BATCH_EVALUATIONS_SQL = """
CREATE TABLE IF NOT EXISTS batch_evaluations (
    batch_id            VARCHAR(36) PRIMARY KEY,
    status              TEXT NOT NULL,
    item_count          INTEGER NOT NULL,
    belt_speed          REAL NOT NULL,
    clutter_density     REAL NOT NULL,
    seed                INTEGER NOT NULL,
    progress_percentage REAL NOT NULL DEFAULT 0,
    pick_success_rate   REAL,
    avg_cycle_time_ms   REAL,
    rejection_breakdown TEXT,
    oee_metrics         TEXT,
    created_at          TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    completed_at        TIMESTAMP
);
"""


class BatchStatus(str, Enum):
    """Batch evaluation lifecycle states."""

    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class BatchRunRequest(BaseModel):
    """Request body for starting a batch evaluation run."""

    model_config = ConfigDict(strict=True)

    item_count: int = Field(
        default=100,
        ge=1,
        le=10000,
        description="Number of items to sort in the batch",
    )
    belt_speed: float = Field(
        default=1.0,
        gt=0,
        le=10,
        description="Conveyor belt speed multiplier",
    )
    clutter_density: float = Field(
        default=0.3,
        ge=0,
        le=1,
        description="Probability that an item is cluttered (harder to pick)",
    )
    seed: int = Field(
        default=42,
        description="Random seed for deterministic replay",
    )


class BatchRunResponse(BaseModel):
    """Response returned when starting a batch evaluation."""

    model_config = ConfigDict(from_attributes=True)

    batch_id: str
    status: BatchStatus
    message: str


class BatchStatusResponse(BaseModel):
    """Response for batch status queries."""

    model_config = ConfigDict(from_attributes=True)

    batch_id: str
    status: BatchStatus
    progress_percentage: float


class BatchResult(BaseModel):
    """Full results of a completed batch evaluation."""

    model_config = ConfigDict(from_attributes=True)

    batch_id: str
    status: BatchStatus
    item_count: int
    belt_speed: float
    clutter_density: float
    seed: int
    progress_percentage: float
    pick_success_rate: float | None = None
    avg_cycle_time_ms: float | None = None
    rejection_breakdown: dict[str, int] | None = None
    oee_metrics: dict[str, float] | None = None
    created_at: str | None = None
    completed_at: str | None = None


class BatchHistoryItem(BaseModel):
    """Summary entry for the batch history endpoint."""

    model_config = ConfigDict(from_attributes=True)

    batch_id: str
    status: BatchStatus
    item_count: int
    belt_speed: float
    clutter_density: float
    seed: int
    progress_percentage: float
    created_at: str | None = None
    completed_at: str | None = None


# In-memory task registry: batch_id -> task info.
_tasks: dict[str, dict[str, Any]] = {}
_tasks_lock = asyncio.Lock()


def _get_db_path(request: Request) -> Path:
    """Resolve the SQLite path from app state, with a repo-local fallback."""
    return Path(getattr(request.app.state, "db_path", DB_PATH))


def _init_db(conn: sqlite3.Connection) -> None:
    """Ensure the batch_evaluations table exists (idempotent) with WAL mode."""
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute(BATCH_EVALUATIONS_SQL)
    conn.commit()


def _insert_batch_record(
    conn: sqlite3.Connection,
    batch_id: str,
    status: str,
    item_count: int,
    belt_speed: float,
    clutter_density: float,
    seed: int,
) -> None:
    """Insert a new batch evaluation record into SQLite."""
    conn.execute(
        """
        INSERT INTO batch_evaluations (
            batch_id, status, item_count, belt_speed,
            clutter_density, seed, progress_percentage
        ) VALUES (?, ?, ?, ?, ?, ?, 0)
        """,
        (batch_id, status, item_count, belt_speed, clutter_density, seed),
    )
    conn.commit()


def _update_progress(
    conn: sqlite3.Connection,
    batch_id: str,
    status: str,
    progress: float,
) -> None:
    """Update the status and progress of a batch record."""
    conn.execute(
        """
        UPDATE batch_evaluations
        SET status = ?, progress_percentage = ?
        WHERE batch_id = ?
        """,
        (status, progress, batch_id),
    )
    conn.commit()


def _store_results(
    conn: sqlite3.Connection,
    batch_id: str,
    status: str,
    pick_success_rate: float | None,
    avg_cycle_time_ms: float | None,
    rejection_breakdown: dict[str, int] | None,
    oee_metrics: dict[str, float] | None,
) -> None:
    """Store final results for a completed batch evaluation."""
    now = time.time()
    conn.execute(
        """
        UPDATE batch_evaluations
        SET status = ?, progress_percentage = 100,
            pick_success_rate = ?, avg_cycle_time_ms = ?,
            rejection_breakdown = ?, oee_metrics = ?, completed_at = ?
        WHERE batch_id = ?
        """,
        (
            status,
            pick_success_rate,
            avg_cycle_time_ms,
            json.dumps(rejection_breakdown) if rejection_breakdown else None,
            json.dumps(oee_metrics) if oee_metrics else None,
            now,
            batch_id,
        ),
    )
    conn.commit()


router = APIRouter(prefix="/api/batch", tags=["batch"])


@router.post("/run", response_model=BatchRunResponse)
async def run_batch(request: Request, body: BatchRunRequest) -> BatchRunResponse:
    """Start a new batch evaluation run.

    Accepts configuration parameters (item_count, belt_speed, clutter_density,
    seed) and queues an asynchronous background task. Returns a batch_id that
    can be used to query status and results.

    Args:
        request: FastAPI request object (provides app.state for DB path).
        body: Batch run configuration.

    Returns:
        BatchRunResponse with the assigned batch_id and initial status.

    Raises:
        HTTPException: If the database operation fails.
    """
    db_path = _get_db_path(request)
    batch_id = str(uuid.uuid4())

    try:
        with sqlite3.connect(db_path) as conn:
            _init_db(conn)
            _insert_batch_record(
                conn,
                batch_id,
                BatchStatus.QUEUED,
                body.item_count,
                body.belt_speed,
                body.clutter_density,
                body.seed,
            )
    except sqlite3.Error as exc:
        logger.exception("Failed to insert batch evaluation record")
        raise HTTPException(
            status_code=500, detail="Failed to create batch evaluation"
        ) from exc

    # Register the in-memory task info.
    task_info: dict[str, Any] = {
        "batch_id": batch_id,
        "status": BatchStatus.QUEUED,
        "progress": 0.0,
        "config": {
            "item_count": body.item_count,
            "belt_speed": body.belt_speed,
            "clutter_density": body.clutter_density,
            "seed": body.seed,
        },
        "task": None,
    }
    async with _tasks_lock:
        _tasks[batch_id] = task_info

    # Launch the background evaluation task.
    task = asyncio.create_task(_run_batch_evaluation(batch_id, body, db_path))
    task_info["task"] = task

    logger.info("Started batch evaluation %s (%d items)", batch_id, body.item_count)
    return BatchRunResponse(
        batch_id=batch_id,
        status=BatchStatus.QUEUED,
        message="Batch evaluation queued",
    )


@router.get("/status/{batch_id}", response_model=BatchStatusResponse)
async def get_batch_status(batch_id: str) -> BatchStatusResponse:
    """Return the current progress of a batch evaluation.

    Args:
        batch_id: Identifier of the batch evaluation.

    Returns:
        BatchStatusResponse with status and progress percentage.

    Raises:
        HTTPException: If the batch_id is not found.
    """
    async with _tasks_lock:
        task_info = _tasks.get(batch_id)

    if task_info is not None:
        return BatchStatusResponse(
            batch_id=batch_id,
            status=task_info["status"],
            progress_percentage=task_info["progress"],
        )

    # Fall back to the database for persisted records.
    db_path = DB_PATH
    try:
        with sqlite3.connect(db_path) as conn:
            _init_db(conn)
            row = conn.execute(
                """
                SELECT status, progress_percentage
                FROM batch_evaluations WHERE batch_id = ?
                """,
                (batch_id,),
            ).fetchone()
    except sqlite3.Error as exc:
        logger.exception("Failed to query batch status")
        raise HTTPException(
            status_code=500, detail="Failed to read batch status"
        ) from exc

    if row is None:
        raise HTTPException(status_code=404, detail="Batch not found")

    return BatchStatusResponse(
        batch_id=batch_id,
        status=BatchStatus(row[0]),
        progress_percentage=row[1] or 0.0,
    )


@router.get("/results/{batch_id}", response_model=BatchResult)
async def get_batch_results(batch_id: str) -> BatchResult:
    """Return the full results of a completed batch evaluation.

    Args:
        batch_id: Identifier of the batch evaluation.

    Returns:
        BatchResult with pick success rate, average cycle time, rejection
        breakdown, and OEE metrics.

    Raises:
        HTTPException: If the batch_id is not found or the batch is not
            completed.
    """
    async with _tasks_lock:
        task_info = _tasks.get(batch_id)

    if task_info is not None:
        if task_info["status"] != BatchStatus.COMPLETED:
            raise HTTPException(
                status_code=400,
                detail=f"Batch not completed (status={task_info['status']})",
            )
        return BatchResult(
            batch_id=batch_id,
            status=task_info["status"],
            item_count=task_info["config"]["item_count"],
            belt_speed=task_info["config"]["belt_speed"],
            clutter_density=task_info["config"]["clutter_density"],
            seed=task_info["config"]["seed"],
            progress_percentage=task_info["progress"],
            pick_success_rate=task_info.get("pick_success_rate"),
            avg_cycle_time_ms=task_info.get("avg_cycle_time_ms"),
            rejection_breakdown=task_info.get("rejection_breakdown"),
            oee_metrics=task_info.get("oee_metrics"),
            created_at=task_info.get("created_at"),
            completed_at=task_info.get("completed_at"),
        )

    # Fall back to the database for persisted records.
    db_path = DB_PATH
    try:
        with sqlite3.connect(db_path) as conn:
            _init_db(conn)
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                """
                SELECT *
                FROM batch_evaluations WHERE batch_id = ?
                """,
                (batch_id,),
            ).fetchone()
    except sqlite3.Error as exc:
        logger.exception("Failed to query batch results")
        raise HTTPException(
            status_code=500, detail="Failed to read batch results"
        ) from exc

    if row is None:
        raise HTTPException(status_code=404, detail="Batch not found")

    if row["status"] != BatchStatus.COMPLETED:
        raise HTTPException(
            status_code=400,
            detail=f"Batch not completed (status={row['status']})",
        )

    return BatchResult(
        batch_id=row["batch_id"],
        status=BatchStatus(row["status"]),
        item_count=row["item_count"],
        belt_speed=row["belt_speed"],
        clutter_density=row["clutter_density"],
        seed=row["seed"],
        progress_percentage=row["progress_percentage"] or 0.0,
        pick_success_rate=row["pick_success_rate"],
        avg_cycle_time_ms=row["avg_cycle_time_ms"],
        rejection_breakdown=(
            json.loads(row["rejection_breakdown"]) if row["rejection_breakdown"] else None
        ),
        oee_metrics=(
            json.loads(row["oee_metrics"]) if row["oee_metrics"] else None
        ),
        created_at=str(row["created_at"]) if row["created_at"] else None,
        completed_at=str(row["completed_at"]) if row["completed_at"] else None,
    )


@router.get("/history", response_model=list[BatchHistoryItem])
async def get_batch_history() -> list[BatchHistoryItem]:
    """Return a list of past batch evaluation runs.

    Returns:
        List of BatchHistoryItem summaries ordered by creation time
        (newest first).
    """
    db_path = DB_PATH
    try:
        with sqlite3.connect(db_path) as conn:
            _init_db(conn)
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                """
                SELECT batch_id, status, item_count, belt_speed,
                       clutter_density, seed, progress_percentage,
                       created_at, completed_at
                FROM batch_evaluations
                ORDER BY created_at DESC
                """
            ).fetchall()
    except sqlite3.Error as exc:
        logger.exception("Failed to query batch history")
        raise HTTPException(
            status_code=500, detail="Failed to read batch history"
        ) from exc

    return [
        BatchHistoryItem(
            batch_id=row["batch_id"],
            status=BatchStatus(row["status"]),
            item_count=row["item_count"],
            belt_speed=row["belt_speed"],
            clutter_density=row["clutter_density"],
            seed=row["seed"],
            progress_percentage=row["progress_percentage"] or 0.0,
            created_at=str(row["created_at"]) if row["created_at"] else None,
            completed_at=str(row["completed_at"]) if row["completed_at"] else None,
        )
        for row in rows
    ]


async def _run_batch_evaluation(
    batch_id: str,
    config: BatchRunRequest,
    db_path: Path,
) -> None:
    """Background coroutine that simulates a batch evaluation run.

    Processes items one at a time, updating progress in the in-memory task
    registry and persisting status to SQLite. On completion, stores pick
    success rate, average cycle time, rejection breakdown, and OEE metrics.

    Args:
        batch_id: Identifier of the batch evaluation.
        config: Batch run configuration.
        db_path: Path to the SQLite database file.
    """
    rng = random.Random(config.seed)
    item_count = config.item_count
    belt_speed = config.belt_speed
    clutter_density = config.clutter_density

    async def _update_task(
        status: BatchStatus, progress: float
    ) -> None:
        async with _tasks_lock:
            if batch_id in _tasks:
                _tasks[batch_id]["status"] = status
                _tasks[batch_id]["progress"] = progress

    try:
        await _update_task(BatchStatus.RUNNING, 0.0)
        with sqlite3.connect(db_path) as conn:
            _init_db(conn)
            _update_progress(conn, batch_id, BatchStatus.RUNNING, 0.0)

        success_count = 0
        cycle_times: list[float] = []
        rejection_breakdown: dict[str, int] = {
            "clutter": 0,
            "timeout": 0,
            "misaligned": 0,
        }

        for i in range(item_count):
            # Simulate pick cycle time (ms), faster belt = shorter cycle.
            base_cycle_ms = 800.0 / belt_speed
            cycle_time_ms = base_cycle_ms + rng.uniform(0, 200.0)
            cycle_times.append(cycle_time_ms)

            # Determine pick outcome based on clutter density.
            roll = rng.random()
            if roll < clutter_density * 0.6:
                rejection_breakdown["clutter"] += 1
            elif roll < clutter_density * 0.8:
                rejection_breakdown["timeout"] += 1
            elif roll < clutter_density:
                rejection_breakdown["misaligned"] += 1
            else:
                success_count += 1

            # Update progress every item.
            progress = ((i + 1) / item_count) * 100.0
            await _update_task(BatchStatus.RUNNING, progress)
            with sqlite3.connect(db_path) as conn:
                _init_db(conn)
                _update_progress(conn, batch_id, BatchStatus.RUNNING, progress)

            # Yield control to allow other async tasks to run.
            await asyncio.sleep(0)

        pick_success_rate = success_count / item_count if item_count > 0 else 0.0
        avg_cycle_time_ms = sum(cycle_times) / len(cycle_times) if cycle_times else 0.0

        # Compute OEE metrics for the batch.
        planned_time_ms = item_count * base_cycle_ms
        operating_time_ms = sum(cycle_times)
        availability = (
            operating_time_ms / planned_time_ms if planned_time_ms > 0 else 0.0
        )
        performance = (
            (base_cycle_ms * item_count) / operating_time_ms
            if operating_time_ms > 0
            else 0.0
        )
        quality = pick_success_rate
        oee = availability * performance * quality

        oee_metrics = {
            "availability": round(availability, 4),
            "performance": round(performance, 4),
            "quality": round(quality, 4),
            "oee": round(oee, 4),
        }

        now = time.time()
        result = {
            "status": BatchStatus.COMPLETED,
            "progress": 100.0,
            "pick_success_rate": round(pick_success_rate, 4),
            "avg_cycle_time_ms": round(avg_cycle_time_ms, 2),
            "rejection_breakdown": rejection_breakdown,
            "oee_metrics": oee_metrics,
            "created_at": time.strftime(
                "%Y-%m-%dT%H:%M:%S", time.localtime(now)
            ),
            "completed_at": time.strftime(
                "%Y-%m-%dT%H:%M:%S", time.localtime(now)
            ),
        }

        async with _tasks_lock:
            if batch_id in _tasks:
                _tasks[batch_id].update(result)

        with sqlite3.connect(db_path) as conn:
            _init_db(conn)
            _store_results(
                conn,
                batch_id,
                BatchStatus.COMPLETED,
                result["pick_success_rate"],
                result["avg_cycle_time_ms"],
                result["rejection_breakdown"],
                result["oee_metrics"],
            )

        logger.info(
            "Batch evaluation %s completed (success_rate=%.4f, oee=%.4f)",
            batch_id,
            pick_success_rate,
            oee,
        )

    except asyncio.CancelledError:
        await _update_task(BatchStatus.FAILED, 0.0)
        with sqlite3.connect(db_path) as conn:
            _init_db(conn)
            _update_progress(conn, batch_id, BatchStatus.FAILED, 0.0)
        logger.warning("Batch evaluation %s was cancelled", batch_id)
        raise
    except Exception as exc:  # noqa: BLE001
        await _update_task(BatchStatus.FAILED, 0.0)
        with sqlite3.connect(db_path) as conn:
            _init_db(conn)
            _update_progress(conn, batch_id, BatchStatus.FAILED, 0.0)
        logger.exception("Batch evaluation %s failed: %s", batch_id, exc)
