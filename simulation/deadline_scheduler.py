"""D24 — Velocity-based interception deadlines and deterministic priority queue.

This module implements the D24 deadline/urgency engine that turns the per-frame
:class:`~simulation.bytetrack_filter.TrackedObjectState` records produced by D23
into a deterministic, schema v3.1 deadline schedule for the single primary UR5
picking arm:

* the downstream reachability exit ``X_exit`` is derived from the D17
  ``R = 0.85 m`` operational radial envelope on each item's constant-``(Y, Z)``
  transport line, intersected with the D18 belt discharge boundary
  ``x <= 0.90 m``;
* the remaining travel distance is ``dX_rem = X_exit - X_B`` and the raw
  time-to-go is ``ttg_ms = 1000 * max(dX_rem, 0) / v_eff``, where ``v_eff`` is
  the Kalman-filtered conveyor velocity anchored to the nominal
  ``v_b = 0.25 m/s`` whenever the estimate stalls or reverses, then clamped into
  the roadmap belt band ``[0.1, 0.5] m/s``;
* the deadline slack is ``slack_ms = ttg_ms - T_exec_min - T_margin``;
* Stream 0 residue is routed as ``BYPASS_RESIDUE``; negative slack, downstream
  overshoot, laterally unreachable ``Y_B`` and missing D22 grasp descriptors are
  rejected with ``DEADLINE_MISSED``, ``BEYOND_DISCHARGE``, ``OUT_OF_WORKSPACE``
  and ``NO_VALID_GRASP``;
* feasible ``operational_stream`` 1-4 candidates are ranked by a bounded
  composite urgency score over deadline urgency, ``grasp_score`` and
  ``depth_confidence`` with deterministic tie-breaking on ``track_id``;
* every frame emits a JSON-serializable :class:`DeadlineScheduleFrame` carrying
  ``frame_id``, ``timestamp_s``, ``ordered_queue`` and ``rejected_tracks``.

The module is pure arithmetic on already-computed state: it never imports
PyBullet, never touches a database and never edits a D01-D23 module.
"""

from __future__ import annotations

import json
import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import Enum
from numbers import Integral
from typing import Final, Optional, cast

from simulation.bytetrack_filter import TrackedObjectState
from simulation.moving_frame import (
    BELT_DISCHARGE_X_M,
    MAX_BELT_SPEED_MPS,
    MIN_BELT_SPEED_MPS,
    NOMINAL_BELT_SPEED_MPS,
    InterceptionWindow,
    MovingFramePredictor,
)
from simulation.pca_grasp import GraspPoseDescriptor
from simulation.workspace import (
    BELT_WIDTH_M,
    OPERATIONAL_REACH_RADIUS_M,
    UR5_BASE_WORLD_POSITION_M,
)

__all__ = [
    "BELT_DISCHARGE_X_M",
    "BELT_WIDTH_M",
    "D24_SCHEMA_VERSION",
    "DEFAULT_DEADLINE_WEIGHT",
    "DEFAULT_DEPTH_WEIGHT",
    "DEFAULT_EXECUTION_TIME_MIN_MS",
    "DEFAULT_GRASP_WEIGHT",
    "DEFAULT_SAFETY_MARGIN_MS",
    "DEFAULT_URGENCY_HORIZON_MS",
    "DEFAULT_VELOCITY_EPSILON_MPS",
    "MAX_BELT_SPEED_MPS",
    "MIN_BELT_SPEED_MPS",
    "NOMINAL_BELT_SPEED_MPS",
    "OPERATIONAL_REACH_RADIUS_M",
    "W6_VERIFICATION_HORIZON_S",
    "DeadlineScheduleFrame",
    "DeadlineScheduler",
    "DeadlineSchedulerConfig",
    "InterceptionDeadline",
    "RejectedTrack",
    "ScheduleRejectionReason",
    "ScheduledCandidate",
    "schedule_deadlines",
    "verify_interceptability",
]

#: Schema version emitted on every D24 event-bus payload.
D24_SCHEMA_VERSION: Final[str] = "3.1"

#: Minimum required arm execution / approach duration ``T_exec_min`` (ms).
DEFAULT_EXECUTION_TIME_MIN_MS: Final[float] = 250.0
#: Safety margin ``T_margin`` reserved for latency jitter (ms).
DEFAULT_SAFETY_MARGIN_MS: Final[float] = 100.0
#: Slack span over which deadline urgency ramps from 0 to 1 (ms).
DEFAULT_URGENCY_HORIZON_MS: Final[float] = 2000.0
#: Composite urgency weights (deadline-dominant earliest-deadline-first).
DEFAULT_DEADLINE_WEIGHT: Final[float] = 0.70
DEFAULT_GRASP_WEIGHT: Final[float] = 0.20
DEFAULT_DEPTH_WEIGHT: Final[float] = 0.10
#: Velocity floor below which the nominal belt speed is used instead.
DEFAULT_VELOCITY_EPSILON_MPS: Final[float] = 1e-3
#: Minimum D18 window-search horizon used by the W-6 cross-verification (s).
#: ``verify_interceptability`` searches at least this far, the configured
#: urgency horizon and the predictor's own horizon, so a D24 ``ttg_ms`` that
#: targets the downstream reachability exit is reconciled with the D18 window.
W6_VERIFICATION_HORIZON_S: Final[float] = 4.0

#: Tool-down grasp normal used when a descriptor omits ``grasp_normal``.
_TOOL_DOWN_NORMAL: Final[tuple[float, float, float]] = (0.0, 0.0, 1.0)
_GEOMETRY_EPSILON: Final[float] = 1e-9


class ScheduleRejectionReason(str, Enum):
    """Structured D24 reasons for keeping a track out of the picking queue."""

    BYPASS_RESIDUE = "BYPASS_RESIDUE"
    DEADLINE_MISSED = "DEADLINE_MISSED"
    BEYOND_DISCHARGE = "BEYOND_DISCHARGE"
    OUT_OF_WORKSPACE = "OUT_OF_WORKSPACE"
    NO_VALID_GRASP = "NO_VALID_GRASP"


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


def _as_point3(values: Sequence[float], name: str) -> tuple[float, float, float]:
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


def _as_int(value: object, name: str) -> int:
    """Validate a non-negative integer."""
    if isinstance(value, bool) or not isinstance(value, Integral):
        raise ValueError(f"{name} must be an integer >= 0")
    number = int(value)
    if number < 0:
        raise ValueError(f"{name} must be an integer >= 0")
    return number


