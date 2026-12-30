"""D20 - Dynamic interception of a moving belt target in headless PyBullet.

The controller closes the Week 4 loop:

1. the D18 :class:`~simulation.moving_frame.MovingFramePredictor` predicts the
   belt-transported target ``X_B(t) = X_0 + v_b (t - t0)`` (with analytic belt
   jitter compensation) and returns the reachable interception window; the
   window midpoint is the interception instant ``t*``;
2. the D17 :class:`~simulation.workspace.WorkspaceEnvelope` gates the grasp pose
   (``R = 0.85 m`` radial bound, base dead zone, belt clearance, keep-out
   volumes) and rejects out-of-reach or residue targets;
3. the D19 :class:`~simulation.quintic_planner.QuinticPlanner` solves the
   terminal configuration with the D16 ``solve_dls_ik`` and maps the belt twist
   ``v_EE(t*) = [v_b, 0, 0, 0, 0, 0]^T`` through the UR5 Jacobian onto the
   terminal joint velocity of a quintic spline ``q(t)``;
4. the spline is executed at ``240 Hz`` in headless PyBullet against a real box
   carried by the active conveyor (``mu_s = 0.5``, ``mu_k = 0.35``), the
   end-effector-to-grasp-point distance and the suction-pad contact points are
   measured every step, the D08 suction constraint is attached to the moving
   item, and the item is lifted, transferred and deposited in a sorting bin.

Every executed step produces one structured JSONL telemetry record. Valid but
impossible requests (target past ``x = 0.90 m``, outside the envelope, Stream 0
residue, late horizon, IK failure, infeasible quintic) return a structured
:class:`InterceptionPlan` rejection and never command the arm.

Public API (handoff for Reza's Gate 4 review and D41-D45 trials):

- :data:`DYNAMIC_INTERCEPTION_SCHEMA_VERSION`, :data:`PHYSICS_RATE_HZ`,
  :data:`TIME_STEP_S`, :data:`CONTACT_TOLERANCE_M`, :data:`MAX_INTERCEPT_X_M`,
  :data:`SUCTION_PAD_RADIUS_M`, :data:`SUCTION_PAD_HEIGHT_M`,
  :data:`LIFT_CLEARANCE_M`, :data:`TRANSFER_SETTLE_S`,
  :data:`DEFAULT_INTERCEPTION_CONFIG`
- :class:`InterceptionPhase`, :class:`InterceptionRejectionReason`,
  :class:`InterceptionConfig`, :class:`InterceptionPlan`,
  :class:`InterceptionTelemetryRecord`, :class:`InterceptionResult`,
  :class:`DynamicInterceptionController`
- :func:`make_predictor`, :func:`plan_dynamic_interception`,
  :func:`write_telemetry_jsonl`

The module writes JSONL telemetry and never creates or opens a database.
"""

from __future__ import annotations

import argparse
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from enum import Enum
import json
import math
from os import PathLike
from pathlib import Path
from typing import Final, TypeAlias, cast

import numpy as np
import pybullet as bullet

from .config import SimulationConfig
from .ik_dls import DEFAULT_IK_SEED, rotation_matrix_from_quaternion
from .integration import apply_belt_traction
from .moving_frame import (
    BELT_DISCHARGE_X_M,
    BELT_ENTRY_X_M,
    BELT_WIDTH_M,
    CONVEYOR_PICK_HEIGHT_M,
    InterceptionWindow,
    InterceptionWindowReason,
    MAX_BELT_SPEED_MPS,
    MIN_BELT_SPEED_MPS,
    MovingFramePredictor,
    MovingTargetState,
    NOMINAL_BELT_SPEED_MPS,
)
from .paths import data_path
from .quintic_planner import (
    DEFAULT_PLANNER,
    QuinticInfeasibilityReason,
    QuinticPlanInfeasibleError,
    QuinticPlanner,
    QuinticTrajectory,
)
from .sim_arm import UR5Arm
from .sim_pause import SimulationPauseController, wait_while_paused
from .workspace import (
    DEFAULT_TARGET_ROTATION_SO3,
    DEFAULT_WORKSPACE,
    WorkspaceEnvelope,
    is_target_reachable,
)
from .world import (
    Workcell,
    bin_transfer_height,
    create_workcell,
    sorting_bin_center,
)

__all__ = [
    "BELT_ENTRY_X_M",
    "BELT_WIDTH_M",
    "CONTACT_TOLERANCE_M",
    "DEFAULT_INTERCEPTION_CONFIG",
    "DYNAMIC_INTERCEPTION_SCHEMA_VERSION",
    "LIFT_CLEARANCE_M",
    "MAX_BELT_SPEED_MPS",
    "MAX_INTERCEPT_X_M",
    "MIN_BELT_SPEED_MPS",
    "NOMINAL_BELT_SPEED_MPS",
    "PHYSICS_RATE_HZ",
    "SUCTION_PAD_HEIGHT_M",
    "SUCTION_PAD_RADIUS_M",
    "TIME_STEP_S",
    "TRANSFER_SETTLE_S",
    "DynamicInterceptionController",
    "InterceptionConfig",
    "InterceptionPhase",
    "InterceptionPlan",
    "InterceptionRejectionReason",
    "InterceptionResult",
    "InterceptionTelemetryRecord",
    "make_predictor",
    "plan_dynamic_interception",
    "write_telemetry_jsonl",
]

# ---------------------------------------------------------------------------
# Roadmap constants
# ---------------------------------------------------------------------------

#: D20 telemetry/handoff schema version.
DYNAMIC_INTERCEPTION_SCHEMA_VERSION: Final[str] = "d20.1"

#: Roadmap physics rate and the matching integration step.
PHYSICS_RATE_HZ: Final[float] = 240.0
TIME_STEP_S: Final[float] = 1.0 / PHYSICS_RATE_HZ

#: End-effector-to-grasp-point acceptance radius for a touch.
CONTACT_TOLERANCE_M: Final[float] = 0.03

#: Suction can bridge at most this gap when it attaches.
_ATTACH_DISTANCE_M: Final[float] = 0.015

#: Never chase a target past the belt discharge boundary.
MAX_INTERCEPT_X_M: Final[float] = BELT_DISCHARGE_X_M

#: Cylindrical suction pad attached to ``tool0`` (collision evidence).
SUCTION_PAD_RADIUS_M: Final[float] = 0.018
SUCTION_PAD_HEIGHT_M: Final[float] = 0.010

#: Grasp point offset above the predicted capture height: item half height
#: ``0.04 m`` plus ``4 mm`` of pad penetration (``1 mm`` past the box top).
GRASP_SURFACE_OFFSET_M: Final[float] = 0.044

#: Lift clearance and deposit settle time.
LIFT_CLEARANCE_M: Final[float] = 0.12
#: Lateral transfer height above the bin rim so the held box clears the walls.
TRANSFER_CLEARANCE_M: Final[float] = 0.12
TRANSFER_SETTLE_S: Final[float] = 0.35

#: Belt is considered stalled below this commanded speed.
BELT_STALL_EPSILON_MPS: Final[float] = 1e-3

#: Tracking gains for the 240 Hz spline follower.
TRACKING_POSITION_GAIN: Final[float] = 0.4
TRACKING_VELOCITY_GAIN: Final[float] = 1.0
TRACKING_MAX_VELOCITY_RAD_S: Final[float] = 6.0

#: Post-horizon grace window used to latch contact before declaring a miss.
CONTACT_GRACE_S: Final[float] = 0.25

#: Default lift/transfer durations.
LIFT_DURATION_S: Final[float] = 0.45
TRANSFER_DURATION_S: Final[float] = 1.2

#: Default telemetry destination for CLI trials.
DEFAULT_TELEMETRY_PATH: Final[Path] = data_path(
    "runs", "d20_interception", "d20_dynamic_interception.jsonl"
)

_GEOMETRY_EPSILON: Final[float] = 1e-9

#: Accepted W-5 SO(3) rotation inputs: fixed 3x3 tuples, nested/sequence rows,
#: scalar-first quaternions and NumPy 3x3 arrays (matching ``_as_rotation_so3``).
RotationSO3Input: TypeAlias = (
    tuple[
        tuple[float, float, float],
        tuple[float, float, float],
        tuple[float, float, float],
    ]
    | Sequence[Sequence[float]]
    | Sequence[float]
    | np.ndarray
    | None
)


# ---------------------------------------------------------------------------
# Input validation
# ---------------------------------------------------------------------------


