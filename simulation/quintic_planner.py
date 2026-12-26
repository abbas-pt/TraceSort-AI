"""D19 — Quintic spline planner with Jacobian-mapped interception boundaries.

The roadmap fixes the D19 motion contract in joint space: for every UR5 joint
(``UR5_JOINT_NAMES`` order) generate

    ``q(t) = a0 + a1 t + a2 t^2 + a3 t^3 + a4 t^4 + a5 t^5``

over ``t in [0, t*]`` with exact analytic velocity, acceleration and jerk, and
enforce the six boundary conditions

    ``q(0) = q_start``, ``qdot(0) = 0``, ``qddot(0) = 0``,
    ``q(t*) = q_target``, ``qddot(t*) = 0``,
    ``qdot(t*) = J_pinv(q(t*)) @ v_EE(t*)``

where ``v_EE(t*) = [v_b, 0, 0, 0, 0, 0]^T`` is the conveyor twist carried by the
D18 moving-frame prediction.  The terminal joint velocity is therefore the
joint-space image of the belt velocity through the D16 geometric Jacobian, so
the tool arrives already moving with the belt and lands without tangential slip.

The terminal configuration is solved with the D16 ``solve_dls_ik`` solver after
the D17 ``is_target_reachable`` envelope gates the pose.  The polynomial is
solved in normalized time (``s = t / t*``), which makes the rest-condition
structure explicit and reduces the six boundary conditions to the closed form
``b3 = 10*Delta - 4U``, ``b4 = -15*Delta + 7U``, ``b5 = 6*Delta - 3U`` with
``U = t* * qdot_terminal``.

Bound validation is exact rather than grid-limited: position, velocity,
acceleration and jerk extrema are the endpoints plus the roots of the
derivative polynomials (quadratics, plus one linear jerk root).  Peaks are
checked against ``UR5_JOINT_LIMITS``, the URDF ``pi rad/s`` joint velocity
limit, a documented ``10 rad/s^2`` acceleration limit and the configurable
``max_jerk_rad_s3``.  A too-short horizon is either stretched automatically to
the minimum feasible duration (reported) or rejected with a structured
``QuinticInfeasibilityReport``.

Public API (handoff for Reza's D19 trajectory viewer):

- :data:`QUINTIC_SCHEMA_VERSION`, :data:`UR5_JOINT_VELOCITY_LIMITS`,
  :data:`UR5_JOINT_ACCELERATION_LIMITS`, :data:`DEFAULT_MAX_JERK_RAD_S3`,
  :data:`DEFAULT_PLANNING_DURATION_S`, :data:`DEFAULT_MAX_DURATION_S`,
  :data:`DEFAULT_SAMPLE_COUNT`
- :class:`QuinticBoundaryConfig`, :class:`TrajectorySample`,
  :class:`QuinticTrajectory`, :class:`QuinticPlanner`
- :class:`QuinticInfeasibilityReason`, :class:`QuinticInfeasibilityReport`,
  :class:`QuinticPlanInfeasibleError`
- :func:`solve_quintic_trajectory`, :func:`jacobian_pseudoinverse`,
  :func:`map_terminal_velocity`, :func:`plan_quintic_interception`,
  :func:`sample_trajectory`, :func:`export_trajectory_for_viewer`

The module is pure kinematics: it never creates a PyBullet client, steps
physics, writes files, or touches a database.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum
from numbers import Integral
from typing import Final, cast

import numpy as np

from .ik_dls import (
    UR5_JOINT_LIMITS,
    UR5_JOINT_NAMES,
    DLSConfig,
    forward_kinematics,
    geometric_jacobian,
    rotation_matrix_from_quaternion,
    solve_dls_ik,
)
from .moving_frame import (
    MAX_BELT_SPEED_MPS,
    MIN_BELT_SPEED_MPS,
    NOMINAL_BELT_SPEED_MPS,
    MovingTargetState,
)
from .workspace import (
    DEFAULT_TARGET_ROTATION_SO3,
    DEFAULT_WORKSPACE,
    REACHABILITY_IK_SEED,
    UR5_BASE_WORLD_POSITION_M,
    ReachabilityReason,
    WorkspaceEnvelope,
)

Mat3 = tuple[
    tuple[float, float, float],
    tuple[float, float, float],
    tuple[float, float, float],
]

__all__ = [
    "DEFAULT_MAX_DURATION_S",
    "DEFAULT_MAX_JERK_RAD_S3",
    "DEFAULT_PLANNER",
    "DEFAULT_PLANNING_DURATION_S",
    "DEFAULT_SAMPLE_COUNT",
    "DEFAULT_TARGET_ROTATION_SO3",
    "DEFAULT_WORKSPACE",
    "DURATION_SCALE_SAFETY",
    "JACOBIAN_SINGULAR_VALUE_THRESHOLD",
    "LIMIT_TOLERANCE",
    "MAX_BELT_SPEED_MPS",
    "MAX_JOINT_VELOCITY_RAD_S",
    "MIN_BELT_SPEED_MPS",
    "NOMINAL_BELT_SPEED_MPS",
    "QUINTIC_SCHEMA_VERSION",
    "UR5_BASE_WORLD_POSITION_M",
    "UR5_JOINT_ACCELERATION_LIMITS",
    "UR5_JOINT_LIMITS",
    "UR5_JOINT_NAMES",
    "UR5_JOINT_VELOCITY_LIMITS",
    "QuinticBoundaryConfig",
    "QuinticInfeasibilityReason",
    "QuinticInfeasibilityReport",
    "QuinticPlanInfeasibleError",
    "QuinticPlanner",
    "QuinticTrajectory",
    "TrajectorySample",
    "export_trajectory_for_viewer",
    "jacobian_pseudoinverse",
    "map_terminal_velocity",
    "plan_quintic_interception",
    "sample_trajectory",
    "solve_quintic_trajectory",
]

# ---------------------------------------------------------------------------
# Roadmap constants
# ---------------------------------------------------------------------------

#: Reza D19 viewer payload schema version.
QUINTIC_SCHEMA_VERSION: Final[str] = "d19.1"

#: UR5 URDF ``<limit velocity="3.141592653589793">`` on all six joints.
MAX_JOINT_VELOCITY_RAD_S: Final[float] = math.pi
UR5_JOINT_VELOCITY_LIMITS: Final[tuple[float, ...]] = (MAX_JOINT_VELOCITY_RAD_S,) * 6

#: The URDF declares no acceleration limit; this documented bound is conservative
#: for the UR5 picking motion and is overridable per plan.
UR5_JOINT_ACCELERATION_LIMITS: Final[tuple[float, ...]] = (10.0,) * 6

#: Default configurable jerk bound (rad/s^3).
DEFAULT_MAX_JERK_RAD_S3: Final[float] = 200.0

#: Default requested segment duration (s) and the auto-scaling ceiling (s).
DEFAULT_PLANNING_DURATION_S: Final[float] = 1.0
DEFAULT_MAX_DURATION_S: Final[float] = 5.0

#: Default sample density for sampling and viewer export.
DEFAULT_SAMPLE_COUNT: Final[int] = 51

#: Smallest singular value below which the damped pseudoinverse replaces pinv.
JACOBIAN_SINGULAR_VALUE_THRESHOLD: Final[float] = 1e-6

#: Relative tolerance for inclusive limit checks.
LIMIT_TOLERANCE: Final[float] = 1e-9

#: Safety factor applied to every duration-scaling estimate.
DURATION_SCALE_SAFETY: Final[float] = 1.0005

_MAX_SCALE_ITERATIONS: Final[int] = 64
_BOUNDARY_TIME_EPSILON_S: Final[float] = 1e-12
_QUADRATIC_EPSILON: Final[float] = 1e-14

#: Terminal refinement after the D17 gate: D16's documented 1e-4 m / 1e-4 rad
#: acceptance, capped so the single authoritative solve stays inside the budget.
_TERMINAL_IK_CONFIG: Final[DLSConfig] = DLSConfig(
    position_tolerance_m=1e-4,
    orientation_tolerance_rad=1e-4,
    max_iterations=20,
)

#: Joint names in URDF order, used by the viewer payload.
JOINT_NAMES: Final[tuple[str, ...]] = UR5_JOINT_NAMES


class QuinticInfeasibilityReason(str, Enum):
    """Structured D19 rejection reason codes (values equal member names)."""

    JOINT_POSITION_LIMIT = "JOINT_POSITION_LIMIT"
    JOINT_VELOCITY_LIMIT = "JOINT_VELOCITY_LIMIT"
    JOINT_ACCELERATION_LIMIT = "JOINT_ACCELERATION_LIMIT"
    JOINT_JERK_LIMIT = "JOINT_JERK_LIMIT"
    MAX_DURATION_EXCEEDED = "MAX_DURATION_EXCEEDED"
    IK_NOT_CONVERGED = "IK_NOT_CONVERGED"
    TARGET_UNREACHABLE = "TARGET_UNREACHABLE"


# ---------------------------------------------------------------------------
# Input validation
# ---------------------------------------------------------------------------


def _as_float(value: object, name: str) -> float:
    """Return ``value`` as a finite float, else raise ``ValueError``."""

    if isinstance(value, bool):
        raise ValueError(f"{name} must be a finite number")
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError) as error:
        raise ValueError(f"{name} must be a finite number") from error
    if not math.isfinite(number):
        raise ValueError(f"{name} must be a finite number")
    return number


def _as_joint_vector(
    values: Sequence[float] | np.ndarray, name: str
) -> tuple[float, ...]:
    """Validate a length-6 finite vector and return it as a tuple of floats."""

    try:
        items = tuple(values)
    except TypeError as error:
        raise ValueError(f"{name} must be a 6-element sequence") from error
    if len(items) != 6:
        raise ValueError(f"{name} must contain exactly 6 values")
    return tuple(_as_float(item, name) for item in items)


def _as_point3(
    values: Sequence[float] | np.ndarray, name: str
) -> tuple[float, float, float]:
    """Validate a length-3 finite vector and return it as floats."""

    try:
        items = tuple(values)
    except TypeError as error:
        raise ValueError(f"{name} must be a 3-element sequence") from error
    if len(items) != 3:
        raise ValueError(f"{name} must contain exactly 3 values")
    return (
        _as_float(items[0], name),
        _as_float(items[1], name),
        _as_float(items[2], name),
    )


def _as_belt_speed(value: object, name: str = "belt_velocity_mps") -> float:
    """Validate the roadmap belt-speed contract ``[0.1, 0.5] m/s``."""

    speed = _as_float(value, name)
    if speed < MIN_BELT_SPEED_MPS or speed > MAX_BELT_SPEED_MPS:
        raise ValueError(
            f"{name} must be within [{MIN_BELT_SPEED_MPS}, {MAX_BELT_SPEED_MPS}] m/s"
        )
    return speed


def _as_sample_count(value: object, name: str = "samples") -> int:
    """Validate an integer sample count ``>= 2``."""

    if isinstance(value, bool) or not isinstance(value, Integral):
        raise ValueError(f"{name} must be an integer >= 2")
    count = int(value)
    if count < 2:
        raise ValueError(f"{name} must be an integer >= 2")
    return count


def _as_position_limits(
    limits: Sequence[Sequence[float]], name: str = "joint_position_limits"
) -> tuple[tuple[float, float], ...]:
    """Validate six ordered ``(lower, upper)`` joint-limit pairs."""

    try:
        pairs = tuple(tuple(pair) for pair in limits)
    except TypeError as error:
        raise ValueError(f"{name} must contain six (lower, upper) pairs") from error
    if len(pairs) != 6:
        raise ValueError(f"{name} must contain exactly 6 pairs")
    resolved: list[tuple[float, float]] = []
    for index, pair in enumerate(pairs):
        if len(pair) != 2:
            raise ValueError(f"{name}[{index}] must be a (lower, upper) pair")
        lower = _as_float(pair[0], f"{name}[{index}].lower")
        upper = _as_float(pair[1], f"{name}[{index}].upper")
        if lower >= upper:
            raise ValueError(f"{name}[{index}] lower limit must be below upper limit")
        resolved.append((lower, upper))
    return tuple(resolved)


def _as_absolute_limits(limits: Sequence[float], name: str) -> tuple[float, ...]:
    """Validate six strictly positive magnitude limits."""

    try:
        items = tuple(limits)
    except TypeError as error:
        raise ValueError(f"{name} must contain six values") from error
    if len(items) != 6:
        raise ValueError(f"{name} must contain exactly 6 values")
    resolved = [_as_float(item, name) for item in items]
    if any(value <= 0.0 for value in resolved):
        raise ValueError(f"{name} values must be positive")
    return tuple(resolved)


def _as_rotation_so3(
    values: Mat3 | Sequence[Sequence[float]] | Sequence[float] | np.ndarray,
) -> Mat3:
    """Validate an SO(3) rotation given as a 3x3 matrix or quaternion."""

    array = np.asarray(cast(np.ndarray, values), dtype=np.float64)
    if array.shape == (4,):
        array = rotation_matrix_from_quaternion(array)
    elif array.shape != (3, 3):
        raise ValueError(
            "target_rotation_so3 must be a 3x3 matrix or a 4-element quaternion"
        )
    rows = array.tolist()
    if not all(math.isfinite(value) for row in rows for value in row):
        raise ValueError("target_rotation_so3 must contain only finite values")
    columns = [(rows[0][index], rows[1][index], rows[2][index]) for index in range(3)]
    for left in range(3):
        for right in range(left, 3):
            dot = sum(columns[left][axis] * columns[right][axis] for axis in range(3))
            expected = 1.0 if left == right else 0.0
            if abs(dot - expected) > 1e-6:
                raise ValueError(
                    "target_rotation_so3 must be an orthonormal rotation matrix"
                )
    a, b, c = rows[0]
    d, e, f = rows[1]
    g, h, i = rows[2]
    determinant = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)
    if determinant <= 0.0 or abs(determinant - 1.0) > 1e-6:
        raise ValueError("target_rotation_so3 must have determinant +1")
    return (
        (rows[0][0], rows[0][1], rows[0][2]),
        (rows[1][0], rows[1][1], rows[1][2]),
        (rows[2][0], rows[2][1], rows[2][2]),
    )


def _within_position_limits(
    joints: Sequence[float], limits: Sequence[tuple[float, float]]
) -> bool:
    """Return ``True`` when every joint sits inside its inclusive limits."""

    return all(lower <= value <= upper for value, (lower, upper) in zip(joints, limits))


def _check_position_values(
    joints: Sequence[float],
    limits: Sequence[tuple[float, float]],
    name: str,
) -> None:
    """Raise ``ValueError`` when ``joints`` leaves ``limits``."""

    for index, (value, (lower, upper)) in enumerate(zip(joints, limits)):
        if value < lower or value > upper:
            raise ValueError(
                f"{name}[{index}] = {value:.6f} rad is outside the joint limits "
                f"[{lower:.6f}, {upper:.6f}]"
            )


# ---------------------------------------------------------------------------
# Structured infeasibility reporting
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class QuinticInfeasibilityReport:
    """Structured D19 rejection record for a valid but impossible plan."""

    reason: QuinticInfeasibilityReason
    requested_duration_s: float
    max_duration_s: float
    joint_name: str = ""
    joint_index: int = -1
    minimum_feasible_duration_s: float | None = None
    peak_value: float = 0.0
    limit_value: float = 0.0
    detail: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.reason, QuinticInfeasibilityReason):
            raise ValueError("QuinticInfeasibilityReport.reason must be a reason enum")
        requested = _as_float(self.requested_duration_s, "requested_duration_s")
        if requested <= 0.0:
            raise ValueError(
                "QuinticInfeasibilityReport.requested_duration_s must be > 0"
            )
        maximum = _as_float(self.max_duration_s, "max_duration_s")
        if maximum <= 0.0:
            raise ValueError("QuinticInfeasibilityReport.max_duration_s must be > 0")
        object.__setattr__(self, "requested_duration_s", requested)
        object.__setattr__(self, "max_duration_s", maximum)
        if not isinstance(self.joint_name, str):
            raise ValueError("QuinticInfeasibilityReport.joint_name must be a string")
        if (
            isinstance(self.joint_index, bool)
            or not isinstance(self.joint_index, Integral)
            or int(self.joint_index) < -1
        ):
            raise ValueError(
                "QuinticInfeasibilityReport.joint_index must be an int >= -1"
            )
        index = int(self.joint_index)
        if index >= len(JOINT_NAMES):
            raise ValueError("QuinticInfeasibilityReport.joint_index must be < 6")
        object.__setattr__(self, "joint_index", index)
        if self.minimum_feasible_duration_s is not None:
            minimum = _as_float(
                self.minimum_feasible_duration_s, "minimum_feasible_duration_s"
            )
            if minimum <= 0.0:
                raise ValueError(
                    "QuinticInfeasibilityReport.minimum_feasible_duration_s must be > 0"
                )
            object.__setattr__(self, "minimum_feasible_duration_s", minimum)
        peak = _as_float(self.peak_value, "peak_value")
        limit = _as_float(self.limit_value, "limit_value")
        if peak < 0.0 or limit < 0.0:
            raise ValueError(
                "QuinticInfeasibilityReport.peak_value/limit_value must be >= 0"
            )
        object.__setattr__(self, "peak_value", peak)
        object.__setattr__(self, "limit_value", limit)
        if not isinstance(self.detail, str):
            raise ValueError("QuinticInfeasibilityReport.detail must be a string")

    def to_dict(self) -> dict[str, object]:
        """Return a JSON-serializable snapshot of the report."""

        return {
            "reason": self.reason.value,
            "joint_name": self.joint_name,
            "joint_index": self.joint_index,
            "requested_duration_s": self.requested_duration_s,
            "minimum_feasible_duration_s": self.minimum_feasible_duration_s,
            "max_duration_s": self.max_duration_s,
            "peak_value": self.peak_value,
            "limit_value": self.limit_value,
            "detail": self.detail,
        }


class QuinticPlanInfeasibleError(ValueError):
    """Raised when a valid planning request cannot satisfy the kinematic bounds."""

    def __init__(self, report: QuinticInfeasibilityReport) -> None:
        self.report = report
        parts = [f"D19 quintic plan infeasible: {report.reason.value}"]
        if report.joint_name:
            parts.append(f"joint={report.joint_name}")
        parts.append(f"requested_t={report.requested_duration_s:.6f}s")
        if report.minimum_feasible_duration_s is not None:
            parts.append(f"minimum_t={report.minimum_feasible_duration_s:.6f}s")
        if report.detail:
            parts.append(report.detail)
        super().__init__("; ".join(parts))

    def to_dict(self) -> dict[str, object]:
        """Return a JSON-serializable snapshot of the failure."""

        return {"error": str(self), "report": self.report.to_dict()}


# ---------------------------------------------------------------------------
# Boundary configuration
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class QuinticBoundaryConfig:
    """Boundary conditions and kinematic limits of one quintic segment.

    ``duration_s`` is the requested ``t*``; ``terminal_velocity_rad_s`` is the
    Jacobian-mapped ``qdot(t*)`` (the roadmap twist is ``[v_b, 0, 0, 0, 0, 0]``).
    """

    q_start: tuple[float, ...]
    q_target: tuple[float, ...]
    duration_s: float
    terminal_velocity_rad_s: tuple[float, ...] = (0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    joint_position_limits: tuple[tuple[float, float], ...] = UR5_JOINT_LIMITS
    joint_velocity_limits: tuple[float, ...] = UR5_JOINT_VELOCITY_LIMITS
    joint_acceleration_limits: tuple[float, ...] = UR5_JOINT_ACCELERATION_LIMITS
    max_jerk_rad_s3: float = DEFAULT_MAX_JERK_RAD_S3
    auto_scale_duration: bool = True
    max_duration_s: float = DEFAULT_MAX_DURATION_S

    def __post_init__(self) -> None:
        position_limits = _as_position_limits(self.joint_position_limits)
        object.__setattr__(self, "joint_position_limits", position_limits)
        q_start = _as_joint_vector(self.q_start, "q_start")
        q_target = _as_joint_vector(self.q_target, "q_target")
        _check_position_values(q_start, position_limits, "q_start")
        _check_position_values(q_target, position_limits, "q_target")
        object.__setattr__(self, "q_start", q_start)
        object.__setattr__(self, "q_target", q_target)
        duration = _as_float(self.duration_s, "duration_s")
        if duration <= 0.0:
            raise ValueError("QuinticBoundaryConfig.duration_s must be > 0")
        maximum = _as_float(self.max_duration_s, "max_duration_s")
        if maximum <= 0.0:
            raise ValueError("QuinticBoundaryConfig.max_duration_s must be > 0")
        if maximum < duration:
            raise ValueError(
                "QuinticBoundaryConfig.max_duration_s must be >= duration_s"
            )
        object.__setattr__(self, "duration_s", duration)
        object.__setattr__(self, "max_duration_s", maximum)
        object.__setattr__(
            self,
            "terminal_velocity_rad_s",
            _as_joint_vector(self.terminal_velocity_rad_s, "terminal_velocity_rad_s"),
        )
        object.__setattr__(
            self,
            "joint_velocity_limits",
            _as_absolute_limits(self.joint_velocity_limits, "joint_velocity_limits"),
        )
        object.__setattr__(
            self,
            "joint_acceleration_limits",
            _as_absolute_limits(
                self.joint_acceleration_limits, "joint_acceleration_limits"
            ),
        )
        jerk = _as_float(self.max_jerk_rad_s3, "max_jerk_rad_s3")
        if jerk <= 0.0:
            raise ValueError("QuinticBoundaryConfig.max_jerk_rad_s3 must be > 0")
        object.__setattr__(self, "max_jerk_rad_s3", jerk)
        if not isinstance(self.auto_scale_duration, bool):
            raise ValueError("QuinticBoundaryConfig.auto_scale_duration must be a bool")

    def to_dict(self) -> dict[str, object]:
        """Return a JSON-serializable snapshot of the configuration."""

        return {
            "q_start": list(self.q_start),
            "q_target": list(self.q_target),
            "duration_s": self.duration_s,
            "terminal_velocity_rad_s": list(self.terminal_velocity_rad_s),
            "joint_position_limits": [
                list(pair) for pair in self.joint_position_limits
            ],
            "joint_velocity_limits": list(self.joint_velocity_limits),
            "joint_acceleration_limits": list(self.joint_acceleration_limits),
            "max_jerk_rad_s3": self.max_jerk_rad_s3,
            "auto_scale_duration": self.auto_scale_duration,
            "max_duration_s": self.max_duration_s,
        }

    @classmethod
    def _trusted(cls, **fields: object) -> "QuinticBoundaryConfig":
        """Build a configuration from already-validated components (hot path)."""

        config = object.__new__(cls)
        for name, value in fields.items():
            object.__setattr__(config, name, value)
        return config  # type: ignore[return-value]


# ---------------------------------------------------------------------------
# Quintic polynomial solve and exact bound analysis
# ---------------------------------------------------------------------------


def _quadratic_roots_in_unit_interval(a: float, b: float, c: float) -> list[float]:
    """Return the real roots of ``a s^2 + b s + c`` strictly inside ``(0, 1)``."""

    roots: list[float] = []
    if abs(a) <= _QUADRATIC_EPSILON:
        if abs(b) > _QUADRATIC_EPSILON:
            root = -c / b
            if 0.0 < root < 1.0:
                roots.append(root)
        return roots
    discriminant = b * b - 4.0 * a * c
    if discriminant < 0.0:
        return roots
    square_root = math.sqrt(discriminant)
    for root in ((-b + square_root) / (2.0 * a), (-b - square_root) / (2.0 * a)):
        if 0.0 < root < 1.0:
            roots.append(root)
    return roots


def _normalized_boundaries(
    q_start: Sequence[float],
    q_target: Sequence[float],
    terminal_velocity: Sequence[float],
    duration: float,
) -> tuple[tuple[float, float, float, float], ...]:
    """Return ``(q0, b3, b4, b5)`` per joint in normalized time ``s = t / t*``."""

    rows: list[tuple[float, float, float, float]] = []
    for q0, q1, v1 in zip(q_start, q_target, terminal_velocity):
        delta = q1 - q0
        u = duration * v1
        rows.append(
            (
                q0,
                10.0 * delta - 4.0 * u,
                -15.0 * delta + 7.0 * u,
                6.0 * delta - 3.0 * u,
            )
        )
    return tuple(rows)


def _row_extrema(
    q0: float, b3: float, b4: float, b5: float, duration: float
) -> tuple[float, float, float, float, float]:
    """Return ``(min_q, max_q, peak_v, peak_a, peak_j)`` for one joint."""

    position_candidates = [0.0, 1.0] + _quadratic_roots_in_unit_interval(
        5.0 * b5, 4.0 * b4, 3.0 * b3
    )
    minimum_position = math.inf
    maximum_position = -math.inf
    for s in position_candidates:
        value = q0 + s * s * s * (b3 + s * (b4 + s * b5))
        minimum_position = min(minimum_position, value)
        maximum_position = max(maximum_position, value)

    velocity_candidates = [0.0, 1.0] + _quadratic_roots_in_unit_interval(
        20.0 * b5, 12.0 * b4, 6.0 * b3
    )
    peak_velocity = 0.0
    for s in velocity_candidates:
        value = (3.0 * b3 * s * s + 4.0 * b4 * s**3 + 5.0 * b5 * s**4) / duration
        peak_velocity = max(peak_velocity, abs(value))

    acceleration_candidates = [0.0, 1.0] + _quadratic_roots_in_unit_interval(
        60.0 * b5, 24.0 * b4, 6.0 * b3
    )
    peak_acceleration = 0.0
    for s in acceleration_candidates:
        value = (6.0 * b3 * s + 12.0 * b4 * s * s + 20.0 * b5 * s**3) / (
            duration * duration
        )
        peak_acceleration = max(peak_acceleration, abs(value))

    jerk_candidates = [0.0, 1.0]
    if abs(b5) > _QUADRATIC_EPSILON:
        root = -b4 / (5.0 * b5)
        if 0.0 < root < 1.0:
            jerk_candidates.append(root)
    peak_jerk = 0.0
    for s in jerk_candidates:
        value = (6.0 * b3 + 24.0 * b4 * s + 60.0 * b5 * s * s) / (
            duration * duration * duration
        )
        peak_jerk = max(peak_jerk, abs(value))

    return (
        minimum_position,
        maximum_position,
        peak_velocity,
        peak_acceleration,
        peak_jerk,
    )


def _peak_profile(
    q_start: Sequence[float],
    q_target: Sequence[float],
    terminal_velocity: Sequence[float],
    duration: float,
) -> tuple[
    tuple[float, ...],
    tuple[float, ...],
    tuple[float, ...],
    tuple[float, ...],
    tuple[float, ...],
]:
    """Return per-joint ``(min_q, max_q, peak_v, peak_a, peak_j)`` tuples."""

    minima: list[float] = []
    maxima: list[float] = []
    velocities: list[float] = []
    accelerations: list[float] = []
    jerks: list[float] = []
    for row in _normalized_boundaries(q_start, q_target, terminal_velocity, duration):
        minimum, maximum, velocity, acceleration, jerk = _row_extrema(*row, duration)
        minima.append(minimum)
        maxima.append(maximum)
        velocities.append(velocity)
        accelerations.append(acceleration)
        jerks.append(jerk)
    return (
        tuple(minima),
        tuple(maxima),
        tuple(velocities),
        tuple(accelerations),
        tuple(jerks),
    )


@dataclass(frozen=True)
class _BoundViolation:
    """One exact bound violation used to build the structured report."""

    reason: QuinticInfeasibilityReason
    joint_index: int
    peak: float
    limit: float
    ratio: float


def _exceeds(peak: float, limit: float) -> bool:
    """Return ``True`` when ``peak`` is above ``limit`` beyond the tolerance."""

    return peak > limit * (1.0 + LIMIT_TOLERANCE)


def _limit_violations(
    config: QuinticBoundaryConfig,
    peaks: tuple[
        tuple[float, ...],
        tuple[float, ...],
        tuple[float, ...],
        tuple[float, ...],
        tuple[float, ...],
    ],
) -> list[_BoundViolation]:
    """Return every exact bound violation for ``peaks``."""

    minima, maxima, velocities, accelerations, jerks = peaks
    violations: list[_BoundViolation] = []
    for index, (minimum, maximum) in enumerate(zip(minima, maxima)):
        lower, upper = config.joint_position_limits[index]
        margin = LIMIT_TOLERANCE * max(1.0, abs(lower), abs(upper))
        if maximum > upper + margin:
            violations.append(
                _BoundViolation(
                    QuinticInfeasibilityReason.JOINT_POSITION_LIMIT,
                    index,
                    maximum,
                    upper,
                    (maximum - upper) / max(abs(upper), 1e-12) + 1.0,
                )
            )
        elif minimum < lower - margin:
            violations.append(
                _BoundViolation(
                    QuinticInfeasibilityReason.JOINT_POSITION_LIMIT,
                    index,
                    minimum,
                    lower,
                    (lower - minimum) / max(abs(lower), 1e-12) + 1.0,
                )
            )
    for index, peak in enumerate(velocities):
        limit = config.joint_velocity_limits[index]
        if _exceeds(peak, limit):
            violations.append(
                _BoundViolation(
                    QuinticInfeasibilityReason.JOINT_VELOCITY_LIMIT,
                    index,
                    peak,
                    limit,
                    peak / limit,
                )
            )
    for index, peak in enumerate(accelerations):
        limit = config.joint_acceleration_limits[index]
        if _exceeds(peak, limit):
            violations.append(
                _BoundViolation(
                    QuinticInfeasibilityReason.JOINT_ACCELERATION_LIMIT,
                    index,
                    peak,
                    limit,
                    peak / limit,
                )
            )
    for index, peak in enumerate(jerks):
        limit = config.max_jerk_rad_s3
        if _exceeds(peak, limit):
            violations.append(
                _BoundViolation(
                    QuinticInfeasibilityReason.JOINT_JERK_LIMIT,
                    index,
                    peak,
                    limit,
                    peak / limit,
                )
            )
    return violations


def _worst_violation(violations: Sequence[_BoundViolation]) -> _BoundViolation:
    """Return the violation with the largest overshoot ratio."""

    worst = violations[0]
    for violation in violations[1:]:
        if violation.ratio > worst.ratio:
            worst = violation
    return worst


def _required_scale(violations: Sequence[_BoundViolation]) -> float:
    """Return the multiplicative duration increase implied by violations."""

    scale = 1.0
    for violation in violations:
        if violation.reason is QuinticInfeasibilityReason.JOINT_VELOCITY_LIMIT:
            estimate = violation.ratio
        elif violation.reason is QuinticInfeasibilityReason.JOINT_ACCELERATION_LIMIT:
            estimate = math.sqrt(violation.ratio)
        elif violation.reason is QuinticInfeasibilityReason.JOINT_JERK_LIMIT:
            estimate = violation.ratio ** (1.0 / 3.0)
        else:
            continue
        scale = max(scale, estimate)
    return scale


def _scale_duration(
    config: QuinticBoundaryConfig,
    start_duration: float,
    start_violations: Sequence[_BoundViolation],
) -> float | None:
    """Return the smallest feasible duration at or above ``start_duration``.

    ``None`` means the search hit ``config.max_duration_s`` while the exact
    extrema still violated a scalable (velocity/acceleration/jerk) bound.
    """

    duration = start_duration
    violations = list(start_violations)
    for _ in range(_MAX_SCALE_ITERATIONS):
        if not violations:
            return duration
        if any(
            violation.reason is QuinticInfeasibilityReason.JOINT_POSITION_LIMIT
            for violation in violations
        ):
            return None
        scale = _required_scale(violations)
        if scale <= 1.0 + 1e-12:
            return None
        next_duration = duration * scale * DURATION_SCALE_SAFETY
        if next_duration > config.max_duration_s:
            if duration >= config.max_duration_s * (1.0 - 1e-12):
                return None
            next_duration = config.max_duration_s
        duration = next_duration
        violations = _limit_violations(
            config,
            _peak_profile(
                config.q_start,
                config.q_target,
                config.terminal_velocity_rad_s,
                duration,
            ),
        )
    return None


def _build_report(
    config: QuinticBoundaryConfig,
    violation: _BoundViolation | None,
    minimum_duration: float | None,
    *,
    reason: QuinticInfeasibilityReason | None = None,
    detail: str = "",
) -> QuinticInfeasibilityReport:
    """Build a structured report from a violation (or an explicit reason)."""

    if violation is not None:
        resolved_reason = violation.reason
        joint_name = JOINT_NAMES[violation.joint_index]
        joint_index = violation.joint_index
        peak = violation.peak
        limit = violation.limit
    else:
        resolved_reason = reason or QuinticInfeasibilityReason.MAX_DURATION_EXCEEDED
        joint_name = ""
        joint_index = -1
        peak = 0.0
        limit = 0.0
    if reason is not None:
        resolved_reason = reason
    return QuinticInfeasibilityReport(
        reason=resolved_reason,
        requested_duration_s=config.duration_s,
        max_duration_s=config.max_duration_s,
        joint_name=joint_name,
        joint_index=joint_index,
        minimum_feasible_duration_s=minimum_duration,
        peak_value=peak,
        limit_value=limit,
        detail=detail,
    )


def _absolute_coefficients(
    q_start: Sequence[float],
    q_target: Sequence[float],
    terminal_velocity: Sequence[float],
    duration: float,
) -> tuple[tuple[float, float, float, float, float, float], ...]:
    """Return the six absolute-time coefficients ``a0..a5`` per joint."""

    coefficients: list[tuple[float, float, float, float, float, float]] = []
    duration_squared = duration * duration
    duration_cubed = duration_squared * duration
    for q0, b3, b4, b5 in _normalized_boundaries(
        q_start, q_target, terminal_velocity, duration
    ):
        coefficients.append(
            (
                q0,
                0.0,
                0.0,
                b3 / duration_cubed,
                b4 / (duration_cubed * duration),
                b5 / (duration_cubed * duration_squared),
            )
        )
    return tuple(coefficients)


def solve_quintic_trajectory(config: QuinticBoundaryConfig) -> QuinticTrajectory:
    """Solve the six quintic polynomials and enforce every kinematic bound.

    Returns a :class:`QuinticTrajectory` whose duration may exceed the requested
    ``config.duration_s`` when ``config.auto_scale_duration`` is set. Raises
    ``QuinticPlanInfeasibleError`` with a structured report when no duration up
    to ``config.max_duration_s`` satisfies the position, velocity, acceleration
    and jerk bounds. Raises ``ValueError`` for a non-config argument.
    """

    if not isinstance(config, QuinticBoundaryConfig):
        raise ValueError("config must be a QuinticBoundaryConfig")

    for index, (velocity, limit) in enumerate(
        zip(config.terminal_velocity_rad_s, config.joint_velocity_limits)
    ):
        if abs(velocity) > limit * (1.0 + LIMIT_TOLERANCE):
            raise QuinticPlanInfeasibleError(
                _build_report(
                    config,
                    _BoundViolation(
                        QuinticInfeasibilityReason.JOINT_VELOCITY_LIMIT,
                        index,
                        abs(velocity),
                        limit,
                        abs(velocity) / limit,
                    ),
                    None,
                    detail=(
                        "the terminal joint velocity exceeds the UR5 velocity limit "
                        "and cannot be fixed by scaling the duration"
                    ),
                )
            )

    requested = config.duration_s
    duration = requested
    peaks = _peak_profile(
        config.q_start, config.q_target, config.terminal_velocity_rad_s, duration
    )
    violations = _limit_violations(config, peaks)

    if violations:
        position_violations = [
            violation
            for violation in violations
            if violation.reason is QuinticInfeasibilityReason.JOINT_POSITION_LIMIT
        ]
        if position_violations:
            raise QuinticPlanInfeasibleError(
                _build_report(
                    config,
                    _worst_violation(position_violations),
                    None,
                    detail=(
                        "the polynomial leaves the UR5 joint position limits, which "
                        "cannot be fixed by scaling the duration"
                    ),
                )
            )

        if not config.auto_scale_duration:
            minimum = _scale_duration(config, requested, violations)
            raise QuinticPlanInfeasibleError(
                _build_report(
                    config,
                    _worst_violation(violations),
                    minimum,
                    detail=(
                        "the requested horizon is too short and duration auto-scaling "
                        "is disabled"
                    ),
                )
            )

        scaled = _scale_duration(config, requested, violations)
        if scaled is None:
            worst = _worst_violation(violations)
            raise QuinticPlanInfeasibleError(
                _build_report(
                    config,
                    worst,
                    None,
                    reason=QuinticInfeasibilityReason.MAX_DURATION_EXCEEDED,
                    detail=(
                        "no feasible duration exists at or below max_duration_s for "
                        f"the {worst.reason.value} bound"
                    ),
                )
            )
        duration = scaled
        peaks = _peak_profile(
            config.q_start, config.q_target, config.terminal_velocity_rad_s, duration
        )
        violations = _limit_violations(config, peaks)
        if violations:
            raise QuinticPlanInfeasibleError(
                _build_report(config, _worst_violation(violations), None)
            )

    minima, maxima, velocities, accelerations, jerks = peaks
    return QuinticTrajectory(
        config=config,
        coefficients=_absolute_coefficients(
            config.q_start,
            config.q_target,
            config.terminal_velocity_rad_s,
            duration,
        ),
        duration_s=duration,
        requested_duration_s=requested,
        duration_scaled=duration > requested * (1.0 + 1e-12),
        terminal_velocity_rad_s=config.terminal_velocity_rad_s,
        peak_position_rad=tuple(
            max(abs(minimum), abs(maximum)) for minimum, maximum in zip(minima, maxima)
        ),
        peak_velocity_rad_s=velocities,
        peak_acceleration_rad_s2=accelerations,
        peak_jerk_rad_s3=jerks,
    )


# ---------------------------------------------------------------------------
# Trajectory records
# ---------------------------------------------------------------------------


def _polynomial_position(coefficients: Sequence[float], time_s: float) -> float:
    """Evaluate ``a0 + a1 t + ... + a5 t^5`` with Horner's method."""

    a0, a1, a2, a3, a4, a5 = coefficients
    return a0 + time_s * (
        a1 + time_s * (a2 + time_s * (a3 + time_s * (a4 + time_s * a5)))
    )