def _clamp(value: float, low: float, high: float) -> float:
    return low if value < low else high if value > high else value


def _clamp01(value: float) -> float:
    return _clamp(value, 0.0, 1.0)


@dataclass(frozen=True)
class DeadlineSchedulerConfig:
    """Validated D24 deadline/urgency parameters (documented initial defaults)."""

    nominal_belt_speed_mps: float = NOMINAL_BELT_SPEED_MPS
    velocity_epsilon_mps: float = DEFAULT_VELOCITY_EPSILON_MPS
    min_effective_velocity_mps: float = MIN_BELT_SPEED_MPS
    max_effective_velocity_mps: float = MAX_BELT_SPEED_MPS
    execution_time_min_ms: float = DEFAULT_EXECUTION_TIME_MIN_MS
    safety_margin_ms: float = DEFAULT_SAFETY_MARGIN_MS
    urgency_horizon_ms: float = DEFAULT_URGENCY_HORIZON_MS
    deadline_weight: float = DEFAULT_DEADLINE_WEIGHT
    grasp_weight: float = DEFAULT_GRASP_WEIGHT
    depth_weight: float = DEFAULT_DEPTH_WEIGHT
    belt_half_width_m: float = BELT_WIDTH_M / 2.0
    discharge_x_m: float = BELT_DISCHARGE_X_M
    reach_radius_m: float = OPERATIONAL_REACH_RADIUS_M
    base_position_m: tuple[float, float, float] = UR5_BASE_WORLD_POSITION_M

    def __post_init__(self) -> None:
        nominal = _as_float(self.nominal_belt_speed_mps, "nominal_belt_speed_mps")
        epsilon = _as_float(self.velocity_epsilon_mps, "velocity_epsilon_mps")
        minimum = _as_float(
            self.min_effective_velocity_mps, "min_effective_velocity_mps"
        )
        maximum = _as_float(
            self.max_effective_velocity_mps, "max_effective_velocity_mps"
        )
        exec_min = _as_float(self.execution_time_min_ms, "execution_time_min_ms")
        margin = _as_float(self.safety_margin_ms, "safety_margin_ms")
        horizon = _as_float(self.urgency_horizon_ms, "urgency_horizon_ms")
        w_deadline = _as_float(self.deadline_weight, "deadline_weight")
        w_grasp = _as_float(self.grasp_weight, "grasp_weight")
        w_depth = _as_float(self.depth_weight, "depth_weight")
        half_width = _as_float(self.belt_half_width_m, "belt_half_width_m")
        discharge = _as_float(self.discharge_x_m, "discharge_x_m")
        reach = _as_float(self.reach_radius_m, "reach_radius_m")
        base = _as_point3(self.base_position_m, "base_position_m")

        if not MIN_BELT_SPEED_MPS <= nominal <= MAX_BELT_SPEED_MPS:
            raise ValueError(
                "nominal_belt_speed_mps must be inside the belt-speed band "
                f"[{MIN_BELT_SPEED_MPS}, {MAX_BELT_SPEED_MPS}] m/s"
            )
        if epsilon <= 0.0:
            raise ValueError("velocity_epsilon_mps must be > 0")
        if not 0.0 < minimum <= maximum <= MAX_BELT_SPEED_MPS:
            raise ValueError(
                "effective velocity bounds must satisfy 0 < min <= max <= "
                f"{MAX_BELT_SPEED_MPS} m/s"
            )
        if not minimum <= nominal <= maximum:
            raise ValueError(
                "nominal_belt_speed_mps must lie inside the effective bounds"
            )
        if exec_min < 0.0:
            raise ValueError("execution_time_min_ms must be >= 0")
        if margin < 0.0:
            raise ValueError("safety_margin_ms must be >= 0")
        if horizon <= 0.0:
            raise ValueError("urgency_horizon_ms must be > 0")
        if w_deadline < 0.0 or w_grasp < 0.0 or w_depth < 0.0:
            raise ValueError("composite urgency weights must be >= 0")
        if w_deadline + w_grasp + w_depth <= 0.0:
            raise ValueError("at least one composite urgency weight must be positive")
        if half_width <= 0.0:
            raise ValueError("belt_half_width_m must be > 0")
        if discharge <= 0.0:
            raise ValueError("discharge_x_m must be > 0")
        if reach <= 0.0:
            raise ValueError("reach_radius_m must be > 0")

        object.__setattr__(self, "nominal_belt_speed_mps", nominal)
        object.__setattr__(self, "velocity_epsilon_mps", epsilon)
        object.__setattr__(self, "min_effective_velocity_mps", minimum)
        object.__setattr__(self, "max_effective_velocity_mps", maximum)
        object.__setattr__(self, "execution_time_min_ms", exec_min)
        object.__setattr__(self, "safety_margin_ms", margin)
        object.__setattr__(self, "urgency_horizon_ms", horizon)
        object.__setattr__(self, "deadline_weight", w_deadline)
        object.__setattr__(self, "grasp_weight", w_grasp)
        object.__setattr__(self, "depth_weight", w_depth)
        object.__setattr__(self, "belt_half_width_m", half_width)
        object.__setattr__(self, "discharge_x_m", discharge)
        object.__setattr__(self, "reach_radius_m", reach)
        object.__setattr__(self, "base_position_m", base)

    @property
    def weight_sum(self) -> float:
        return self.deadline_weight + self.grasp_weight + self.depth_weight

    def to_dict(self) -> dict[str, object]:
        return {
            "nominal_belt_speed_mps": self.nominal_belt_speed_mps,
            "velocity_epsilon_mps": self.velocity_epsilon_mps,
            "min_effective_velocity_mps": self.min_effective_velocity_mps,
            "max_effective_velocity_mps": self.max_effective_velocity_mps,
            "execution_time_min_ms": self.execution_time_min_ms,
            "safety_margin_ms": self.safety_margin_ms,
            "urgency_horizon_ms": self.urgency_horizon_ms,
            "deadline_weight": self.deadline_weight,
            "grasp_weight": self.grasp_weight,
            "depth_weight": self.depth_weight,
            "belt_half_width_m": self.belt_half_width_m,
            "discharge_x_m": self.discharge_x_m,
            "reach_radius_m": self.reach_radius_m,
            "base_position_m": list(self.base_position_m),
        }


