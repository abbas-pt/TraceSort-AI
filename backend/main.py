"""FastAPI application factory for TraceSort-AI (Week 2 scope)."""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.routers.batch_evaluator import router as batch_evaluator_router
from backend.routers.video_stream import router as video_stream_router

from .ipc_bridge import IPCBridge
from .queue import create_worker
from .routers import events
from .routers.emergency import router as emergency_router

# CORS-safe: specific origins only, no wildcard origins allowed.
ALLOWED_ORIGINS = [
    "http://localhost:3000",
    "http://localhost:5173",
    "http://127.0.0.1:3000",
    "http://127.0.0.1:5173",
]


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan: startup and shutdown."""
    # Startup
    # Create IPC bridge and queue worker
    ipc_bridge = IPCBridge()
    worker = await create_worker(ipc_bridge)

    # Store in app state for access in routers
    app.state.ipc_bridge = ipc_bridge
    app.state.worker = worker
    app.state.db_path = "backend/tracesort.db"

    yield

    # Shutdown
    await worker.stop()
    await ipc_bridge.disconnect()


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    app = FastAPI(
        title="TraceSort-AI API",
        version="0.1.0",
        lifespan=lifespan,
    )

    # CORS middleware - specific origins only, no wildcard
    app.add_middleware(
        CORSMiddleware,
        allow_origins=ALLOWED_ORIGINS,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "Authorization", "X-Requested-With"],
    )

    # Include routers
    app.include_router(events.router, prefix="/api/v1")
    app.include_router(video_stream_router)
    app.include_router(emergency_router)
    app.include_router(batch_evaluator_router)

    @app.get("/health")
    async def health_check():
        return {"status": "ok"}

    return app


app = create_app()