def _polynomial_velocity(coefficients: Sequence[float], time_s: float) -> float:
    """Evaluate the exact first time derivative of the quintic."""

    _, a1, a2, a3, a4, a5 = coefficients
    return a1 + time_s * (
        2.0 * a2 + time_s * (3.0 * a3 + time_s * (4.0 * a4 + time_s * 5.0 * a5))
    )


def _polynomial_acceleration(coefficients: Sequence[float], time_s: float) -> float:
    """Evaluate the exact second time derivative of the quintic."""

    _, _, a2, a3, a4, a5 = coefficients
    return 2.0 * a2 + time_s * (6.0 * a3 + time_s * (12.0 * a4 + time_s * 20.0 * a5))


def _polynomial_jerk(coefficients: Sequence[float], time_s: float) -> float:
    """Evaluate the exact third time derivative of the quintic."""

    _, _, _, a3, a4, a5 = coefficients
    return 6.0 * a3 + time_s * (24.0 * a4 + time_s * 60.0 * a5)


def _rotation_rows(rotation: np.ndarray) -> Mat3:
    """Convert a 3x3 ``numpy`` rotation into a nested tuple."""

    rows = rotation.tolist()
    return (
        (float(rows[0][0]), float(rows[0][1]), float(rows[0][2])),
        (float(rows[1][0]), float(rows[1][1]), float(rows[1][2])),
        (float(rows[2][0]), float(rows[2][1]), float(rows[2][2])),
    )