@dataclass(frozen=True)
class InterceptionDeadline:
    """Analytic D24 deadline for one tracked item on the conveyor."""

    track_id: int
    x_b_m: float
    y_b_m: float
    z_m: float
    measured_velocity_x_mps: float
    effective_velocity_mps: float
    x_exit_m: float
    delta_x_rem_m: float
    ttg_ms: float
    slack_ms: float
    radial_distance_m: float
    lateral_reachable: bool

    def __post_init__(self) -> None:
        object.__setattr__(self, "track_id", _as_int(self.track_id, "track_id"))
        for name in (
            "x_b_m",
            "y_b_m",
            "z_m",
            "measured_velocity_x_mps",
            "x_exit_m",
            "delta_x_rem_m",
        ):
            object.__setattr__(self, name, _as_float(getattr(self, name), name))
        effective = _as_float(self.effective_velocity_mps, "effective_velocity_mps")
        if effective <= 0.0:
            raise ValueError("effective_velocity_mps must be > 0")
        object.__setattr__(self, "effective_velocity_mps", effective)
        ttg = _as_float(self.ttg_ms, "ttg_ms")
        if ttg < 0.0:
            raise ValueError("ttg_ms must be >= 0")
        object.__setattr__(self, "ttg_ms", ttg)
        object.__setattr__(self, "slack_ms", _as_float(self.slack_ms, "slack_ms"))
        radial = _as_float(self.radial_distance_m, "radial_distance_m")
        if radial < 0.0:
            raise ValueError("radial_distance_m must be >= 0")
        object.__setattr__(self, "radial_distance_m", radial)
        if not isinstance(self.lateral_reachable, bool):
            raise ValueError("lateral_reachable must be a bool")

    @property
    def time_to_grasp_ms(self) -> float:
        """Schema v3.1 alias of :attr:`ttg_ms`."""
        return self.ttg_ms

    @classmethod
    def _validated(
        cls,
        *,
        track_id: int,
        x_b_m: float,
        y_b_m: float,
        z_m: float,
        measured_velocity_x_mps: float,
        effective_velocity_mps: float,
        x_exit_m: float,
        delta_x_rem_m: float,
        ttg_ms: float,
        slack_ms: float,
        radial_distance_m: float,
        lateral_reachable: bool,
    ) -> "InterceptionDeadline":
        """Build a deadline from already-validated values (hot path only)."""
        deadline = object.__new__(cls)
        object.__setattr__(
            deadline,
            "__dict__",
            {
                "track_id": track_id,
                "x_b_m": x_b_m,
                "y_b_m": y_b_m,
                "z_m": z_m,
                "measured_velocity_x_mps": measured_velocity_x_mps,
                "effective_velocity_mps": effective_velocity_mps,
                "x_exit_m": x_exit_m,
                "delta_x_rem_m": delta_x_rem_m,
                "ttg_ms": ttg_ms,
                "slack_ms": slack_ms,
                "radial_distance_m": radial_distance_m,
                "lateral_reachable": lateral_reachable,
            },
        )
        return deadline

    @property
    def beyond_discharge(self) -> bool:
        return self.x_b_m > self.x_exit_m

    @property
    def missed(self) -> bool:
        return self.slack_ms < 0.0

    def to_dict(self) -> dict[str, object]:
        return {
            "track_id": self.track_id,
            "x_b_m": self.x_b_m,
            "y_b_m": self.y_b_m,
            "z_m": self.z_m,
            "measured_velocity_x_mps": self.measured_velocity_x_mps,
            "effective_velocity_mps": self.effective_velocity_mps,
            "x_exit_m": self.x_exit_m,
            "delta_x_rem_m": self.delta_x_rem_m,
            "ttg_ms": self.ttg_ms,
            "time_to_grasp_ms": self.time_to_grasp_ms,
            "slack_ms": self.slack_ms,
            "radial_distance_m": self.radial_distance_m,
            "lateral_reachable": self.lateral_reachable,
        }


@dataclass(frozen=True)
class RejectedTrack:
    """One tracked item kept out of the active D24 picking queue."""

    track_id: int
    operational_stream: int
    reason: ScheduleRejectionReason
    x_b_m: float
    y_b_m: float
    x_exit_m: float
    detail: str
    ttg_ms: Optional[float] = None
    slack_ms: Optional[float] = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "track_id", _as_int(self.track_id, "track_id"))
        if isinstance(self.operational_stream, bool) or not isinstance(
            self.operational_stream, Integral
        ):
            raise ValueError("operational_stream must be an integer in 0..4")
        stream = int(self.operational_stream)
        if stream not in range(0, 5):
            raise ValueError("operational_stream must be an integer in 0..4")
        object.__setattr__(self, "operational_stream", stream)
        if not isinstance(self.reason, ScheduleRejectionReason):
            raise ValueError("reason must be a ScheduleRejectionReason")
        for name in ("x_b_m", "y_b_m", "x_exit_m"):
            object.__setattr__(self, name, _as_float(getattr(self, name), name))
        if self.ttg_ms is not None:
            ttg = _as_float(self.ttg_ms, "ttg_ms")
            if ttg < 0.0:
                raise ValueError("ttg_ms must be >= 0")
            object.__setattr__(self, "ttg_ms", ttg)
        if self.slack_ms is not None:
            object.__setattr__(self, "slack_ms", _as_float(self.slack_ms, "slack_ms"))
        if not isinstance(self.detail, str) or not self.detail:
            raise ValueError("detail must be a non-empty string")

    def to_dict(self) -> dict[str, object]:
        return {
            "track_id": self.track_id,
            "operational_stream": self.operational_stream,
            "reason": self.reason.value,
            "x_b_m": self.x_b_m,
            "y_b_m": self.y_b_m,
            "x_exit_m": self.x_exit_m,
            "ttg_ms": self.ttg_ms,
            "slack_ms": self.slack_ms,
            "detail": self.detail,
        }


