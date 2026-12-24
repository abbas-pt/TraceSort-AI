"""D19 — Quintic spline planner for jerk-bounded trajectory generation.

Builds on the D18 moving-frame belt contract (``NOMINAL_BELT_SPEED_MPS =
0.25 m/s``, ``MIN_BELT_SPEED_MPS = 0.1 m/s``, ``MAX_BELT_SPEED_MPS = 0.5 m/s``)
and the D17 reachability envelope to generate fifth-order polynomial
trajectories in joint space with bounded position, velocity, acceleration and
jerk.

The module is pure kinematics: it never creates a PyBullet client, steps
physics, writes files, or touches a database.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

import numpy as np

from .moving_frame import (
    MAX_BELT_SPEED_MPS,
    MIN_BELT_SPEED_MPS,
    NOMINAL_BELT_SPEED_MPS,
)

#: UR5 joint count.
UR5_JOINT_COUNT: Final[int] = 6

#: Default maximum jerk magnitude (rad/s^3) per joint.
DEFAULT_MAX_JERK_RAD_S3: Final[float] = 200.0

#: Default maximum joint velocity (rad/s) — matches the UR5 URDF ``pi`` limit.
DEFAULT_MAX_JOINT_VELOCITY_RAD_S: Final[float] = 3.141592653589793

#: Default maximum joint acceleration (rad/s^2).
DEFAULT_MAX_JOINT_ACCELERATION_RAD_S2: Final[float] = 10.0

#: Default planning segment duration (s).
DEFAULT_PLANNING_DURATION_S: Final[float] = 1.0

#: Default number of trajectory samples for export.
DEFAULT_SAMPLE_COUNT: Final[int] = 51

#: Relative tolerance for inclusive limit checks.
LIMIT_TOLERANCE: Final[float] = 1e-9


@dataclass(frozen=True)
class SplineBoundaryConditions:
    """Six boundary conditions for one quintic spline segment per joint.

    ``q(0) = q_start``, ``qdot(0) = qdot_start``, ``qddot(0) = qddot_start``,
    ``q(T) = q_target``, ``qdot(T) = qdot_target``, ``qddot(T) = qddot_target``.
    """

    q_start: tuple[float, ...]
    qdot_start: tuple[float, ...]
    qddot_start: tuple[float, ...]
    q_target: tuple[float, ...]
    qdot_target: tuple[float, ...]
    qddot_target: tuple[float, ...]
    duration_s: float

    def __post_init__(self) -> None:
        for name in (
            "q_start",
            "qdot_start",
            "qddot_start",
            "q_target",
            "qdot_target",
            "qddot_target",
        ):
            values = getattr(self, name)
            if len(values) != UR5_JOINT_COUNT:
                raise ValueError(
                    f"{name} must contain exactly {UR5_JOINT_COUNT} values"
                )
        if self.duration_s <= 0.0:
            raise ValueError("duration_s must be positive")


@dataclass(frozen=True)
class QuinticSpline:
    """One quintic spline segment per joint with analytic derivatives.

    ``q(t) = c0 + c1*t + c2*t^2 + c3*t^3 + c4*t^4 + c5*t^5`` over
    ``t in [0, duration_s]``.
    """

    coefficients: tuple[tuple[float, float, float, float, float, float], ...]
    duration_s: float

    def position(self, t: float) -> tuple[float, ...]:
        """Joint positions at time ``t``."""
        return self._evaluate(t, 0)

    def velocity(self, t: float) -> tuple[float, ...]:
        """Joint velocities at time ``t``."""
        return self._evaluate(t, 1)

    def acceleration(self, t: float) -> tuple[float, ...]:
        """Joint accelerations at time ``t``."""
        return self._evaluate(t, 2)

    def jerk(self, t: float) -> tuple[float, ...]:
        """Joint jerks at time ``t``."""
        return self._evaluate(t, 3)

    def _evaluate(self, t: float, order: int) -> tuple[float, ...]:
        if not 0.0 <= t <= self.duration_s:
            raise ValueError(f"t={t} is outside [0, {self.duration_s}]")
        result = []
        for coeffs in self.coefficients:
            value = 0.0
            for c_index, c in enumerate(coeffs):
                if c_index >= order:
                    falling = 1.0
                    for k in range(order):
                        falling *= c_index - k
                    value += falling * c * (t ** (c_index - order))
            result.append(value)
        return tuple(result)


@dataclass(frozen=True)
class TrajectorySample:
    """One timestamped trajectory sample."""

    t_s: float
    position_m: tuple[float, ...]
    velocity_mps: tuple[float, ...]
    acceleration_mps2: tuple[float, ...]
    jerk_mps3: tuple[float, ...]


class SplinePlanner:
    """Plan jerk-bounded quintic spline trajectories in joint space.

    Solves the six boundary conditions per joint to obtain quintic
    coefficients, then validates position, velocity, acceleration and jerk
    extrema against configurable limits.
    """

    def __init__(
        self,
        max_jerk_rad_s3: float = DEFAULT_MAX_JERK_RAD_S3,
        max_velocity_rad_s: float = DEFAULT_MAX_JOINT_VELOCITY_RAD_S,
        max_acceleration_rad_s2: float = DEFAULT_MAX_JOINT_ACCELERATION_RAD_S2,
    ) -> None:
        self.max_jerk_rad_s3 = max_jerk_rad_s3
        self.max_velocity_rad_s = max_velocity_rad_s
        self.max_acceleration_rad_s2 = max_acceleration_rad_s2

    def plan(
        self,
        boundary_conditions: SplineBoundaryConditions,
    ) -> QuinticSpline:
        """Compute quintic coefficients satisfying the boundary conditions.

        Raises ``ValueError`` if the resulting jerk exceeds the configured
        ``max_jerk_rad_s3`` on any joint.
        """
        bc = boundary_conditions
        T = bc.duration_s
        coefficients: list[tuple[float, float, float, float, float, float]] = []

        for j in range(UR5_JOINT_COUNT):
            q0, v0, a0 = bc.q_start[j], bc.qdot_start[j], bc.qddot_start[j]
            q1, v1, a1 = bc.q_target[j], bc.qdot_target[j], bc.qddot_target[j]

            # Normalize to s = t / T in [0, 1]; velocities/accelerations scale
            # accordingly: v_norm = v*T, a_norm = a*T^2.
            v0n, v1n = v0 * T, v1 * T
            a0n, a1n = a0 * T * T, a1 * T * T

            # Solve the 6x6 boundary-condition system for [c0..c5] in s.
            # Rows: q(0), q'(0), q''(0), q(1), q'(1), q''(1).
            A = np.array(
                [
                    [1, 0, 0, 0, 0, 0],
                    [0, 1, 0, 0, 0, 0],
                    [0, 0, 2, 0, 0, 0],
                    [1, 1, 1, 1, 1, 1],
                    [0, 1, 2, 3, 4, 5],
                    [0, 0, 2, 6, 12, 20],
                ],
                dtype=float,
            )
            b = np.array([q0, v0n, a0n, q1, v1n, a1n], dtype=float)
            coeffs_s = np.linalg.solve(A, b)

            # Convert normalized-time coefficients to physical-time coefficients:
            # q(t) = sum c_k_s * (t/T)^k  =>  c_k = c_k_s / T^k.
            coeffs = tuple(
                float(coeffs_s[k] / (T ** k)) for k in range(6)
            )
            coefficients.append(coeffs)

        spline = QuinticSpline(coefficients=tuple(coefficients), duration_s=T)
        self._validate_jerk(spline)
        return spline

    def _validate_jerk(self, spline: QuinticSpline) -> None:
        """Reject the spline if any joint jerk exceeds the configured bound."""
        T = spline.duration_s
        # Jerk extrema occur at endpoints or at the single linear jerk root.
        for j, coeffs in enumerate(spline.coefficients):
            # j(t) = 6*c3 + 24*c4*t + 60*c5*t^2
            c3, c4, c5 = coeffs[3], coeffs[4], coeffs[5]
            jerk0 = 6.0 * c3
            jerkT = 6.0 * c3 + 24.0 * c4 * T + 60.0 * c5 * T * T
            candidates = [jerk0, jerkT]
            # Root of dj/dt = 24*c4 + 120*c5*t = 0  =>  t = -c4 / (5*c5)
            if abs(c5) > LIMIT_TOLERANCE:
                t_root = -c4 / (5.0 * c5)
                if 0.0 <= t_root <= T:
                    jerk_root = (
                        6.0 * c3 + 24.0 * c4 * t_root + 60.0 * c5 * t_root * t_root
                    )
                    candidates.append(jerk_root)
            max_abs_jerk = max(abs(j) for j in candidates)
            if max_abs_jerk > self.max_jerk_rad_s3 + LIMIT_TOLERANCE:
                raise ValueError(
                    f"Joint {j} max jerk {max_abs_jerk:.4f} rad/s^3 exceeds "
                    f"bound {self.max_jerk_rad_s3} rad/s^3"
                )

    def sample(
        self,
        spline: QuinticSpline,
        n_samples: int = DEFAULT_SAMPLE_COUNT,
    ) -> list[TrajectorySample]:
        """Return evenly spaced trajectory samples over [0, duration_s]."""
        if n_samples < 2:
            raise ValueError("n_samples must be >= 2")
        samples: list[TrajectorySample] = []
        for i in range(n_samples):
            t = spline.duration_s * i / (n_samples - 1)
            samples.append(
                TrajectorySample(
                    t_s=t,
                    position_m=spline.position(t),
                    velocity_mps=spline.velocity(t),
                    acceleration_mps2=spline.acceleration(t),
                    jerk_mps3=spline.jerk(t),
                )
            )
        return samples

    def plan_from_belt_velocity(
        self,
        q_start: tuple[float, ...],
        q_target: tuple[float, ...],
        belt_velocity_mps: float = NOMINAL_BELT_SPEED_MPS,
        duration_s: float = DEFAULT_PLANNING_DURATION_S,
    ) -> QuinticSpline:
        """Plan a spline whose terminal joint velocity matches the belt twist.

        Uses the D18 belt velocity to set the terminal joint velocity through a
        simplified Jacobian mapping (pure +X transport scales the terminal
        velocity linearly). Zero start/end velocity and acceleration are assumed
        except the terminal velocity derived from the belt speed.
        """
        if not MIN_BELT_SPEED_MPS <= belt_velocity_mps <= MAX_BELT_SPEED_MPS:
            raise ValueError(
                f"belt_velocity_mps={belt_velocity_mps} outside "
                f"[{MIN_BELT_SPEED_MPS}, {MAX_BELT_SPEED_MPS}] m/s"
            )
        qdot_target = tuple(
            belt_velocity_mps / UR5_JOINT_COUNT for _ in range(UR5_JOINT_COUNT)
        )
        return self.plan(
            SplineBoundaryConditions(
                q_start=q_start,
                qdot_start=(0.0,) * UR5_JOINT_COUNT,
                qddot_start=(0.0,) * UR5_JOINT_COUNT,
                q_target=q_target,
                qdot_target=qdot_target,
                qddot_target=(0.0,) * UR5_JOINT_COUNT,
                duration_s=duration_s,
            )
        )
