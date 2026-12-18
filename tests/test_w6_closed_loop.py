"""Tests for Week 6 Option B (C5 / specs/018-closed-loop-integration).

Covers:
- W-5: ``tool_rotation_from_grasp`` sign convention and SO(3) validity.
- W-6: D24/D18/D19 ``ttg_ms`` scheduling consistency (``verify_interceptability``).
- W-3: closed-loop execution orchestrator smoke tests.
"""

from __future__ import annotations

import math
from typing import Final

import numpy as np
import pytest

from simulation.deadline_scheduler import (
    DeadlineScheduler,
    DeadlineSchedulerConfig,
    InterceptionDeadline,
)
from simulation.dynamic_interception import (
    InterceptionConfig,
    InterceptionPlan,
    plan_dynamic_interception,
)
from simulation.ik_dls import DEFAULT_IK_SEED
from simulation.moving_frame import (
    MovingFramePredictor,
    NOMINAL_BELT_SPEED_MPS,
)
from simulation.pca_grasp import tool_rotation_from_grasp


# ---------------------------------------------------------------------------
# W-5: tool orientation transform sign convention
# ---------------------------------------------------------------------------


def test_tool_rotation_from_grasp_is_proper_rotation() -> None:
    """The transform must return an orthonormal SO(3) matrix (det = +1)."""
    rotation = tool_rotation_from_grasp(0.0, (0.0, 0.0, 1.0))
    assert rotation.shape == (3, 3)
    assert np.allclose(rotation @ rotation.T, np.eye(3), atol=1e-9)
    assert np.allclose(rotation.T @ rotation, np.eye(3), atol=1e-9)
    assert float(np.linalg.det(rotation)) == pytest.approx(1.0, abs=1e-9)


def test_tool_rotation_from_grasp_tool_z_is_anti_parallel_to_normal() -> None:
    """Tool z (third column) must be anti-parallel to the PCA surface normal."""
    rotation = tool_rotation_from_grasp(0.0, (0.0, 0.0, 1.0))
    assert np.allclose(rotation[:, 2], (0.0, 0.0, -1.0), atol=1e-9)

    tilted = (0.3, 0.4, math.sqrt(1.0 - 0.09 - 0.16))
    unit = np.asarray(tilted, dtype=np.float64)
    unit = unit / np.linalg.norm(unit)
    tilted_rotation = tool_rotation_from_grasp(0.5, tuple(unit))
    assert np.allclose(tilted_rotation[:, 2], -unit, atol=1e-9)


def test_tool_rotation_from_grasp_yaw_follows_obb_theta() -> None:
    """Tool x (first column) must rotate with obb_theta_rad inside the belt plane."""
    flat = (0.0, 0.0, 1.0)
    assert np.allclose(
        tool_rotation_from_grasp(0.0, flat)[:, 0], (1.0, 0.0, 0.0), atol=1e-9
    )
    assert np.allclose(
        tool_rotation_from_grasp(math.pi / 2.0, flat)[:, 0], (0.0, 1.0, 0.0), atol=1e-9
    )
    assert np.allclose(
        tool_rotation_from_grasp(-math.pi / 2.0, flat)[:, 0], (0.0, -1.0, 0.0), atol=1e-9
    )
    assert np.allclose(
        tool_rotation_from_grasp(math.pi, flat)[:, 0], (-1.0, 0.0, 0.0), atol=1e-9
    )


def test_tool_rotation_from_grasp_never_uses_raw_theta_as_joint_angle() -> None:
    """A 180 deg yaw must produce a reversed tool x but an unchanged tool z."""
    flat = (0.0, 0.0, 1.0)
    rotation = tool_rotation_from_grasp(math.pi, flat)
    assert np.allclose(rotation[:, 2], (0.0, 0.0, -1.0), atol=1e-9)
    # Right-handed consistency: y = z x x
    assert np.allclose(rotation[:, 1], np.cross(rotation[:, 2], rotation[:, 0]), atol=1e-9)