def _as_float(value: object, name: str) -> float:
    """Return ``value`` as a finite float, else raise ``ValueError``."""

    if isinstance(value, bool):
        raise ValueError(f"{name} must be a finite number")
    try:
        number = float(cast(float, value))
    except (TypeError, ValueError) as error:
        raise ValueError(f"{name} must be a finite number") from error
    if not math.isfinite(number):
        raise ValueError(f"{name} must be a finite number")
    return number


def _as_bool(value: object, name: str) -> bool:
    """Return ``value`` when it is a real bool, else raise ``ValueError``."""

    if not isinstance(value, bool):
        raise ValueError(f"{name} must be a bool")
    return value


def _as_point3(value: object, name: str) -> tuple[float, float, float]:
    """Validate a length-3 finite vector and return it as floats."""

    try:
        items = tuple(cast(Iterable[object], value))
    except TypeError as error:
        raise ValueError(f"{name} must be a 3-element sequence") from error
    if len(items) != 3:
        raise ValueError(f"{name} must contain exactly 3 values")
    return (_as_float(items[0], name), _as_float(items[1], name), _as_float(items[2], name))


def _as_rotation_so3(
    value: object, name: str = "target_rotation_so3"
) -> tuple[tuple[float, float, float], ...]:
    """Validate a 3x3 SO(3) matrix or a scalar-first quaternion.

    Returns the rotation as nested tuples so the value is hashable and
    JSON-serializable when a frozen D20 record carries it.
    """

    try:
        array = np.asarray(value, dtype=np.float64)
    except (TypeError, ValueError) as error:
        raise ValueError(
            f"{name} must be a 3x3 matrix or a 4-element quaternion"
        ) from error
    if array.shape == (4,):
        array = rotation_matrix_from_quaternion(array)
    elif array.shape != (3, 3):
        raise ValueError(f"{name} must be a 3x3 matrix or a 4-element quaternion")
    if not bool(np.all(np.isfinite(array))):
        raise ValueError(f"{name} must contain only finite values")
    if not bool(np.allclose(array @ array.T, np.eye(3), atol=1e-6)):
        raise ValueError(f"{name} must be an orthonormal rotation matrix")
    determinant = float(np.linalg.det(array))
    if determinant <= 0.0 or abs(determinant - 1.0) > 1e-6:
        raise ValueError(f"{name} must have determinant +1")
    rows = array.tolist()
    return (
        (float(rows[0][0]), float(rows[0][1]), float(rows[0][2])),
        (float(rows[1][0]), float(rows[1][1]), float(rows[1][2])),
        (float(rows[2][0]), float(rows[2][1]), float(rows[2][2])),
    )


def _as_belt_speed(value: object, name: str = "belt_velocity_mps") -> float:
    """Validate a belt speed inside the roadmap ``[0.1, 0.5] m/s`` band."""

    speed = _as_float(value, name)
    if speed < MIN_BELT_SPEED_MPS or speed > MAX_BELT_SPEED_MPS:
        raise ValueError(
            f"{name} must be within [{MIN_BELT_SPEED_MPS}, {MAX_BELT_SPEED_MPS}] m/s"
        )
    return speed


def _as_joint_vector(value: object, name: str = "q_start") -> tuple[float, ...]:
    """Validate a length-6 finite joint vector."""

    try:
        items = tuple(cast(Iterable[object], value))
    except TypeError as error:
        raise ValueError(f"{name} must be a 6-element sequence") from error
    if len(items) != 6:
        raise ValueError(f"{name} must contain exactly 6 values")
    return tuple(_as_float(item, name) for item in items)


def _as_int(value: object, name: str, *, minimum: int, maximum: int) -> int:
    """Validate an integer inside ``[minimum, maximum]``."""

    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer")
    if value < minimum or value > maximum:
        raise ValueError(f"{name} must be within [{minimum}, {maximum}]")
    return value


# ---------------------------------------------------------------------------
# Outcome enums
# ---------------------------------------------------------------------------


class InterceptionPhase(str, Enum):
    """Closed-loop interception phases (string values for JSONL telemetry)."""

    IDLE = "IDLE"
    SETTLING = "SETTLING"
    CAPTURED = "CAPTURED"
    TRACKING = "TRACKING"
    CONTACT = "CONTACT"
    GRASPED = "GRASPED"
    TRANSFERRED = "TRANSFERRED"
    DEPOSITED = "DEPOSITED"
    REJECTED = "REJECTED"
    MISSED = "MISSED"
    FAILED = "FAILED"


class InterceptionRejectionReason(str, Enum):
    """Structured D20 rejection/outcome reason codes."""

    TARGET_BEYOND_DISCHARGE = "TARGET_BEYOND_DISCHARGE"
    TARGET_UNREACHABLE = "TARGET_UNREACHABLE"
    RESIDUE_BYPASS = "RESIDUE_BYPASS"
    LATE_HORIZON = "LATE_HORIZON"
    IK_NOT_CONVERGED = "IK_NOT_CONVERGED"
    PLAN_INFEASIBLE = "PLAN_INFEASIBLE"
    MISSED_CONTACT = "MISSED_CONTACT"
    GRASP_FAILED = "GRASP_FAILED"
    BELT_STALLED = "BELT_STALLED"


