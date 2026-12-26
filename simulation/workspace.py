"""D17 — Workspace envelope: the ``R = 0.85 m`` operational reachability filter.

The roadmap defines the reach filter as ``R = 0.85 m`` and explicitly states it
is the *operational* workspace reachability bound, **not** the raw link-length
sum. The raw sum ``d1 + a2 + a3 + hypot(d4, d5) + d6`` is ``~1.133 m`` for the
UR5; a picking pose additionally needs a tool-down grasp, a clear approach over
the bin rim, and a wrist that does not fold into the bin walls, so the usable
envelope is smaller than the kinematic maximum.

``R`` is measured in the base plane (``{R1}`` XY) from the UR5 base column at
world ``(0.48, -0.37)`` — the mount used by :func:`simulation.world.create_workcell`.
A candidate target pose is classified by these stages, in this fixed order:

1. floor plane ``z >= 0``                       -> ``BELOW_FLOOR``
2. workcell keep-out volumes (belt solid, bin floors/walls, gantry, residue
   discharge chute)                              -> per-obstacle reason code
3. operational radial envelope ``r <= 0.85 m``  -> ``OUTSIDE_ENVELOPE_RADIUS``
4. inner base-column dead zone ``r >= 0.12 m``  -> ``INSIDE_BASE_DEAD_ZONE``
5. belt-top grasp clearance ``z >= 0.12 m``     -> ``BELOW_BELT_PLANE``
6. URDF joint limits + D16 DLS IK feasibility   -> ``JOINT_LIMIT_VIOLATION`` /
   ``IK_NOT_CONVERGED``

Stage 2 runs before stage 3 so that a candidate sitting inside a named workcell
solid reports that specific reason code (belt, bin wall, gantry, residue chute)
rather than the generic range code.

Public API (handoff for Reza's D17 unreachable-target rejection pipeline):

- :data:`OPERATIONAL_REACH_RADIUS_M`, :data:`INNER_DEAD_ZONE_RADIUS_M`,
  :data:`RAW_LINK_REACH_SUM_M`, :data:`UR5_BASE_WORLD_POSITION_M`
- :data:`SORTING_BIN_CENTERS_XY`, :data:`RESIDUE_BIN_CENTER_XY`,
  :data:`CONVEYOR_PICK_ZONE_X_RANGE_M`, :data:`CONVEYOR_PICK_ZONE_Y_RANGE_M`
- :data:`DEFAULT_TARGET_ROTATION_SO3`, :data:`WORKCELL_OBSTACLES`
- :class:`ReachabilityReason`, :class:`ReachabilityResult`
- :class:`BoxObstacle`, :class:`WorkspaceEnvelope`, :class:`TargetCandidate`
- :func:`is_target_reachable`, :func:`filter_reachable_targets`
- :func:`sorting_bin_center_world`, :func:`sorting_bin_centers_world`,
  :func:`residue_bin_center_world`, :func:`belt_pick_zone_targets`

The module is pure geometry and kinematics: it never creates a PyBullet client,
steps physics, writes files, or touches a database.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from enum import Enum
from numbers import Integral
from typing import Final

import numpy as np

from .ik_dls import (
    UR5_A2,
    UR5_A3,
    UR5_D1,
    UR5_D4,
    UR5_D5,
    UR5_D6,
    UR5_JOINT_LIMITS,
    DLSConfig,
    rotation_matrix_from_quaternion,
    solve_dls_ik,
)

__all__ = [
    "BELT_CLEARANCE_M",
    "BELT_LENGTH_M",
    "BELT_THICKNESS_M",
    "BELT_WIDTH_M",
    "BIN_DEPTH_M",
    "BIN_TRANSFER_HEIGHT_M",
    "BIN_WALL_HEIGHT_M",
    "BIN_WALL_THICKNESS_M",
    "BIN_WIDTH_M",
    "CONVEYOR_PICK_HEIGHT_M",
    "CONVEYOR_PICK_ZONE_X_RANGE_M",
    "CONVEYOR_PICK_ZONE_Y_RANGE_M",
    "DEFAULT_TARGET_ROTATION_SO3",
    "DEFAULT_WORKSPACE",
    "INNER_DEAD_ZONE_RADIUS_M",
    "MIN_TARGET_HEIGHT_M",
    "OBSTACLE_CLEARANCE_M",
    "OPERATIONAL_REACH_RADIUS_M",
    "RAW_LINK_REACH_SUM_M",
    "REACHABILITY_DLS_CONFIG",
    "REACHABILITY_IK_SEED",
    "RESIDUE_BIN_CENTER_XY",
    "RESIDUE_BIN_FLOOR_HEIGHT_M",
    "SORTING_BIN_CENTERS_XY",
    "UR5_BASE_WORLD_POSITION_M",
    "WORKCELL_OBSTACLES",
    "BoxObstacle",
    "ReachabilityReason",
    "ReachabilityResult",
    "TargetCandidate",
    "WorkspaceEnvelope",
    "belt_pick_zone_targets",
    "filter_reachable_targets",
    "is_target_reachable",
    "residue_bin_center_world",
    "sorting_bin_center_world",
    "sorting_bin_centers_world",
]

# ---------------------------------------------------------------------------
# Operational envelope constants
# ---------------------------------------------------------------------------

#: Roadmap reach filter: the operational reachability bound (metres).
OPERATIONAL_REACH_RADIUS_M: Final[float] = 0.85

#: Raw UR5 extended reach (all links aligned). Documented only to prove that the
#: D17 filter is an operational bound, not this link-length sum.
RAW_LINK_REACH_SUM_M: Final[float] = (
    UR5_D1 + UR5_A2 + UR5_A3 + math.hypot(UR5_D4, UR5_D5) + UR5_D6
)

#: Base-column dead zone: the wrist cannot fold into its own shoulder column.
INNER_DEAD_ZONE_RADIUS_M: Final[float] = 0.12

# UR5 mount used by simulation.world.create_workcell:
# x = 0.48, y = -(belt_width / 2 + 0.12) = -0.37, z = belt_thickness = 0.10.
UR5_MOUNT_X_M: Final[float] = 0.48
UR5_MOUNT_Y_OFFSET_M: Final[float] = 0.12
BELT_LENGTH_M: Final[float] = 1.8
BELT_WIDTH_M: Final[float] = 0.5
BELT_THICKNESS_M: Final[float] = 0.1
BELT_CLEARANCE_M: Final[float] = 0.02

UR5_BASE_WORLD_POSITION_M: Final[tuple[float, float, float]] = (
    UR5_MOUNT_X_M,
    -(BELT_WIDTH_M / 2.0 + UR5_MOUNT_Y_OFFSET_M),
    BELT_THICKNESS_M,
)

#: Lowest safe Cartesian grasp height: belt top + the workcell's 2 cm clearance.
MIN_TARGET_HEIGHT_M: Final[float] = BELT_THICKNESS_M + BELT_CLEARANCE_M

#: Numerical tolerance for inclusive envelope/clearance boundaries (metres).
_GEOMETRY_EPSILON_M: Final[float] = 1e-9

#: Inflation margin applied to workcell keep-out volumes.
OBSTACLE_CLEARANCE_M: Final[float] = 0.01


BIN_DEPTH_M: Final[float] = 0.25
BIN_WIDTH_M: Final[float] = 0.22
BIN_WALL_THICKNESS_M: Final[float] = 0.015
BIN_WALL_HEIGHT_M: Final[float] = 0.18

#: Bin drop/transfer waypoint (matches simulation.world.bin_transfer_height).
BIN_TRANSFER_HEIGHT_M: Final[float] = 0.3

# 2x2 ergonomic bin grid beside the UR5 arm (matches world.SORTING_BIN_GRID).
SORTING_BIN_CENTERS_XY: Final[tuple[tuple[float, float], ...]] = (
    (0.56, -0.74),  # Bin 1 - rigid plastics
    (0.84, -0.74),  # Bin 2 - soft plastics
    (0.56, -1.02),  # Bin 3 - cardboard & paper
    (0.84, -1.02),  # Bin 4 - metals
)

#: Full-size Bin 0 residue trough at the conveyor discharge end.
RESIDUE_BIN_CENTER_XY: Final[tuple[float, float]] = (1.04, 0.0)

#: Approximate trough floor height of Bin 0 (world.py seats it on the ground).
RESIDUE_BIN_FLOOR_HEIGHT_M: Final[float] = 0.03

#: Reachable subset of the belt around the pick station. The arm is mounted at
#: y = -0.37, so the far (y > 0.05) upstream belt edge lies outside R = 0.85 m.
CONVEYOR_PICK_ZONE_X_RANGE_M: Final[tuple[float, float]] = (-0.25, 0.05)
CONVEYOR_PICK_ZONE_Y_RANGE_M: Final[tuple[float, float]] = (-0.25, 0.05)

#: Item-top grasp height above the belt.
CONVEYOR_PICK_HEIGHT_M: Final[float] = 0.15

#: Tool-down grasp orientation (matches sim_arm.UR5_TOOL_DOWN_EULER = (pi, 0, 0)).
DEFAULT_TARGET_ROTATION_SO3: Final[
    tuple[
        tuple[float, float, float],
        tuple[float, float, float],
        tuple[float, float, float],
    ]
] = (
    (1.0, 0.0, 0.0),
    (0.0, -1.0, 0.0),
    (0.0, 0.0, -1.0),
)

#: D16 acceptance tolerances used as the D17 "reachable" definition.
REACHABILITY_DLS_CONFIG: Final[DLSConfig] = DLSConfig(
    position_tolerance_m=1e-3,
    orientation_tolerance_rad=1e-2,
    max_iterations=40,
)

#: Seed for the D17 feasibility probe. It is a limit-safe, elbow-up, wrist-down
#: posture that converges the whole operational target set (four bin centres plus
#: the active pick region) in 7-13 DLS iterations (128 total) and accepts
#: 110/111 random in-envelope poses, versus 172 iterations (max 20) and 106/111
#: for the D16 default seed.
REACHABILITY_IK_SEED: Final[tuple[float, ...]] = (0.6, -1.35, 1.5, -1.55, -1.45, 0.2)


# Camera-gantry frame (world.py mounts it at x = -0.40 over the belt).
GANTRY_FRAME_X_M: Final[float] = -0.4
GANTRY_POST_OFFSET_Y_M: Final[float] = 0.29
GANTRY_POST_HALF_SIZE_M: Final[float] = 0.012
GANTRY_FRAME_UPPER_M: Final[float] = 0.65
GANTRY_HEAD_MIN_M: Final[tuple[float, float, float]] = (-0.45, -0.32, 0.52)
GANTRY_HEAD_MAX_M: Final[tuple[float, float, float]] = (-0.35, 0.32, 0.68)

# Bin 0 discharge chute keep-out: Stream 0 residue leaves the cell by gravity.
RESIDUE_KEEPOUT_MIN_M: Final[tuple[float, float, float]] = (0.92, -0.27, 0.0)
RESIDUE_KEEPOUT_MAX_M: Final[tuple[float, float, float]] = (1.18, 0.27, 0.45)

_BIN_FLOOR_TOP_M: Final[float] = BELT_THICKNESS_M + BIN_WALL_THICKNESS_M
_BIN_WALL_TOP_M: Final[float] = BELT_THICKNESS_M + BIN_WALL_HEIGHT_M

# ---------------------------------------------------------------------------
# Reason codes and input validation
# ---------------------------------------------------------------------------


class ReachabilityReason(str, Enum):
    """Structured D17 rejection/acceptance reason codes.

    Values equal the member names, so ``reason_code.value`` is stable for JSON
    logging in Reza's unreachable-target rejection pipeline.
    """

    REACHABLE = "REACHABLE"
    OUTSIDE_ENVELOPE_RADIUS = "OUTSIDE_ENVELOPE_RADIUS"
    INSIDE_BASE_DEAD_ZONE = "INSIDE_BASE_DEAD_ZONE"
    BELOW_FLOOR = "BELOW_FLOOR"
    CONVEYOR_COLLISION = "CONVEYOR_COLLISION"
    BELOW_BELT_PLANE = "BELOW_BELT_PLANE"
    BIN_WALL_COLLISION = "BIN_WALL_COLLISION"
    BIN_FLOOR_COLLISION = "BIN_FLOOR_COLLISION"
    GANTRY_COLLISION = "GANTRY_COLLISION"
    RESIDUE_DISCHARGE_KEEPOUT = "RESIDUE_DISCHARGE_KEEPOUT"
    JOINT_LIMIT_VIOLATION = "JOINT_LIMIT_VIOLATION"
    IK_NOT_CONVERGED = "IK_NOT_CONVERGED"


def _as_point3(
    values: Sequence[float] | np.ndarray, name: str
) -> tuple[float, float, float]:
    """Validate a length-3 finite vector and return it as floats."""

    try:
        values_tuple = tuple(values)
    except TypeError as error:
        raise ValueError(f"{name} must be a 3-element sequence") from error
    if len(values_tuple) != 3:
        raise ValueError(f"{name} must contain exactly 3 values")
    try:
        x = float(values_tuple[0])
        y = float(values_tuple[1])
        z = float(values_tuple[2])
    except (TypeError, ValueError) as error:
        raise ValueError(f"{name} must contain only numeric values") from error
    if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(z)):
        raise ValueError(f"{name} must contain only finite values")
    return x, y, z


def _as_height(value: float, name: str = "height_m") -> float:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a finite positive number")
    height = float(value)
    if not math.isfinite(height) or height <= 0.0:
        raise ValueError(f"{name} must be a finite positive number")
    return height


def _as_rotation_so3(
    values: Sequence[float] | np.ndarray,
) -> tuple[
    tuple[float, float, float],
    tuple[float, float, float],
    tuple[float, float, float],
]:
    """Validate an SO(3) rotation (3x3 matrix or scalar-first quaternion).

    Mirrors the D16 rules: finite, orthonormal to ``1e-6``, determinant ``+1``.
    """

    array = np.asarray(values, dtype=np.float64)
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


@dataclass(frozen=True)
class BoxObstacle:
    """Named axis-aligned workcell keep-out volume in world coordinates (m).

    Bounds are inclusive and inflated by :attr:`clearance_m` on every axis, so a
    target must clear the solid by that margin. ``clearance_m=0`` is used for the
    conveyor belt body so that touching ``z = belt_thickness`` counts as contact.
    """

    name: str
    reason_code: ReachabilityReason
    minimum_m: tuple[float, float, float]
    maximum_m: tuple[float, float, float]
    clearance_m: float = OBSTACLE_CLEARANCE_M

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name:
            raise ValueError("BoxObstacle.name must be a non-empty string")
        if not isinstance(self.reason_code, ReachabilityReason):
            raise ValueError("BoxObstacle.reason_code must be a ReachabilityReason")
        if self.reason_code is ReachabilityReason.REACHABLE:
            raise ValueError("BoxObstacle.reason_code must be a rejection code")
        minimum = _as_point3(self.minimum_m, "BoxObstacle.minimum_m")
        maximum = _as_point3(self.maximum_m, "BoxObstacle.maximum_m")
        if any(low >= high for low, high in zip(minimum, maximum)):
            raise ValueError(
                "BoxObstacle.minimum_m must be strictly below BoxObstacle.maximum_m"
            )
        if (
            isinstance(self.clearance_m, bool)
            or not math.isfinite(float(self.clearance_m))
            or float(self.clearance_m) < 0.0
        ):
            raise ValueError("BoxObstacle.clearance_m must be a finite value >= 0")
        object.__setattr__(self, "minimum_m", minimum)
        object.__setattr__(self, "maximum_m", maximum)

    def contains(
        self,
        point: Sequence[float] | np.ndarray,
        *,
        clearance_m: float | None = None,
    ) -> bool:
        """Return ``True`` when ``point`` lies inside the inflated keep-out box."""

        x, y, z = _as_point3(point, "point")
        margin = self.clearance_m if clearance_m is None else clearance_m
        minimum = self.minimum_m
        maximum = self.maximum_m
        return (
            minimum[0] - margin <= x <= maximum[0] + margin
            and minimum[1] - margin <= y <= maximum[1] + margin
            and minimum[2] - margin <= z <= maximum[2] + margin
        )


def _sorting_bin_obstacles() -> tuple[BoxObstacle, ...]:
    """Return the floor and four wall solids of every sorting bin."""

    half_depth = BIN_DEPTH_M / 2.0
    half_width = BIN_WIDTH_M / 2.0
    wall = BIN_WALL_THICKNESS_M
    boxes: list[BoxObstacle] = []
    for index, (center_x, center_y) in enumerate(SORTING_BIN_CENTERS_XY, start=1):
        prefix = f"sorting_bin_{index}"
        boxes.append(
            BoxObstacle(
                name=f"{prefix}_floor",
                reason_code=ReachabilityReason.BIN_FLOOR_COLLISION,
                minimum_m=(
                    center_x - half_depth,
                    center_y - half_width,
                    BELT_THICKNESS_M,
                ),
                maximum_m=(
                    center_x + half_depth,
                    center_y + half_width,
                    _BIN_FLOOR_TOP_M,
                ),
            )
        )
        boxes.append(
            BoxObstacle(
                name=f"{prefix}_wall_south",
                reason_code=ReachabilityReason.BIN_WALL_COLLISION,
                minimum_m=(
                    center_x - half_depth,
                    center_y - half_width - wall,
                    BELT_THICKNESS_M,
                ),
                maximum_m=(
                    center_x + half_depth,
                    center_y - half_width,
                    _BIN_WALL_TOP_M,
                ),
            )
        )
        boxes.append(
            BoxObstacle(
                name=f"{prefix}_wall_north",
                reason_code=ReachabilityReason.BIN_WALL_COLLISION,
                minimum_m=(
                    center_x - half_depth,
                    center_y + half_width,
                    BELT_THICKNESS_M,
                ),
                maximum_m=(
                    center_x + half_depth,
                    center_y + half_width + wall,
                    _BIN_WALL_TOP_M,
                ),
            )
        )
        boxes.append(
            BoxObstacle(
                name=f"{prefix}_wall_west",
                reason_code=ReachabilityReason.BIN_WALL_COLLISION,
                minimum_m=(
                    center_x - half_depth - wall,
                    center_y - half_width,
                    BELT_THICKNESS_M,
                ),
                maximum_m=(
                    center_x - half_depth,
                    center_y + half_width,
                    _BIN_WALL_TOP_M,
                ),
            )
        )
        boxes.append(
            BoxObstacle(
                name=f"{prefix}_wall_east",
                reason_code=ReachabilityReason.BIN_WALL_COLLISION,
                minimum_m=(
                    center_x + half_depth,
                    center_y - half_width,
                    BELT_THICKNESS_M,
                ),
                maximum_m=(
                    center_x + half_depth + wall,
                    center_y + half_width,
                    _BIN_WALL_TOP_M,
                ),
            )
        )
    return tuple(boxes)


def _gantry_obstacles() -> tuple[BoxObstacle, ...]:
    """Return the camera-gantry posts and the overhead camera head solids."""

    half = GANTRY_POST_HALF_SIZE_M
    boxes: list[BoxObstacle] = []
    for label, sign in (("north", 1.0), ("south", -1.0)):
        post_y = sign * GANTRY_POST_OFFSET_Y_M
        boxes.append(
            BoxObstacle(
                name=f"camera_gantry_post_{label}",
                reason_code=ReachabilityReason.GANTRY_COLLISION,
                minimum_m=(
                    GANTRY_FRAME_X_M - half,
                    post_y - half,
                    BELT_THICKNESS_M,
                ),
                maximum_m=(
                    GANTRY_FRAME_X_M + half,
                    post_y + half,
                    GANTRY_FRAME_UPPER_M,
                ),
            )
        )
    boxes.append(
        BoxObstacle(
            name="camera_gantry_head",
            reason_code=ReachabilityReason.GANTRY_COLLISION,
            minimum_m=GANTRY_HEAD_MIN_M,
            maximum_m=GANTRY_HEAD_MAX_M,
        )
    )
    return tuple(boxes)


#: Ordered workcell keep-out volumes evaluated by the obstacle stage.
WORKCELL_OBSTACLES: Final[tuple[BoxObstacle, ...]] = (
    BoxObstacle(
        name="conveyor_belt",
        reason_code=ReachabilityReason.CONVEYOR_COLLISION,
        minimum_m=(-BELT_LENGTH_M / 2.0, -BELT_WIDTH_M / 2.0, 0.0),
        maximum_m=(BELT_LENGTH_M / 2.0, BELT_WIDTH_M / 2.0, BELT_THICKNESS_M),
        clearance_m=0.0,
    ),
    *_sorting_bin_obstacles(),
    *_gantry_obstacles(),
    BoxObstacle(
        name="residue_discharge_chute",
        reason_code=ReachabilityReason.RESIDUE_DISCHARGE_KEEPOUT,
        minimum_m=RESIDUE_KEEPOUT_MIN_M,
        maximum_m=RESIDUE_KEEPOUT_MAX_M,
    ),
)


@dataclass(frozen=True)
class ReachabilityResult:
    """Outcome of one D17 reachability query.

    ``reachable`` is ``True`` only for ``ReachabilityReason.REACHABLE`` and
    ``ik_verified`` is ``True`` only when the URDF joint-limit/DLS IK stage ran
    and passed. Every other field is diagnostic metadata for Reza's pipeline.
    """

    reachable: bool
    reason_code: ReachabilityReason
    radial_distance_m: float
    ik_verified: bool
    target_position_m: tuple[float, float, float]
    target_position_base_m: tuple[float, float, float]
    straight_line_distance_m: float
    envelope_margin_m: float
    blocking_obstacle: str | None = None
    joint_positions: tuple[float, ...] | None = None
    ik_iterations: int = 0
    ik_position_error_m: float | None = None
    ik_orientation_error_rad: float | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.reachable, bool):
            raise ValueError("ReachabilityResult.reachable must be a bool")
        if not isinstance(self.reason_code, ReachabilityReason):
            raise ValueError(
                "ReachabilityResult.reason_code must be a ReachabilityReason"
            )
        if self.reachable != (self.reason_code is ReachabilityReason.REACHABLE):
            raise ValueError(
                "ReachabilityResult.reachable must agree with reason_code REACHABLE"
            )
        if not isinstance(self.ik_verified, bool):
            raise ValueError("ReachabilityResult.ik_verified must be a bool")
        if self.ik_verified and not self.reachable:
            raise ValueError(
                "ReachabilityResult.ik_verified requires a reachable target"
            )
        if not math.isfinite(self.radial_distance_m) or self.radial_distance_m < 0.0:
            raise ValueError(
                "ReachabilityResult.radial_distance_m must be finite and >= 0"
            )
        if (
            not math.isfinite(self.straight_line_distance_m)
            or self.straight_line_distance_m < 0.0
        ):
            raise ValueError(
                "ReachabilityResult.straight_line_distance_m must be finite and >= 0"
            )
        if not math.isfinite(self.envelope_margin_m):
            raise ValueError("ReachabilityResult.envelope_margin_m must be finite")
        if self.blocking_obstacle is not None and (
            not isinstance(self.blocking_obstacle, str) or not self.blocking_obstacle
        ):
            raise ValueError(
                "ReachabilityResult.blocking_obstacle must be None or a non-empty string"
            )
        if self.joint_positions is not None:
            joints = tuple(float(value) for value in self.joint_positions)
            if len(joints) != 6:
                raise ValueError(
                    "ReachabilityResult.joint_positions must contain 6 values"
                )
            if not all(math.isfinite(value) for value in joints):
                raise ValueError("ReachabilityResult.joint_positions must be finite")
            object.__setattr__(self, "joint_positions", joints)
        has_ik_metadata = self.joint_positions is not None
        has_ik_errors = (
            self.ik_position_error_m is not None
            and self.ik_orientation_error_rad is not None
        )
        if has_ik_metadata != has_ik_errors:
            raise ValueError(
                "ReachabilityResult IK metadata must be all present or all absent"
            )
        for name, value in (
            ("ik_position_error_m", self.ik_position_error_m),
            ("ik_orientation_error_rad", self.ik_orientation_error_rad),
        ):
            if value is not None and (not math.isfinite(value) or value < 0.0):
                raise ValueError(f"ReachabilityResult.{name} must be finite and >= 0")
        if (
            isinstance(self.ik_iterations, bool)
            or not isinstance(self.ik_iterations, Integral)
            or self.ik_iterations < 0
        ):
            raise ValueError("ReachabilityResult.ik_iterations must be an integer >= 0")
        object.__setattr__(self, "ik_iterations", int(self.ik_iterations))

    @property
    def rejected(self) -> bool:
        """Return ``True`` when the target was rejected for any reason."""

        return not self.reachable

    def to_dict(self) -> dict[str, object]:
        """Return a JSON-serializable snapshot of the result."""

        return {
            "reachable": self.reachable,
            "reason_code": self.reason_code.value,
            "radial_distance_m": self.radial_distance_m,
            "ik_verified": self.ik_verified,
            "envelope_margin_m": self.envelope_margin_m,
            "straight_line_distance_m": self.straight_line_distance_m,
            "target_position_m": list(self.target_position_m),
            "target_position_base_m": list(self.target_position_base_m),
            "blocking_obstacle": self.blocking_obstacle,
            "joint_positions": (
                None if self.joint_positions is None else list(self.joint_positions)
            ),
            "ik_iterations": self.ik_iterations,
            "ik_position_error_m": self.ik_position_error_m,
            "ik_orientation_error_rad": self.ik_orientation_error_rad,
        }


@dataclass(frozen=True)
class TargetCandidate:
    """One candidate grasp pose in world metres, with an optional SO(3) pose."""

    position_m: tuple[float, float, float]
    rotation_so3: Sequence[float] | np.ndarray | None = None
    label: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "position_m",
            _as_point3(self.position_m, "TargetCandidate.position_m"),
        )
        if self.rotation_so3 is not None:
            object.__setattr__(
                self, "rotation_so3", _as_rotation_so3(self.rotation_so3)
            )
        if not isinstance(self.label, str):
            raise ValueError("TargetCandidate.label must be a string")


def _joints_within_limits(joint_positions: Sequence[float]) -> bool:
    """Return ``True`` when every joint value is inside the URDF limits."""

    return all(
        lower <= value <= upper
        for value, (lower, upper) in zip(joint_positions, UR5_JOINT_LIMITS)
    )


@dataclass(frozen=True)
class WorkspaceEnvelope:
    """Configurable D17 reachability filter for the primary UR5 picking arm."""

    base_position_m: tuple[float, float, float] = UR5_BASE_WORLD_POSITION_M
    operational_radius_m: float = OPERATIONAL_REACH_RADIUS_M
    inner_dead_zone_radius_m: float = INNER_DEAD_ZONE_RADIUS_M
    minimum_target_height_m: float = MIN_TARGET_HEIGHT_M
    obstacles: tuple[BoxObstacle, ...] = WORKCELL_OBSTACLES
    ik_config: DLSConfig = REACHABILITY_DLS_CONFIG

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "base_position_m",
            _as_point3(self.base_position_m, "WorkspaceEnvelope.base_position_m"),
        )
        if (
            not math.isfinite(self.operational_radius_m)
            or self.operational_radius_m <= 0.0
        ):
            raise ValueError(
                "WorkspaceEnvelope.operational_radius_m must be finite and > 0"
            )
        if (
            not math.isfinite(self.inner_dead_zone_radius_m)
            or self.inner_dead_zone_radius_m < 0.0
            or self.inner_dead_zone_radius_m >= self.operational_radius_m
        ):
            raise ValueError(
                "WorkspaceEnvelope.inner_dead_zone_radius_m must be finite, >= 0 "
                "and below operational_radius_m"
            )
        if (
            not math.isfinite(self.minimum_target_height_m)
            or self.minimum_target_height_m < 0.0
        ):
            raise ValueError(
                "WorkspaceEnvelope.minimum_target_height_m must be finite and >= 0"
            )
        obstacles = tuple(self.obstacles)
        if not obstacles:
            raise ValueError("WorkspaceEnvelope.obstacles must not be empty")
        if not all(isinstance(item, BoxObstacle) for item in obstacles):
            raise ValueError("WorkspaceEnvelope.obstacles must be BoxObstacle volumes")
        names = [item.name for item in obstacles]
        if len(set(names)) != len(names):
            raise ValueError("WorkspaceEnvelope.obstacles names must be unique")
        object.__setattr__(self, "obstacles", obstacles)
        if not isinstance(self.ik_config, DLSConfig):
            raise ValueError("WorkspaceEnvelope.ik_config must be a DLSConfig")

    # -- frame helpers ----------------------------------------------------

    def to_base_frame(self, position_m: Sequence[float] | np.ndarray) -> np.ndarray:
        """Return a world position expressed in the UR5 base frame ``{R1}``."""

        x, y, z = _as_point3(position_m, "position_m")
        base_x, base_y, base_z = self.base_position_m
        return np.array((x - base_x, y - base_y, z - base_z), dtype=np.float64)

    def to_world_frame(
        self, position_base_m: Sequence[float] | np.ndarray
    ) -> np.ndarray:
        """Return a ``{R1}`` base-frame position expressed in world coordinates."""

        x, y, z = _as_point3(position_base_m, "position_base_m")
        base_x, base_y, base_z = self.base_position_m
        return np.array((x + base_x, y + base_y, z + base_z), dtype=np.float64)

    def radial_distance_m(self, position_m: Sequence[float] | np.ndarray) -> float:
        """Return the horizontal distance from the base column axis (metres)."""

        x, y, _ = _as_point3(position_m, "position_m")
        base_x, base_y, _ = self.base_position_m
        return math.hypot(x - base_x, y - base_y)

    # -- stages -----------------------------------------------------------

    def _static_verdict(
        self, point: tuple[float, float, float], radial_distance_m: float
    ) -> tuple[ReachabilityReason, str | None]:
        """Classify ``point`` against the floor, obstacle, and envelope stages.

        Keep-out volumes are evaluated before the radial envelope so a candidate
        that lies inside a named workcell solid reports that specific reason
        code (belt, bin, gantry, residue chute) instead of a generic range code.
        """

        if point[2] < 0.0:
            return ReachabilityReason.BELOW_FLOOR, None
        for obstacle in self.obstacles:
            if obstacle.contains(point):
                return obstacle.reason_code, obstacle.name
        if radial_distance_m > self.operational_radius_m + _GEOMETRY_EPSILON_M:
            return ReachabilityReason.OUTSIDE_ENVELOPE_RADIUS, None
        if radial_distance_m < self.inner_dead_zone_radius_m - _GEOMETRY_EPSILON_M:
            return ReachabilityReason.INSIDE_BASE_DEAD_ZONE, None
        if point[2] < self.minimum_target_height_m - _GEOMETRY_EPSILON_M:
            return ReachabilityReason.BELOW_BELT_PLANE, None
        return ReachabilityReason.REACHABLE, None

    def static_rejection(
        self, position_m: Sequence[float] | np.ndarray
    ) -> tuple[ReachabilityReason, str | None]:
        """Return the geometric/obstacle verdict without running IK.

        This is the fast pre-filter used to drop candidates before the DLS IK
        stage. The second element names the blocking obstacle, if any.
        """

        point = _as_point3(position_m, "position_m")
        base_x, base_y, _ = self.base_position_m
        radial = math.hypot(point[0] - base_x, point[1] - base_y)
        return self._static_verdict(point, radial)

    def evaluate(
        self,
        target_position_m: Sequence[float] | np.ndarray,
        target_rotation_so3: Sequence[float] | np.ndarray | None = None,
        *,
        verify_ik: bool = True,
        q_init: Sequence[float] | np.ndarray | None = None,
    ) -> ReachabilityResult:
        """Classify one candidate target pose and return a structured result."""

        world = _as_point3(target_position_m, "target_position_m")
        rotation = (
            None
            if target_rotation_so3 is None
            else _as_rotation_so3(target_rotation_so3)
        )
        base_x, base_y, base_z = self.base_position_m
        offset_x = world[0] - base_x
        offset_y = world[1] - base_y
        offset_z = world[2] - base_z
        radial = math.hypot(offset_x, offset_y)
        straight = math.sqrt(
            offset_x * offset_x + offset_y * offset_y + offset_z * offset_z
        )

        reason, blocking_obstacle = self._static_verdict(world, radial)
        solution = None
        ik_verified = False
        if reason is ReachabilityReason.REACHABLE and verify_ik:
            rotation_matrix = np.asarray(
                DEFAULT_TARGET_ROTATION_SO3 if rotation is None else rotation,
                dtype=np.float64,
            )
            solution = solve_dls_ik(
                (offset_x, offset_y, offset_z),
                rotation_matrix,
                q_init=REACHABILITY_IK_SEED if q_init is None else q_init,
                config=self.ik_config,
            )
            if not _joints_within_limits(solution.joint_positions):
                reason = ReachabilityReason.JOINT_LIMIT_VIOLATION
            elif not solution.success:
                reason = ReachabilityReason.IK_NOT_CONVERGED
            else:
                ik_verified = True

        return ReachabilityResult(
            reachable=reason is ReachabilityReason.REACHABLE,
            reason_code=reason,
            radial_distance_m=radial,
            ik_verified=ik_verified,
            target_position_m=world,
            target_position_base_m=(offset_x, offset_y, offset_z),
            straight_line_distance_m=straight,
            envelope_margin_m=self.operational_radius_m - radial,
            blocking_obstacle=blocking_obstacle,
            joint_positions=None if solution is None else solution.joint_positions,
            ik_iterations=0 if solution is None else solution.iterations,
            ik_position_error_m=(
                None if solution is None else solution.position_error_m
            ),
            ik_orientation_error_rad=(
                None if solution is None else solution.orientation_error_rad
            ),
        )

    def is_target_reachable(
        self,
        target_position_m: Sequence[float] | np.ndarray,
        target_rotation_so3: Sequence[float] | np.ndarray | None = None,
        *,
        verify_ik: bool = True,
        q_init: Sequence[float] | np.ndarray | None = None,
    ) -> ReachabilityResult:
        """Method form of :func:`is_target_reachable` bound to this envelope."""

        return self.evaluate(
            target_position_m,
            target_rotation_so3,
            verify_ik=verify_ik,
            q_init=q_init,
        )

    def filter_targets(
        self,
        targets: Iterable[TargetInput],
        *,
        verify_ik: bool = True,
        q_init: Sequence[float] | np.ndarray | None = None,
        include_rejected: bool = False,
    ) -> list[ReachabilityResult]:
        """Method form of :func:`filter_reachable_targets` for this envelope."""

        return filter_reachable_targets(
            targets,
            verify_ik=verify_ik,
            q_init=q_init,
            include_rejected=include_rejected,
            workspace=self,
        )


# ---------------------------------------------------------------------------
# Module-level (default) API and target helpers
# ---------------------------------------------------------------------------

#: Position input accepted by the public helpers (world metres, length 3).
PositionInput = Sequence[float] | np.ndarray
#: Rotation input accepted by the public helpers (SO(3) matrix or quaternion).
RotationInput = Sequence[float] | np.ndarray
#: One batch-filter input: a candidate record, a ``(position, rotation)`` pair,
#: or a bare length-3 world position.
TargetInput = (
    TargetCandidate | tuple[PositionInput, RotationInput | None] | PositionInput
)

#: The documented workcell envelope used when no override is supplied.
DEFAULT_WORKSPACE: Final[WorkspaceEnvelope] = WorkspaceEnvelope()


def is_target_reachable(
    target_position_m: PositionInput,
    target_rotation_so3: RotationInput | None = None,
    *,
    verify_ik: bool = True,
    q_init: Sequence[float] | np.ndarray | None = None,
    workspace: WorkspaceEnvelope | None = None,
) -> ReachabilityResult:
    """Classify one candidate target pose against the D17 workspace envelope.

    ``target_position_m`` is a world-frame position in metres. When
    ``target_rotation_so3`` is omitted the documented tool-down grasp
    orientation is used for IK verification. Set ``verify_ik=False`` for the
    sub-millisecond geometric/obstacle pre-filter.

    Returns a :class:`ReachabilityResult` for every valid query (including
    rejections); raises ``ValueError`` only for invalid input.
    """

    envelope = DEFAULT_WORKSPACE if workspace is None else workspace
    return envelope.evaluate(
        target_position_m,
        target_rotation_so3,
        verify_ik=verify_ik,
        q_init=q_init,
    )


def _coerce_target(target: object) -> tuple[PositionInput, RotationInput | None]:
    """Normalize one batch item to a ``(position, rotation)`` pair.

    Accepted forms: :class:`TargetCandidate`, a ``(position, rotation)`` pair,
    or a bare length-3 position (which uses the default tool-down rotation).
    """

    if isinstance(target, TargetCandidate):
        return target.position_m, target.rotation_so3
    try:
        values = tuple(target)  # type: ignore[arg-type]
    except TypeError as error:
        raise ValueError(
            "each target must be a TargetCandidate, a (position, rotation) pair, "
            "or a 3-element position"
        ) from error
    if len(values) == 2:
        return values[0], values[1]
    if len(values) == 3:
        return values, None
    raise ValueError(
        "each target must be a TargetCandidate, a (position, rotation) pair, "
        "or a 3-element position"
    )


def filter_reachable_targets(
    targets: Iterable[TargetInput],
    *,
    verify_ik: bool = True,
    q_init: Sequence[float] | np.ndarray | None = None,
    include_rejected: bool = False,
    workspace: WorkspaceEnvelope | None = None,
) -> list[ReachabilityResult]:
    """Classify a batch of candidate targets, preserving input order.

    Each item may be a :class:`TargetCandidate`, a ``(position, rotation)``
    pair, or a bare length-3 world position (default tool-down rotation).

    With ``include_rejected=False`` (default) only reachable targets are
    returned, which is the direct "keep the pickable candidates" filter Reza's
    D17 pipeline needs. Pass ``include_rejected=True`` to obtain one
    :class:`ReachabilityResult` per input (reason codes included).
    """

    envelope = DEFAULT_WORKSPACE if workspace is None else workspace
    try:
        iterator = iter(targets)
    except TypeError as error:
        raise ValueError("targets must be an iterable of candidates") from error
    results: list[ReachabilityResult] = []
    for target in iterator:
        position, rotation = _coerce_target(target)
        result = envelope.evaluate(
            position,
            rotation,
            verify_ik=verify_ik,
            q_init=q_init,
        )
        if result.reachable or include_rejected:
            results.append(result)
    return results


def sorting_bin_center_world(
    bin_number: int,
    *,
    height_m: float = BIN_TRANSFER_HEIGHT_M,
) -> tuple[float, float, float]:
    """Return the world centre of sorting bin ``1..4`` at ``height_m``.

    The default height is the workcell's ``0.30 m`` transfer waypoint, which
    clears the ``0.28 m`` bin walls.
    """

    if isinstance(bin_number, bool) or not isinstance(bin_number, Integral):
        raise ValueError("bin_number must be an integer in 1..4")
    index = int(bin_number)
    if index not in range(1, len(SORTING_BIN_CENTERS_XY) + 1):
        raise ValueError("bin_number must be an integer in 1..4")
    height = _as_height(height_m)
    center_x, center_y = SORTING_BIN_CENTERS_XY[index - 1]
    return center_x, center_y, height


def sorting_bin_centers_world(
    *, height_m: float = BIN_TRANSFER_HEIGHT_M
) -> tuple[tuple[float, float, float], ...]:
    """Return the world centres of all four sorting bins at ``height_m``."""

    return tuple(
        sorting_bin_center_world(index, height_m=height_m)
        for index in range(1, len(SORTING_BIN_CENTERS_XY) + 1)
    )


def residue_bin_center_world(
    *, height_m: float = RESIDUE_BIN_FLOOR_HEIGHT_M
) -> tuple[float, float, float]:
    """Return the world centre of the ``Bin 0`` residue trough.

    The trough is inside the discharge-chute keep-out, so this pose is always
    rejected; the helper exists so Reza's pipeline and the tests can assert that
    deterministically.
    """

    height = _as_height(height_m)
    center_x, center_y = RESIDUE_BIN_CENTER_XY
    return center_x, center_y, height


def belt_pick_zone_targets(
    *,
    height_m: float = CONVEYOR_PICK_HEIGHT_M,
    steps: int = 3,
    rotation_so3: RotationInput | None = None,
) -> tuple[TargetCandidate, ...]:
    """Return a grid of target candidates over the active conveyor pick region."""

    if isinstance(steps, bool) or not isinstance(steps, Integral) or int(steps) < 2:
        raise ValueError("steps must be an integer >= 2")
    height = _as_height(height_m)
    count = int(steps)
    x_low, x_high = CONVEYOR_PICK_ZONE_X_RANGE_M
    y_low, y_high = CONVEYOR_PICK_ZONE_Y_RANGE_M
    x_step = (x_high - x_low) / float(count - 1)
    y_step = (y_high - y_low) / float(count - 1)
    candidates: list[TargetCandidate] = []
    for x_index in range(count):
        for y_index in range(count):
            position = (
                x_low + x_step * x_index,
                y_low + y_step * y_index,
                height,
            )
            candidates.append(
                TargetCandidate(
                    position,
                    rotation_so3,
                    label=f"belt_pick_{x_index}_{y_index}",
                )
            )
    return tuple(candidates)
