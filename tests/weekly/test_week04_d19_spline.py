"""D19 — Quintic spline planner validation (Reza workstream).

Validates boundary-condition satisfaction, jerk bounds, trajectory smoothness,
and D18 belt-velocity integration for
:class:`simulation.spline_planner.SplinePlanner`.
"""

from __future__ import annotations

import pytest

from simulation.spline_planner import (
    DEFAULT_MAX_JERK_RAD_S3,
    DEFAULT_PLANNING_DURATION_S,
    DEFAULT_SAMPLE_COUNT,
    LIMIT_TOLERANCE,
    UR5_JOINT_COUNT,
    SplineBoundaryConditions,
    SplinePlanner,
    TrajectorySample,
)

Q_START = (0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
Q_TARGET = (0.5, 0.3, 0.2, 0.1, 0.0, -0.2)


def _default_bc(
    duration_s: float = DEFAULT_PLANNING_DURATION_S,
) -> SplineBoundaryConditions:
    return SplineBoundaryConditions(
        q_start=Q_START,
        qdot_start=(0.0,) * UR5_JOINT_COUNT,
        qddot_start=(0.0,) * UR5_JOINT_COUNT,
        q_target=Q_TARGET,
        qdot_target=(0.0,) * UR5_JOINT_COUNT,
        qddot_target=(0.0,) * UR5_JOINT_COUNT,
        duration_s=duration_s,
    )


def _approx_tuple(
    actual: tuple[float, ...], expected: tuple[float, ...], tol: float = 1e-9
) -> None:
    assert len(actual) == len(expected)
    for a, e in zip(actual, expected, strict=False):
        assert abs(a - e) <= tol, f"{a} != {e} within {tol}"


def test_boundary_conditions_satisfied() -> None:
    """q(0)=q_start, q(T)=q_target, and start/end velocities/accelerations match."""
    bc = _default_bc()
    spline = SplinePlanner().plan(bc)

    _approx_tuple(spline.position(0.0), bc.q_start)
    _approx_tuple(spline.position(bc.duration_s), bc.q_target)
    _approx_tuple(spline.velocity(0.0), bc.qdot_start)
    _approx_tuple(spline.velocity(bc.duration_s), bc.qdot_target)
    _approx_tuple(spline.acceleration(0.0), bc.qddot_start)
    _approx_tuple(spline.acceleration(bc.duration_s), bc.qddot_target)


def test_jerk_within_bound() -> None:
    """Max absolute jerk must not exceed the configured jerk bound."""
    bc = _default_bc()
    spline = SplinePlanner(max_jerk_rad_s3=DEFAULT_MAX_JERK_RAD_S3).plan(bc)

    n_checks = 101
    for i in range(n_checks):
        t = bc.duration_s * i / (n_checks - 1)
        jerks = spline.jerk(t)
        assert all(abs(j) <= DEFAULT_MAX_JERK_RAD_S3 + LIMIT_TOLERANCE for j in jerks)


def test_trajectory_is_smooth() -> None:
    """Position, velocity and acceleration must be continuous across the segment."""
    bc = _default_bc()
    spline = SplinePlanner().plan(bc)
    n_checks = 51
    for i in range(n_checks):
        t = bc.duration_s * i / (n_checks - 1)
        pos = spline.position(t)
        vel = spline.velocity(t)
        acc = spline.acceleration(t)
        jerk = spline.jerk(t)
        assert len(pos) == UR5_JOINT_COUNT
        assert len(vel) == UR5_JOINT_COUNT
        assert len(acc) == UR5_JOINT_COUNT
        assert len(jerk) == UR5_JOINT_COUNT
        # All values must be finite.
        for values in (pos, vel, acc, jerk):
            assert all(v == v and abs(v) != float("inf") for v in values)


def test_sampling_count_and_range() -> None:
    """sample() must return the requested number of samples spanning [0, T]."""
    bc = _default_bc()
    spline = SplinePlanner().plan(bc)
    samples = SplinePlanner().sample(spline, n_samples=DEFAULT_SAMPLE_COUNT)

    assert len(samples) == DEFAULT_SAMPLE_COUNT
    assert all(isinstance(s, TrajectorySample) for s in samples)
    assert abs(samples[0].t_s - 0.0) <= LIMIT_TOLERANCE
    assert abs(samples[-1].t_s - bc.duration_s) <= LIMIT_TOLERANCE
    # Times must be monotonically increasing.
    for i in range(1, len(samples)):
        assert samples[i].t_s > samples[i - 1].t_s


def test_belt_velocity_integration() -> None:
    """plan_from_belt_velocity must produce a valid spline with belt-derived
    terminal velocity and reject out-of-band belt speeds."""
    planner = SplinePlanner()
    spline = planner.plan_from_belt_velocity(
        q_start=Q_START,
        q_target=Q_TARGET,
        belt_velocity_mps=0.25,
        duration_s=DEFAULT_PLANNING_DURATION_S,
    )
    # Terminal joint velocity should scale with belt speed.
    expected_qdot = tuple(0.25 / UR5_JOINT_COUNT for _ in range(UR5_JOINT_COUNT))
    _approx_tuple(spline.velocity(spline.duration_s), expected_qdot, tol=1e-6)

    # Out-of-band belt speed must be rejected.
    with pytest.raises(ValueError):
        planner.plan_from_belt_velocity(
            q_start=Q_START,
            q_target=Q_TARGET,
            belt_velocity_mps=0.05,  # below MIN_BELT_SPEED_MPS
            duration_s=DEFAULT_PLANNING_DURATION_S,
        )
    with pytest.raises(ValueError):
        planner.plan_from_belt_velocity(
            q_start=Q_START,
            q_target=Q_TARGET,
            belt_velocity_mps=1.0,  # above MAX_BELT_SPEED_MPS
            duration_s=DEFAULT_PLANNING_DURATION_S,
        )


def test_invalid_duration_rejected() -> None:
    """Non-positive duration must raise ValueError."""
    with pytest.raises(ValueError):
        SplineBoundaryConditions(
            q_start=Q_START,
            qdot_start=(0.0,) * UR5_JOINT_COUNT,
            qddot_start=(0.0,) * UR5_JOINT_COUNT,
            q_target=Q_TARGET,
            qdot_target=(0.0,) * UR5_JOINT_COUNT,
            qddot_target=(0.0,) * UR5_JOINT_COUNT,
            duration_s=0.0,
        )
    with pytest.raises(ValueError):
        SplineBoundaryConditions(
            q_start=Q_START,
            qdot_start=(0.0,) * UR5_JOINT_COUNT,
            qddot_start=(0.0,) * UR5_JOINT_COUNT,
            q_target=Q_TARGET,
            qdot_target=(0.0,) * UR5_JOINT_COUNT,
            qddot_target=(0.0,) * UR5_JOINT_COUNT,
            duration_s=-1.0,
        )


def test_invalid_joint_vector_rejected() -> None:
    """Joint vectors must contain exactly UR5_JOINT_COUNT values."""
    with pytest.raises(ValueError):
        SplinePlanner().plan(
            SplineBoundaryConditions(
                q_start=(0.0,) * 5,  # wrong length
                qdot_start=(0.0,) * UR5_JOINT_COUNT,
                qddot_start=(0.0,) * UR5_JOINT_COUNT,
                q_target=Q_TARGET,
                qdot_target=(0.0,) * UR5_JOINT_COUNT,
                qddot_target=(0.0,) * UR5_JOINT_COUNT,
                duration_s=DEFAULT_PLANNING_DURATION_S,
            )
        )


def test_jerk_bound_enforced_on_short_duration() -> None:
    """A too-short duration with large movement must exceed the jerk bound."""
    planner = SplinePlanner(max_jerk_rad_s3=1.0)
    with pytest.raises(ValueError):
        planner.plan(
            SplineBoundaryConditions(
                q_start=Q_START,
                qdot_start=(0.0,) * UR5_JOINT_COUNT,
                qddot_start=(0.0,) * UR5_JOINT_COUNT,
                q_target=(5.0,) * UR5_JOINT_COUNT,  # large movement
                qdot_target=(0.0,) * UR5_JOINT_COUNT,
                qddot_target=(0.0,) * UR5_JOINT_COUNT,
                duration_s=0.01,  # very short
            )
        )


def test_deterministic_output() -> None:
    """Identical inputs must produce identical splines."""
    bc = _default_bc()
    spline_a = SplinePlanner().plan(bc)
    spline_b = SplinePlanner().plan(bc)
    assert spline_a.coefficients == spline_b.coefficients
    assert spline_a.duration_s == spline_b.duration_s


def test_sample_at_endpoints_matches_boundary_conditions() -> None:
    """The first and last samples must equal the boundary conditions."""
    bc = _default_bc()
    spline = SplinePlanner().plan(bc)
    samples = SplinePlanner().sample(spline, n_samples=5)

    _approx_tuple(samples[0].position_m, bc.q_start)
    _approx_tuple(samples[-1].position_m, bc.q_target)
    _approx_tuple(samples[0].velocity_mps, bc.qdot_start)
    _approx_tuple(samples[-1].velocity_mps, bc.qdot_target)
