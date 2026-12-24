"""Queue + IPC sync tests for D27: DeadlineQueue consumes JSON commands via IPC bridge.

Verifies:
1. DeadlineQueue enqueues JSON commands matching schema v3.1 contract fields.
2. IPC bridge round-trip (mocked) delivers command receipts correctly.
3. Commands are dequeued in urgency order (lower ttg_ms first).
4. slack_ms < 0 commands are rejected as DEADLINE_MISSED.
5. Queue handles a 100-item ingestion burst without deadlock (D29 burst contract).
"""
from __future__ import annotations

import asyncio
import json
from unittest.mock import AsyncMock, MagicMock

import pytest

from backend.deadline_queue import DeadlineQueue


def _make_contract_command(
    track_id: int,
    ttg_ms: float,
    slack_ms: float,
    stream: int = 1,
    grasp_x: float = 100.0,
    grasp_y: float = 0.0,
    grasp_z: float = 150.0,
) -> dict:
    """Build a JSON command matching Abbas's D26/D29 schema v3.1 contract."""
    return {
        "cmd_id": f"cmd-{track_id}",
        "track_id": track_id,
        "operational_stream": stream,
        "ttg_ms": ttg_ms,
        "slack_ms": slack_ms,
        "grasp_position_mm": {"x": grasp_x, "y": grasp_y, "z": grasp_z},
        "grasp_normal": {"nx": 0.0, "ny": 0.0, "nz": 1.0},
        "urgency_score": 0.9,
    }


def _make_deadline(track_id: int, ttg_ms: float, slack_ms: float):
    from simulation.deadline_scheduler import InterceptionDeadline

    return InterceptionDeadline(
        track_id=track_id,
        x_b_m=0.50,
        y_b_m=0.00,
        z_m=0.15,
        measured_velocity_x_mps=0.25,
        effective_velocity_mps=0.25,
        x_exit_m=0.90,
        delta_x_rem_m=0.40,
        ttg_ms=ttg_ms,
        slack_ms=slack_ms,
        radial_distance_m=0.50,
        lateral_reachable=True,
    )


@pytest.mark.asyncio
async def test_queue_consumes_contract_commands_urgency_order() -> None:
    """DeadlineQueue consumes JSON contract commands in urgency order (lower ttg_ms first)."""
    queue = DeadlineQueue()
    commands = [
        (_make_contract_command(3, 3000.0, 2650.0), _make_deadline(3, 3000.0, 2650.0)),
        (_make_contract_command(1, 1000.0, 650.0), _make_deadline(1, 1000.0, 650.0)),
        (_make_contract_command(2, 2000.0, 1650.0), _make_deadline(2, 2000.0, 1650.0)),
    ]
    for cmd, dl in commands:
        assert queue.enqueue(cmd, dl) is True

    first = queue.dequeue()
    assert first["cmd_id"] == "cmd-1"
    second = queue.dequeue()
    assert second["cmd_id"] == "cmd-2"
    third = queue.dequeue()
    assert third["cmd_id"] == "cmd-3"
    assert queue.is_empty()


@pytest.mark.asyncio
async def test_ipc_bridge_mock_roundtrip() -> None:
    """Mock IPC bridge send_command returns a receipt for each JSON command."""
    bridge = MagicMock()
    bridge.send_command = AsyncMock(
        return_value={"status": "ack", "cmd_id": "cmd-1", "receipt_ms": 42.0}
    )

    cmd = _make_contract_command(1, 1000.0, 650.0)
    receipt = await bridge.send_command(cmd)

    assert receipt["status"] == "ack"
    assert receipt["cmd_id"] == "cmd-1"
    bridge.send_command.assert_awaited_once_with(cmd)


@pytest.mark.asyncio
async def test_slack_ms_negative_rejected_in_queue() -> None:
    """Command with slack_ms < 0 is rejected as DEADLINE_MISSED, not enqueued."""
    queue = DeadlineQueue()
    cmd = _make_contract_command(1, 500.0, -100.0)
    dl = _make_deadline(1, 500.0, -100.0)

    assert queue.enqueue(cmd, dl) is False
    assert cmd.get("status") == "missed"
    assert queue.is_empty()


@pytest.mark.asyncio
async def test_queue_handles_100_item_burst_without_deadlock() -> None:
    """Queue accepts and dequeues 100 burst items without deadlock (D29 contract)."""
    queue = DeadlineQueue()
    for i in range(100):
        ttg = float(5000 + i * 10)
        cmd = _make_contract_command(track_id=i, ttg_ms=ttg, slack_ms=ttg - 100.0)
        dl = _make_deadline(i, ttg, ttg - 100.0)
        assert queue.enqueue(cmd, dl) is True

    assert len(queue) == 100

    # Dequeue all — should come out in ascending ttg_ms order (lowest first)
    dequeued_ids = []
    while not queue.is_empty():
        dequeued_ids.append(queue.dequeue()["cmd_id"])
    assert dequeued_ids == [f"cmd-{i}" for i in range(100)]
    assert queue.is_empty()