@dataclass(frozen=True)
class ScheduledCandidate:
    """One feasible, ranked D24 picking candidate (schema v3.1 ready)."""

    rank: int
    track_id: int
    operational_stream: int
    ttg_ms: float
    slack_ms: float
    urgency_score: float
    grasp_position_mm: tuple[float, float, float]
    grasp_normal: tuple[float, float, float]
    grasp_score: float
    depth_confidence: float
    x_b_m: float
    y_b_m: float
    z_m: float
    x_exit_m: float
    delta_x_rem_m: float
    measured_velocity_x_mps: float
    effective_velocity_mps: float
    class_id: int = 0
    confidence: float = 0.0

    def __post_init__(self) -> None:
        rank = _as_int(self.rank, "rank")
        if rank < 1:
            raise ValueError("rank must be >= 1")
        object.__setattr__(self, "rank", rank)
        object.__setattr__(self, "track_id", _as_int(self.track_id, "track_id"))
        if isinstance(self.operational_stream, bool) or not isinstance(
            self.operational_stream, Integral
        ):
            raise ValueError("operational_stream must be an integer in 1..4")
        stream = int(self.operational_stream)
        if stream not in range(1, 5):
            raise ValueError("operational_stream must be an integer in 1..4")
        object.__setattr__(self, "operational_stream", stream)
        ttg = _as_float(self.ttg_ms, "ttg_ms")
        if ttg < 0.0:
            raise ValueError("ttg_ms must be >= 0")
        object.__setattr__(self, "ttg_ms", ttg)
        slack = _as_float(self.slack_ms, "slack_ms")
        if slack < 0.0:
            raise ValueError("a queued candidate cannot carry a negative slack_ms")
        object.__setattr__(self, "slack_ms", slack)
        urgency = _as_float(self.urgency_score, "urgency_score")
        if not 0.0 <= urgency <= 1.0:
            raise ValueError("urgency_score must be inside [0, 1]")
        object.__setattr__(self, "urgency_score", urgency)
        position = _as_point3(self.grasp_position_mm, "grasp_position_mm")
        normal = _as_point3(self.grasp_normal, "grasp_normal")
        norm = math.sqrt(normal[0] ** 2 + normal[1] ** 2 + normal[2] ** 2)
        if norm <= _GEOMETRY_EPSILON:
            raise ValueError("grasp_normal must be a non-zero vector")
        object.__setattr__(self, "grasp_position_mm", position)
        object.__setattr__(
            self,
            "grasp_normal",
            (normal[0] / norm, normal[1] / norm, normal[2] / norm),
        )
        for name in ("grasp_score", "depth_confidence", "confidence"):
            value = _as_float(getattr(self, name), name)
            if not 0.0 <= value <= 1.0:
                raise ValueError(f"{name} must be inside [0, 1]")
            object.__setattr__(self, name, value)
        for name in (
            "x_b_m",
            "y_b_m",
            "z_m",
            "x_exit_m",
            "delta_x_rem_m",
            "measured_velocity_x_mps",
            "effective_velocity_mps",
        ):
            object.__setattr__(self, name, _as_float(getattr(self, name), name))
        if self.effective_velocity_mps <= 0.0:
            raise ValueError("effective_velocity_mps must be > 0")
        object.__setattr__(self, "class_id", _as_int(self.class_id, "class_id"))

    @classmethod
    def _validated(
        cls,
        *,
        rank: int,
        track_id: int,
        operational_stream: int,
        ttg_ms: float,
        slack_ms: float,
        urgency_score: float,
        grasp_position_mm: tuple[float, float, float],
        grasp_normal: tuple[float, float, float],
        grasp_score: float,
        depth_confidence: float,
        x_b_m: float,
        y_b_m: float,
        z_m: float,
        x_exit_m: float,
        delta_x_rem_m: float,
        measured_velocity_x_mps: float,
        effective_velocity_mps: float,
        class_id: int = 0,
        confidence: float = 0.0,
    ) -> "ScheduledCandidate":
        """Build a candidate from already-validated values (hot path only)."""
        candidate = object.__new__(cls)
        object.__setattr__(
            candidate,
            "__dict__",
            {
                "rank": rank,
                "track_id": track_id,
                "operational_stream": operational_stream,
                "ttg_ms": ttg_ms,
                "slack_ms": slack_ms,
                "urgency_score": urgency_score,
                "grasp_position_mm": grasp_position_mm,
                "grasp_normal": grasp_normal,
                "grasp_score": grasp_score,
                "depth_confidence": depth_confidence,
                "x_b_m": x_b_m,
                "y_b_m": y_b_m,
                "z_m": z_m,
                "x_exit_m": x_exit_m,
                "delta_x_rem_m": delta_x_rem_m,
                "measured_velocity_x_mps": measured_velocity_x_mps,
                "effective_velocity_mps": effective_velocity_mps,
                "class_id": class_id,
                "confidence": confidence,
            },
        )
        return candidate

    @property
    def time_to_grasp_ms(self) -> float:
        """Schema v3.1 alias of :attr:`ttg_ms`."""
        return self.ttg_ms

    def to_dict(self) -> dict[str, object]:
        return {
            "rank": self.rank,
            "track_id": self.track_id,
            "class_id": self.class_id,
            "operational_stream": self.operational_stream,
            "confidence": self.confidence,
            "ttg_ms": self.ttg_ms,
            "time_to_grasp_ms": self.time_to_grasp_ms,
            "slack_ms": self.slack_ms,
            "urgency_score": self.urgency_score,
            "grasp_position_mm": {
                "x": float(self.grasp_position_mm[0]),
                "y": float(self.grasp_position_mm[1]),
                "z": float(self.grasp_position_mm[2]),
            },
            "grasp_normal": {
                "nx": float(self.grasp_normal[0]),
                "ny": float(self.grasp_normal[1]),
                "nz": float(self.grasp_normal[2]),
            },
            "grasp_score": self.grasp_score,
            "depth_confidence": self.depth_confidence,
            "x_b_m": self.x_b_m,
            "y_b_m": self.y_b_m,
            "z_m": self.z_m,
            "x_exit_m": self.x_exit_m,
            "delta_x_rem_m": self.delta_x_rem_m,
            "measured_velocity_x_mps": self.measured_velocity_x_mps,
            "effective_velocity_mps": self.effective_velocity_mps,
        }