@dataclass(frozen=True)
class TrajectorySample:
    """One sampled joint state, its derivatives, and the ``{R1}`` tool pose."""

    time_s: float
    phase: float
    joint_positions: tuple[float, ...]
    joint_velocities: tuple[float, ...]
    joint_accelerations: tuple[float, ...]
    joint_jerks: tuple[float, ...]
    end_effector_position_m: tuple[float, float, float]
    end_effector_rotation_so3: Mat3

    def __post_init__(self) -> None:
        time_s = _as_float(self.time_s, "TrajectorySample.time_s")
        if time_s < 0.0:
            raise ValueError("TrajectorySample.time_s must be >= 0")
        phase = _as_float(self.phase, "TrajectorySample.phase")
        if phase < -1e-12 or phase > 1.0 + 1e-12:
            raise ValueError("TrajectorySample.phase must be within [0, 1]")
        object.__setattr__(self, "time_s", time_s)
        object.__setattr__(self, "phase", min(max(phase, 0.0), 1.0))
        for name in (
            "joint_positions",
            "joint_velocities",
            "joint_accelerations",
            "joint_jerks",
        ):
            object.__setattr__(
                self,
                name,
                _as_joint_vector(getattr(self, name), f"TrajectorySample.{name}"),
            )
        object.__setattr__(
            self,
            "end_effector_position_m",
            _as_point3(
                self.end_effector_position_m, "TrajectorySample.end_effector_position_m"
            ),
        )
        object.__setattr__(
            self,
            "end_effector_rotation_so3",
            _as_rotation_so3(self.end_effector_rotation_so3),
        )

    def to_dict(self) -> dict[str, object]:
        """Return a JSON-serializable snapshot of the sample."""

        return {
            "time_s": self.time_s,
            "phase": self.phase,
            "joint_positions": list(self.joint_positions),
            "joint_velocities": list(self.joint_velocities),
            "joint_accelerations": list(self.joint_accelerations),
            "joint_jerks": list(self.joint_jerks),
            "end_effector_position_m": list(self.end_effector_position_m),
            "end_effector_rotation_so3": [
                list(row) for row in self.end_effector_rotation_so3
            ],
        }


