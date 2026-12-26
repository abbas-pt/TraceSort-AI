"""Emergency stop (E-stop) API router (D38).

Provides REST endpoints and WebSocket broadcast for emergency stop state
management. Integrates with the simulation daemon (robot_daemon) for
pause/resume hooks per the Abbas D38 dependency.

All comments and docstrings are in English.
CORS-safe: no wildcard origins.
"""

from __future__ import annotations

import asyncio
import logging
import sqlite3
import time
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Optional, Set

from fastapi import (
    APIRouter,
    HTTPException,
    Request,
    WebSocket,
    WebSocketDisconnect,
)
from pydantic import BaseModel, ConfigDict, Field

logger = logging.getLogger(__name__)

DB_PATH = Path(__file__).resolve().parents[1] / "tracesort.db"

EMERGENCY_STATE_SQL = """
CREATE TABLE IF NOT EXISTS emergency_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    state TEXT NOT NULL CHECK (state IN ('RUNNING', 'STOPPED')),
    updated_at REAL NOT NULL,
    updated_by TEXT,
    reason TEXT
);
"""


class EmergencyState(str, Enum):
    """Emergency stop state values."""

    RUNNING = "RUNNING"
    STOPPED = "STOPPED"


class StopRequest(BaseModel):
    """Request body for triggering an emergency stop."""

    model_config = ConfigDict(strict=True)
    reason: Optional[str] = Field(
        default="E-stop triggered",
        max_length=256,
        description="Human-readable reason for the stop",
    )
    source: Optional[str] = Field(
        default="api",
        max_length=64,
        description="Origin of the stop request (e.g. 'api', 'ui', 'hardware')",
    )


class ResetRequest(BaseModel):
    """Request body for clearing the emergency state.

    Requires explicit confirmation to prevent accidental resets.
    """

    model_config = ConfigDict(strict=True)
    confirmation: str = Field(
        ...,
        description="Must be exactly 'confirm' to clear the emergency state",
    )
    reason: Optional[str] = Field(
        default=None,
        max_length=256,
        description="Human-readable reason for the reset",
    )


class StatusResponse(BaseModel):
    """Emergency stop status response."""

    model_config = ConfigDict(from_attributes=True)
    state: EmergencyState
    updated_at: float
    updated_by: Optional[str] = None
    reason: Optional[str] = None


class ConnectionManager:
    """Tracks active WebSocket clients for emergency state broadcasts."""

    def __init__(self) -> None:
        self._active: Set[WebSocket] = set()
        self._lock = asyncio.Lock()

    async def connect(self, websocket: WebSocket) -> None:
        """Accept and register a new WebSocket client."""
        await websocket.accept()
        async with self._lock:
            self._active.add(websocket)
        logger.info("Emergency client connected (%d active)", len(self._active))

    async def disconnect(self, websocket: WebSocket) -> None:
        """Remove a WebSocket client from the active set."""
        async with self._lock:
            self._active.discard(websocket)
        logger.info("Emergency client disconnected (%d active)", len(self._active))

    async def broadcast(self, message: dict[str, Any]) -> None:
        """Send a state-change message to all active clients.

        Clients that fail to receive are dropped from the active set.
        """
        disconnected: list[WebSocket] = []
        async with self._lock:
            clients = list(self._active)
        for client in clients:
            try:
                await client.send_json(message)
            except Exception:
                disconnected.append(client)
        for client in disconnected:
            await self.disconnect(client)

    @property
    def client_count(self) -> int:
        """Return the number of active WebSocket clients."""
        return len(self._active)


manager = ConnectionManager()

# Optional integration hook for simulation pause/resume (Abbas D38 dependency).
# Registered externally via set_simulation_pause_hook().
_simulation_pause_hook: Optional[Callable[[bool], Any]] = None


def set_simulation_pause_hook(hook: Optional[Callable[[bool], Any]]) -> None:
    """Register the simulation pause/resume integration hook.

    The hook is invoked with ``True`` when the emergency state transitions to
    STOPPED (pause simulation) and with ``False`` when it transitions to
    RUNNING (resume simulation).

    Args:
        hook: Callable receiving a boolean pause flag, or None to clear.
    """
    global _simulation_pause_hook
    _simulation_pause_hook = hook


def _get_db_path(request: Request) -> Path:
    """Resolve the SQLite path from app state, with a repo-local fallback."""
    return Path(getattr(request.app.state, "db_path", DB_PATH))


def _init_db(conn: sqlite3.Connection) -> None:
    """Ensure the emergency_state table exists (idempotent) with WAL mode."""
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute(EMERGENCY_STATE_SQL)
    conn.commit()


def _get_state(conn: sqlite3.Connection) -> dict[str, Any]:
    """Read the current emergency state from SQLite, initializing if needed."""
    row = conn.execute(
        "SELECT state, updated_at, updated_by, reason "
        "FROM emergency_state WHERE id = 1"
    ).fetchone()
    if row is None:
        now = time.time()
        conn.execute(
            "INSERT INTO emergency_state (id, state, updated_at, updated_by, reason) "
            "VALUES (1, 'RUNNING', ?, NULL, NULL)",
            (now,),
        )
        conn.commit()
        return {
            "state": "RUNNING",
            "updated_at": now,
            "updated_by": None,
            "reason": None,
        }
    return {
        "state": row[0],
        "updated_at": row[1],
        "updated_by": row[2],
        "reason": row[3],
    }