def test_tool_rotation_from_grasp_rejects_invalid_input() -> None:
    """Non-finite theta, degenerate normals and bad shapes must raise ValueError."""
    with pytest.raises(ValueError):
        tool_rotation_from_grasp(float("nan"), (0.0, 0.0, 1.0))
    with pytest.raises(ValueError):
        tool_rotation_from_grasp(0.0, (1.0, 2.0))
    with pytest.raises(ValueError):
        tool_rotation_from_grasp(0.0, (float("nan"), 0.0, 0.0))
    # A zero-length normal falls back to the tool-down axis instead of failing.
    fallback = tool_rotation_from_grasp(0.0, (0.0, 0.0, 0.0))
    assert np.allclose(fallback[:, 2], (0.0, 0.0, -1.0), atol=1e-9)


# ---------------------------------------------------------------------------
# W-6: D24 <-> D18 / D19 ttg_ms scheduling consistency
# ---------------------------------------------------------------------------

DEADLINE_CONFIG: Final[DeadlineSchedulerConfig] = DeadlineSchedulerConfig(
    execution_time_min_ms=250.0,
    safety_margin_ms=100.0,
    urgency_horizon_ms=2000.0,
)


def _deadline(
    *,
    ttg_ms: float,
    x_b_m: float = -0.50,
    y_b_m: float = 0.0,
    lateral_reachable: bool = True,
) -> InterceptionDeadline:
    """Build a validated D24 deadline for the W-6 consistency checks."""
    return InterceptionDeadline._validated(
        track_id=1,
        x_b_m=x_b_m,
        y_b_m=y_b_m,
        z_m=0.15,
        measured_velocity_x_mps=NOMINAL_BELT_SPEED_MPS,
        effective_velocity_mps=NOMINAL_BELT_SPEED_MPS,
        x_exit_m=0.30,
        delta_x_rem_m=0.30 - x_b_m,
        ttg_ms=ttg_ms,
        slack_ms=ttg_ms - DEADLINE_CONFIG.execution_time_min_ms
        - DEADLINE_CONFIG.safety_margin_ms,
        radial_distance_m=0.5,
        lateral_reachable=lateral_reachable,
    )


def test_verify_interceptability_accepts_reconciled_deadline() -> None:
    """A deadline whose ttg_ms equals the D18 window end is interceptable."""
    scheduler = DeadlineScheduler(DEADLINE_CONFIG)
    predictor = MovingFramePredictor(
        initial_position_m=(-0.50, 0.0, 0.15),
        nominal_velocity_mps=NOMINAL_BELT_SPEED_MPS,
    )
    window = predictor.find_interception_window(t_max_s=4.0)
    assert window.feasible
    window_end_ms = 1000.0 * float(window.end_time_s or 0.0)

    ok, detail = scheduler.verify_interceptability(
        _deadline(ttg_ms=window_end_ms), predictor
    )
    assert ok is True, detail
    assert "Interceptable" in detail


def test_verify_interceptability_rejects_infeasible_d18_window() -> None:
    """A target that already left the belt has no D18 window and is rejected."""
    scheduler = DeadlineScheduler(DEADLINE_CONFIG)
    predictor = MovingFramePredictor(
        initial_position_m=(1.0, 0.0, 0.15),
        nominal_velocity_mps=NOMINAL_BELT_SPEED_MPS,
    )
    ok, detail = scheduler.verify_interceptability(
        _deadline(ttg_ms=0.0, x_b_m=1.0, lateral_reachable=False), predictor
    )
    assert ok is False
    assert "D18 window infeasible" in detail


def test_verify_interceptability_rejects_ttg_below_d19_min_duration() -> None:
    """D18 window end shorter than the D19 minimum execution must be rejected."""
    scheduler = DeadlineScheduler(DEADLINE_CONFIG)
    predictor = MovingFramePredictor(
        initial_position_m=(-0.50, 0.0, 0.15),
        nominal_velocity_mps=NOMINAL_BELT_SPEED_MPS,
    )
    ok, detail = scheduler.verify_interceptability(
        _deadline(ttg_ms=50.0),
        predictor,
        min_execution_duration_ms=1200.0,
    )
    assert ok is False
    assert "D19 min execution" in detail


