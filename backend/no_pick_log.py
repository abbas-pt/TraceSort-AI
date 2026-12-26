"""D34 No-Pick Event Logger for the backend.

Logs no-pick / rejection events emitted by the priority queue
(``backend.deadline_queue.DeadlineQueue`` and ``backend.queue.PriorityQueueWorker``).
Each rejected command carries ``status`` and ``rejection_reason`` fields set by
the queue; this logger records them into an append-only event table for
downstream Gate 7 review.
"""

from __future__ import annotations

import time
from typing import Any


class NoPickEventLogger:
    """Append-only log of no-pick / rejection events from the priority queue.

    The logger does not intercept the queue itself; callers pass a command
    dict that the queue has already marked as rejected (``status == "missed"``)
    together with the queue name. The logger snapshots the command and stores
    an immutable event record.
    """

    def __init__(self) -> None:
        self._events: list[dict[str, Any]] = []
        self._sequence = 0

    def log_rejection(
        self,
        command: dict[str, Any],
        queue_name: str,
    ) -> dict[str, Any]:
        """Record a no-pick rejection event.

        Args:
            command: Command dict already annotated by the queue with
                ``status`` and ``rejection_reason`` fields.
            queue_name: Human-readable name of the queue that rejected it.

        Returns:
            The immutable event record that was stored.
        """
        self._sequence += 1
        event: dict[str, Any] = {
            "event_id": f"np-{self._sequence:04d}",
            "sequence": self._sequence,
            "timestamp_ms": time.time() * 1000.0,
            "queue": queue_name,
            "item_id": command.get("cmd_id"),
            "candidate_id": command.get("cmd_id"),
            "status": command.get("status"),
            "rejection_reason": command.get("rejection_reason"),
            "ttg_ms": command.get("ttg_ms"),
            "command": dict(command),
        }
        self._events.append(event)
        return event

    def get_events(self) -> list[dict[str, Any]]:
        """Return a copy of all logged no-pick events."""
        return list(self._events)

    def get_events_by_reason(self, reason: str) -> list[dict[str, Any]]:
        """Return all logged events whose ``rejection_reason`` matches."""
        return [e for e in self._events if e.get("rejection_reason") == reason]

    def get_rejection_stats(self) -> dict:
        """Return summary stats of all logged no-pick events."""
        by_reason: dict[str, int] = {}
        for e in self._events:
            reason = e.get("rejection_reason", "unknown")
            by_reason[reason] = by_reason.get(reason, 0) + 1
        return {
            "total": len(self._events),
            "by_reason": by_reason,
            "last_seq": self._sequence,
        }

    def get_recent_rejections(self, limit: int = 10) -> list[dict[str, Any]]:
        """Return the most recent ``limit`` rejection events."""
        return list(self._events[-limit:])

    def get_event_count(self) -> int:
        """Return the total number of logged no-pick events."""
        return len(self._events)

    def clear(self) -> None:
        """Remove all logged events (primarily for test isolation)."""
        self._events.clear()
        self._sequence = 0