@dataclass(frozen=True)
class QuinticTrajectory:
    """Solved six-joint quintic segment with exact peaks and optional D19 metadata.

    ``coefficients`` holds ``a0..a5`` in absolute time for each joint in URDF
    order. ``requested_duration_s`` is the requested ``t*`` and ``duration_s``
    is the achieved (possibly auto-scaled) duration.
    """

    config: QuinticBoundaryConfig
    coefficients: tuple[tuple[float, float, float, float, float, float], ...]
    duration_s: float
    requested_duration_s: float
    duration_scaled: bool
    terminal_velocity_rad_s: tuple[float, ...]
    peak_position_rad: tuple[float, ...]
    peak_velocity_rad_s: tuple[float, ...]
    peak_acceleration_rad_s2: tuple[float, ...]
    peak_jerk_rad_s3: tuple[float, ...]
    target_position_base_m: tuple[float, float, float] | None = None
    target_rotation_so3: Mat3 | None = None
    terminal_twist: tuple[float, ...] | None = None
    terminal_twist_residual: tuple[float, ...] | None = None
    jacobian_damping_used: float = 0.0
    ik_iterations: int = 0
    ik_position_error_m: float | None = None
    ik_orientation_error_rad: float | None = None
    reachability_reason: ReachabilityReason | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.config, QuinticBoundaryConfig):
            raise ValueError("QuinticTrajectory.config must be a QuinticBoundaryConfig")
        rows = tuple(tuple(row) for row in self.coefficients)
        if len(rows) != 6 or any(len(row) != 6 for row in rows):
            raise ValueError(
                "QuinticTrajectory.coefficients must be 6 joints x 6 coefficients"
            )
        if not all(math.isfinite(value) for row in rows for value in row):
            raise ValueError("QuinticTrajectory.coefficients must be finite")
        object.__setattr__(
            self,
            "coefficients",
            tuple((row[0], row[1], row[2], row[3], row[4], row[5]) for row in rows),
        )
        duration = _as_float(self.duration_s, "duration_s")
        requested = _as_float(self.requested_duration_s, "requested_duration_s")
        if duration <= 0.0 or requested <= 0.0:
            raise ValueError("QuinticTrajectory durations must be > 0")
        object.__setattr__(self, "duration_s", duration)
        object.__setattr__(self, "requested_duration_s", requested)
        if not isinstance(self.duration_scaled, bool):
            raise ValueError("QuinticTrajectory.duration_scaled must be a bool")
        object.__setattr__(
            self,
            "terminal_velocity_rad_s",
            _as_joint_vector(self.terminal_velocity_rad_s, "terminal_velocity_rad_s"),
        )
        for name in (
            "peak_position_rad",
            "peak_velocity_rad_s",
            "peak_acceleration_rad_s2",
            "peak_jerk_rad_s3",
        ):
            peaks = _as_joint_vector(getattr(self, name), f"QuinticTrajectory.{name}")
            if any(value < 0.0 for value in peaks):
                raise ValueError(f"QuinticTrajectory.{name} values must be >= 0")
            object.__setattr__(self, name, peaks)
        if self.target_position_base_m is not None:
            object.__setattr__(
                self,
                "target_position_base_m",
                _as_point3(self.target_position_base_m, "target_position_base_m"),
            )
        if self.target_rotation_so3 is not None:
            object.__setattr__(
                self,
                "target_rotation_so3",
                _as_rotation_so3(self.target_rotation_so3),
            )
        if self.terminal_twist is not None:
            object.__setattr__(
                self,
                "terminal_twist",
                _as_joint_vector(self.terminal_twist, "terminal_twist"),
            )
        if self.terminal_twist_residual is not None:
            object.__setattr__(
                self,
                "terminal_twist_residual",
                _as_joint_vector(
                    self.terminal_twist_residual, "terminal_twist_residual"
                ),
            )
        damping = _as_float(self.jacobian_damping_used, "jacobian_damping_used")
        if damping < 0.0:
            raise ValueError("QuinticTrajectory.jacobian_damping_used must be >= 0")
        object.__setattr__(self, "jacobian_damping_used", damping)
        if (
            isinstance(self.ik_iterations, bool)
            or not isinstance(self.ik_iterations, Integral)
            or int(self.ik_iterations) < 0
        ):
            raise ValueError("QuinticTrajectory.ik_iterations must be an int >= 0")
        object.__setattr__(self, "ik_iterations", int(self.ik_iterations))
        for name in ("ik_position_error_m", "ik_orientation_error_rad"):
            value = getattr(self, name)
            if value is not None:
                resolved = _as_float(value, name)
                if resolved < 0.0:
                    raise ValueError(f"QuinticTrajectory.{name} must be >= 0")
                object.__setattr__(self, name, resolved)
        if self.reachability_reason is not None and not isinstance(
            self.reachability_reason, ReachabilityReason
        ):
            raise ValueError(
                "QuinticTrajectory.reachability_reason must be a ReachabilityReason"
            )

    # -- fast validated construction -------------------------------------

    @classmethod
    def _trusted(cls, **fields: object) -> "QuinticTrajectory":
        """Build a trajectory from already-validated components (hot path)."""

        trajectory = object.__new__(cls)
        for name, value in fields.items():
            object.__setattr__(trajectory, name, value)
        return trajectory  # type: ignore[return-value]

    def _with_interception(self, **overrides: object) -> "QuinticTrajectory":
        """Return a copy with interception metadata (already validated)."""

        values = {name: getattr(self, name) for name in self.__dataclass_fields__}
        values.update(overrides)
        return QuinticTrajectory._trusted(**values)

    # -- evaluation ------------------------------------------------------

    def _resolve_time(self, time_s: object) -> float:
        """Validate and clamp ``time_s`` to ``[0, duration_s]``."""

        value = _as_float(time_s, "time_s")
        if (
            value < -_BOUNDARY_TIME_EPSILON_S
            or value > self.duration_s + _BOUNDARY_TIME_EPSILON_S
        ):
            raise ValueError(f"time_s={value} must be within [0, {self.duration_s}]")
        return min(max(value, 0.0), self.duration_s)

    def position_at(self, time_s: float) -> tuple[float, ...]:
        """Return the six joint positions at ``time_s``."""

        resolved = self._resolve_time(time_s)
        return tuple(
            _polynomial_position(coefficients, resolved)
            for coefficients in self.coefficients
        )

    def velocity_at(self, time_s: float) -> tuple[float, ...]:
        """Return the six analytic joint velocities at ``time_s``."""

        resolved = self._resolve_time(time_s)
        return tuple(
            _polynomial_velocity(coefficients, resolved)
            for coefficients in self.coefficients
        )

    def acceleration_at(self, time_s: float) -> tuple[float, ...]:
        """Return the six analytic joint accelerations at ``time_s``."""

        resolved = self._resolve_time(time_s)
        return tuple(
            _polynomial_acceleration(coefficients, resolved)
            for coefficients in self.coefficients
        )

    def jerk_at(self, time_s: float) -> tuple[float, ...]:
        """Return the six analytic joint jerks at ``time_s``."""

        resolved = self._resolve_time(time_s)
        return tuple(
            _polynomial_jerk(coefficients, resolved)
            for coefficients in self.coefficients
        )

    def sample(self, samples: int | None = None) -> tuple[TrajectorySample, ...]:
        """Return evenly spaced samples including both endpoints."""

        return sample_trajectory(self, samples)

    def to_dict(self) -> dict[str, object]:
        """Return a JSON-serializable snapshot of the trajectory."""

        return {
            "duration_s": self.duration_s,
            "requested_duration_s": self.requested_duration_s,
            "duration_scaled": self.duration_scaled,
            "q_start": list(self.config.q_start),
            "q_target": list(self.config.q_target),
            "terminal_velocity_rad_s": list(self.terminal_velocity_rad_s),
            "coefficients": [list(row) for row in self.coefficients],
            "peak_position_rad": list(self.peak_position_rad),
            "peak_velocity_rad_s": list(self.peak_velocity_rad_s),
            "peak_acceleration_rad_s2": list(self.peak_acceleration_rad_s2),
            "peak_jerk_rad_s3": list(self.peak_jerk_rad_s3),
            "target_position_base_m": (
                None
                if self.target_position_base_m is None
                else list(self.target_position_base_m)
            ),
            "target_rotation_so3": (
                None
                if self.target_rotation_so3 is None
                else [list(row) for row in self.target_rotation_so3]
            ),
            "terminal_twist": (
                None if self.terminal_twist is None else list(self.terminal_twist)
            ),
            "terminal_twist_residual": (
                None
                if self.terminal_twist_residual is None
                else list(self.terminal_twist_residual)
            ),
            "jacobian_damping_used": self.jacobian_damping_used,
            "ik_iterations": self.ik_iterations,
            "ik_position_error_m": self.ik_position_error_m,
            "ik_orientation_error_rad": self.ik_orientation_error_rad,
            "reachability_reason": (
                None
                if self.reachability_reason is None
                else self.reachability_reason.value
            ),
            "config": self.config.to_dict(),
        }


