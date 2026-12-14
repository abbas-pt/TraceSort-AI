"""FastAPI application factory for TraceSort-AI (Week 2 scope)."""

from contextlib import asynccontextmanager

from fastapi import FastAPI

from .ipc_bridge import IPCBridge
from .queue import create_worker
from .routers import events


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

    # Include routers
    app.include_router(events.router, prefix="/api/v1")

    @app.get("/health")
    async def health_check():
        return {"status": "ok"}

    return app


app = create_app()