@dataclass(frozen=True)
class DeadlineScheduleFrame:
    """Deterministic per-frame D24 deadline schedule (schema v3.1)."""

    frame_id: str
    timestamp_s: float
    ordered_queue: tuple[ScheduledCandidate, ...]
    rejected_tracks: tuple[RejectedTrack, ...]
    schema_version: str = D24_SCHEMA_VERSION

    def __post_init__(self) -> None:
        if not isinstance(self.frame_id, str) or not self.frame_id:
            raise ValueError("frame_id must be a non-empty string")
        timestamp = _as_float(self.timestamp_s, "timestamp_s")
        if timestamp < 0.0:
            raise ValueError("timestamp_s must be >= 0")
        object.__setattr__(self, "timestamp_s", timestamp)
        queue = tuple(self.ordered_queue)
        rejected = tuple(self.rejected_tracks)
        if any(not isinstance(item, ScheduledCandidate) for item in queue):
            raise ValueError("ordered_queue must contain ScheduledCandidate values")
        if any(not isinstance(item, RejectedTrack) for item in rejected):
            raise ValueError("rejected_tracks must contain RejectedTrack values")
        ranks = [item.rank for item in queue]
        if ranks != list(range(1, len(queue) + 1)):
            raise ValueError("ordered_queue ranks must be contiguous starting at 1")
        queue_ids = [item.track_id for item in queue]
        rejected_ids = [item.track_id for item in rejected]
        if len(set(queue_ids)) != len(queue_ids):
            raise ValueError("ordered_queue track_ids must be unique")
        if len(set(rejected_ids)) != len(rejected_ids):
            raise ValueError("rejected_tracks track_ids must be unique")
        if set(queue_ids) & set(rejected_ids):
            raise ValueError("a track cannot be both queued and rejected")
        if self.schema_version != D24_SCHEMA_VERSION:
            raise ValueError(f"schema_version must be {D24_SCHEMA_VERSION!r}")
        object.__setattr__(self, "ordered_queue", queue)
        object.__setattr__(self, "rejected_tracks", rejected)

    @property
    def bypassed_tracks(self) -> tuple[RejectedTrack, ...]:
        """The Stream 0 residue subset of :attr:`rejected_tracks`."""
        return tuple(
            item
            for item in self.rejected_tracks
            if item.reason is ScheduleRejectionReason.BYPASS_RESIDUE
        )

    @property
    def queue_length(self) -> int:
        return len(self.ordered_queue)

    @property
    def rejected_count(self) -> int:
        return len(self.rejected_tracks)

    @property
    def bypassed_count(self) -> int:
        return len(self.bypassed_tracks)

    def to_dict(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version,
            "frame_id": self.frame_id,
            "timestamp_s": self.timestamp_s,
            "ordered_queue": [item.to_dict() for item in self.ordered_queue],
            "rejected_tracks": [item.to_dict() for item in self.rejected_tracks],
            "bypassed_tracks": [item.to_dict() for item in self.bypassed_tracks],
            "queue_length": self.queue_length,
            "rejected_count": self.rejected_count,
            "bypassed_count": self.bypassed_count,
        }

    def to_json(self, indent: Optional[int] = None) -> str:
        return json.dumps(self.to_dict(), indent=indent)


def _position_of(state: TrackedObjectState) -> tuple[float, float, float]:
    """Return the tracked metric position in metres."""
    position = state.position_mm
    if not isinstance(position, Mapping):
        raise ValueError("TrackedObjectState.position_mm must be a mapping")
    try:
        return (
            _as_float(position["x"], "position_mm.x") / 1000.0,
            _as_float(position["y"], "position_mm.y") / 1000.0,
            _as_float(position["z"], "position_mm.z") / 1000.0,
        )
    except KeyError as error:
        raise ValueError("position_mm must contain x, y and z") from error


def _velocity_of(state: TrackedObjectState) -> tuple[float, float]:
    """Return the tracked metric velocity in m/s."""
    velocity = state.velocity_mps
    if not isinstance(velocity, Mapping):
        raise ValueError("TrackedObjectState.velocity_mps must be a mapping")
    try:
        return (
            _as_float(velocity["vx"], "velocity_mps.vx"),
            _as_float(velocity["vy"], "velocity_mps.vy"),
        )
    except KeyError as error:
        raise ValueError("velocity_mps must contain vx and vy") from error


def _extract_grasp(
    state: TrackedObjectState,
) -> Optional[
    tuple[tuple[float, float, float], tuple[float, float, float], float, float]
]:
    """Extract ``(position_mm, normal, grasp_score, depth_confidence)``.

    Returns ``None`` when the track has no usable D22 descriptor, in which case
    the scheduler rejects it with ``NO_VALID_GRASP``.
    """
    descriptor = state.grasp_descriptor
    if descriptor is None:
        return None
    payload: object
    if isinstance(descriptor, GraspPoseDescriptor):
        payload = descriptor.to_pick_fields()
    elif isinstance(descriptor, Mapping):
        payload = descriptor
    else:
        to_pick_fields = getattr(descriptor, "to_pick_fields", None)
        if not callable(to_pick_fields):
            return None
        try:
            payload = to_pick_fields()
        except Exception:  # pragma: no cover - defensive against bad descriptors
            return None
    if not isinstance(payload, Mapping):
        return None
    score_raw = payload.get("grasp_score")
    if score_raw is None:
        return None
    try:
        score_value = float(cast(float, score_raw))
    except (TypeError, ValueError):
        return None
    if not math.isfinite(score_value):
        return None
    grasp_score = _clamp01(score_value)
    try:
        depth_value = float(cast(float, payload.get("depth_confidence", 1.0)))
    except (TypeError, ValueError):
        depth_value = 1.0
    depth_confidence = _clamp01(depth_value) if math.isfinite(depth_value) else 1.0

    fallback_position = (
        float(state.position_mm["x"]),
        float(state.position_mm["y"]),
        float(state.position_mm["z"]),
    )
    position = fallback_position
    position_payload = payload.get("grasp_position_mm")
    if isinstance(position_payload, Mapping) and all(
        axis in position_payload for axis in ("x", "y", "z")
    ):
        try:
            position = (
                float(cast(float, position_payload["x"])),
                float(cast(float, position_payload["y"])),
                float(cast(float, position_payload["z"])),
            )
        except (TypeError, ValueError):
            position = fallback_position

    normal = _TOOL_DOWN_NORMAL
    normal_payload = payload.get("grasp_normal")
    if isinstance(normal_payload, Mapping) and all(
        axis in normal_payload for axis in ("nx", "ny", "nz")
    ):
        try:
            candidate_normal = (
                float(cast(float, normal_payload["nx"])),
                float(cast(float, normal_payload["ny"])),
                float(cast(float, normal_payload["nz"])),
            )
        except (TypeError, ValueError):
            candidate_normal = _TOOL_DOWN_NORMAL
        length = math.sqrt(
            candidate_normal[0] * candidate_normal[0]
            + candidate_normal[1] * candidate_normal[1]
            + candidate_normal[2] * candidate_normal[2]
        )
        if length > _GEOMETRY_EPSILON and math.isfinite(length):
            normal = (
                candidate_normal[0] / length,
                candidate_normal[1] / length,
                candidate_normal[2] / length,
            )
    return position, normal, grasp_score, depth_confidence