# ---------------------------------------------------------------------------
# Jacobian pseudoinverse and terminal velocity mapping
# ---------------------------------------------------------------------------


def _resolve_damping(
    jacobian: np.ndarray, damping: float, singular_value_threshold: float
) -> float:
    """Return the damping actually applied to ``jacobian``."""

    applied = _as_float(damping, "damping")
    if applied < 0.0:
        raise ValueError("damping must be >= 0")
    threshold = _as_float(singular_value_threshold, "singular_value_threshold")
    if threshold < 0.0:
        raise ValueError("singular_value_threshold must be >= 0")
    if applied > 0.0:
        return applied
    singular_values = np.linalg.svd(jacobian, compute_uv=False)
    if float(singular_values[-1]) < threshold:
        return max(threshold, 1e-3)
    return 0.0


def _pseudoinverse(jacobian: np.ndarray, applied_damping: float) -> np.ndarray:
    """Return the Moore-Penrose or damped pseudoinverse of ``jacobian``."""

    if applied_damping == 0.0:
        return np.linalg.pinv(jacobian)
    normal = jacobian @ jacobian.T + (applied_damping * applied_damping) * np.eye(6)
    inverse = np.linalg.solve(normal, np.eye(6))
    return jacobian.T @ inverse


def _map_twist(
    jacobian: np.ndarray,
    twist: np.ndarray,
    damping: float,
    singular_value_threshold: float,
) -> tuple[np.ndarray, float]:
    """Map a twist to joint rates and return ``(qdot, damping_used)``.

    For a full-rank square Jacobian the Moore-Penrose solution is the unique
    ``J^-1 v``, so a 6x6 solve replaces the explicit inverse on the hot path.
    """

    applied = _resolve_damping(jacobian, damping, singular_value_threshold)
    if applied == 0.0:
        try:
            return np.linalg.solve(jacobian, twist), 0.0
        except np.linalg.LinAlgError:
            applied = max(singular_value_threshold, 1e-3)
    return _pseudoinverse(jacobian, applied) @ twist, applied