_WINDOW_REASON_MAP: Final[dict[InterceptionWindowReason, InterceptionRejectionReason]] = {
    InterceptionWindowReason.BELT_EXIT_BOUNDARY: (
        InterceptionRejectionReason.TARGET_BEYOND_DISCHARGE
    ),
    InterceptionWindowReason.OUTSIDE_WORKSPACE_ENVELOPE: (
        InterceptionRejectionReason.TARGET_UNREACHABLE
    ),
    InterceptionWindowReason.OUTSIDE_TIME_WINDOW: (
        InterceptionRejectionReason.LATE_HORIZON
    ),
    InterceptionWindowReason.IK_NOT_CONVERGED: (
        InterceptionRejectionReason.IK_NOT_CONVERGED
    ),
}


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class InterceptionConfig:
    """Frozen D20 interception configuration.

    ``capture_x_m`` is the belt coordinate where the item is spawned for the
    trial; ``capture_height_m`` is the D18 prediction height (item centre). The
    grasp point adds :data:`GRASP_SURFACE_OFFSET_M` so the suction pad lands on
    the box top surface. ``belt_jitter_amplitude_mps`` must keep the whole
    profile inside the roadmap ``[0.1, 0.5] m/s`` band.
    """

    belt_velocity_mps: float = NOMINAL_BELT_SPEED_MPS
    belt_jitter_amplitude_mps: float = 0.0
    belt_jitter_frequency_hz: float = 0.0
    belt_jitter_phase_rad: float = 0.0
    contact_tolerance_m: float = CONTACT_TOLERANCE_M
    capture_x_m: float = -0.30
    capture_y_m: float = 0.0
    capture_height_m: float = CONVEYOR_PICK_HEIGHT_M
    item_stream_id: int = 1
    t_max_s: float = 6.5
    settle_s: float = 0.5
    target_bin: int = 1
    telemetry_path: Path | None = None
    gui: bool = False
    seed: int = 0

    def __post_init__(self) -> None:
        speed = _as_belt_speed(self.belt_velocity_mps)
        amplitude = _as_float(self.belt_jitter_amplitude_mps, "belt_jitter_amplitude_mps")
        frequency = _as_float(self.belt_jitter_frequency_hz, "belt_jitter_frequency_hz")
        phase = _as_float(self.belt_jitter_phase_rad, "belt_jitter_phase_rad")
        if amplitude < 0.0:
            raise ValueError("belt_jitter_amplitude_mps must be >= 0")
        if frequency < 0.0:
            raise ValueError("belt_jitter_frequency_hz must be >= 0")
        if amplitude > 0.0 and frequency <= 0.0:
            raise ValueError("belt_jitter_amplitude_mps requires belt_jitter_frequency_hz > 0")
        if (
            speed - amplitude < MIN_BELT_SPEED_MPS - _GEOMETRY_EPSILON
            or speed + amplitude > MAX_BELT_SPEED_MPS + _GEOMETRY_EPSILON
        ):
            raise ValueError(
                "belt_velocity_mps +/- belt_jitter_amplitude_mps must stay inside "
                f"[{MIN_BELT_SPEED_MPS}, {MAX_BELT_SPEED_MPS}] m/s"
            )
        tolerance = _as_float(self.contact_tolerance_m, "contact_tolerance_m")
        if tolerance <= 0.0:
            raise ValueError("contact_tolerance_m must be > 0")
        capture_x = _as_float(self.capture_x_m, "capture_x_m")
        capture_y = _as_float(self.capture_y_m, "capture_y_m")
        capture_z = _as_float(self.capture_height_m, "capture_height_m")
        if not BELT_ENTRY_X_M <= capture_x <= BELT_DISCHARGE_X_M:
            raise ValueError("capture_x_m must lie on the conveyor belt")
        if abs(capture_y) > BELT_WIDTH_M / 2.0:
            raise ValueError("capture_y_m must lie inside the belt width")
        if capture_z <= 0.0:
            raise ValueError("capture_height_m must be > 0")
        horizon = _as_float(self.t_max_s, "t_max_s")
        if horizon <= 0.0:
            raise ValueError("t_max_s must be > 0")
        settle = _as_float(self.settle_s, "settle_s")
        if settle < 0.0:
            raise ValueError("settle_s must be >= 0")
        telemetry_source: object = self.telemetry_path
        telemetry: Path | None
        if telemetry_source is None:
            telemetry = None
        elif isinstance(telemetry_source, Path):
            telemetry = telemetry_source
        elif isinstance(telemetry_source, str):
            telemetry = Path(telemetry_source)
        else:
            telemetry = Path(cast(PathLike[str], telemetry_source))
        seed_source: object = self.seed
        if isinstance(seed_source, bool) or not isinstance(seed_source, int):
            raise ValueError("seed must be an integer")
        seed = int(seed_source)

        object.__setattr__(self, "belt_velocity_mps", speed)
        object.__setattr__(self, "belt_jitter_amplitude_mps", amplitude)
        object.__setattr__(self, "belt_jitter_frequency_hz", frequency)
        object.__setattr__(self, "belt_jitter_phase_rad", phase)
        object.__setattr__(self, "contact_tolerance_m", tolerance)
        object.__setattr__(self, "capture_x_m", capture_x)
        object.__setattr__(self, "capture_y_m", capture_y)
        object.__setattr__(self, "capture_height_m", capture_z)
        object.__setattr__(
            self,
            "item_stream_id",
            _as_int(self.item_stream_id, "item_stream_id", minimum=0, maximum=4),
        )
        object.__setattr__(self, "t_max_s", horizon)
        object.__setattr__(self, "settle_s", settle)
        object.__setattr__(
            self, "target_bin", _as_int(self.target_bin, "target_bin", minimum=1, maximum=4)
        )
        object.__setattr__(self, "telemetry_path", telemetry)
        object.__setattr__(self, "gui", _as_bool(self.gui, "gui"))
        object.__setattr__(self, "seed", int(seed))

    def to_dict(self) -> dict[str, object]:
        """Return a JSON-serializable snapshot of the configuration."""

        return {
            "belt_velocity_mps": self.belt_velocity_mps,
            "belt_jitter_amplitude_mps": self.belt_jitter_amplitude_mps,
            "belt_jitter_frequency_hz": self.belt_jitter_frequency_hz,
            "belt_jitter_phase_rad": self.belt_jitter_phase_rad,
            "contact_tolerance_m": self.contact_tolerance_m,
            "capture_x_m": self.capture_x_m,
            "capture_y_m": self.capture_y_m,
            "capture_height_m": self.capture_height_m,
            "item_stream_id": self.item_stream_id,
            "t_max_s": self.t_max_s,
            "settle_s": self.settle_s,
            "target_bin": self.target_bin,
            "telemetry_path": None if self.telemetry_path is None else str(self.telemetry_path),
            "gui": self.gui,
            "seed": self.seed,
        }


#: Documented controller configuration used by the CLI and the tests.
DEFAULT_INTERCEPTION_CONFIG: Final[InterceptionConfig] = InterceptionConfig()


# ---------------------------------------------------------------------------
# Plan and telemetry records
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class InterceptionPlan:
    """Frozen interception plan (feasible segment or structured rejection).

    ``window`` is always the D18 record that was evaluated. A feasible plan
    carries the D19 trajectory, the intercept instant ``t*``, the predicted item
    pose and the grasp point, plus the Jacobian-mapped terminal twist and its
    residual. A rejected plan carries ``reason_code``, ``detail`` and the
    underlying D17/D18 ``rejection_reason`` string.
    """

    feasible: bool
    reason_code: InterceptionRejectionReason | None
    detail: str
    window: InterceptionWindow
    trajectory: QuinticTrajectory | None = None
    q_start: tuple[float, ...] = ()
    intercept_time_s: float = 0.0
    intercept_belt_speed_mps: float = NOMINAL_BELT_SPEED_MPS
    intercept_position_world: tuple[float, float, float] = (0.0, 0.0, 0.0)
    grasp_position_world: tuple[float, float, float] = (0.0, 0.0, 0.0)
    terminal_twist: tuple[float, ...] | None = None
    terminal_twist_residual: tuple[float, ...] | None = None
    rejection_reason: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.feasible, bool):
            raise ValueError("InterceptionPlan.feasible must be a bool")
        if not isinstance(self.window, InterceptionWindow):
            raise ValueError("InterceptionPlan.window must be an InterceptionWindow")
        if not isinstance(self.detail, str):
            raise ValueError("InterceptionPlan.detail must be a string")
        if self.reason_code is not None and not isinstance(
            self.reason_code, InterceptionRejectionReason
        ):
            raise ValueError("InterceptionPlan.reason_code must be a rejection reason")
        if self.q_start:
            object.__setattr__(self, "q_start", _as_joint_vector(self.q_start))
        object.__setattr__(
            self, "intercept_time_s", _as_float(self.intercept_time_s, "intercept_time_s")
        )
        if self.intercept_time_s < 0.0:
            raise ValueError("InterceptionPlan.intercept_time_s must be >= 0")
        object.__setattr__(
            self,
            "intercept_belt_speed_mps",
            _as_belt_speed(self.intercept_belt_speed_mps),
        )
        object.__setattr__(
            self,
            "intercept_position_world",
            _as_point3(self.intercept_position_world, "intercept_position_world"),
        )
        object.__setattr__(
            self,
            "grasp_position_world",
            _as_point3(self.grasp_position_world, "grasp_position_world"),
        )
        if self.terminal_twist is not None:
            twist = tuple(_as_float(value, "terminal_twist") for value in self.terminal_twist)
            if len(twist) != 6:
                raise ValueError("InterceptionPlan.terminal_twist must contain 6 values")
            object.__setattr__(self, "terminal_twist", twist)
        if self.terminal_twist_residual is not None:
            residual = tuple(
                _as_float(value, "terminal_twist_residual")
                for value in self.terminal_twist_residual
            )
            if len(residual) != 6:
                raise ValueError(
                    "InterceptionPlan.terminal_twist_residual must contain 6 values"
                )
            object.__setattr__(self, "terminal_twist_residual", residual)
        if self.feasible:
            if self.trajectory is None:
                raise ValueError("a feasible plan requires a D19 trajectory")
            if self.reason_code is not None:
                raise ValueError("a feasible plan must not carry a rejection reason")
        elif self.reason_code is None:
            raise ValueError("a rejected plan requires a reason_code")

    def to_dict(self) -> dict[str, object]:
        """Return a JSON-serializable snapshot of the plan."""

        trajectory: dict[str, object] | None = None
        if self.trajectory is not None:
            trajectory = {
                "duration_s": self.trajectory.duration_s,
                "requested_duration_s": self.trajectory.requested_duration_s,
                "duration_scaled": self.trajectory.duration_scaled,
                "terminal_velocity_rad_s": list(self.trajectory.terminal_velocity_rad_s),
                "target_position_base_m": (
                    None
                    if self.trajectory.target_position_base_m is None
                    else list(self.trajectory.target_position_base_m)
                ),
                "ik_iterations": self.trajectory.ik_iterations,
                "ik_position_error_m": self.trajectory.ik_position_error_m,
                "ik_orientation_error_rad": self.trajectory.ik_orientation_error_rad,
                "peak_jerk_rad_s3": list(self.trajectory.peak_jerk_rad_s3),
            }
        return {
            "schema_version": DYNAMIC_INTERCEPTION_SCHEMA_VERSION,
            "feasible": self.feasible,
            "reason_code": None if self.reason_code is None else self.reason_code.value,
            "detail": self.detail,
            "intercept_time_s": self.intercept_time_s,
            "intercept_belt_speed_mps": self.intercept_belt_speed_mps,
            "intercept_position_world": list(self.intercept_position_world),
            "grasp_position_world": list(self.grasp_position_world),
            "q_start": list(self.q_start),
            "terminal_twist": (
                None if self.terminal_twist is None else list(self.terminal_twist)
            ),
            "terminal_twist_residual": (
                None
                if self.terminal_twist_residual is None
                else list(self.terminal_twist_residual)
            ),
            "rejection_reason": self.rejection_reason,
            "window": self.window.to_dict(),
            "trajectory": trajectory,
        }


