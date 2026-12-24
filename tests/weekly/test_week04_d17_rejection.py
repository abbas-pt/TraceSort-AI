"""D17 — Unreachable target rejection in the priority queue (Reza workstream).

Verifies that candidate targets outside the ``R = 0.85 m`` operational envelope
or with kinematically infeasible IK are marked ``missed`` and purged from the
:class:`backend.queue.PriorityQueueWorker` without retry, while feasible targets
remain queued / dispatched normally.
"""

from __future__ import annotations

import asyncio

import pytest

from backend.ipc_bridge import IPCBridge
from backend.queue import D17_REJECT_REASONS, PriorityQueueWorker
from simulation.workspace import ReachabilityReason


def _command(command_id: str, position_mm: tuple[float, float, float],
             ttg_ms: int = 100) -> dict:
    """Build a schema v3.1 command with a grasp position in millimetres."""
    x, y, z = position_mm
    return {
        "schema_version": "3.1",
        "command_id": command_id,
        "track_id": 1,
        "target_bin": 1,
        "action": "PICK_AND_PLACE",
        "grasp_position_mm": {"x": x, "y": y, "z": z},
        "grasp_normal": {"nx": 0.0, "ny": 0.0, "nz": 1.0},
        "ttg_ms": ttg_ms,
    }


@pytest.mark.week4
def test_d17_outside_envelope_marked_missed_and_purged() -> None:
    """A target outside R = 0.85 m is marked ``missed`` and removed from queue."""

    async def scenario() -> None:
        worker = PriorityQueueWorker(IPCBridge())
        # World metres (2.0, 0.0, 0.1) -> radial distance ~1.56 m > 0.85 m.
        command = _command("cmd_far", (2000.0, 0.0, 100.0))
        dispatched = worker.dispatch(command)
        assert dispatched is False
        assert command["status"] == "missed"
        reason = command["rejection_reason"]
        assert reason == ReachabilityReason.OUTSIDE_ENVELOPE_RADIUS.value
        assert ReachabilityReason.OUTSIDE_ENVELOPE_RADIUS in D17_REJECT_REASONS
        assert worker.pending_commands() == []
        await worker.stop()

    asyncio.run(scenario())


@pytest.mark.week4
def test_d17_ik_non_convergence_marked_missed_and_purged() -> None:
    """A target with kinematically infeasible IK is marked ``missed`` (no retry)."""

    async def scenario() -> None:
        worker = PriorityQueueWorker(IPCBridge())
        # Envelope-valid but IK-infeasible target (see d17_workspace_audit.md).
        command = _command("cmd_ik", (1050.0, -370.0, 950.0))
        dispatched = worker.dispatch(command)
        assert dispatched is False
        assert command["status"] == "missed"
        assert command["rejection_reason"] == ReachabilityReason.IK_NOT_CONVERGED.value
        assert ReachabilityReason.IK_NOT_CONVERGED in D17_REJECT_REASONS
        assert worker.pending_commands() == []
        await worker.stop()

    asyncio.run(scenario())


@pytest.mark.week4
def test_d17_feasible_target_remains_queued() -> None:
    """A feasible target remains queued and is dispatched normally."""

    async def scenario() -> None:
        worker = PriorityQueueWorker(IPCBridge())
        # Bin 1 centre: reachable, IK-verified (see d17_workspace_audit.md).
        command = _command("cmd_ok", (560.0, -740.0, 300.0))
        dispatched = worker.dispatch(command)
        assert dispatched is True
        assert command["status"] != "missed"
        pending = [c["command_id"] for c in worker.pending_commands()]
        assert "cmd_ok" in pending
        await worker.stop()

    asyncio.run(scenario())