def jacobian_pseudoinverse(
    joint_positions: Sequence[float] | np.ndarray,
    *,
    damping: float = 0.0,
    singular_value_threshold: float = JACOBIAN_SINGULAR_VALUE_THRESHOLD,
) -> np.ndarray:
    """Return the damped/Moore-Penrose pseudoinverse of the D16 Jacobian.

    ``damping=0`` gives the Moore-Penrose inverse for a well-conditioned
    Jacobian; a near-singular Jacobian or an explicit positive ``damping`` uses
    ``J^T (J J^T + lambda^2 I)^-1``.
    """

    joints = _as_joint_vector(joint_positions, "joint_positions")
    jacobian = geometric_jacobian(joints)
    applied = _resolve_damping(jacobian, damping, singular_value_threshold)
    return _pseudoinverse(jacobian, applied)


def map_terminal_velocity(
    joint_positions: Sequence[float] | np.ndarray,
    end_effector_twist: Sequence[float] | np.ndarray,
    *,
    damping: float = 0.0,
    singular_value_threshold: float = JACOBIAN_SINGULAR_VALUE_THRESHOLD,
) -> tuple[tuple[float, ...], float]:
    """Return ``(qdot_terminal, damping_used)`` for an end-effector twist.

    The roadmap twist is ``[v_b, 0, 0, 0, 0, 0]``; the returned joint velocity
    is ``J_pinv(q) @ v_EE`` with the Moore-Penrose inverse by default.
    """

    joints = _as_joint_vector(joint_positions, "joint_positions")
    twist = _as_joint_vector(end_effector_twist, "end_effector_twist")
    jacobian = geometric_jacobian(joints)
    solution, applied = _map_twist(
        jacobian,
        np.asarray(twist, dtype=np.float64),
        damping,
        singular_value_threshold,
    )
    return tuple(float(value) for value in solution), applied


