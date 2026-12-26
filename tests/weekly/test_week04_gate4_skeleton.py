"""Week 4 Gate 4 Skeleton & Contract Verification Suite."""

from __future__ import annotations

import time

import pytest

from backend.interfaces.ik_solver_stub import UR5DampedLeastSquaresIK


@pytest.mark.week4
def test_D16_dls_ik_contract_and_limits() -> None:
    """Verify D16 IK solver bounds and contract schema."""
    solver = UR5DampedLeastSquaresIK()
    target_pose = {
        "grasp_position_mm": {"x": 350.0, "y": -150.0, "z": 200.0},
        "grasp_normal": {"nx": 0.0, "ny": 0.0, "nz": 1.0},
    }

    q_sol = solver.solve(target_pose)
    assert len(q_sol) == 6, f"Expected 6 joint angles, got {len(q_sol)}"
    assert all(-3.14159265 <= q <= 3.14159265 for q in q_sol), (
        "Joint limit violation detected"
    )


@pytest.mark.week4
@pytest.mark.perf
def test_D16_ik_execution_latency_constraint() -> None:
    """Ensure numerical IK convergence stays strictly under 1.0 ms budget."""
    solver = UR5DampedLeastSquaresIK()
    target_pose = {
        "grasp_position_mm": {"x": 400.0, "y": 0.0, "z": 250.0},
        "grasp_normal": {"nx": 0.0, "ny": 0.0, "nz": 1.0},
    }

    # Warmup
    for _ in range(10):
        solver.solve(target_pose)

    start_time = time.perf_counter()
    iterations = 500
    for _ in range(iterations):
        solver.solve(target_pose)
    elapsed_total = time.perf_counter() - start_time

    mean_latency_ms = (elapsed_total / iterations) * 1000.0
    assert mean_latency_ms <= 1.0, (
        f"IK latency exceeded threshold: {mean_latency_ms:.4f} ms > 1.0 ms"
    )