def _set_state(
    conn: sqlite3.Connection,
    state: str,
    updated_by: Optional[str],
    reason: Optional[str],
) -> dict[str, Any]:
    """Persist a new emergency state to SQLite and return the resulting record."""
    now = time.time()
    conn.execute(
        "UPDATE emergency_state "
        "SET state = ?, updated_at = ?, updated_by = ?, reason = ? "
        "WHERE id = 1",
        (state, now, updated_by, reason),
    )
    conn.commit()
    return {
        "state": state,
        "updated_at": now,
        "updated_by": updated_by,
        "reason": reason,
    }


router = APIRouter(prefix="/api/emergency", tags=["emergency"])


@router.post("/stop", response_model=StatusResponse)
async def emergency_stop(
    request: Request, body: StopRequest
) -> StatusResponse:
    """Trigger an immediate emergency halt.

    Sets the emergency state to STOPPED, persists it to SQLite, invokes the
    simulation pause hook (if registered), and broadcasts the state change to
    all connected WebSocket clients.

    Args:
        request: FastAPI request object (provides app.state for DB path).
        body: Stop request with optional reason and source.

    Returns:
        StatusResponse with the new STOPPED state.

    Raises:
        HTTPException: If the database operation fails.
    """
    start = time.monotonic()
    db_path = _get_db_path(request)
    try:
        with sqlite3.connect(db_path) as conn:
            _init_db(conn)
            result = _set_state(conn, "STOPPED", body.source, body.reason)
    except sqlite3.Error as exc:
        logger.exception("Failed to persist emergency stop state")
        raise HTTPException(
            status_code=500, detail="Failed to persist emergency state"
        ) from exc

    # Invoke simulation pause hook (D38 integration)
    if _simulation_pause_hook is not None:
        try:
            if asyncio.iscoroutinefunction(_simulation_pause_hook):
                await _simulation_pause_hook(True)
            else:
                _simulation_pause_hook(True)
        except Exception:
            logger.exception("Simulation pause hook failed")

    # Broadcast state change to all WebSocket clients
    await manager.broadcast(
        {
            "event": "emergency_state_changed",
            "state": "STOPPED",
            "updated_at": result["updated_at"],
            "reason": result["reason"],
        }
    )
    elapsed_ms = (time.monotonic() - start) * 1000
    logger.info("E-stop activated in %.1f ms (state=STOPPED)", elapsed_ms)
    return StatusResponse(**result)


@router.post("/reset", response_model=StatusResponse)
async def emergency_reset(
    request: Request, body: ResetRequest
) -> StatusResponse:
    """Clear the emergency state.

    Requires ``confirmation == 'confirm'``. Only transitions from STOPPED to
    RUNNING. Persists the new state to SQLite, invokes the simulation resume
    hook (if registered), and broadcasts the state change to all connected
    WebSocket clients.

    Args:
        request: FastAPI request object (provides app.state for DB path).
        body: Reset request requiring explicit confirmation.

    Returns:
        StatusResponse with the new RUNNING state.

    Raises:
        HTTPException: If confirmation is missing, state is not STOPPED, or
            the database operation fails.
    """
    if body.confirmation != "confirm":
        raise HTTPException(
            status_code=400,
            detail="Confirmation required to reset emergency state",
        )
    db_path = _get_db_path(request)
    try:
        with sqlite3.connect(db_path) as conn:
            _init_db(conn)
            current = _get_state(conn)
            if current["state"] != "STOPPED":
                raise HTTPException(
                    status_code=400,
                    detail="Emergency state is not STOPPED",
                )
            result = _set_state(
                conn, "RUNNING", body.source or "api", body.reason
            )
    except HTTPException:
        raise
    except sqlite3.Error as exc:
        logger.exception("Failed to persist emergency reset state")
        raise HTTPException(
            status_code=500, detail="Failed to persist emergency state"
        ) from exc

    # Invoke simulation resume hook (D38 integration)
    if _simulation_pause_hook is not None:
        try:
            if asyncio.iscoroutinefunction(_simulation_pause_hook):
                await _simulation_pause_hook(False)
            else:
                _simulation_pause_hook(False)
        except Exception:
            logger.exception("Simulation resume hook failed")

    # Broadcast state change to all WebSocket clients
    await manager.broadcast(
        {
            "event": "emergency_state_changed",
            "state": "RUNNING",
            "updated_at": result["updated_at"],
            "reason": result["reason"],
        }
    )
    return StatusResponse(**result)


@router.get("/status", response_model=StatusResponse)
async def emergency_status(request: Request) -> StatusResponse:
    """Return the current emergency state (RUNNING or STOPPED).

    Reads the persisted state from SQLite. Falls back to RUNNING if no
    record exists yet.

    Args:
        request: FastAPI request object (provides app.state for DB path).

    Returns:
        StatusResponse with the current emergency state.
    """
    db_path = _get_db_path(request)
    with sqlite3.connect(db_path) as conn:
        _init_db(conn)
        result = _get_state(conn)
    return StatusResponse(**result)


@router.websocket("/ws")
async def emergency_ws(websocket: WebSocket) -> None:
    """WebSocket endpoint for emergency state broadcast.

    Clients receive the current state immediately upon connecting, and
    subsequent state-change notifications whenever the emergency state
    transitions between RUNNING and STOPPED.

    Args:
        websocket: The WebSocket connection.
    """
    await manager.connect(websocket)
    try:
        # Send current state immediately on connect
        with sqlite3.connect(DB_PATH) as conn:
            _init_db(conn)
            current = _get_state(conn)
            await websocket.send_json(
                {
                    "event": "emergency_state",
                    "state": current["state"],
                    "updated_at": current["updated_at"],
                }
            )
        # Keep the connection alive; wait for client messages (ignored)
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        await manager.disconnect(websocket)