# ---------------------------------------------------------------------------
# Planner
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class QuinticPlanner:
    """Interception planner: D17 gate -> D16 IK -> Jacobian -> quintic solve.

    The D17 gate runs geometrically by default (``verify_workspace_ik=False``)
    and the D16 ``solve_dls_ik`` call that follows is the single authoritative
    IK-feasibility check — the same solver D17 would invoke — which avoids
    paying for two identical IK queries inside the planning budget. Set
    ``verify_workspace_ik=True`` to also run the D17 IK stage (its solution then
    warm-starts the terminal solve).

    The default ``jacobian_damping=0.0`` uses the Moore-Penrose solution so the
    terminal twist is reproduced to machine precision; set a positive value to
    force the damped form at near-singular grasp poses.
    """

    envelope: WorkspaceEnvelope = DEFAULT_WORKSPACE
    ik_config: DLSConfig = _TERMINAL_IK_CONFIG
    ik_seed: tuple[float, ...] | None = None
    joint_position_limits: tuple[tuple[float, float], ...] = UR5_JOINT_LIMITS
    joint_velocity_limits: tuple[float, ...] = UR5_JOINT_VELOCITY_LIMITS
    joint_acceleration_limits: tuple[float, ...] = UR5_JOINT_ACCELERATION_LIMITS
    max_jerk_rad_s3: float = DEFAULT_MAX_JERK_RAD_S3
    max_duration_s: float = DEFAULT_MAX_DURATION_S
    default_duration_s: float = DEFAULT_PLANNING_DURATION_S
    auto_scale_duration: bool = True
    jacobian_damping: float = 0.0
    singular_value_threshold: float = JACOBIAN_SINGULAR_VALUE_THRESHOLD
    sample_count: int = DEFAULT_SAMPLE_COUNT
    default_target_rotation_so3: Mat3 = DEFAULT_TARGET_ROTATION_SO3
    verify_workspace_gate: bool = True
    verify_workspace_ik: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.envelope, WorkspaceEnvelope):
            raise ValueError("QuinticPlanner.envelope must be a WorkspaceEnvelope")
        if not isinstance(self.ik_config, DLSConfig):
            raise ValueError("QuinticPlanner.ik_config must be a DLSConfig")
        if self.ik_seed is not None:
            object.__setattr__(
                self, "ik_seed", _as_joint_vector(self.ik_seed, "ik_seed")
            )
        object.__setattr__(
            self,
            "joint_position_limits",
            _as_position_limits(self.joint_position_limits),
        )
        object.__setattr__(
            self,
            "joint_velocity_limits",
            _as_absolute_limits(self.joint_velocity_limits, "joint_velocity_limits"),
        )
        object.__setattr__(
            self,
            "joint_acceleration_limits",
            _as_absolute_limits(
                self.joint_acceleration_limits, "joint_acceleration_limits"
            ),
        )
        jerk = _as_float(self.max_jerk_rad_s3, "max_jerk_rad_s3")
        if jerk <= 0.0:
            raise ValueError("QuinticPlanner.max_jerk_rad_s3 must be > 0")
        object.__setattr__(self, "max_jerk_rad_s3", jerk)
        maximum = _as_float(self.max_duration_s, "max_duration_s")
        default = _as_float(self.default_duration_s, "default_duration_s")
        if maximum <= 0.0 or default <= 0.0:
            raise ValueError("QuinticPlanner durations must be > 0")
        if default > maximum:
            raise ValueError(
                "QuinticPlanner.default_duration_s must be <= max_duration_s"
            )
        object.__setattr__(self, "max_duration_s", maximum)
        object.__setattr__(self, "default_duration_s", default)
        if not isinstance(self.auto_scale_duration, bool):
            raise ValueError("QuinticPlanner.auto_scale_duration must be a bool")
        damping = _as_float(self.jacobian_damping, "jacobian_damping")
        if damping < 0.0:
            raise ValueError("QuinticPlanner.jacobian_damping must be >= 0")
        object.__setattr__(self, "jacobian_damping", damping)
        threshold = _as_float(self.singular_value_threshold, "singular_value_threshold")
        if threshold < 0.0:
            raise ValueError("QuinticPlanner.singular_value_threshold must be >= 0")
        object.__setattr__(self, "singular_value_threshold", threshold)
        object.__setattr__(
            self, "sample_count", _as_sample_count(self.sample_count, "sample_count")
        )
        object.__setattr__(
            self,
            "default_target_rotation_so3",
            _as_rotation_so3(self.default_target_rotation_so3),
        )
        if not isinstance(self.verify_workspace_gate, bool):
            raise ValueError("QuinticPlanner.verify_workspace_gate must be a bool")
        if not isinstance(self.verify_workspace_ik, bool):
            raise ValueError("QuinticPlanner.verify_workspace_ik must be a bool")

    # -- planning ---------------------------------------------------------

    def plan(
        self,
        q_start: Sequence[float] | np.ndarray,
        target: MovingTargetState | Sequence[float] | np.ndarray,
        *,
        duration_s: float | None = None,
        belt_velocity_mps: float | None = None,
        target_rotation_so3: Sequence[float] | np.ndarray | None = None,
        auto_scale_duration: bool | None = None,
    ) -> QuinticTrajectory:
        """Plan a Jacobian-mapped quintic interception trajectory.

        ``target`` is a D18 :class:`MovingTargetState` (world pose, grasp
        orientation and belt speed) or a bare world position (which then needs
        ``belt_velocity_mps``). The D17 envelope gates the pose, the D16 solver
        refines the terminal joints, the Jacobian maps the belt twist onto joint
        velocities, and the quintic solve enforces every bound.
        """

        q0 = _as_joint_vector(q_start, "q_start")
        _check_position_values(q0, self.joint_position_limits, "q_start")

        if isinstance(target, MovingTargetState):
            world_position = target.position_m
            rotation_input = (
                target.rotation_so3
                if target_rotation_so3 is None
                else target_rotation_so3
            )
            speed = (
                target.belt_velocity_mps
                if belt_velocity_mps is None
                else _as_belt_speed(belt_velocity_mps)
            )
        else:
            world_position = _as_point3(target, "target")
            rotation_input = (
                self.default_target_rotation_so3
                if target_rotation_so3 is None
                else target_rotation_so3
            )
            if belt_velocity_mps is None:
                raise ValueError(
                    "belt_velocity_mps is required when target is a world position"
                )
            speed = _as_belt_speed(belt_velocity_mps)
        rotation = _as_rotation_so3(rotation_input)

        requested = (
            self.default_duration_s
            if duration_s is None
            else _as_float(duration_s, "duration_s")
        )
        if requested <= 0.0:
            raise ValueError("duration_s must be > 0")
        if requested > self.max_duration_s:
            raise ValueError(
                f"duration_s must be <= max_duration_s ({self.max_duration_s})"
            )
        auto_scale = (
            self.auto_scale_duration
            if auto_scale_duration is None
            else auto_scale_duration
        )
        if not isinstance(auto_scale, bool):
            raise ValueError("auto_scale_duration must be a bool")

        gate = None
        if self.verify_workspace_gate:
            gate = self.envelope.evaluate(
                world_position,
                np.asarray(rotation, dtype=np.float64),
                verify_ik=self.verify_workspace_ik,
                q_init=self.ik_seed,
            )
            if not gate.reachable:
                detail = (
                    f"D17 envelope rejected the terminal pose: {gate.reason_code.value}"
                )
                if gate.blocking_obstacle:
                    detail = f"{detail} ({gate.blocking_obstacle})"
                raise QuinticPlanInfeasibleError(
                    QuinticInfeasibilityReport(
                        reason=QuinticInfeasibilityReason.TARGET_UNREACHABLE,
                        requested_duration_s=requested,
                        max_duration_s=self.max_duration_s,
                        detail=detail,
                    )
                )
        if gate is not None and gate.joint_positions is not None:
            seed: Sequence[float] | None = gate.joint_positions
        elif self.ik_seed is not None:
            seed = self.ik_seed
        else:
            seed = REACHABILITY_IK_SEED

        target_base = self.envelope.to_base_frame(world_position)
        solution = solve_dls_ik(
            target_base,
            np.asarray(rotation, dtype=np.float64),
            q_init=seed,
            config=self.ik_config,
        )
        if not solution.success:
            raise QuinticPlanInfeasibleError(
                QuinticInfeasibilityReport(
                    reason=QuinticInfeasibilityReason.IK_NOT_CONVERGED,
                    requested_duration_s=requested,
                    max_duration_s=self.max_duration_s,
                    detail=(
                        "the D16 terminal IK did not converge: "
                        f"position_error={solution.position_error_m:.6f} m, "
                        f"orientation_error={solution.orientation_error_rad:.6f} rad"
                    ),
                )
            )
        q_target = _as_joint_vector(solution.joint_positions, "q_target")
        if not _within_position_limits(q_target, self.joint_position_limits):
            raise QuinticPlanInfeasibleError(
                QuinticInfeasibilityReport(
                    reason=QuinticInfeasibilityReason.JOINT_POSITION_LIMIT,
                    requested_duration_s=requested,
                    max_duration_s=self.max_duration_s,
                    detail="the D16 terminal IK solution leaves the UR5 joint limits",
                )
            )

        twist = (speed, 0.0, 0.0, 0.0, 0.0, 0.0)
        jacobian = geometric_jacobian(q_target)
        twist_array = np.asarray(twist, dtype=np.float64)
        joint_velocity, damping_used = _map_twist(
            jacobian,
            twist_array,
            self.jacobian_damping,
            self.singular_value_threshold,
        )
        residual = jacobian @ joint_velocity - twist_array

        config = QuinticBoundaryConfig._trusted(
            q_start=q0,
            q_target=q_target,
            duration_s=requested,
            terminal_velocity_rad_s=tuple(float(value) for value in joint_velocity),
            joint_position_limits=self.joint_position_limits,
            joint_velocity_limits=self.joint_velocity_limits,
            joint_acceleration_limits=self.joint_acceleration_limits,
            max_jerk_rad_s3=self.max_jerk_rad_s3,
            auto_scale_duration=auto_scale,
            max_duration_s=self.max_duration_s,
        )
        trajectory = solve_quintic_trajectory(config)
        return trajectory._with_interception(
            target_position_base_m=(
                float(target_base[0]),
                float(target_base[1]),
                float(target_base[2]),
            ),
            target_rotation_so3=rotation,
            terminal_twist=twist,
            terminal_twist_residual=tuple(float(value) for value in residual),
            jacobian_damping_used=damping_used,
            ik_iterations=solution.iterations,
            ik_position_error_m=solution.position_error_m,
            ik_orientation_error_rad=solution.orientation_error_rad,
            reachability_reason=None if gate is None else gate.reason_code,
        )


