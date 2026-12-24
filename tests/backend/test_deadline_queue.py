"""Async tests for backend.deadline_queue.D24 urgency-sorted priority queue.

Verifies:
1. Commands with lower ttg_ms are dequeued before commands with higher ttg_ms.
2. Commands with slack_ms < 0 are rejected with status 'missed' and
   rejection_reason 'DEADLINE_MISSED'.
3. get_urgent_items(max_ttg_ms) returns only items within the threshold,
   sorted by urgency.

Synthetic data mimics Abbas's InterceptionDeadline output from
simulation/deadline_scheduler.py.
"""
from __future__ import annotations

import asyncio

import pytest

from backend.deadline_queue import DeadlineQueue
from simulation.deadline_scheduler import InterceptionDeadline


def _make_deadline(
    track_id: int,
    ttg_ms: float,
    slack_ms: float,
    effective_velocity_mps: float = 0.25,
) -> InterceptionDeadline:
    """Build a synthetic InterceptionDeadline mimicking Abbas's deadline output."""
    return InterceptionDeadline(
        track_id=track_id,
        x_b_m=0.50,
        y_b_m=0.00,
        z_m=0.15,
        measured_velocity_x_mps=0.25,
        effective_velocity_mps=effective_velocity_mps,
        x_exit_m=0.90,
        delta_x_rem_m=0.40,
        ttg_ms=ttg_ms,
        slack_ms=slack_ms,
        radial_distance_m=0.50,
        lateral_reachable=True,
    )


@pytest.mark.asyncio
async def test_lower_ttg_ms_dequeued_first() -> None:
    """Commands with lower ttg_ms are dequeued before commands with higher ttg_ms."""
    queue = DeadlineQueue()
    commands = [
        {"cmd_id": "c3", "ttg_ms": 3000.0},
        {"cmd_id": "c1", "ttg_ms": 1000.0},
        {"cmd_id": "c2", "ttg_ms": 2000.0},
    ]
    deadlines = [
        _make_deadline(3, 3000.0, 2650.0),
        _make_deadline(1, 1000.0, 650.0),
        _make_deadline(2, 2000.0, 1650.0),
    ]
    for cmd, dl in zip(commands, deadlines):
        assert queue.enqueue(cmd, dl) is True

    first = queue.dequeue()
    assert first["cmd_id"] == "c1"
    second = queue.dequeue()
    assert second["cmd_id"] == "c2"
    third = queue.dequeue()
    assert third["cmd_id"] == "c3"
    assert queue.is_empty()


@pytest.mark.asyncio
async def test_slack_ms_negative_rejected_as_deadline_missed() -> None:
    """slack_ms < 0 marks command as missed with DEADLINE_MISSED reason."""
    queue = DeadlineQueue()
    command = {"cmd_id": "c_missed", "ttg_ms": 500.0}
    deadline = _make_deadline(1, 500.0, -100.0)  # slack_ms < 0

    assert queue.enqueue(command, deadline) is False
    assert command["status"] == "missed"
    assert command["rejection_reason"] == "DEADLINE_MISSED"
    assert queue.is_empty()


@pytest.mark.asyncio
async def test_get_urgent_items_within_threshold() -> None:
    """get_urgent_items(max_ttg_ms) returns only items within threshold, sorted by urgency."""
    queue = DeadlineQueue()
    items = [
        ({"cmd_id": "a", "ttg_ms": 500.0}, _make_deadline(1, 500.0, 400.0)),
        ({"cmd_id": "b", "ttg_ms": 200.0}, _make_deadline(2, 200.0, 100.0)),
        ({"cmd_id": "c", "ttg_ms": 800.0}, _make_deadline(3, 800.0, 700.0)),
        ({"cmd_id": "d", "ttg_ms": 1500.0}, _make_deadline(4, 1500.0, 1400.0)),
    ]
    for cmd, dl in items:
        queue.enqueue(cmd, dl)

    urgent = queue.get_urgent_items(max_ttg_ms=600.0)
    assert len(urgent) == 2
    assert urgent[0]["cmd_id"] == "b"
    assert urgent[1]["cmd_id"] == "a"


@pytest.mark.asyncio
async def test_deadline_missed_not_enqueued() -> None:
    """A missed deadline item is never inserted into the heap."""
    queue = DeadlineQueue()
    good_cmd = {"cmd_id": "good", "ttg_ms": 1000.0}
    good_dl = _make_deadline(1, 1000.0, 500.0)
    missed_cmd = {"cmd_id": "missed", "ttg_ms": 100.0}
    missed_dl = _make_deadline(2, 100.0, -50.0)

    assert queue.enqueue(good_cmd, good_dl) is True
    assert queue.enqueue(missed_cmd, missed_dl) is False
    assert missed_cmd["status"] == "missed"

    assert len(queue) == 1
    assert queue.dequeue()["cmd_id"] == "good"
    assert queue.is_empty()


def test_queue_is_sync_usable_without_event_loop() -> None:
    """DeadlineQueue enqueue/dequeue are synchronous; usable without asyncio."""
    queue = DeadlineQueue()
    cmd = {"cmd_id": "sync", "ttg_ms": 42.0}
    dl = _make_deadline(1, 42.0, 10.0)
    assert queue.enqueue(cmd, dl) is True
    assert queue.dequeue()["cmd_id"] == "sync"
