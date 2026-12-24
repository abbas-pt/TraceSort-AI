"""D24 Urgency-sorted deadline priority queue for the backend.

Consumes ``ttg_ms`` from Abbas's deadline equations
(``simulation/deadline_scheduler.InterceptionDeadline``). Lower ``ttg_ms`` =
higher urgency = dispatched first. Provides slack_ms gating and
deadline-missed detection.

Integrates with the existing D06 ``PriorityQueueWorker`` pattern in
``backend/queue.py`` but adds urgency-sorted ordering guarantees and
deadline-missed rejection required for D24.
"""

from __future__ import annotations

import heapq
from dataclasses import dataclass, field
from typing import Any, Optional

from simulation.deadline_scheduler import (
    InterceptionDeadline,
    ScheduleRejectionReason,
)


@dataclass(order=True)
class QueuedDeadlineItem:
    """Queue item ordered by urgency (ttg_ms). Lower ttg_ms = higher priority."""
    urgency_ttg_ms: float
    sequence: int = field(compare=True)
    command: dict[str, Any] = field(compare=False)
    deadline: Optional[InterceptionDeadline] = field(compare=False, default=None)


class DeadlineQueue:
    """Urgency-sorted priority queue for interception deadline scheduling.

    Items are ordered by ``ttg_ms`` (time-to-go in milliseconds). Lower
    ``ttg_ms`` means the interception deadline is sooner, so the item is
    more urgent and is dequeued first.
    """

    def __init__(self) -> None:
        self._heap: list[QueuedDeadlineItem] = []
        self._counter = 0

    def enqueue(
        self,
        command: dict[str, Any],
        deadline: Optional[InterceptionDeadline] = None,
    ) -> bool:
        """Enqueue a command with urgency based on ``ttg_ms``.

        Returns ``False`` (and marks the command ``missed``) if the deadline
        is already passed (``slack_ms < 0``). Otherwise enqueues with
        ``ttg_ms`` as the urgency key and returns ``True``.
        """
        ttg_ms = float(command.get("ttg_ms", 0.0))

        if deadline is not None and deadline.slack_ms < 0.0:
            command["status"] = "missed"
            command["rejection_reason"] = ScheduleRejectionReason.DEADLINE_MISSED.value
            return False

        self._counter += 1
        item = QueuedDeadlineItem(
            urgency_ttg_ms=ttg_ms,
            sequence=self._counter,
            command=command,
            deadline=deadline,
        )
        heapq.heappush(self._heap, item)
        command["status"] = "queued"
        return True

    def dequeue(self) -> Optional[dict[str, Any]]:
        """Dequeue the most urgent item (lowest ``ttg_ms``).

        Returns ``None`` if the queue is empty.
        """
        if not self._heap:
            return None
        item = heapq.heappop(self._heap)
        return item.command

    def peek(self) -> Optional[dict[str, Any]]:
        """Peek at the most urgent item without removing it."""
        if not self._heap:
            return None
        return self._heap[0].command

    def __len__(self) -> int:
        return len(self._heap)

    def is_empty(self) -> bool:
        return len(self._heap) == 0

    def get_urgent_items(self, max_ttg_ms: float) -> list[dict[str, Any]]:
        """Return items with ``ttg_ms <= max_ttg_ms``, sorted by urgency.

        These are items whose interception deadline is imminent enough to
        warrant immediate dispatch.
        """
        urgent = [
            item.command
            for item in self._heap
            if item.urgency_ttg_ms <= max_ttg_ms
        ]
        urgent.sort(key=lambda c: float(c.get("ttg_ms", 0.0)))
        return urgent

    def ordered_items(self) -> list[dict[str, Any]]:
        """Return all items in dispatch order (most urgent first) without
        consuming them."""
        return [item.command for item in sorted(self._heap)]