# ---------------------------------------------------------------------------
# Sampling, viewer export, and the module-level planning entry point
# ---------------------------------------------------------------------------


def sample_trajectory(
    trajectory: QuinticTrajectory, samples: int | None = None
) -> tuple[TrajectorySample, ...]:
    """Return evenly spaced samples of ``trajectory`` including both endpoints.

    Each sample carries the joint positions, analytic derivatives, and the D16
    ``forward_kinematics`` Cartesian pose in the UR5 base frame ``{R1}``.
    """

    if not isinstance(trajectory, QuinticTrajectory):
        raise ValueError("trajectory must be a QuinticTrajectory")
    count = DEFAULT_SAMPLE_COUNT if samples is None else _as_sample_count(samples)
    duration = trajectory.duration_s
    records: list[TrajectorySample] = []
    for index in range(count):
        phase = index / float(count - 1)
        time_s = duration * phase
        positions = trajectory.position_at(time_s)
        position, rotation = forward_kinematics(positions)
        records.append(
            TrajectorySample(
                time_s=time_s,
                phase=phase,
                joint_positions=positions,
                joint_velocities=trajectory.velocity_at(time_s),
                joint_accelerations=trajectory.acceleration_at(time_s),
                joint_jerks=trajectory.jerk_at(time_s),
                end_effector_position_m=(
                    float(position[0]),
                    float(position[1]),
                    float(position[2]),
                ),
                end_effector_rotation_so3=_rotation_rows(rotation),
            )
        )
    return tuple(records)


def export_trajectory_for_viewer(
    trajectory: QuinticTrajectory, *, samples: int | None = None
) -> dict[str, object]:
    """Return Reza's JSON-safe D19 trajectory-viewer payload."""

    if not isinstance(trajectory, QuinticTrajectory):
        raise ValueError("trajectory must be a QuinticTrajectory")
    records = sample_trajectory(trajectory, samples)
    config = trajectory.config

    target: dict[str, object] | None = None
    if trajectory.target_position_base_m is not None:
        target = {
            "position_base_m": list(trajectory.target_position_base_m),
            "rotation_so3": (
                None
                if trajectory.target_rotation_so3 is None
                else [list(row) for row in trajectory.target_rotation_so3]
            ),
        }

    ik: dict[str, object] | None = None
    if trajectory.ik_position_error_m is not None:
        ik = {
            "iterations": trajectory.ik_iterations,
            "position_error_m": trajectory.ik_position_error_m,
            "orientation_error_rad": trajectory.ik_orientation_error_rad,
        }

    return {
        "schema_version": QUINTIC_SCHEMA_VERSION,
        "joint_names": list(JOINT_NAMES),
        "duration_s": trajectory.duration_s,
        "requested_duration_s": trajectory.requested_duration_s,
        "duration_scaled": trajectory.duration_scaled,
        "sample_count": len(records),
        "boundary": {
            "q_start": list(config.q_start),
            "q_target": list(config.q_target),
            "terminal_velocity_rad_s": list(config.terminal_velocity_rad_s),
            "joint_position_limits": [
                list(pair) for pair in config.joint_position_limits
            ],
            "joint_velocity_limits": list(config.joint_velocity_limits),
            "joint_acceleration_limits": list(config.joint_acceleration_limits),
            "max_jerk_rad_s3": config.max_jerk_rad_s3,
            "max_duration_s": config.max_duration_s,
        },
        "peaks": {
            "position_rad": list(trajectory.peak_position_rad),
            "velocity_rad_s": list(trajectory.peak_velocity_rad_s),
            "acceleration_rad_s2": list(trajectory.peak_acceleration_rad_s2),
            "jerk_rad_s3": list(trajectory.peak_jerk_rad_s3),
        },
        "terminal_twist": (
            None
            if trajectory.terminal_twist is None
            else list(trajectory.terminal_twist)
        ),
        "terminal_twist_residual": (
            None
            if trajectory.terminal_twist_residual is None
            else list(trajectory.terminal_twist_residual)
        ),
        "jacobian_damping_used": trajectory.jacobian_damping_used,
        "reachability_reason": (
            None
            if trajectory.reachability_reason is None
            else trajectory.reachability_reason.value
        ),
        "target": target,
        "ik": ik,
        "samples": [record.to_dict() for record in records],
    }


def plan_quintic_interception(
    q_start: Sequence[float] | np.ndarray,
    target: MovingTargetState | Sequence[float] | np.ndarray,
    *,
    duration_s: float | None = None,
    belt_velocity_mps: float | None = None,
    target_rotation_so3: Sequence[float] | np.ndarray | None = None,
    planner: QuinticPlanner | None = None,
) -> QuinticTrajectory:
    """Module-level form of :meth:`QuinticPlanner.plan`.

    ``target`` is a D18 :class:`MovingTargetState` or a world position paired
    with ``belt_velocity_mps``. Returns the Jacobian-mapped quintic trajectory.
    """

    resolved = DEFAULT_PLANNER if planner is None else planner
    if not isinstance(resolved, QuinticPlanner):
        raise ValueError("planner must be a QuinticPlanner")
    return resolved.plan(
        q_start,
        target,
        duration_s=duration_s,
        belt_velocity_mps=belt_velocity_mps,
        target_rotation_so3=target_rotation_so3,
    )


#: Documented planner used when no override is supplied.
DEFAULT_PLANNER: Final[QuinticPlanner] = QuinticPlanner()
