"""Priority queue worker for non-blocking command dispatch (D06)."""

import asyncio
from dataclasses import dataclass, field
from typing import Any

from .ipc_bridge import IPCBridge


@dataclass(order=True)
class QueuedCommand:
    """Command with priority and sequence for deadline-sorted dispatch."""

    priority: int
    sequence: int = field(compare=True)
    command: dict[str, Any] = field(compare=False)
    future: asyncio.Future = field(compare=False, default_factory=asyncio.Future)


def _consume_future_exception(future: asyncio.Future) -> None:
    """Mark worker future exceptions as retrieved to avoid loop warnings."""
    if not future.cancelled():
        future.exception()


class PriorityQueueWorker:
    """Async priority queue worker for non-blocking command dispatch."""

    def __init__(self, ipc_bridge: IPCBridge):
        self._queue: asyncio.PriorityQueue[QueuedCommand] = asyncio.PriorityQueue()
        self._ipc_bridge = ipc_bridge
        self._worker_task: asyncio.Task | None = None
        self._sequence = 0
        self._running = False

    async def start(self) -> None:
        """Start the worker background task."""
        if self._running:
            return
        self._running = True
        self._worker_task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        """Stop the worker."""
        self._running = False
        if self._worker_task:
            self._worker_task.cancel()
            try:
                await self._worker_task
            except asyncio.CancelledError:
                pass

    def dispatch(self, command: dict[str, Any]) -> bool:
        """Enqueue ``command`` without awaiting the simulator roundtrip.

        Priority is the command's ``ttg_ms``: lower time-to-go sorts first.
        Returns immediately after a non-blocking ``put_nowait``.
        """
        loop = asyncio.get_running_loop()
        future = loop.create_future()
        future.add_done_callback(_consume_future_exception)
        priority = int(command.get("ttg_ms", 0))
        self._sequence += 1
        queued = QueuedCommand(
            priority=priority,
            sequence=self._sequence,
            command=command,
            future=future,
        )
        self._queue.put_nowait(queued)
        return True

    def pending_commands(self) -> list[dict[str, Any]]:
        """Return pending commands in dispatch order without consuming them."""
        return [item.command for item in sorted(self._queue._queue)]

    async def enqueue(
        self, command: dict[str, Any], priority: int = 0
    ) -> dict[str, Any]:
        """Enqueue a command and await its execution receipt."""
        self._sequence += 1
        future: asyncio.Future = asyncio.Future()
        future.add_done_callback(_consume_future_exception)
        queued = QueuedCommand(
            priority=priority,
            sequence=self._sequence,
            command=command,
            future=future,
        )
        await self._queue.put(queued)
        return await future

    async def _run(self) -> None:
        """Main worker loop: dispatch commands via IPC bridge."""
        while self._running:
            try:
                queued = await asyncio.wait_for(self._queue.get(), timeout=0.1)
            except asyncio.TimeoutError:
                continue

            try:
                receipt = await self._ipc_bridge.send_command(queued.command)
                queued.future.set_result(receipt)
            except Exception as exc:
                queued.future.set_exception(exc)
            finally:
                self._queue.task_done()


async def create_worker(ipc_bridge: IPCBridge | None = None) -> PriorityQueueWorker:
    """Create and start a worker with a lazily connected IPC bridge."""
    bridge = ipc_bridge or IPCBridge()
    worker = PriorityQueueWorker(bridge)
    await worker.start()
    return worker
