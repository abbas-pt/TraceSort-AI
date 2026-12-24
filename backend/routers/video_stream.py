"""Video stream WebSocket router (D36).

FastAPI WebSocket endpoint that streams JPEG-encoded frames from the
PyBullet simulation at 25+ FPS to connected clients. Maintains a connection
manager tracking active WebSocket clients and performs graceful shutdown on
client disconnect.
"""

from __future__ import annotations

import asyncio
import io
import logging
from typing import Set

import cv2
import numpy as np
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

logger = logging.getLogger(__name__)

# Target frame rate: 25+ FPS
TARGET_FPS = 25
FRAME_INTERVAL_S = 1.0 / TARGET_FPS

# JPEG encoding quality (1-100)
JPEG_QUALITY = 80

# Frame dimensions
FRAME_WIDTH = 640
FRAME_HEIGHT = 480


class ConnectionManager:
    """Tracks active WebSocket clients for the video stream."""

    def __init__(self) -> None:
        self._active: Set[WebSocket] = set()
        self._lock = asyncio.Lock()

    async def connect(self, websocket: WebSocket) -> None:
        """Accept and register a new WebSocket client."""
        await websocket.accept()
        async with self._lock:
            self._active.add(websocket)
        logger.info("Video client connected (%d active)", len(self._active))

    async def disconnect(self, websocket: WebSocket) -> None:
        """Remove a WebSocket client from the active set."""
        async with self._lock:
            self._active.discard(websocket)
        logger.info("Video client disconnected (%d active)", len(self._active))

    async def broadcast(self, data: bytes) -> None:
        """Send a frame to all active clients, dropping disconnected ones."""
        disconnected: list[WebSocket] = []
        async with self._lock:
            clients = list(self._active)
        for client in clients:
            try:
                await client.send_bytes(data)
            except Exception:
                disconnected.append(client)
        for client in disconnected:
            await self.disconnect(client)

    @property
    def client_count(self) -> int:
        """Return the number of active clients."""
        return len(self._active)


manager = ConnectionManager()


def generate_frame() -> bytes:
    """Generate a single JPEG-encoded frame from the simulation.

    Returns a JPEG byte payload representing the current simulation frame.
    This placeholder renders a synthetic frame; integrate with PyBullet
    camera output when the simulator is connected.
    """
    frame = np.zeros((FRAME_HEIGHT, FRAME_WIDTH, 3), dtype=np.uint8)
    frame[:] = (40, 40, 60)  # dark slate background
    cx = FRAME_WIDTH // 2
    cy = FRAME_HEIGHT // 2
    cv2.circle(frame, (cx, cy), 60, (0, 255, 0), -1)
    cv2.putText(
        frame,
        "SIMULATION",
        (cx - 90, cy + 10),
        cv2.FONT_HERSHEY_SIMPLEX,
        1.0,
        (255, 255, 255),
        2,
    )
    encode_param = [int(cv2.IMWRITE_JPEG_QUALITY), JPEG_QUALITY]
    _, encoded = cv2.imencode(".jpg", frame, encode_param)
    return encoded.tobytes()


router = APIRouter(tags=["video"])


@router.websocket("/video")
async def video_stream(websocket: WebSocket) -> None:
    """WebSocket endpoint streaming JPEG frames from the simulation.

    Accepts a WebSocket connection, registers the client in the connection
    manager, and continuously sends JPEG frames at ~25 FPS until the client
    disconnects. On disconnect, the client is removed from the active set.
    """
    await manager.connect(websocket)
    try:
        while True:
            frame = generate_frame()
            await manager.broadcast(frame)
            await asyncio.sleep(FRAME_INTERVAL_S)
    except WebSocketDisconnect:
        pass
    finally:
        await manager.disconnect(websocket)