class DeadlineScheduler:
    """Velocity-based D24 deadline gate and deterministic priority scheduler."""

    def __init__(self, config: Optional[DeadlineSchedulerConfig] = None) -> None:
        if config is None:
            config = DeadlineSchedulerConfig()
        if not isinstance(config, DeadlineSchedulerConfig):
            raise ValueError("config must be a DeadlineSchedulerConfig")
        self.config = config

    # -- geometry ----------------------------------------------------------
    def _lateral_reachable(self, y_b_m: float) -> bool:
        """Return ``True`` when the track's constant-``Y`` line is reachable."""
        base_y = self.config.base_position_m[1]
        dy = y_b_m - base_y
        return (
            abs(y_b_m) <= self.config.belt_half_width_m + _GEOMETRY_EPSILON
            and abs(dy) <= self.config.reach_radius_m + _GEOMETRY_EPSILON
        )

    def _x_exit_m(self, y_b_m: float) -> float:
        """Downstream reachability exit on the constant-``Y`` transport line."""
        base_x, base_y, _ = self.config.base_position_m
        dy = y_b_m - base_y
        radius = self.config.reach_radius_m
        if abs(dy) > radius:
            return self.config.discharge_x_m
        x_high = base_x + math.sqrt(max(radius * radius - dy * dy, 0.0))
        return min(x_high, self.config.discharge_x_m)

    def _effective_velocity_mps(self, v_x_mps: float) -> float:
        """Anchor ``v_x`` to nominal on stalls/reversals and clamp to the band."""
        raw = (
            v_x_mps
            if v_x_mps > self.config.velocity_epsilon_mps
            else self.config.nominal_belt_speed_mps
        )
        return _clamp(
            raw,
            self.config.min_effective_velocity_mps,
            self.config.max_effective_velocity_mps,
        )

    def _deadline_components(
        self, state: TrackedObjectState, *, validate: bool
    ) -> tuple[
        float, float, float, float, float, float, float, float, float, float, bool
    ]:
        """Return the scalar deadline components (optionally fully validated)."""
        if validate:
            x_b, y_b, z_m = _position_of(state)
            v_x, _ = _velocity_of(state)
        else:
            position = state.position_mm
            velocity = state.velocity_mps
            x_b = float(position["x"]) * 0.001
            y_b = float(position["y"]) * 0.001
            z_m = float(position["z"]) * 0.001
            v_x = float(velocity["vx"])
        base_x, base_y, _ = self.config.base_position_m
        radial = math.hypot(x_b - base_x, y_b - base_y)
        lateral_reachable = self._lateral_reachable(y_b)
        x_exit = self._x_exit_m(y_b)
        delta_x_rem = x_exit - x_b
        effective = self._effective_velocity_mps(v_x)
        ttg_ms = 1000.0 * max(delta_x_rem, 0.0) / effective
        slack_ms = (
            ttg_ms - self.config.execution_time_min_ms - self.config.safety_margin_ms
        )
        return (
            x_b,
            y_b,
            z_m,
            v_x,
            effective,
            x_exit,
            delta_x_rem,
            ttg_ms,
            slack_ms,
            radial,
            lateral_reachable,
        )

    # -- deadline ----------------------------------------------------------
    def compute_deadline(self, state: TrackedObjectState) -> InterceptionDeadline:
        """Compute the D24 interception deadline for one D23 track."""
        if not isinstance(state, TrackedObjectState):
            raise ValueError("state must be a TrackedObjectState")
        (
            x_b,
            y_b,
            z_m,
            v_x,
            effective,
            x_exit,
            delta_x_rem,
            ttg_ms,
            slack_ms,
            radial,
            lateral_reachable,
        ) = self._deadline_components(state, validate=True)
        return InterceptionDeadline._validated(
            track_id=int(state.track_id),
            x_b_m=x_b,
            y_b_m=y_b,
            z_m=z_m,
            measured_velocity_x_mps=v_x,
            effective_velocity_mps=effective,
            x_exit_m=x_exit,
            delta_x_rem_m=delta_x_rem,
            ttg_ms=ttg_ms,
            slack_ms=slack_ms,
            radial_distance_m=radial,
            lateral_reachable=lateral_reachable,
        )

    def deadline_from_window(
        self, window: InterceptionWindow, *, track_id: int = 0
    ) -> InterceptionDeadline:
        """Convert a D18 :class:`InterceptionWindow` into a D24 deadline.

        The downstream exit is the end of the *last* feasible range, because the
        belt passes through the UR5 base dead zone between ranges.
        """
        if not isinstance(window, InterceptionWindow):
            raise ValueError("window must be an InterceptionWindow")
        end_time = 0.0 if window.end_time_s is None else float(window.end_time_s)
        if window.feasible_ranges_s:
            end_time = max(end_time, max(item[1] for item in window.feasible_ranges_s))
        ttg_ms = 1000.0 * max(end_time, 0.0)
        x_b = 0.0 if window.start_x_m is None else float(window.start_x_m)
        y_b = 0.0
        if window.start_state is not None:
            x_b = float(window.start_state.position_m[0])
            y_b = float(window.start_state.position_m[1])
        x_exit = self._x_exit_m(y_b) if window.feasible else self.config.discharge_x_m
        measured = (
            self.config.nominal_belt_speed_mps
            if window.end_state is None
            else float(window.end_state.belt_velocity_mps)
        )
        effective = self._effective_velocity_mps(measured)
        slack_ms = (
            ttg_ms - self.config.execution_time_min_ms - self.config.safety_margin_ms
        )
        return InterceptionDeadline(
            track_id=_as_int(track_id, "track_id"),
            x_b_m=x_b,
            y_b_m=y_b,
            z_m=0.0,
            measured_velocity_x_mps=measured,
            effective_velocity_mps=effective,
            x_exit_m=x_exit,
            delta_x_rem_m=x_exit - x_b,
            ttg_ms=ttg_ms,
            slack_ms=slack_ms,
            radial_distance_m=0.0,
            lateral_reachable=bool(window.feasible),
        )

    def verify_interceptability(
        self,
        deadline: InterceptionDeadline,
        predictor: MovingFramePredictor,
        min_execution_duration_ms: float | None = None,
    ) -> tuple[bool, str]:
        """Verify that a D24 deadline candidate is interceptable by D20.

        Reconciles D24 `ttg_ms` with the D18 interception window and the D19
        minimum execution duration so any candidate accepted by D24 is verified
        interceptable by D20 (W-6 unification).

        The D18 window is searched at least
        :data:`W6_VERIFICATION_HORIZON_S`, the configured urgency horizon and
        the predictor's own horizon, then the D24 time-to-go must:

        * leave at least ``min_execution_duration_ms`` for the D19 segment;
        * not precede the D18 window start by more than the safety margin; and
        * match the D18 window end within the safety margin.

        Args:
            deadline: The D24 deadline candidate to verify.
            predictor: D18 MovingFramePredictor for the target.
            min_execution_duration_ms: Minimum execution time from D19 quintic planner
                (defaults to config.execution_time_min_ms).

        Returns:
            Tuple of (is_interceptable, detail_reason).
        """
        if not isinstance(deadline, InterceptionDeadline):
            raise ValueError("deadline must be an InterceptionDeadline")
        if not isinstance(predictor, MovingFramePredictor):
            raise ValueError("predictor must be a MovingFramePredictor")
        if min_execution_duration_ms is None:
            min_execution_duration_ms = self.config.execution_time_min_ms
        min_execution_ms = _as_float(
            min_execution_duration_ms, "min_execution_duration_ms"
        )
        if min_execution_ms < 0.0:
            raise ValueError("min_execution_duration_ms must be >= 0")

        # Search far enough for the D24 deadline exit as well as the D18 window.
        horizon_s = max(
            W6_VERIFICATION_HORIZON_S,
            self.config.urgency_horizon_ms / 1000.0,
            float(predictor.horizon_s),
        )
        window = predictor.find_interception_window(t_max_s=horizon_s)
        if not window.feasible:
            return False, f"D18 window infeasible: {window.reason_code.value}"

        # D19 minimum execution budget must fit inside the D24 time-to-go.
        ttg_ms = deadline.ttg_ms
        if ttg_ms < min_execution_ms:
            return False, (
                f"D24 ttg_ms ({ttg_ms:.1f} ms) < D19 min execution "
                f"({min_execution_ms:.1f} ms)"
            )

        window_start_ms = 1000.0 * float(window.start_time_s or 0.0)
        window_end_ms = 1000.0 * float(window.end_time_s or 0.0)
        margin_ms = self.config.safety_margin_ms

        # Reject a deadline that would arrive before the target is reachable.
        if ttg_ms < window_start_ms - margin_ms:
            return False, (
                f"D24 ttg_ms ({ttg_ms:.1f} ms) precedes D18 window start "
                f"({window_start_ms:.1f} ms) beyond safety margin"
            )

        # The D24 time-to-go is the downstream exit; it must agree with D18.
        if abs(ttg_ms - window_end_ms) > margin_ms:
            return False, (
                f"D24 ttg_ms ({ttg_ms:.1f} ms) inconsistent with D18 window end "
                f"({window_end_ms:.1f} ms) beyond safety margin"
            )

        return True, "Interceptable by D20"

    # -- scoring -----------------------------------------------------------
    def score_candidate(
        self,
        deadline: InterceptionDeadline,
        grasp_score: float,
        depth_confidence: float,
    ) -> float:
        """Bounded composite urgency score in ``[0, 1]``."""
        if not isinstance(deadline, InterceptionDeadline):
            raise ValueError("deadline must be an InterceptionDeadline")
        grasp = _clamp01(_as_float(grasp_score, "grasp_score"))
        depth = _clamp01(_as_float(depth_confidence, "depth_confidence"))
        deadline_urgency = _clamp01(
            1.0 - deadline.slack_ms / self.config.urgency_horizon_ms
        )
        score = (
            self.config.deadline_weight * deadline_urgency
            + self.config.grasp_weight * grasp
            + self.config.depth_weight * depth
        ) / self.config.weight_sum
        return _clamp01(score)

    # -- scheduling --------------------------------------------------------
    def schedule_frame(
        self,
        frame_id: str,
        timestamp_s: float,
        tracked_objects: Iterable[TrackedObjectState],
    ) -> DeadlineScheduleFrame:
        """Gate, rank and serialize one frame of D23 tracked objects."""
        if not isinstance(frame_id, str) or not frame_id:
            raise ValueError("frame_id must be a non-empty string")
        timestamp = _as_float(timestamp_s, "timestamp_s")
        if timestamp < 0.0:
            raise ValueError("timestamp_s must be >= 0")
        try:
            states = list(tracked_objects)
        except TypeError as error:
            raise ValueError("tracked_objects must be an iterable") from error

        seen_ids: set[int] = set()
        pending: list[
            tuple[
                float,
                float,
                int,
                int,
                InterceptionDeadline,
                tuple[float, float, float],
                tuple[float, float, float],
                float,
                float,
                int,
                float,
            ]
        ] = []
        rejected: list[RejectedTrack] = []

        for state in states:
            if not isinstance(state, TrackedObjectState):
                raise ValueError(
                    "tracked_objects must contain TrackedObjectState values"
                )
            track_id = _as_int(state.track_id, "track_id")
            if track_id in seen_ids:
                raise ValueError(f"duplicate track_id {track_id} in one frame")
            seen_ids.add(track_id)
            stream = _as_int(state.operational_stream, "operational_stream")
            if stream not in range(0, 5):
                raise ValueError("operational_stream must be an integer in 0..4")
            (
                x_b,
                y_b,
                z_m,
                v_x,
                effective,
                x_exit,
                delta_x_rem,
                ttg_ms,
                slack_ms,
                radial,
                lateral_reachable,
            ) = self._deadline_components(state, validate=False)
            deadline = InterceptionDeadline._validated(
                track_id=track_id,
                x_b_m=x_b,
                y_b_m=y_b,
                z_m=z_m,
                measured_velocity_x_mps=v_x,
                effective_velocity_mps=effective,
                x_exit_m=x_exit,
                delta_x_rem_m=delta_x_rem,
                ttg_ms=ttg_ms,
                slack_ms=slack_ms,
                radial_distance_m=radial,
                lateral_reachable=lateral_reachable,
            )

            if stream == 0:
                rejected.append(
                    RejectedTrack(
                        track_id=track_id,
                        operational_stream=stream,
                        reason=ScheduleRejectionReason.BYPASS_RESIDUE,
                        x_b_m=deadline.x_b_m,
                        y_b_m=deadline.y_b_m,
                        x_exit_m=deadline.x_exit_m,
                        detail="Stream 0 residue is bypassed to the discharge chute",
                        ttg_ms=deadline.ttg_ms,
                        slack_ms=deadline.slack_ms,
                    )
                )
                continue
            if not deadline.lateral_reachable:
                rejected.append(
                    RejectedTrack(
                        track_id=track_id,
                        operational_stream=stream,
                        reason=ScheduleRejectionReason.OUT_OF_WORKSPACE,
                        x_b_m=deadline.x_b_m,
                        y_b_m=deadline.y_b_m,
                        x_exit_m=deadline.x_exit_m,
                        detail=(
                            f"Y_B={deadline.y_b_m:.3f} m is outside the reachable belt "
                            f"cross-section (radial {deadline.radial_distance_m:.3f} m)"
                        ),
                        ttg_ms=deadline.ttg_ms,
                        slack_ms=deadline.slack_ms,
                    )
                )
                continue
            if deadline.x_b_m > deadline.x_exit_m:
                rejected.append(
                    RejectedTrack(
                        track_id=track_id,
                        operational_stream=stream,
                        reason=ScheduleRejectionReason.BEYOND_DISCHARGE,
                        x_b_m=deadline.x_b_m,
                        y_b_m=deadline.y_b_m,
                        x_exit_m=deadline.x_exit_m,
                        detail=(
                            f"X_B={deadline.x_b_m:.3f} m is beyond the reachability "
                            f"exit X_exit={deadline.x_exit_m:.3f} m"
                        ),
                        ttg_ms=deadline.ttg_ms,
                        slack_ms=deadline.slack_ms,
                    )
                )
                continue

            grasp = _extract_grasp(state)
            if grasp is None:
                rejected.append(
                    RejectedTrack(
                        track_id=track_id,
                        operational_stream=stream,
                        reason=ScheduleRejectionReason.NO_VALID_GRASP,
                        x_b_m=deadline.x_b_m,
                        y_b_m=deadline.y_b_m,
                        x_exit_m=deadline.x_exit_m,
                        detail="No usable D22 3D grasp descriptor was attached",
                        ttg_ms=deadline.ttg_ms,
                        slack_ms=deadline.slack_ms,
                    )
                )
                continue
            if deadline.slack_ms < 0.0:
                rejected.append(
                    RejectedTrack(
                        track_id=track_id,
                        operational_stream=stream,
                        reason=ScheduleRejectionReason.DEADLINE_MISSED,
                        x_b_m=deadline.x_b_m,
                        y_b_m=deadline.y_b_m,
                        x_exit_m=deadline.x_exit_m,
                        detail=(
                            f"slack_ms={deadline.slack_ms:.1f} ms < 0 after "
                            f"T_exec_min={self.config.execution_time_min_ms:.1f} ms and "
                            f"T_margin={self.config.safety_margin_ms:.1f} ms"
                        ),
                        ttg_ms=deadline.ttg_ms,
                        slack_ms=deadline.slack_ms,
                    )
                )
                continue

            position_mm, normal, grasp_score, depth_confidence = grasp
            urgency = self.score_candidate(deadline, grasp_score, depth_confidence)
            confidence = _clamp01(_as_float(state.confidence, "confidence"))
            pending.append(
                (
                    urgency,
                    deadline.ttg_ms,
                    track_id,
                    stream,
                    deadline,
                    position_mm,
                    normal,
                    grasp_score,
                    depth_confidence,
                    _as_int(state.class_id, "class_id"),
                    confidence,
                )
            )

        pending.sort(key=lambda item: (-item[0], item[1], item[2]))
        queue: list[ScheduledCandidate] = []
        for rank, item in enumerate(pending, start=1):
            (
                urgency,
                _ttg,
                _track_id,
                stream,
                deadline,
                position_mm,
                normal,
                grasp_score,
                depth_confidence,
                class_id,
                confidence,
            ) = item
            queue.append(
                ScheduledCandidate._validated(
                    rank=rank,
                    track_id=deadline.track_id,
                    operational_stream=stream,
                    ttg_ms=deadline.ttg_ms,
                    slack_ms=deadline.slack_ms,
                    urgency_score=urgency,
                    grasp_position_mm=position_mm,
                    grasp_normal=normal,
                    grasp_score=grasp_score,
                    depth_confidence=depth_confidence,
                    x_b_m=deadline.x_b_m,
                    y_b_m=deadline.y_b_m,
                    z_m=deadline.z_m,
                    x_exit_m=deadline.x_exit_m,
                    delta_x_rem_m=deadline.delta_x_rem_m,
                    measured_velocity_x_mps=deadline.measured_velocity_x_mps,
                    effective_velocity_mps=deadline.effective_velocity_mps,
                    class_id=class_id,
                    confidence=confidence,
                )
            )

        return DeadlineScheduleFrame(
            frame_id=frame_id,
            timestamp_s=timestamp,
            ordered_queue=tuple(queue),
            rejected_tracks=tuple(rejected),
        )

    def update(
        self,
        frame_id: str,
        timestamp_s: float,
        tracked_objects: Iterable[TrackedObjectState],
    ) -> DeadlineScheduleFrame:
        """Alias of :meth:`schedule_frame` matching the per-frame update idiom."""
        return self.schedule_frame(frame_id, timestamp_s, tracked_objects)


def schedule_deadlines(
    tracked_objects: Iterable[TrackedObjectState],
    *,
    frame_id: str,
    timestamp_s: float,
    config: Optional[DeadlineSchedulerConfig] = None,
) -> DeadlineScheduleFrame:
    """Module-level convenience wrapper around :class:`DeadlineScheduler`."""
    return DeadlineScheduler(config).schedule_frame(
        frame_id, timestamp_s, tracked_objects
    )


def verify_interceptability(
    deadline: InterceptionDeadline,
    predictor: MovingFramePredictor,
    min_execution_duration_ms: float | None = None,
    *,
    config: Optional[DeadlineSchedulerConfig] = None,
) -> tuple[bool, str]:
    """Module-level W-6 wrapper around :meth:`DeadlineScheduler.verify_interceptability`."""
    return DeadlineScheduler(config).verify_interceptability(
        deadline,
        predictor,
        min_execution_duration_ms,
    )