@dataclass(frozen=True)
class InterceptionTelemetryRecord:
    """One 240 Hz control-step telemetry record (one JSONL line)."""

    step: int
    time_s: float
    phase: InterceptionPhase
    belt_command_mps: float
    item_position_m: tuple[float, float, float]
    item_velocity_mps: tuple[float, float, float]
    end_effector_position_m: tuple[float, float, float]
    target_position_m: tuple[float, float, float]
    distance_m: float
    contact: bool
    attached: bool
    pad_contact_points: int = 0

    def __post_init__(self) -> None:
        step = self.step
        if isinstance(step, bool) or not isinstance(step, int) or step < 0:
            raise ValueError("step must be an integer >= 0")
        object.__setattr__(self, "time_s", _as_float(self.time_s, "time_s"))
        if self.time_s < 0.0:
            raise ValueError("time_s must be >= 0")
        if not isinstance(self.phase, InterceptionPhase):
            raise ValueError("phase must be an InterceptionPhase")
        object.__setattr__(
            self, "belt_command_mps", _as_belt_speed(self.belt_command_mps)
        )
        object.__setattr__(
            self, "item_position_m", _as_point3(self.item_position_m, "item_position_m")
        )
        object.__setattr__(
            self,
            "item_velocity_mps",
            _as_point3(self.item_velocity_mps, "item_velocity_mps"),
        )
        object.__setattr__(
            self,
            "end_effector_position_m",
            _as_point3(self.end_effector_position_m, "end_effector_position_m"),
        )
        object.__setattr__(
            self,
            "target_position_m",
            _as_point3(self.target_position_m, "target_position_m"),
        )
        distance = _as_float(self.distance_m, "distance_m")
        if distance < 0.0:
            raise ValueError("distance_m must be >= 0")
        object.__setattr__(self, "distance_m", distance)
        object.__setattr__(self, "contact", _as_bool(self.contact, "contact"))
        object.__setattr__(self, "attached", _as_bool(self.attached, "attached"))
        points = self.pad_contact_points
        if isinstance(points, bool) or not isinstance(points, int) or points < 0:
            raise ValueError("pad_contact_points must be an integer >= 0")
        object.__setattr__(self, "pad_contact_points", points)

    def to_dict(self) -> dict[str, object]:
        """Return the JSONL-ready record."""

        return {
            "step": self.step,
            "time_s": self.time_s,
            "phase": self.phase.value,
            "belt_command_mps": self.belt_command_mps,
            "item_position_m": list(self.item_position_m),
            "item_velocity_mps": list(self.item_velocity_mps),
            "end_effector_position_m": list(self.end_effector_position_m),
            "target_position_m": list(self.target_position_m),
            "distance_m": self.distance_m,
            "contact": self.contact,
            "attached": self.attached,
            "pad_contact_points": self.pad_contact_points,
        }


