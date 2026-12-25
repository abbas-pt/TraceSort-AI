"""D23 Asyncio event bus for the FastAPI loop.

Provides an asyncio-based pub/sub event bus with sub-ms event dispatch for the
TraceSort-AI backend. Subscribers register coroutine or callable handlers for
event types; publishers publish events that are dispatched to matching
subscribers via an asyncio queue and a dedicated dispatch task.

Integrates with the existing FastAPI lifespan pattern in ``backend/main.py``
via ``start_event_bus()`` / ``stop_event_bus()``.
"""

from __future__ import annotations

import asyncio
import time
from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Callable

EventType = str
EventHandler = Callable[[dict[str, Any]], object]


@dataclass(frozen=True)
class EventBusStats:
    """Event bus performance statistics (immutable snapshot)."""

    events_published: int = 0
    events_dispatched: int = 0
    dispatch_errors: int = 0
    max_dispatch_latency_ms: float = 0.0
    mean_dispatch_latency_ms: float = 0.0


class AsyncEventBus:
    """Asyncio event bus for sub-ms event dispatch in the FastAPI loop.

    Usage:
        bus = AsyncEventBus()
        await bus.start()
        bus.subscribe("item_detected", my_handler)
        bus.publish("item_detected", {"track_id": 1, "x": 0.5})
        await bus.stop()
    """

    def __init__(self) -> None:
        self._subscribers: dict[EventType, list[EventHandler]] = defaultdict(list)
        self._queue: asyncio.Queue[tuple[EventType, dict[str, Any]]] = asyncio.Queue()
        self._task: asyncio.Task | None = None
        self._running = False
        self._published = 0
        self._dispatched = 0
        self._errors = 0
        self._max_latency_ms = 0.0
        self._mean_latency_ms = 0.0
        self._lock = asyncio.Lock()

    async def start(self) -> None:
        """Start the event bus dispatch loop."""
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._dispatch_loop())

    async def stop(self) -> None:
        """Stop the event bus and drain the dispatch loop."""
        self._running = False
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    def subscribe(self, event_type: EventType, handler: EventHandler) -> None:
        """Register ``handler`` for ``event_type``.

        Handlers may be sync callables or async coroutine functions. Sync
        handlers are invoked directly; async handlers are awaited.
        """
        self._subscribers[event_type].append(handler)

    def unsubscribe(self, event_type: EventType, handler: EventHandler) -> None:
        """Remove ``handler`` from ``event_type`` subscribers."""
        handlers = self._subscribers.get(event_type)
        if handlers is not None and handler in handlers:
            handlers.remove(handler)

    def publish(self, event_type: EventType, payload: dict[str, Any]) -> None:
        """Publish an event non-blocking.

        Safe to call from sync or async contexts. The event is enqueued and
        dispatched asynchronously by the dispatch loop.
        """
        if not self._running:
            raise RuntimeError("event bus is not started; call start() first")
        self._published += 1
        self._queue.put_nowait((event_type, dict(payload)))

    async def _dispatch_loop(self) -> None:
        """Main dispatch loop: pull events from the queue and fan out to subscribers."""
        while self._running:
            try:
                event_type, payload = await asyncio.wait_for(
                    self._queue.get(), timeout=0.1
                )
            except asyncio.TimeoutError:
                continue

            start = time.perf_counter()
            handlers = list(self._subscribers.get(event_type, []))
            for handler in handlers:
                try:
                    result = handler(payload)
                    if asyncio.iscoroutine(result):
                        await result
                    self._dispatched += 1
                except Exception:
                    self._errors += 1

            elapsed_ms = (time.perf_counter() - start) * 1000.0
            self._max_latency_ms = max(self._max_latency_ms, elapsed_ms)
            n = self._dispatched
            if n > 0:
                self._mean_latency_ms = (
                    self._mean_latency_ms * (n - 1) + elapsed_ms
                ) / n
            else:
                self._mean_latency_ms = elapsed_ms
            self._queue.task_done()

    def stats(self) -> EventBusStats:
        """Return an immutable snapshot of current event bus statistics."""
        return EventBusStats(
            events_published=self._published,
            events_dispatched=self._dispatched,
            dispatch_errors=self._errors,
            max_dispatch_latency_ms=self._max_latency_ms,
            mean_dispatch_latency_ms=self._mean_latency_ms,
        )


# ---------------------------------------------------------------------------
# Module-level singleton
# ---------------------------------------------------------------------------

_event_bus: AsyncEventBus | None = None


def get_event_bus() -> AsyncEventBus:
    """Return the module-level event bus singleton (create if needed)."""
    global _event_bus
    if _event_bus is None:
        _event_bus = AsyncEventBus()
    return _event_bus


async def start_event_bus() -> AsyncEventBus:
    """Create (if needed) and start the module-level event bus."""
    bus = get_event_bus()
    await bus.start()
    return bus


async def stop_event_bus() -> None:
    """Stop the module-level event bus."""
    global _event_bus
    if _event_bus is not None:
        await _event_bus.stop()
        _event_bus = None