def test_verify_interceptability_rejects_ttg_inconsistent_with_d18_window() -> None:
    """A D24 ttg_ms outside the D18 window end +/- safety margin is inconsistent."""
    scheduler = DeadlineScheduler(DEADLINE_CONFIG)
    predictor = MovingFramePredictor(
        initial_position_m=(-0.50, 0.0, 0.15),
        nominal_velocity_mps=NOMINAL_BELT_SPEED_MPS,
    )
    window = predictor.find_interception_window(t_max_s=4.0)
    window_end_ms = 1000.0 * float(window.end_time_s or 0.0)
    ok, detail = scheduler.verify_interceptability(
        _deadline(ttg_ms=window_end_ms + 500.0), predictor
    )
    assert ok is False
    assert "inconsistent" in detail


def test_deadline_from_window_matches_d19_min_duration_budget() -> None:
    """D24 deadline_from_window ttg_ms must cover the D19 minimum execution."""
    scheduler = DeadlineScheduler(DEADLINE_CONFIG)
    predictor = MovingFramePredictor(
        initial_position_m=(-0.50, 0.0, 0.15),
        nominal_velocity_mps=NOMINAL_BELT_SPEED_MPS,
    )
    window = predictor.find_interception_window(t_max_s=4.0)
    deadline = scheduler.deadline_from_window(window, track_id=3)
    assert deadline.track_id == 3
    assert deadline.ttg_ms == pytest.approx(1000.0 * float(window.end_time_s or 0.0))
    assert deadline.slack_ms == pytest.approx(
        deadline.ttg_ms
        - DEADLINE_CONFIG.execution_time_min_ms
        - DEADLINE_CONFIG.safety_margin_ms
    )
    ok, detail = scheduler.verify_interceptability(deadline, predictor)
    assert ok is True, detail


def test_plan_dynamic_interception_accepts_so3_target_rotation() -> None:
    """D20 must accept the W-5 SO(3) rotation and reject malformed matrices."""
    predictor = MovingFramePredictor(
        initial_position_m=(-0.30, 0.0, 0.15),
        nominal_velocity_mps=NOMINAL_BELT_SPEED_MPS,
    )
    rotation = tool_rotation_from_grasp(0.4, (0.0, 0.0, 1.0))
    plan = plan_dynamic_interception(
        predictor,
        DEFAULT_IK_SEED,
        config=InterceptionConfig(capture_x_m=-0.30, t_max_s=6.5),
        target_rotation_so3=rotation,
    )
    assert isinstance(plan, InterceptionPlan)

    with pytest.raises(ValueError):
        plan_dynamic_interception(
            predictor,
            DEFAULT_IK_SEED,
            target_rotation_so3=((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 0.0)),
        )


# ---------------------------------------------------------------------------
# W-3: closed-loop orchestrator wiring
# ---------------------------------------------------------------------------


def test_closed_loop_module_exposes_orchestrator_api() -> None:
    """The thin orchestrator module must expose its public entry points."""
    from simulation import closed_loop

    for name in (
        "ClosedLoopOrchestrator",
        "run_closed_loop_simulation",
        "CLOSED_LOOP_SCHEMA_VERSION",
        "DEFAULT_CLOSED_LOOP_MODE",
    ):
        assert hasattr(closed_loop, name), name


def test_closed_loop_orchestrator_runs_headless() -> None:
    """The orchestrator must run a headless closed-loop pass and emit telemetry."""
    from simulation import closed_loop

    result = closed_loop.run_closed_loop_simulation(
        headless=True,
        fast=True,
        mock=True,
        seconds=0.5,
        num_items=1,
    )
    assert result["mode"] == closed_loop.DEFAULT_CLOSED_LOOP_MODE
    assert result["schema_version"] == closed_loop.CLOSED_LOOP_SCHEMA_VERSION
    assert result["telemetry_path"].endswith(".jsonl")
    assert result["ttg_verified"] is True
    assert result["tool_rotation_source"] == "tool_rotation_from_grasp"


def test_run_sim_mode_selection() -> None:
    """run_sim.main must dispatch on the --mode selector (W-3)."""
    import run_sim

    parser = run_sim.build_argument_parser()
    args = parser.parse_args(["--mode", "closed-loop", "--seconds", "0.25"])
    assert args.mode == "closed-loop"
    assert args.seconds == pytest.approx(0.25)

    default_args = parser.parse_args([])
    assert default_args.mode == "d15-legacy"

    with pytest.raises(SystemExit):
        parser.parse_args(["--mode", "not-a-mode"])


if __name__ == "__main__":  # pragma: no cover - manual debugging entry point
    pytest.main([__file__, "-v"])