@dataclass(frozen=True)
class InterceptionResult:
    """Frozen outcome of one interception trial (telemetry lives in JSONL)."""

    success: bool
    phase: InterceptionPhase
    reason_code: InterceptionRejectionReason | None
    detail: str
    plan: InterceptionPlan
    telemetry: tuple[InterceptionTelemetryRecord, ...] = ()
    telemetry_path: Path | None = None
    min_distance_m: float | None = None
    contact_time_s: float | None = None
    contact_x_m: float | None = None
    pad_contact_points: int = 0
    arm_contact_points: int = 0
    grasp_acquired: bool = False
    deposited: bool = False
    target_bin: int = 0
    belt_command_min_mps: float | None = None
    belt_command_max_mps: float | None = None
    steps: int = 0

    def __post_init__(self) -> None:
        if not isinstance(self.success, bool):
            raise ValueError("InterceptionResult.success must be a bool")
        if not isinstance(self.phase, InterceptionPhase):
            raise ValueError("InterceptionResult.phase must be an InterceptionPhase")
        if self.reason_code is not None and not isinstance(
            self.reason_code, InterceptionRejectionReason
        ):
            raise ValueError("InterceptionResult.reason_code must be a rejection reason")
        if not isinstance(self.plan, InterceptionPlan):
            raise ValueError("InterceptionResult.plan must be an InterceptionPlan")
        if self.telemetry_path is not None and not isinstance(self.telemetry_path, Path):
            object.__setattr__(self, "telemetry_path", Path(self.telemetry_path))
        for name in ("min_distance_m", "contact_time_s", "contact_x_m"):
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(self, name, _as_float(value, name))
        for name in ("belt_command_min_mps", "belt_command_max_mps"):
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(self, name, _as_belt_speed(value, name))
        for name in ("pad_contact_points", "arm_contact_points", "steps"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be an integer >= 0")
        if not isinstance(self.grasp_acquired, bool) or not isinstance(self.deposited, bool):
            raise ValueError("grasp_acquired and deposited must be bools")

    def to_dict(self) -> dict[str, object]:
        """Return a JSON-serializable trial summary (telemetry is summarized)."""

        return {
            "schema_version": DYNAMIC_INTERCEPTION_SCHEMA_VERSION,
            "success": self.success,
            "phase": self.phase.value,
            "reason_code": None if self.reason_code is None else self.reason_code.value,
            "detail": self.detail,
            "min_distance_m": self.min_distance_m,
            "contact_time_s": self.contact_time_s,
            "contact_x_m": self.contact_x_m,
            "pad_contact_points": self.pad_contact_points,
            "arm_contact_points": self.arm_contact_points,
            "grasp_acquired": self.grasp_acquired,
            "deposited": self.deposited,
            "target_bin": self.target_bin,
            "belt_command_min_mps": self.belt_command_min_mps,
            "belt_command_max_mps": self.belt_command_max_mps,
            "steps": self.steps,
            "telemetry_count": len(self.telemetry),
            "telemetry_path": None if self.telemetry_path is None else str(self.telemetry_path),
            "plan": self.plan.to_dict(),
        }


# ---------------------------------------------------------------------------
# Planning helpers
# ---------------------------------------------------------------------------


def make_predictor(
    config: InterceptionConfig,
    *,
    initial_position_m: tuple[float, float, float] | None = None,
) -> MovingFramePredictor:
    """Build the D18 predictor described by ``config``.

    ``initial_position_m`` defaults to the configured capture pose. The predictor
    carries the nominal belt speed, the optional jitter profile and the D20
    prediction horizon, so callers never duplicate the profile wiring.
    """

    if not isinstance(config, InterceptionConfig):
        raise ValueError("config must be an InterceptionConfig")
    position = (
        (config.capture_x_m, config.capture_y_m, config.capture_height_m)
        if initial_position_m is None
        else _as_point3(initial_position_m, "initial_position_m")
    )
    return MovingFramePredictor(
        initial_position_m=position,
        nominal_velocity_mps=config.belt_velocity_mps,
        jitter_amplitude_m_s=config.belt_jitter_amplitude_mps,
        jitter_frequency_hz=config.belt_jitter_frequency_hz,
        jitter_phase_rad=config.belt_jitter_phase_rad,
        horizon_s=config.t_max_s,
    )


def _rejected_plan(
    window: InterceptionWindow,
    reason: InterceptionRejectionReason,
    detail: str,
    *,
    reason_code: str | None = None,
    intercept_time_s: float = 0.0,
) -> InterceptionPlan:
    """Return a structured rejection plan."""

    return InterceptionPlan(
        feasible=False,
        reason_code=reason,
        detail=detail,
        window=window,
        intercept_time_s=intercept_time_s,
        rejection_reason=reason_code,
    )


def _predicted_grasp_point(
    predictor: MovingFramePredictor, elapsed_s: float
) -> tuple[MovingTargetState, tuple[float, float, float]]:
    """Return the predicted state and the top-surface grasp point at ``elapsed_s``."""

    state = predictor.predict(elapsed_s)
    x, y, z = state.position_m
    return state, (x, y, z + GRASP_SURFACE_OFFSET_M)


def _map_infeasibility(
    reason: QuinticInfeasibilityReason,
) -> InterceptionRejectionReason:
    """Map a D19 infeasibility reason onto the D20 rejection taxonomy."""

    if reason is QuinticInfeasibilityReason.IK_NOT_CONVERGED:
        return InterceptionRejectionReason.IK_NOT_CONVERGED
    if reason is QuinticInfeasibilityReason.TARGET_UNREACHABLE:
        return InterceptionRejectionReason.TARGET_UNREACHABLE
    return InterceptionRejectionReason.PLAN_INFEASIBLE


def plan_dynamic_interception(
    predictor: MovingFramePredictor,
    q_start: tuple[float, ...] | list[float],
    *,
    config: InterceptionConfig = DEFAULT_INTERCEPTION_CONFIG,
    envelope: WorkspaceEnvelope = DEFAULT_WORKSPACE,
    planner: QuinticPlanner = DEFAULT_PLANNER,
    duration_s: float | None = None,
    target_rotation_so3: RotationSO3Input = None,
) -> InterceptionPlan:
    """Plan the D18 -> D17 -> D16/D19 interception segment.

    Runs the D18 window search, rejects residue/out-of-reach/late/discharge
    targets, gates the top-surface grasp point with the D17 envelope and solves
    the D19 segment with a fixed horizon (``auto_scale_duration=False``) so a
    stretched plan can never arrive after the box has passed.

    ``target_rotation_so3`` carries the W-5 grasp orientation
    (:func:`simulation.pca_grasp.tool_rotation_from_grasp`): the PCA surface
    normal and OBB yaw mapped into SO(3). When omitted the documented tool-down
    D17 rotation is used, preserving the pre-W-6 behaviour.
    """

    if not isinstance(predictor, MovingFramePredictor):
        raise ValueError("predictor must be a MovingFramePredictor")
    if not isinstance(config, InterceptionConfig):
        raise ValueError("config must be an InterceptionConfig")
    if not isinstance(envelope, WorkspaceEnvelope):
        raise ValueError("envelope must be a WorkspaceEnvelope")
    if not isinstance(planner, QuinticPlanner):
        raise ValueError("planner must be a QuinticPlanner")
    rotation = (
        np.asarray(DEFAULT_TARGET_ROTATION_SO3, dtype=np.float64)
        if target_rotation_so3 is None
        else np.asarray(_as_rotation_so3(target_rotation_so3), dtype=np.float64)
    )
    q0 = _as_joint_vector(q_start)
    limits = planner.joint_position_limits
    if not all(lower <= value <= upper for value, (lower, upper) in zip(q0, limits)):
        raise ValueError("q_start must lie inside the UR5 joint limits")

    initial_x = predictor.initial_position_m[0]
    window = predictor.find_interception_window(t_max_s=config.t_max_s)
    if config.item_stream_id == 0:
        return _rejected_plan(
            window,
            InterceptionRejectionReason.RESIDUE_BYPASS,
            "Stream 0 residue is routed to Bin 0 and never intercepted",
            reason_code="RESIDUE_BYPASS",
        )
    if initial_x > MAX_INTERCEPT_X_M + _GEOMETRY_EPSILON:
        return _rejected_plan(
            window,
            InterceptionRejectionReason.TARGET_BEYOND_DISCHARGE,
            f"capture x={initial_x:.4f} m is past the discharge boundary "
            f"x={MAX_INTERCEPT_X_M:.2f} m",
            reason_code=window.reason_code.value,
        )
    if not window.feasible:
        mapped = _WINDOW_REASON_MAP.get(
            window.reason_code, InterceptionRejectionReason.TARGET_UNREACHABLE
        )
        detail = f"D18 interception window rejected: {window.reason_code.value}"
        if window.blocking_reason is not None:
            detail += f" ({window.blocking_reason.value})"
        return _rejected_plan(window, mapped, detail, reason_code=window.reason_code.value)

    t_star_raw = (
        window.intercept_time_s
        if duration_s is None
        else _as_float(duration_s, "duration_s")
    )
    t_star = 0.0 if t_star_raw is None else t_star_raw
    if t_star <= 0.0:
        return _rejected_plan(
            window,
            InterceptionRejectionReason.PLAN_INFEASIBLE,
            "interception instant must be > 0 s",
            reason_code="ZERO_HORIZON",
        )

    predicted_state, grasp_world = _predicted_grasp_point(predictor, t_star)
    if predicted_state.position_m[0] > MAX_INTERCEPT_X_M + _GEOMETRY_EPSILON:
        return _rejected_plan(
            window,
            InterceptionRejectionReason.TARGET_BEYOND_DISCHARGE,
            f"predicted intercept x={predicted_state.position_m[0]:.4f} m is past "
            f"x={MAX_INTERCEPT_X_M:.2f} m",
            reason_code="BELT_EXIT_BOUNDARY",
            intercept_time_s=t_star,
        )

    reachability = is_target_reachable(
        grasp_world,
        rotation,
        verify_ik=False,
        workspace=envelope,
    )
    if not reachability.reachable:
        return _rejected_plan(
            window,
            InterceptionRejectionReason.TARGET_UNREACHABLE,
            f"D17 envelope rejected the grasp pose: {reachability.reason_code.value}",
            reason_code=reachability.reason_code.value,
            intercept_time_s=t_star,
        )

    target_state = replace(
        predicted_state,
        position_m=grasp_world,
        rotation_so3=rotation.tolist(),
    )
    try:
        trajectory = planner.plan(
            q0,
            target_state,
            duration_s=t_star,
            auto_scale_duration=False,
        )
    except QuinticPlanInfeasibleError as error:
        report = error.report
        return _rejected_plan(
            window,
            _map_infeasibility(report.reason),
            report.detail,
            reason_code=report.reason.value,
            intercept_time_s=t_star,
        )
    except ValueError as error:
        return _rejected_plan(
            window,
            InterceptionRejectionReason.PLAN_INFEASIBLE,
            f"D19 planner rejected the request: {error}",
            reason_code="INVALID_PLAN",
            intercept_time_s=t_star,
        )

    return InterceptionPlan(
        feasible=True,
        reason_code=None,
        detail=(
            f"interception at t*={t_star:.4f} s, x={predicted_state.position_m[0]:.4f} m, "
            f"v_b={predicted_state.belt_velocity_mps:.4f} m/s"
        ),
        window=window,
        trajectory=trajectory,
        q_start=q0,
        intercept_time_s=t_star,
        intercept_belt_speed_mps=predicted_state.belt_velocity_mps,
        intercept_position_world=predicted_state.position_m,
        grasp_position_world=grasp_world,
        terminal_twist=trajectory.terminal_twist,
        terminal_twist_residual=trajectory.terminal_twist_residual,
    )


def write_telemetry_jsonl(records: object, path: Path | str) -> Path:
    """Write structured telemetry records as JSON Lines and return the path.

    ``records`` is an iterable of :class:`InterceptionTelemetryRecord` instances
    or plain dictionaries. Parent directories are created; write failures
    propagate as ``OSError``. No database is created.
    """

    destination = path if isinstance(path, Path) else Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        iterator = iter(cast(Iterable[object], records))
    except TypeError as error:
        raise ValueError("records must be an iterable of telemetry records") from error
    lines: list[str] = []
    for record in iterator:
        payload = (
            record.to_dict()
            if isinstance(record, InterceptionTelemetryRecord)
            else record
        )
        if not isinstance(payload, dict):
            raise ValueError("each telemetry record must be a record or a dict")
        lines.append(json.dumps(payload, sort_keys=True))
    destination.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    return destination


# ---------------------------------------------------------------------------
# Controller
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class DynamicInterceptionController:
    """Closed-loop D20 dynamic interception controller.

    ``config`` carries the belt/jitter profile, the capture pose, the contact
    tolerance and the target bin. ``envelope`` and ``planner`` are the D17 and
    D19 authorities; they are consumed read-only. ``run`` creates a headless
    workcell, settles the arm, spawns the box at ``capture_x_m``, plans and
    executes the interception, then grasps and deposits the item.
    """

    config: InterceptionConfig = DEFAULT_INTERCEPTION_CONFIG
    envelope: WorkspaceEnvelope = DEFAULT_WORKSPACE
    planner: QuinticPlanner = DEFAULT_PLANNER
    grasp_flatness: float = 1.0
    grasp_tilt_rad: float = 0.0
    target_rotation_so3: RotationSO3Input = None
    pause_controller: SimulationPauseController | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.config, InterceptionConfig):
            raise ValueError("config must be an InterceptionConfig")
        if not isinstance(self.envelope, WorkspaceEnvelope):
            raise ValueError("envelope must be a WorkspaceEnvelope")
        if not isinstance(self.planner, QuinticPlanner):
            raise ValueError("planner must be a QuinticPlanner")
        if self.pause_controller is not None and not (
            callable(getattr(self.pause_controller, "should_step", None))
            and hasattr(self.pause_controller, "is_paused")
        ):
            raise ValueError("pause_controller must expose should_step() and is_paused")
        flatness = _as_float(self.grasp_flatness, "grasp_flatness")
        if not 0.0 <= flatness <= 1.0:
            raise ValueError("grasp_flatness must be in [0, 1]")
        tilt = _as_float(self.grasp_tilt_rad, "grasp_tilt_rad")
        if not 0.0 <= tilt <= math.pi:
            raise ValueError("grasp_tilt_rad must be in [0, pi]")
        object.__setattr__(self, "grasp_flatness", flatness)
        object.__setattr__(self, "grasp_tilt_rad", tilt)
        if self.target_rotation_so3 is not None:
            object.__setattr__(
                self,
                "target_rotation_so3",
                _as_rotation_so3(self.target_rotation_so3),
            )

    # -- planning ---------------------------------------------------------

    def plan(
        self,
        predictor: MovingFramePredictor,
        q_start: tuple[float, ...] | list[float],
        *,
        duration_s: float | None = None,
        target_rotation_so3: RotationSO3Input = None,
    ) -> InterceptionPlan:
        """Return the interception plan for ``predictor`` from ``q_start``.

        ``target_rotation_so3`` overrides the controller-level W-5 rotation for
        this call; both default to the W-5 PCA/orientation transform when set,
        otherwise the documented D17 tool-down rotation.
        """

        rotation = (
            self.target_rotation_so3
            if target_rotation_so3 is None
            else target_rotation_so3
        )
        return plan_dynamic_interception(
            predictor,
            q_start,
            config=self.config,
            envelope=self.envelope,
            planner=self.planner,
            duration_s=duration_s,
            target_rotation_so3=rotation,
        )

    # -- small helpers ----------------------------------------------------

    @staticmethod
    def _belt_speed(predictor: MovingFramePredictor, elapsed_s: float) -> float:
        """Return the D18 belt speed at ``elapsed_s``, clamped to the contract."""

        speed = predictor.profile().velocity_at(elapsed_s)
        return min(MAX_BELT_SPEED_MPS, max(MIN_BELT_SPEED_MPS, speed))

    @staticmethod
    def _command_tracking(client_id: int, arm: UR5Arm, q: tuple[float, ...]) -> None:
        """Command a high-gain position target for one 240 Hz tracking step."""

        for joint, value in zip(arm.joints, q):
            target = min(joint.upper_limit, max(joint.lower_limit, float(value)))
            bullet.setJointMotorControl2(
                arm.body_id,
                joint.index,
                bullet.POSITION_CONTROL,
                targetPosition=target,
                force=joint.max_effort,
                maxVelocity=min(joint.max_velocity * 1.6, TRACKING_MAX_VELOCITY_RAD_S),
                positionGain=TRACKING_POSITION_GAIN,
                velocityGain=TRACKING_VELOCITY_GAIN,
                physicsClientId=client_id,
            )

    def _create_suction_pad(self, client_id: int, arm: UR5Arm) -> int:
        """Create the cylindrical suction pad rigidly attached to ``tool0``."""

        state = bullet.getLinkState(
            arm.body_id,
            arm.end_effector_link,
            computeForwardKinematics=True,
            physicsClientId=client_id,
        )
        visual = bullet.createVisualShape(
            bullet.GEOM_CYLINDER,
            radius=SUCTION_PAD_RADIUS_M,
            length=SUCTION_PAD_HEIGHT_M,
            rgbaColor=(0.95, 0.35, 0.10, 1.0),
            physicsClientId=client_id,
        )
        collision = bullet.createCollisionShape(
            bullet.GEOM_CYLINDER,
            radius=SUCTION_PAD_RADIUS_M,
            height=SUCTION_PAD_HEIGHT_M,
            physicsClientId=client_id,
        )
        pad_id = bullet.createMultiBody(
            baseMass=0.01,
            baseCollisionShapeIndex=collision,
            baseVisualShapeIndex=visual,
            basePosition=state[4],
            baseOrientation=state[5],
            physicsClientId=client_id,
        )
        bullet.createConstraint(
            parentBodyUniqueId=arm.body_id,
            parentLinkIndex=arm.end_effector_link,
            childBodyUniqueId=pad_id,
            childLinkIndex=-1,
            jointType=bullet.JOINT_FIXED,
            jointAxis=(0, 0, 0),
            parentFramePosition=(0, 0, 0),
            childFramePosition=(0, 0, 0),
            parentFrameOrientation=(0, 0, 0, 1),
            childFrameOrientation=(0, 0, 0, 1),
            physicsClientId=client_id,
        )
        return pad_id

    def _apply_belt(
        self,
        client_id: int,
        workcell: Workcell,
        predictor: MovingFramePredictor,
        elapsed_s: float,
    ) -> float:
        """Apply active belt traction at the D18 speed and return that speed."""

        speed = self._belt_speed(predictor, elapsed_s)
        belt_config = replace(workcell.config, belt_speed=speed)
        apply_belt_traction(client_id, belt_config, workcell.belt_id, workcell.item_id)
        return speed

    def _step_simulation(self, client_id: int) -> None:
        """Advance PyBullet by one step, halting cleanly while paused (D27/G-3).

        When an optional ``pause_controller`` was supplied the loop blocks
        before the next physics step while paused and resumes from the exact
        same body state, so no physics step is inserted and the resumed trial
        equals the uninterrupted baseline.
        """

        wait_while_paused(self.pause_controller)
        bullet.stepSimulation(physicsClientId=client_id)

    def _settle(self, client_id: int, workcell: Workcell) -> None:
        """Settle the UR5 at its home posture while the belt keeps running."""

        steps = int(round(self.config.settle_s / workcell.config.time_step))
        belt_config = replace(workcell.config, belt_speed=self.config.belt_velocity_mps)
        for _ in range(steps):
            apply_belt_traction(
                client_id, belt_config, workcell.belt_id, workcell.item_id
            )
            self._step_simulation(client_id)

    @staticmethod
    def _item_center_z(config: SimulationConfig) -> float:
        """Return the spawn centre height of the synthetic box on the belt."""

        return config.belt_thickness + config.item_half_extents[2] + 0.002

    # -- trial execution --------------------------------------------------

    def run(self, *, gui: bool | None = None) -> InterceptionResult:
        """Run one headless interception trial and return its outcome."""

        use_gui = self.config.gui if gui is None else _as_bool(gui, "gui")
        sim_config = SimulationConfig(belt_speed=self.config.belt_velocity_mps)
        workcell = create_workcell(sim_config, gui=use_gui, enable_pick=False)
        try:
            return self._run_in_workcell(workcell)
        finally:
            workcell.close()

    def _rejection_result(self, plan: InterceptionPlan) -> InterceptionResult:
        """Return the frozen rejection result and log it when configured."""

        telemetry_path = self.config.telemetry_path
        if telemetry_path is not None:
            write_telemetry_jsonl(
                [
                    {
                        "event": "rejection",
                        "schema_version": DYNAMIC_INTERCEPTION_SCHEMA_VERSION,
                        "plan": plan.to_dict(),
                    }
                ],
                telemetry_path,
            )
        assert plan.reason_code is not None
        return InterceptionResult(
            success=False,
            phase=InterceptionPhase.REJECTED,
            reason_code=plan.reason_code,
            detail=plan.detail,
            plan=plan,
            telemetry_path=telemetry_path,
            target_bin=self.config.target_bin,
        )

    def _run_in_workcell(self, workcell: Workcell) -> InterceptionResult:
        """Settle, spawn, plan and execute inside an existing workcell."""

        client_id = workcell.client_id
        arm = workcell.arm
        config = self.config
        self._settle(client_id, workcell)

        item_center_z = self._item_center_z(workcell.config)
        bullet.resetBasePositionAndOrientation(
            workcell.item_id,
            (config.capture_x_m, config.capture_y_m, item_center_z),
            (0.0, 0.0, 0.0, 1.0),
            physicsClientId=client_id,
        )
        bullet.resetBaseVelocity(
            workcell.item_id,
            linearVelocity=(0.0, 0.0, 0.0),
            angularVelocity=(0.0, 0.0, 0.0),
            physicsClientId=client_id,
        )
        position, _ = bullet.getBasePositionAndOrientation(
            workcell.item_id, physicsClientId=client_id
        )
        capture_position = (
            float(position[0]),
            float(position[1]),
            float(position[2]),
        )
        predictor = make_predictor(config, initial_position_m=capture_position)
        pad_id = self._create_suction_pad(client_id, arm)
        q_start = arm.current_joint_positions()

        plan = self.plan(predictor, q_start)
        if not plan.feasible:
            return self._rejection_result(plan)
        return self._execute(client_id, workcell, pad_id, predictor, plan)

    def _execute(
        self,
        client_id: int,
        workcell: Workcell,
        pad_id: int,
        predictor: MovingFramePredictor,
        plan: InterceptionPlan,
    ) -> InterceptionResult:
        """Execute the D19 spline at 240 Hz, latch contact and grasp the item."""

        config = self.config
        arm = workcell.arm
        gripper = workcell.gripper
        if gripper is None:
            raise RuntimeError("workcell gripper is required for interception")
        trajectory = plan.trajectory
        if trajectory is None:
            raise RuntimeError("a feasible plan must carry a trajectory")
        dt = workcell.config.time_step
        item_id = workcell.item_id
        tolerance = config.contact_tolerance_m

        telemetry: list[InterceptionTelemetryRecord] = []
        step = 0
        time_s = 0.0
        phase = InterceptionPhase.TRACKING
        min_distance = math.inf
        contact = False
        attached = False
        contact_time: float | None = None
        contact_x: float | None = None
        pad_hits = 0
        arm_hits = 0
        belt_min = math.inf
        belt_max = -math.inf

        track_steps = int(math.ceil((trajectory.duration_s + CONTACT_GRACE_S) / dt))
        for step in range(track_steps + 1):
            time_s = step * dt
            speed = self._belt_speed(predictor, time_s)
            belt_min = min(belt_min, speed)
            belt_max = max(belt_max, speed)
            if time_s <= trajectory.duration_s:
                self._command_tracking(client_id, arm, trajectory.position_at(time_s))
            if not attached:
                belt_config = replace(workcell.config, belt_speed=speed)
                apply_belt_traction(client_id, belt_config, workcell.belt_id, item_id)
            self._step_simulation(client_id)

            item_position, _ = bullet.getBasePositionAndOrientation(
                item_id, physicsClientId=client_id
            )
            item_velocity, _ = bullet.getBaseVelocity(item_id, physicsClientId=client_id)
            ee = arm.end_effector_position()
            _, grasp_point = _predicted_grasp_point(predictor, time_s)
            distance = math.dist(ee, grasp_point)
            min_distance = min(min_distance, distance)
            pad_contacts = bullet.getContactPoints(
                bodyA=pad_id, bodyB=item_id, physicsClientId=client_id
            )
            if pad_contacts:
                pad_hits = max(pad_hits, len(pad_contacts))
            else:
                arm_contacts = bullet.getContactPoints(
                    bodyA=arm.body_id, bodyB=item_id, physicsClientId=client_id
                )
                arm_hits = max(arm_hits, len(arm_contacts))

            touched = distance <= tolerance or bool(pad_contacts)
            if touched and not contact:
                contact = True
                phase = InterceptionPhase.CONTACT
                contact_time = time_s
                contact_x = float(item_position[0])
            if contact and not attached and (
                pad_contacts or distance <= _ATTACH_DISTANCE_M
            ):
                attached = gripper.try_attach(
                    item_id,
                    C_flat=self.grasp_flatness,
                    C_tilt_rad=self.grasp_tilt_rad,
                )
                if attached:
                    phase = InterceptionPhase.GRASPED
                    # A suction-held item must not fight the wrist/pad collision
                    # meshes while the constraint carries it to the bin.
                    bullet.setCollisionFilterPair(
                        arm.body_id, item_id, -1, -1, 0, physicsClientId=client_id
                    )
                    bullet.setCollisionFilterPair(
                        pad_id, item_id, -1, -1, 0, physicsClientId=client_id
                    )

            telemetry.append(
                InterceptionTelemetryRecord(
                    step=step,
                    time_s=time_s,
                    phase=phase,
                    belt_command_mps=speed,
                    item_position_m=(
                        float(item_position[0]),
                        float(item_position[1]),
                        float(item_position[2]),
                    ),
                    item_velocity_mps=(
                        float(item_velocity[0]),
                        float(item_velocity[1]),
                        float(item_velocity[2]),
                    ),
                    end_effector_position_m=(float(ee[0]), float(ee[1]), float(ee[2])),
                    target_position_m=grasp_point,
                    distance_m=distance,
                    contact=contact,
                    attached=attached,
                    pad_contact_points=len(pad_contacts),
                )
            )
            if attached and time_s >= trajectory.duration_s:
                break
            if not attached and time_s >= trajectory.duration_s + CONTACT_GRACE_S:
                break

        steps = step + 1
        grasp_acquired = attached
        deposited = False
        if attached:
            ee_start = arm.end_effector_position()
            lift_target = (
                float(ee_start[0]),
                float(ee_start[1]),
                float(ee_start[2]) + LIFT_CLEARANCE_M,
            )
            lift_steps = int(round(LIFT_DURATION_S / dt))
            for _ in range(lift_steps):
                step += 1
                time_s += dt
                speed = self._belt_speed(predictor, time_s)
                belt_min = min(belt_min, speed)
                belt_max = max(belt_max, speed)
                arm.command_end_effector(lift_target)
                if gripper.step(dt):
                    attached = False
                    break
                self._step_simulation(client_id)
                ee = arm.end_effector_position()
                item_position, _ = bullet.getBasePositionAndOrientation(
                    item_id, physicsClientId=client_id
                )
                item_velocity, _ = bullet.getBaseVelocity(
                    item_id, physicsClientId=client_id
                )
                _, grasp_point = _predicted_grasp_point(predictor, time_s)
                telemetry.append(
                    InterceptionTelemetryRecord(
                        step=step,
                        time_s=time_s,
                        phase=InterceptionPhase.GRASPED,
                        belt_command_mps=speed,
                        item_position_m=(
                            float(item_position[0]),
                            float(item_position[1]),
                            float(item_position[2]),
                        ),
                        item_velocity_mps=(
                            float(item_velocity[0]),
                            float(item_velocity[1]),
                            float(item_velocity[2]),
                        ),
                        end_effector_position_m=(
                            float(ee[0]),
                            float(ee[1]),
                            float(ee[2]),
                        ),
                        target_position_m=grasp_point,
                        distance_m=math.dist(ee, grasp_point),
                        contact=True,
                        attached=attached,
                        pad_contact_points=len(
                            bullet.getContactPoints(
                                bodyA=pad_id, bodyB=item_id, physicsClientId=client_id
                            )
                        ),
                    )
                )

        if attached:
            bin_x, bin_y = sorting_bin_center(workcell.config, config.target_bin)
            transfer_target = (
                bin_x,
                bin_y,
                bin_transfer_height(workcell.config) + TRANSFER_CLEARANCE_M,
            )
            transfer_steps = int(round(TRANSFER_DURATION_S / dt))
            for _ in range(transfer_steps):
                step += 1
                time_s += dt
                speed = self._belt_speed(predictor, time_s)
                belt_min = min(belt_min, speed)
                belt_max = max(belt_max, speed)
                arm.command_end_effector(transfer_target)
                if gripper.step(dt):
                    attached = False
                    break
                self._step_simulation(client_id)
                ee = arm.end_effector_position()
                item_position, _ = bullet.getBasePositionAndOrientation(
                    item_id, physicsClientId=client_id
                )
                item_velocity, _ = bullet.getBaseVelocity(
                    item_id, physicsClientId=client_id
                )
                _, grasp_point = _predicted_grasp_point(predictor, time_s)
                telemetry.append(
                    InterceptionTelemetryRecord(
                        step=step,
                        time_s=time_s,
                        phase=InterceptionPhase.TRANSFERRED,
                        belt_command_mps=speed,
                        item_position_m=(
                            float(item_position[0]),
                            float(item_position[1]),
                            float(item_position[2]),
                        ),
                        item_velocity_mps=(
                            float(item_velocity[0]),
                            float(item_velocity[1]),
                            float(item_velocity[2]),
                        ),
                        end_effector_position_m=(
                            float(ee[0]),
                            float(ee[1]),
                            float(ee[2]),
                        ),
                        target_position_m=grasp_point,
                        distance_m=math.dist(ee, grasp_point),
                        contact=True,
                        attached=attached,
                        pad_contact_points=0,
                    )
                )

        if attached:
            gripper.release()
            attached = False
            settle_steps = int(round(TRANSFER_SETTLE_S / dt))
            for _ in range(settle_steps):
                step += 1
                time_s += dt
                speed = self._belt_speed(predictor, time_s)
                belt_min = min(belt_min, speed)
                belt_max = max(belt_max, speed)
                belt_config = replace(workcell.config, belt_speed=speed)
                apply_belt_traction(client_id, belt_config, workcell.belt_id, item_id)
                self._step_simulation(client_id)
                ee = arm.end_effector_position()
                item_position, _ = bullet.getBasePositionAndOrientation(
                    item_id, physicsClientId=client_id
                )
                item_velocity, _ = bullet.getBaseVelocity(
                    item_id, physicsClientId=client_id
                )
                _, grasp_point = _predicted_grasp_point(predictor, time_s)
                telemetry.append(
                    InterceptionTelemetryRecord(
                        step=step,
                        time_s=time_s,
                        phase=InterceptionPhase.TRANSFERRED,
                        belt_command_mps=speed,
                        item_position_m=(
                            float(item_position[0]),
                            float(item_position[1]),
                            float(item_position[2]),
                        ),
                        item_velocity_mps=(
                            float(item_velocity[0]),
                            float(item_velocity[1]),
                            float(item_velocity[2]),
                        ),
                        end_effector_position_m=(
                            float(ee[0]),
                            float(ee[1]),
                            float(ee[2]),
                        ),
                        target_position_m=grasp_point,
                        distance_m=math.dist(ee, grasp_point),
                        contact=True,
                        attached=False,
                        pad_contact_points=0,
                    )
                )
            item_position, _ = bullet.getBasePositionAndOrientation(
                item_id, physicsClientId=client_id
            )
            bin_x, bin_y = sorting_bin_center(workcell.config, config.target_bin)
            deposited = bool(
                abs(float(item_position[0]) - bin_x)
                <= workcell.config.bin_depth / 2.0 + 0.03
                and abs(float(item_position[1]) - bin_y)
                <= workcell.config.bin_width / 2.0 + 0.03
                and float(item_position[2]) <= 0.34
            )

        return self._build_result(
            plan=plan,
            telemetry=telemetry,
            steps=step + 1,
            contact=contact,
            grasp_acquired=grasp_acquired,
            deposited=deposited,
            min_distance=min_distance,
            contact_time=contact_time,
            contact_x=contact_x,
            pad_hits=pad_hits,
            arm_hits=arm_hits,
            belt_min=belt_min,
            belt_max=belt_max,
        )

    def _build_result(
        self,
        *,
        plan: InterceptionPlan,
        telemetry: list[InterceptionTelemetryRecord],
        steps: int,
        contact: bool,
        grasp_acquired: bool,
        deposited: bool,
        min_distance: float,
        contact_time: float | None,
        contact_x: float | None,
        pad_hits: int,
        arm_hits: int,
        belt_min: float,
        belt_max: float,
    ) -> InterceptionResult:
        """Assemble the frozen result, write JSONL telemetry and return it."""

        tolerance = self.config.contact_tolerance_m
        success = bool(contact and grasp_acquired and deposited)
        reason: InterceptionRejectionReason | None = None
        if success:
            phase = InterceptionPhase.DEPOSITED
            detail = (
                f"contact at t={contact_time:.4f} s / x={contact_x:.4f} m, "
                f"minimum distance {min_distance:.4f} m, deposited in bin "
                f"{self.config.target_bin}"
            )
        elif not contact:
            phase = InterceptionPhase.MISSED
            reason = InterceptionRejectionReason.MISSED_CONTACT
            detail = (
                f"minimum end-effector distance {min_distance:.4f} m exceeded the "
                f"{tolerance:.4f} m contact tolerance"
            )
        elif not grasp_acquired:
            phase = InterceptionPhase.FAILED
            reason = InterceptionRejectionReason.GRASP_FAILED
            detail = "suction attachment failed at the moving contact"
        else:
            phase = InterceptionPhase.FAILED
            reason = InterceptionRejectionReason.GRASP_FAILED
            detail = "grasp was lost before the bin deposit completed"

        if math.isfinite(belt_min) and belt_min <= BELT_STALL_EPSILON_MPS:
            success = False
            phase = InterceptionPhase.FAILED
            reason = InterceptionRejectionReason.BELT_STALLED
            detail = f"belt command dropped to {belt_min:.6f} m/s"

        telemetry_path = self.config.telemetry_path
        result = InterceptionResult(
            success=success,
            phase=phase,
            reason_code=reason,
            detail=detail,
            plan=plan,
            telemetry=tuple(telemetry),
            telemetry_path=telemetry_path,
            min_distance_m=min_distance if math.isfinite(min_distance) else None,
            contact_time_s=contact_time,
            contact_x_m=contact_x,
            pad_contact_points=pad_hits,
            arm_contact_points=arm_hits,
            grasp_acquired=grasp_acquired,
            deposited=deposited,
            target_bin=self.config.target_bin,
            belt_command_min_mps=belt_min if math.isfinite(belt_min) else None,
            belt_command_max_mps=belt_max if math.isfinite(belt_max) else None,
            steps=steps,
        )
        if telemetry_path is not None:
            payloads: list[object] = [record.to_dict() for record in telemetry]
            payloads.append(
                {
                    "event": "result",
                    "schema_version": DYNAMIC_INTERCEPTION_SCHEMA_VERSION,
                    "summary": result.to_dict(),
                }
            )
            write_telemetry_jsonl(payloads, telemetry_path)
        return result


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    """Parse the D20 trial CLI arguments."""

    parser = argparse.ArgumentParser(
        description="D20 headless dynamic interception trial (PyBullet, 240 Hz)"
    )
    parser.add_argument("--belt-speed", type=float, default=0.25)
    parser.add_argument("--jitter-amplitude", type=float, default=0.0)
    parser.add_argument("--jitter-frequency", type=float, default=0.0)
    parser.add_argument("--jitter-phase", type=float, default=0.0)
    parser.add_argument("--capture-x", type=float, default=-0.30)
    parser.add_argument("--capture-y", type=float, default=0.0)
    parser.add_argument("--target-bin", type=int, default=1)
    parser.add_argument("--stream", type=int, default=1)
    parser.add_argument("--t-max", type=float, default=6.5)
    parser.add_argument("--settle", type=float, default=0.5)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--telemetry", type=str, default=None)
    parser.add_argument("--result-json", type=str, default=None)
    parser.add_argument("--plan-only", action="store_true")
    parser.add_argument("--gui", action="store_true")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Run one D20 trial (or a plan-only check) and print the JSON summary."""

    args = _parse_args(argv)
    telemetry_path = None if args.telemetry is None else Path(args.telemetry)
    config = InterceptionConfig(
        belt_velocity_mps=args.belt_speed,
        belt_jitter_amplitude_mps=args.jitter_amplitude,
        belt_jitter_frequency_hz=args.jitter_frequency,
        belt_jitter_phase_rad=args.jitter_phase,
        capture_x_m=args.capture_x,
        capture_y_m=args.capture_y,
        item_stream_id=args.stream,
        t_max_s=args.t_max,
        settle_s=args.settle,
        target_bin=args.target_bin,
        telemetry_path=telemetry_path,
        gui=bool(args.gui),
        seed=args.seed,
    )
    controller = DynamicInterceptionController(config=config)
    payload: dict[str, object]
    if args.plan_only:
        predictor = make_predictor(config)
        plan = controller.plan(predictor, DEFAULT_IK_SEED)
        payload = plan.to_dict()
        exit_code = 0 if plan.feasible else 1
    else:
        result = controller.run()
        payload = result.to_dict()
        exit_code = 0 if result.success else 1
    rendered = json.dumps(payload, indent=2, sort_keys=True)
    if args.result_json is not None:
        result_path = Path(args.result_json)
        result_path.parent.mkdir(parents=True, exist_ok=True)
        result_path.write_text(rendered, encoding="utf-8")
    print(rendered)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
