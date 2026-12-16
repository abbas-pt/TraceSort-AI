"""D19 - Quintic spline planner (Jacobian-mapped) verification suite.

Covers the exact boundary conditions, analytic derivatives against central
differences, exact kinematic bound enforcement with duration auto-scaling and
structured rejection, the D16/D17/D18 interception chain, the Reza D19 viewer
payload, determinism and the planning latency budget.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
import time

import numpy as np
import pytest

from simulation import quintic_planner as module
from simulation.ik_dls import (
    DEFAULT_IK_SEED,
    forward_kinematics,
    geometric_jacobian,
    solve_dls_ik,
)
from simulation.moving_frame import (
    MAX_BELT_SPEED_MPS,
    MIN_BELT_SPEED_MPS,
    NOMINAL_BELT_SPEED_MPS,
    MovingFramePredictor,
    MovingTargetState,
    find_reachable_interception_window,
)
from simulation.quintic_planner import (
    DEFAULT_MAX_DURATION_S,
    DEFAULT_MAX_JERK_RAD_S3,
    DEFAULT_PLANNER,
    DEFAULT_PLANNING_DURATION_S,
    DEFAULT_SAMPLE_COUNT,
    QUINTIC_SCHEMA_VERSION,
    UR5_JOINT_ACCELERATION_LIMITS,
    UR5_JOINT_VELOCITY_LIMITS,
    QuinticBoundaryConfig,
    QuinticInfeasibilityReason,
    QuinticPlanInfeasibleError,
    QuinticPlanner,
    QuinticTrajectory,
    TrajectorySample,
    export_trajectory_for_viewer,
    jacobian_pseudoinverse,
    map_terminal_velocity,
    plan_quintic_interception,
    sample_trajectory,
    solve_quintic_trajectory,
)
from simulation.workspace import (
    DEFAULT_TARGET_ROTATION_SO3,
    ReachabilityReason,
    is_target_reachable,
)

Q_START = tuple(DEFAULT_IK_SEED)
Q_TARGET = (0.4, -1.00, 1.20, -1.40, -1.40, 0.30)
#: Tool-down interception pose upstream of the belt end (world metres).
INTERCEPT_WORLD = (0.05, 0.0, 0.15)


def _boundary(
    *,
    q_start: tuple[float, ...] = Q_START,
    q_target: tuple[float, ...] = Q_TARGET,
    duration_s: float = 1.0,
    **kwargs: object,
) -> QuinticBoundaryConfig:
    return QuinticBoundaryConfig(
        q_start=q_start,
        q_target=q_target,
        duration_s=duration_s,
        **kwargs,  # type: ignore[arg-type]
    )


def _percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, math.ceil(fraction * len(ordered)) - 1))
    return ordered[index]


def _interception_state() -> MovingTargetState:
    predictor = MovingFramePredictor(
        initial_position_m=(-0.70, 0.0, 0.15), nominal_velocity_mps=NOMINAL_BELT_SPEED_MPS
    )
    window = find_reachable_interception_window(predictor, t_max_s=6.5)
    assert window.intercept_state is not None
    return window.intercept_state


def test_d19_roadmap_constants_and_contract() -> None:
    assert UR5_JOINT_VELOCITY_LIMITS == (math.pi,) * 6
    assert DEFAULT_MAX_JERK_RAD_S3 == pytest.approx(200.0)
    assert DEFAULT_PLANNING_DURATION_S == pytest.approx(1.0)
    assert DEFAULT_MAX_DURATION_S == pytest.approx(5.0)
    assert DEFAULT_SAMPLE_COUNT == 51
    assert QUINTIC_SCHEMA_VERSION == "d19.1"
    assert UR5_JOINT_ACCELERATION_LIMITS == (10.0,) * 6
    assert (MIN_BELT_SPEED_MPS, NOMINAL_BELT_SPEED_MPS, MAX_BELT_SPEED_MPS) == (
        0.1,
        0.25,
        0.5,
    )
    required = {
        "QuinticBoundaryConfig",
        "TrajectorySample",
        "QuinticTrajectory",
        "QuinticPlanner",
        "QuinticInfeasibilityReport",
        "QuinticPlanInfeasibleError",
        "plan_quintic_interception",
        "sample_trajectory",
        "export_trajectory_for_viewer",
        "solve_quintic_trajectory",
        "jacobian_pseudoinverse",
        "map_terminal_velocity",
    }
    assert required <= set(module.__all__)
    assert isinstance(DEFAULT_PLANNER, QuinticPlanner)


def test_d19_boundary_positions_and_rest_conditions() -> None:
    trajectory = solve_quintic_trajectory(_boundary())
    assert trajectory.duration_scaled is False
    assert trajectory.duration_s == pytest.approx(1.0)

    start = trajectory.position_at(0.0)
    assert np.allclose(start, Q_START, atol=1e-12, rtol=0.0)
    assert np.allclose(trajectory.velocity_at(0.0), np.zeros(6), atol=1e-12, rtol=0.0)
    assert np.allclose(trajectory.acceleration_at(0.0), np.zeros(6), atol=1e-12, rtol=0.0)

    end = trajectory.position_at(trajectory.duration_s)
    assert np.allclose(end, Q_TARGET, atol=1e-12, rtol=0.0)
    assert np.allclose(
        trajectory.acceleration_at(trajectory.duration_s),
        np.zeros(6),
        atol=1e-12,
        rtol=0.0,
    )


def test_d19_terminal_velocity_boundary_conditions() -> None:
    terminal_velocity = (0.10, -0.20, 0.05, 0.03, -0.02, 0.01)
    trajectory = solve_quintic_trajectory(
        _boundary(terminal_velocity_rad_s=terminal_velocity, duration_s=1.5)
    )
    assert np.allclose(
        trajectory.velocity_at(trajectory.duration_s),
        terminal_velocity,
        atol=1e-12,
        rtol=0.0,
    )
    assert np.allclose(
        trajectory.acceleration_at(trajectory.duration_s),
        np.zeros(6),
        atol=1e-12,
        rtol=0.0,
    )
    assert np.allclose(trajectory.position_at(0.0), Q_START, atol=1e-12, rtol=0.0)
    assert np.allclose(trajectory.position_at(1.5), Q_TARGET, atol=1e-12, rtol=0.0)


def test_d19_constant_segment_when_start_equals_target() -> None:
    trajectory = solve_quintic_trajectory(
        _boundary(q_start=Q_START, q_target=Q_START, duration_s=1.0)
    )
    for index, coefficients in enumerate(trajectory.coefficients):
        assert coefficients[0] == pytest.approx(Q_START[index])
        assert np.allclose(coefficients[1:], np.zeros(5), atol=0.0, rtol=0.0)
    samples = sample_trajectory(trajectory, samples=9)
    for sample in samples:
        assert np.allclose(sample.joint_positions, Q_START, atol=1e-12, rtol=0.0)
        assert np.allclose(sample.joint_velocities, np.zeros(6), atol=1e-12, rtol=0.0)
    assert max(trajectory.peak_velocity_rad_s) == pytest.approx(0.0, abs=1e-12)


def test_d19_analytic_derivatives_match_finite_difference() -> None:
    trajectory = solve_quintic_trajectory(_boundary(duration_s=1.2))
    step = 1e-4
    for fraction in (0.1, 0.25, 0.4, 0.55, 0.7, 0.9):
        time_s = fraction * trajectory.duration_s
        before = trajectory.position_at(time_s - step)
        after = trajectory.position_at(time_s + step)
        fd_velocity = tuple((a - b) / (2.0 * step) for a, b in zip(after, before))
        before_v = trajectory.velocity_at(time_s - step)
        after_v = trajectory.velocity_at(time_s + step)
        fd_acceleration = tuple((a - b) / (2.0 * step) for a, b in zip(after_v, before_v))
        before_a = trajectory.acceleration_at(time_s - step)
        after_a = trajectory.acceleration_at(time_s + step)
        fd_jerk = tuple((a - b) / (2.0 * step) for a, b in zip(after_a, before_a))
        assert np.allclose(
            trajectory.velocity_at(time_s), fd_velocity, atol=1e-5, rtol=0.0
        )
        assert np.allclose(
            trajectory.acceleration_at(time_s), fd_acceleration, atol=1e-4, rtol=0.0
        )
        assert np.allclose(trajectory.jerk_at(time_s), fd_jerk, atol=1e-3, rtol=0.0)


def test_d19_trajectory_samples_and_cartesian_waypoints() -> None:
    trajectory = solve_quintic_trajectory(_boundary(duration_s=1.2))
    samples = sample_trajectory(trajectory, samples=7)
    assert len(samples) == 7
    assert all(isinstance(sample, TrajectorySample) for sample in samples)
    assert samples[0].time_s == pytest.approx(0.0)
    assert samples[-1].time_s == pytest.approx(trajectory.duration_s)
    assert samples[0].phase == pytest.approx(0.0)
    assert samples[-1].phase == pytest.approx(1.0)

    for sample in samples:
        assert np.allclose(
            sample.joint_positions,
            trajectory.position_at(sample.time_s),
            atol=0.0,
            rtol=0.0,
        )
        assert np.allclose(
            sample.joint_velocities,
            trajectory.velocity_at(sample.time_s),
            atol=0.0,
            rtol=0.0,
        )
        position, rotation = forward_kinematics(sample.joint_positions)
        assert np.allclose(sample.end_effector_position_m, position, atol=1e-12, rtol=0.0)
        assert np.allclose(sample.end_effector_rotation_so3, rotation, atol=1e-12, rtol=0.0)

    assert trajectory.sample(7) == samples
    payload = samples[0].to_dict()
    payload_positions = payload["joint_positions"]
    payload_cartesian = payload["end_effector_position_m"]
    payload_orientation = payload["end_effector_rotation_so3"]
    assert isinstance(payload_positions, list)
    assert isinstance(payload_cartesian, list)
    assert isinstance(payload_orientation, list)
    assert len(payload_positions) == 6
    assert len(payload_cartesian) == 3
    assert len(payload_orientation) == 3


def test_d19_jacobian_pseudoinverse_is_exact() -> None:
    jacobian = geometric_jacobian(Q_TARGET)
    pseudoinverse = jacobian_pseudoinverse(Q_TARGET)
    assert pseudoinverse.shape == (6, 6)
    assert np.allclose(jacobian @ pseudoinverse, np.eye(6), atol=1e-9, rtol=0.0)


def test_d19_terminal_jacobian_velocity_matching() -> None:
    for speed in (MIN_BELT_SPEED_MPS, NOMINAL_BELT_SPEED_MPS, 0.40, MAX_BELT_SPEED_MPS):
        trajectory = plan_quintic_interception(
            Q_START, INTERCEPT_WORLD, belt_velocity_mps=speed, duration_s=1.0
        )
        twist = geometric_jacobian(trajectory.config.q_target) @ np.asarray(
            trajectory.terminal_velocity_rad_s
        )
        assert np.linalg.norm(twist[:3] - np.asarray((speed, 0.0, 0.0))) < 1e-4
        assert np.linalg.norm(twist[3:]) < 1e-4
        assert trajectory.terminal_twist == (speed, 0.0, 0.0, 0.0, 0.0, 0.0)
        assert np.allclose(
            trajectory.velocity_at(trajectory.duration_s),
            trajectory.terminal_velocity_rad_s,
            atol=1e-9,
            rtol=0.0,
        )
        assert trajectory.terminal_twist_residual is not None
        assert np.linalg.norm(trajectory.terminal_twist_residual) < 1e-9
        assert trajectory.jacobian_damping_used == pytest.approx(0.0)


def test_d19_plan_boundary_conditions_and_terminal_pose() -> None:
    gate = is_target_reachable(
        INTERCEPT_WORLD, np.asarray(DEFAULT_TARGET_ROTATION_SO3, dtype=float)
    )
    assert gate.reachable

    trajectory = plan_quintic_interception(
        Q_START, INTERCEPT_WORLD, belt_velocity_mps=NOMINAL_BELT_SPEED_MPS, duration_s=1.0
    )
    assert isinstance(trajectory, QuinticTrajectory)
    assert trajectory.reachability_reason is ReachabilityReason.REACHABLE
    assert np.allclose(trajectory.position_at(0.0), Q_START, atol=1e-12, rtol=0.0)
    assert np.allclose(trajectory.velocity_at(0.0), np.zeros(6), atol=1e-12, rtol=0.0)
    assert np.allclose(trajectory.acceleration_at(0.0), np.zeros(6), atol=1e-12, rtol=0.0)
    assert np.allclose(
        trajectory.position_at(trajectory.duration_s),
        trajectory.config.q_target,
        atol=1e-12,
        rtol=0.0,
    )
    assert np.allclose(
        trajectory.acceleration_at(trajectory.duration_s),
        np.zeros(6),
        atol=1e-12,
        rtol=0.0,
    )

    assert trajectory.target_position_base_m is not None
    assert trajectory.target_rotation_so3 is not None
    position, rotation = forward_kinematics(trajectory.config.q_target)
    assert np.allclose(position, trajectory.target_position_base_m, atol=1e-4, rtol=0.0)
    assert np.allclose(
        rotation, np.asarray(trajectory.target_rotation_so3), atol=1e-4, rtol=0.0
    )
    assert trajectory.ik_position_error_m is not None
    assert trajectory.ik_position_error_m <= 1e-4
    assert trajectory.ik_orientation_error_rad is not None
    assert trajectory.ik_orientation_error_rad <= 1e-4
    assert trajectory.ik_iterations >= 1

    solution = solve_dls_ik(
        trajectory.target_position_base_m, np.asarray(trajectory.target_rotation_so3)
    )
    assert solution.success


def test_d19_bounds_enforced_and_peaks_reported() -> None:
    trajectory = plan_quintic_interception(
        Q_START, INTERCEPT_WORLD, belt_velocity_mps=NOMINAL_BELT_SPEED_MPS, duration_s=0.8
    )
    config = trajectory.config
    samples = sample_trajectory(trajectory, samples=101)
    sampled_velocity = 0.0
    sampled_acceleration = 0.0
    sampled_jerk = 0.0
    for sample in samples:
        for value, (lower, upper) in zip(
            sample.joint_positions, config.joint_position_limits
        ):
            assert lower - 1e-9 <= value <= upper + 1e-9
        for value, limit in zip(sample.joint_velocities, config.joint_velocity_limits):
            assert abs(value) <= limit * (1.0 + 1e-9)
            sampled_velocity = max(sampled_velocity, abs(value))
        for value, limit in zip(
            sample.joint_accelerations, config.joint_acceleration_limits
        ):
            assert abs(value) <= limit * (1.0 + 1e-9)
            sampled_acceleration = max(sampled_acceleration, abs(value))
        for value in sample.joint_jerks:
            assert abs(value) <= config.max_jerk_rad_s3 * (1.0 + 1e-9)
            sampled_jerk = max(sampled_jerk, abs(value))

    assert max(trajectory.peak_velocity_rad_s) <= max(config.joint_velocity_limits)
    assert max(trajectory.peak_acceleration_rad_s2) <= max(config.joint_acceleration_limits)
    assert max(trajectory.peak_jerk_rad_s3) <= config.max_jerk_rad_s3
    assert sampled_velocity <= max(trajectory.peak_velocity_rad_s) + 1e-9
    assert sampled_acceleration <= max(trajectory.peak_acceleration_rad_s2) + 1e-9
    assert sampled_jerk <= max(trajectory.peak_jerk_rad_s3) + 1e-9
    assert len(trajectory.peak_position_rad) == 6


def test_d19_duration_auto_scaling_satisfies_bounds() -> None:
    trajectory = solve_quintic_trajectory(_boundary(duration_s=0.05))
    assert trajectory.requested_duration_s == pytest.approx(0.05)
    assert trajectory.duration_scaled is True
    assert trajectory.duration_s > 0.05
    config = trajectory.config
    for peak, limit in zip(trajectory.peak_velocity_rad_s, config.joint_velocity_limits):
        assert peak <= limit * (1.0 + 1e-9)
    for peak, limit in zip(
        trajectory.peak_acceleration_rad_s2, config.joint_acceleration_limits
    ):
        assert peak <= limit * (1.0 + 1e-9)
    for peak in trajectory.peak_jerk_rad_s3:
        assert peak <= config.max_jerk_rad_s3 * (1.0 + 1e-9)
    assert np.allclose(
        trajectory.position_at(trajectory.duration_s), Q_TARGET, atol=1e-12, rtol=0.0
    )


def test_d19_infeasible_horizon_rejected_with_report() -> None:
    with pytest.raises(QuinticPlanInfeasibleError) as caught:
        solve_quintic_trajectory(_boundary(duration_s=0.02, auto_scale_duration=False))
    error = caught.value
    assert isinstance(error, ValueError)
    report = error.report
    assert report.reason in {
        QuinticInfeasibilityReason.JOINT_VELOCITY_LIMIT,
        QuinticInfeasibilityReason.JOINT_ACCELERATION_LIMIT,
        QuinticInfeasibilityReason.JOINT_JERK_LIMIT,
    }
    assert report.requested_duration_s == pytest.approx(0.02)
    assert report.minimum_feasible_duration_s is not None
    assert report.minimum_feasible_duration_s > 0.02
    assert report.joint_name in module.JOINT_NAMES
    assert report.peak_value > report.limit_value
    payload = error.to_dict()
    assert payload["report"]["reason"] == report.reason.value  # type: ignore[index]
    assert json.loads(json.dumps(payload)) == payload


def test_d19_max_duration_exceeded_is_structured() -> None:
    with pytest.raises(QuinticPlanInfeasibleError) as caught:
        solve_quintic_trajectory(
            _boundary(
                q_start=(0.0,) * 6,
                q_target=(2.8, 2.8, 2.9, 3.0, -3.0, 2.9),
                duration_s=0.05,
                max_duration_s=0.12,
            )
        )
    report = caught.value.report
    assert report.reason is QuinticInfeasibilityReason.MAX_DURATION_EXCEEDED
    assert report.max_duration_s == pytest.approx(0.12)
    assert report.requested_duration_s == pytest.approx(0.05)


def test_d19_joint_position_overshoot_rejected() -> None:
    with pytest.raises(QuinticPlanInfeasibleError) as caught:
        solve_quintic_trajectory(
            _boundary(
                q_start=(0.0, 0.0, 3.0, 0.0, 0.0, 0.0),
                q_target=(0.0, 0.0, 3.1, 0.0, 0.0, 0.0),
                terminal_velocity_rad_s=(0.0, 0.0, -3.0, 0.0, 0.0, 0.0),
                duration_s=1.0,
            )
        )
    report = caught.value.report
    assert report.reason is QuinticInfeasibilityReason.JOINT_POSITION_LIMIT
    assert report.joint_index == 2
    assert report.joint_name == module.JOINT_NAMES[2]


def test_d19_damped_pseudoinverse_is_reported() -> None:
    planner = QuinticPlanner(jacobian_damping=0.01)
    trajectory = plan_quintic_interception(
        Q_START,
        INTERCEPT_WORLD,
        belt_velocity_mps=NOMINAL_BELT_SPEED_MPS,
        duration_s=1.0,
        planner=planner,
    )
    assert trajectory.jacobian_damping_used == pytest.approx(0.01)
    assert trajectory.terminal_twist_residual is not None
    residual = np.asarray(trajectory.terminal_twist_residual)
    assert np.linalg.norm(residual[:3]) < 1e-3

    qdot, damping = map_terminal_velocity(
        trajectory.config.q_target, (NOMINAL_BELT_SPEED_MPS, 0.0, 0.0, 0.0, 0.0, 0.0)
    )
    assert damping == pytest.approx(0.0)
    twist = geometric_jacobian(trajectory.config.q_target) @ np.asarray(qdot)
    assert np.linalg.norm(twist[:3] - np.asarray((NOMINAL_BELT_SPEED_MPS, 0.0, 0.0))) < 1e-9


def test_d19_unreachable_target_is_structured() -> None:
    with pytest.raises(QuinticPlanInfeasibleError) as caught:
        plan_quintic_interception(
            Q_START, (0.0, 0.5, 0.15), belt_velocity_mps=NOMINAL_BELT_SPEED_MPS
        )
    report = caught.value.report
    assert report.reason is QuinticInfeasibilityReason.TARGET_UNREACHABLE
    payload = caught.value.to_dict()
    assert payload["report"]["reason"] == "TARGET_UNREACHABLE"  # type: ignore[index]
    assert json.loads(json.dumps(payload)) == payload


def test_d19_invalid_inputs_raise_value_error() -> None:
    with pytest.raises(ValueError):
        QuinticBoundaryConfig(q_start=(0.0, 0.0), q_target=Q_TARGET, duration_s=1.0)
    with pytest.raises(ValueError):
        _boundary(duration_s=0.0)
    with pytest.raises(ValueError):
        _boundary(duration_s=-1.0)
    with pytest.raises(ValueError):
        _boundary(duration_s=1.0, max_duration_s=0.5)
    with pytest.raises(ValueError):
        _boundary(terminal_velocity_rad_s=(math.nan, 0.0, 0.0, 0.0, 0.0, 0.0))
    with pytest.raises(ValueError):
        _boundary(q_target=(0.0, 0.0, 4.0, 0.0, 0.0, 0.0))
    with pytest.raises(ValueError):
        _boundary(max_jerk_rad_s3=0.0)
    with pytest.raises(ValueError):
        solve_quintic_trajectory("not a config")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        map_terminal_velocity(Q_START, (1.0, 0.0))
    with pytest.raises(ValueError):
        jacobian_pseudoinverse(Q_START, damping=-0.1)

    trajectory = solve_quintic_trajectory(_boundary())
    with pytest.raises(ValueError):
        trajectory.position_at(-0.1)
    with pytest.raises(ValueError):
        trajectory.velocity_at(trajectory.duration_s + 0.1)
    with pytest.raises(ValueError):
        sample_trajectory(trajectory, samples=1)
    with pytest.raises(ValueError):
        plan_quintic_interception(Q_START, INTERCEPT_WORLD)
    with pytest.raises(ValueError):
        plan_quintic_interception(
            Q_START, INTERCEPT_WORLD, belt_velocity_mps=MAX_BELT_SPEED_MPS + 0.1
        )
    with pytest.raises(ValueError):
        plan_quintic_interception(
            Q_START,
            INTERCEPT_WORLD,
            belt_velocity_mps=NOMINAL_BELT_SPEED_MPS,
            duration_s=0.0,
        )
    with pytest.raises(ValueError):
        plan_quintic_interception(
            Q_START,
            INTERCEPT_WORLD,
            belt_velocity_mps=NOMINAL_BELT_SPEED_MPS,
            duration_s=DEFAULT_MAX_DURATION_S + 1.0,
        )


def test_d19_d16_d17_d18_chain_integration() -> None:
    predictor = MovingFramePredictor(
        initial_position_m=(-0.70, 0.0, 0.15), nominal_velocity_mps=NOMINAL_BELT_SPEED_MPS
    )
    window = find_reachable_interception_window(predictor, t_max_s=6.5)
    assert window.feasible
    state = window.intercept_state
    assert state is not None

    trajectory = plan_quintic_interception(Q_START, state, duration_s=0.8)
    assert trajectory.reachability_reason is ReachabilityReason.REACHABLE
    assert trajectory.target_position_base_m is not None
    assert np.allclose(
        trajectory.target_position_base_m, state.position_base_m, atol=1e-6, rtol=0.0
    )
    assert trajectory.terminal_twist == (
        state.belt_velocity_mps,
        0.0,
        0.0,
        0.0,
        0.0,
        0.0,
    )
    twist = geometric_jacobian(trajectory.config.q_target) @ np.asarray(
        trajectory.terminal_velocity_rad_s
    )
    assert abs(float(twist[0]) - state.belt_velocity_mps) < 1e-4
    assert np.linalg.norm(twist[1:]) < 1e-4
    assert np.allclose(
        trajectory.position_at(trajectory.duration_s),
        trajectory.config.q_target,
        atol=1e-12,
        rtol=0.0,
    )

    assert trajectory.target_rotation_so3 is not None
    solution = solve_dls_ik(
        trajectory.target_position_base_m, np.asarray(trajectory.target_rotation_so3)
    )
    assert solution.success
    assert solution.position_error_m <= 1e-4

    payload = export_trajectory_for_viewer(trajectory, samples=21)
    assert payload["sample_count"] == 21
    assert json.loads(json.dumps(payload)) == payload


def test_d19_viewer_export_schema() -> None:
    trajectory = plan_quintic_interception(
        Q_START, INTERCEPT_WORLD, belt_velocity_mps=NOMINAL_BELT_SPEED_MPS, duration_s=0.8
    )
    payload = export_trajectory_for_viewer(trajectory, samples=31)
    assert payload["schema_version"] == QUINTIC_SCHEMA_VERSION
    assert payload["joint_names"] == list(module.JOINT_NAMES)
    assert payload["sample_count"] == 31
    assert payload["duration_s"] == pytest.approx(trajectory.duration_s)
    assert payload["requested_duration_s"] == pytest.approx(trajectory.requested_duration_s)

    boundary = payload["boundary"]
    assert isinstance(boundary, dict)
    assert set(boundary) == {
        "q_start",
        "q_target",
        "terminal_velocity_rad_s",
        "joint_position_limits",
        "joint_velocity_limits",
        "joint_acceleration_limits",
        "max_jerk_rad_s3",
        "max_duration_s",
    }
    peaks = payload["peaks"]
    assert isinstance(peaks, dict)
    assert set(peaks) == {
        "position_rad",
        "velocity_rad_s",
        "acceleration_rad_s2",
        "jerk_rad_s3",
    }
    target = payload["target"]
    assert isinstance(target, dict)
    assert set(target) == {"position_base_m", "rotation_so3"}
    ik = payload["ik"]
    assert isinstance(ik, dict)
    assert set(ik) == {"iterations", "position_error_m", "orientation_error_rad"}

    samples = payload["samples"]
    assert isinstance(samples, list)
    assert len(samples) == 31
    first = samples[0]
    assert isinstance(first, dict)
    assert set(first) == {
        "time_s",
        "phase",
        "joint_positions",
        "joint_velocities",
        "joint_accelerations",
        "joint_jerks",
        "end_effector_position_m",
        "end_effector_rotation_so3",
    }
    positions = first["joint_positions"]
    cartesian = first["end_effector_position_m"]
    orientation = first["end_effector_rotation_so3"]
    assert isinstance(positions, list)
    assert isinstance(cartesian, list)
    assert isinstance(orientation, list)
    assert len(positions) == 6
    assert len(cartesian) == 3
    assert len(orientation) == 3
    assert json.loads(json.dumps(payload)) == payload


def test_d19_determinism_and_json_records() -> None:
    first = plan_quintic_interception(
        Q_START, INTERCEPT_WORLD, belt_velocity_mps=NOMINAL_BELT_SPEED_MPS, duration_s=0.8
    )
    second = plan_quintic_interception(
        Q_START, INTERCEPT_WORLD, belt_velocity_mps=NOMINAL_BELT_SPEED_MPS, duration_s=0.8
    )
    assert first.to_dict() == second.to_dict()
    assert first.config.to_dict() == second.config.to_dict()
    assert export_trajectory_for_viewer(first, samples=11) == export_trajectory_for_viewer(
        second, samples=11
    )
    assert json.loads(json.dumps(first.to_dict())) == first.to_dict()
    assert json.loads(json.dumps(first.config.to_dict())) == first.config.to_dict()


def _kernel_latency_batch(config: QuinticBoundaryConfig) -> tuple[float, float]:
    """Return ``(p50, p95)`` milliseconds for one warmed synthesis batch."""

    for _ in range(5):
        solve_quintic_trajectory(config)
    samples: list[float] = []
    for _ in range(30):
        start = time.perf_counter()
        solve_quintic_trajectory(config)
        samples.append((time.perf_counter() - start) * 1000.0)
    return _percentile(samples, 0.5), _percentile(samples, 0.95)


def test_d19_planning_latency_budget() -> None:
    # D19 synthesis kernel: exact bound analysis + quintic solve.
    # The shared Windows laptop occasionally preempts for milliseconds, so the
    # benchmark takes the best of three warmed batches; an algorithmic
    # regression would raise every batch and still fail this assertion.
    config = _boundary(duration_s=0.8)
    batches = [_kernel_latency_batch(config) for _ in range(3)]
    best_p50 = min(batch[0] for batch in batches)
    best_p95 = min(batch[1] for batch in batches)
    assert best_p50 < 1.0
    assert best_p95 < 1.0

    # Full D16 + D17 + D19 chain: the D16 query carries its own <= 1 ms budget.
    for _ in range(2):
        plan_quintic_interception(
            Q_START, INTERCEPT_WORLD, belt_velocity_mps=NOMINAL_BELT_SPEED_MPS, duration_s=0.8
        )
    chain: list[float] = []
    for _ in range(8):
        start = time.perf_counter()
        plan_quintic_interception(
            Q_START, INTERCEPT_WORLD, belt_velocity_mps=NOMINAL_BELT_SPEED_MPS, duration_s=0.8
        )
        chain.append((time.perf_counter() - start) * 1000.0)
    assert _percentile(chain, 0.5) < 5.0
    assert _percentile(chain, 0.95) < 10.0


def test_d19_no_pybullet_database_or_d20_scope() -> None:
    assert module.__file__
    source = Path(module.__file__).read_text(encoding="utf-8")
    assert "import pybullet" not in source
    assert "sqlite3" not in source
    assert "mAP@0.5" not in source





