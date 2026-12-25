"""D22 - Reprojection accuracy audit and 8-stage RGB-D / PCA suction pose selection.

The module consumes the accepted D21 calibration
(:mod:`simulation.rgbd_calibration`) and turns one masked RGB-D item into a
schema v3.1 suction grasp pose. The eight stages are:

1. planar ``(X, Y)`` localisation through :class:`PlanarHomographyCalibration`;
2. plane-relative ``Z`` from the 90th-95th percentile of valid depth samples;
3. masked visible-surface point cloud with belt points stripped
   (``h(P) > h_min``);
4. candidate generation seeded at the OBB centre plus interior mask
   candidates, each evaluated over a window at least as wide as the pad
   contact diameter ``D``;
5. local PCA surface normal (smallest-eigenvalue eigenvector oriented toward
   the camera) with normal variance and flatness;
6. nine-point candidate rejection filter;
7. composite score
   ``S = w1*C_contact + w2*C_flat + w3*C_depth + w4*C_edge + w5*C_clearance
   - w6*C_tilt`` and the :class:`GraspPoseDescriptor`;
8. structured ``NO_VALID_GRASP_CANDIDATE`` rejection with a recommended
   fallback action - the OBB centre is never a forced fallback grasp.

Grasp poses are expressed in the metric belt frame ``{B}`` recovered from the
D21 homography and plane: origin at belt corner ``(0, 0)``, ``+X`` along the
``1.8 m`` length, ``+Y`` across the ``0.5 m`` width and ``+Z`` along the
outward plane normal toward the camera. The ``{B} -> {R1}`` mounting transform
is a fixed D06/D18 workcell constant, so the frame is exposed explicitly
instead of being guessed here.

The module never imports PyBullet, never writes files or a database, and never
mutates a D01-D21 module.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum
from typing import Final

import cv2
import numpy as np

from .rgbd_calibration import (
    BELT_LENGTH_M,
    BELT_WIDTH_M,
    HOMOGRAPHY_MAX_ERROR_LIMIT_MM,
    HOMOGRAPHY_MEAN_ERROR_LIMIT_MM,
    CameraIntrinsics,
    ConveyorPlane,
    PlanarHomographyCalibration,
    back_project_depth,
    median_denoise_depth,
)

__all__ = [
    "BELT_FRAME_ID",
    "D22_SCHEMA_VERSION",
    "DEFAULT_MAX_TILT_RAD",
    "DEFAULT_PAD_DIAMETER_M",
    "DEFAULT_WEIGHTS",
    "NO_VALID_GRASP_CANDIDATE",
    "REJECTION_CODE_REPROJECTION",
    "REPROJECTION_MAX_LIMIT_MM",
    "REPROJECTION_MEAN_LIMIT_MM",
    "BeltFrame",
    "CandidateSource",
    "FallbackAction",
    "GraspCandidate",
    "GraspPoseDescriptor",
    "GraspSelection",
    "ObjectPointCloud",
    "ObbFootprint",
    "RejectionReason",
    "ReprojectionGridReport",
    "SelectionStatus",
    "SuctionGraspConfig",
    "SuctionGraspEngine",
    "SurfaceModel",
    "build_belt_frame",
    "extract_object_point_cloud",
    "fit_local_surface",
    "recommend_fallback_action",
    "select_suction_grasp",
    "tool_rotation_from_grasp",
    "verify_reprojection_grid",
]

#: Command-contract schema produced by this module (roadmap v3.1).
D22_SCHEMA_VERSION: Final[str] = "3.1"
#: Structured Stage 8 rejection code.
NO_VALID_GRASP_CANDIDATE: Final[str] = "NO_VALID_GRASP_CANDIDATE"
#: Stage 1 rejection code used when the reprojection audit fails.
REJECTION_CODE_REPROJECTION: Final[str] = "REPROJECTION_ACCURACY_REJECTED"
#: Identifier of the metric belt frame carried by every descriptor.
BELT_FRAME_ID: Final[str] = "belt_plane_frame"
#: Appendix I.1 reprojection gate re-used from D21.
REPROJECTION_MEAN_LIMIT_MM: Final[float] = HOMOGRAPHY_MEAN_ERROR_LIMIT_MM
#: Appendix I.1 reprojection gate re-used from D21.
REPROJECTION_MAX_LIMIT_MM: Final[float] = HOMOGRAPHY_MAX_ERROR_LIMIT_MM
#: Initial suction pad contact diameter (Open Item #3, tuned only in D47).
DEFAULT_PAD_DIAMETER_M: Final[float] = 0.020
#: Initial composite-scoring weights ``w1..w6`` (Open Item #3).
DEFAULT_WEIGHTS: Final[tuple[float, ...]] = (0.30, 0.25, 0.15, 0.15, 0.10, 0.05)
#: Gripper tilt bound; matches ``sim_gripper.GripperConfig.max_tilt_rad``.
DEFAULT_MAX_TILT_RAD: Final[float] = 0.5236
#: Roadmap 90th-95th belt-height percentile window (lower bound).
MIN_HEIGHT_PERCENTILE: Final[float] = 90.0
#: Roadmap 90th-95th belt-height percentile window (upper bound).
MAX_HEIGHT_PERCENTILE: Final[float] = 95.0
#: Number of stage 6 rejection criteria.
REJECTION_CRITERIA_COUNT: Final[int] = 9

_EPS = 1e-9
#: Padding (pixels) around an object ROI for the pad-disk gather kernels.
_DISK_PADDING_PX: Final[int] = 12
#: Cached pad-disk offset kernels keyed by integer radius.
_DISK_KERNELS: dict[int, tuple[np.ndarray, np.ndarray]] = {}


# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------


class CandidateSource(str, Enum):
    """Provenance of a suction candidate (stage 4: the OBB centre is a seed)."""

    OBB_CENTER = "OBB_CENTER"
    INTERIOR_MASK = "INTERIOR_MASK"


class SelectionStatus(str, Enum):
    """Stage 7/8 outcome of one object."""

    SELECTED = "SELECTED"
    REJECTED = "REJECTED"


class FallbackAction(str, Enum):
    """Stage 8 recommended fallback actions (never an OBB-centre pick)."""

    RE_EVALUATE_NEXT_FRAME = "RE_EVALUATE_NEXT_FRAME"
    ADJUST_TIMING = "ADJUST_TIMING"
    ROUTE_TO_RESIDUE_BYPASS = "ROUTE_TO_RESIDUE_BYPASS"


class RejectionReason(str, Enum):
    """The nine stage 6 rejection criteria plus one structural guard."""

    INSUFFICIENT_POINTS = "INSUFFICIENT_POINTS"
    LOW_PAD_COVERAGE = "LOW_PAD_COVERAGE"
    HIGH_NORMAL_VARIANCE = "HIGH_NORMAL_VARIANCE"
    EDGE_MARGIN = "EDGE_MARGIN"
    DISCONTINUITY = "DISCONTINUITY"
    LOW_DEPTH_RELIABILITY = "LOW_DEPTH_RELIABILITY"
    APPROACH_CORRIDOR_BLOCKED = "APPROACH_CORRIDOR_BLOCKED"
    TILT_LIMIT = "TILT_LIMIT"
    INSUFFICIENT_CONTACT_AREA = "INSUFFICIENT_CONTACT_AREA"
    DEGENERATE_LOCAL_SURFACE = "DEGENERATE_LOCAL_SURFACE"


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------


def _require_finite(value: float, name: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as error:
        raise ValueError(f"{name} must be a finite number") from error
    if not math.isfinite(number):
        raise ValueError(f"{name} must be a finite number")
    return number


def _require_int(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer")
    return value


def _require_range(
    value: float,
    low: float,
    high: float,
    name: str,
    *,
    low_exclusive: bool = False,
    high_exclusive: bool = False,
) -> float:
    number = _require_finite(value, name)
    if low_exclusive:
        if number <= low:
            raise ValueError(f"{name} must be greater than {low}")
    elif number < low:
        raise ValueError(f"{name} must be at least {low}")
    if high_exclusive:
        if number >= high:
            raise ValueError(f"{name} must be less than {high}")
    elif number > high:
        raise ValueError(f"{name} must be at most {high}")
    return number


def _require_vector3(value: Sequence[float], name: str) -> tuple[float, float, float]:
    if len(value) != 3:
        raise ValueError(f"{name} must contain three coordinates")
    return (
        _require_finite(value[0], f"{name} x"),
        _require_finite(value[1], f"{name} y"),
        _require_finite(value[2], f"{name} z"),
    )


def _require_unit_vector(
    value: Sequence[float], name: str
) -> tuple[float, float, float]:
    x, y, z = _require_vector3(value, name)
    magnitude = math.sqrt(x * x + y * y + z * z)
    if abs(magnitude - 1.0) > 1e-6:
        raise ValueError(f"{name} must be a unit vector")
    return (x, y, z)


def _clip01(value: float) -> float:
    if not math.isfinite(value):
        raise ValueError("normalised score terms must be finite")
    return min(1.0, max(0.0, float(value)))


def _angle_between_rad(first: np.ndarray, second: np.ndarray) -> float:
    cosine = float(np.clip(float(np.dot(first, second)), -1.0, 1.0))
    return math.acos(cosine)


def _points_array(points: np.ndarray, name: str) -> np.ndarray:
    array = np.asarray(points, dtype=np.float64)
    if array.ndim == 1:
        array = array.reshape(-1, 3)
    if array.ndim != 2 or array.shape[1] != 3:
        raise ValueError(f"{name} must be an (N, 3) array")
    if array.shape[0] == 0:
        raise ValueError(f"{name} must contain at least one point")
    if not np.all(np.isfinite(array)):
        raise ValueError(f"{name} must be finite")
    return array


def _validate_depth_and_mask(
    depth: np.ndarray, mask: np.ndarray | None, camera: CameraIntrinsics
) -> tuple[np.ndarray, np.ndarray | None]:
    if not isinstance(camera, CameraIntrinsics):
        raise ValueError("camera must be a CameraIntrinsics")
    depth_array = np.asarray(depth)
    if depth_array.ndim != 2:
        raise ValueError("depth must be a 2-D array")
    expected = (camera.height, camera.width)
    if depth_array.shape != expected:
        raise ValueError(
            f"depth shape {depth_array.shape} does not match camera shape {expected}"
        )
    if mask is None:
        return depth_array, None
    mask_array = np.asarray(mask)
    if mask_array.shape != depth_array.shape:
        raise ValueError("mask shape must match the depth image")
    return depth_array, mask_array.astype(bool)


# ---------------------------------------------------------------------------
# Configuration (Open Item #3: initial placeholders, not empirically tuned)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SuctionGraspConfig:
    """Validated D22 parameters for the eight-stage suction pipeline.

    The pad diameter, the height percentile, the edge-margin factor and the
    weights ``w1..w6`` are the roadmap's Open Item #3 placeholders. They are
    explicit, validated and documented so D22/D47 can replace them with
    empirically calibrated values instead of hard-coded magic numbers.
    """

    pad_diameter_m: float = DEFAULT_PAD_DIAMETER_M
    height_percentile: float = 95.0
    min_height_m: float = 0.003
    neighborhood_radius_m: float = 0.015
    min_valid_points: int = 12
    min_pad_contact_coverage: float = 0.55
    max_normal_variance_deg: float = 12.0
    edge_margin_factor: float = 0.75
    min_edge_margin_mm: float = 8.0
    max_step_mm: float = 4.0
    max_hole_fraction: float = 0.35
    min_depth_confidence: float = 0.30
    min_valid_depth_ratio: float = 0.5
    min_local_valid_ratio: float = 0.5
    min_contact_area_ratio: float = 0.35
    max_grasp_height_m: float = 0.30
    max_height_deviation_m: float = 0.015
    max_tilt_rad: float = DEFAULT_MAX_TILT_RAD
    approach_clearance_m: float = 0.050
    corridor_radius_margin_m: float = 0.002
    weights: tuple[float, ...] = DEFAULT_WEIGHTS
    min_ttg_for_adjust_timing_ms: float = 150.0
    candidate_grid_size: int = 3
    candidate_budget: int = 3

    def __post_init__(self) -> None:
        if _require_finite(self.pad_diameter_m, "pad_diameter_m") <= 0.0:
            raise ValueError("pad_diameter_m must be positive")
        _require_range(
            self.height_percentile,
            MIN_HEIGHT_PERCENTILE,
            MAX_HEIGHT_PERCENTILE,
            "height_percentile",
        )
        if _require_finite(self.min_height_m, "min_height_m") <= 0.0:
            raise ValueError("min_height_m must be positive")
        radius = _require_finite(self.neighborhood_radius_m, "neighborhood_radius_m")
        if radius <= 0.0:
            raise ValueError("neighborhood_radius_m must be positive")
        if 2.0 * radius < self.pad_diameter_m:
            raise ValueError(
                "neighborhood window diameter must be at least the pad diameter"
            )
        if _require_int(self.min_valid_points, "min_valid_points") < 3:
            raise ValueError("min_valid_points must be at least three")
        _require_range(
            self.min_pad_contact_coverage, 0.0, 1.0, "min_pad_contact_coverage"
        )
        _require_range(
            self.max_normal_variance_deg,
            0.0,
            90.0,
            "max_normal_variance_deg",
            low_exclusive=True,
        )
        _require_range(
            self.edge_margin_factor, 0.0, 2.0, "edge_margin_factor", low_exclusive=True
        )
        if _require_finite(self.min_edge_margin_mm, "min_edge_margin_mm") < 0.0:
            raise ValueError("min_edge_margin_mm must be non-negative")
        if _require_finite(self.max_step_mm, "max_step_mm") <= 0.0:
            raise ValueError("max_step_mm must be positive")
        _require_range(self.max_hole_fraction, 0.0, 1.0, "max_hole_fraction")
        _require_range(self.min_depth_confidence, 0.0, 1.0, "min_depth_confidence")
        _require_range(self.min_valid_depth_ratio, 0.0, 1.0, "min_valid_depth_ratio")
        _require_range(self.min_local_valid_ratio, 0.0, 1.0, "min_local_valid_ratio")
        _require_range(self.min_contact_area_ratio, 0.0, 1.0, "min_contact_area_ratio")
        maximum_height = _require_finite(self.max_grasp_height_m, "max_grasp_height_m")
        if maximum_height <= self.min_height_m:
            raise ValueError("max_grasp_height_m must exceed min_height_m")
        if (
            _require_finite(self.max_height_deviation_m, "max_height_deviation_m")
            <= 0.0
        ):
            raise ValueError("max_height_deviation_m must be positive")
        _require_range(
            self.max_tilt_rad, 0.0, math.pi, "max_tilt_rad", low_exclusive=True
        )
        if _require_finite(self.approach_clearance_m, "approach_clearance_m") <= 0.0:
            raise ValueError("approach_clearance_m must be positive")
        if (
            _require_finite(self.corridor_radius_margin_m, "corridor_radius_margin_m")
            < 0.0
        ):
            raise ValueError("corridor_radius_margin_m must be non-negative")
        weights = tuple(self.weights)
        if len(weights) != 6:
            raise ValueError("weights must contain exactly six values (w1..w6)")
        if any(_require_finite(value, "weight") < 0.0 for value in weights):
            raise ValueError("weights must be non-negative")
        if (
            _require_finite(
                self.min_ttg_for_adjust_timing_ms, "min_ttg_for_adjust_timing_ms"
            )
            < 0.0
        ):
            raise ValueError("min_ttg_for_adjust_timing_ms must be non-negative")
        grid = _require_int(self.candidate_grid_size, "candidate_grid_size")
        if grid < 3 or grid % 2 == 0:
            raise ValueError("candidate_grid_size must be an odd integer of at least 3")
        budget = _require_int(self.candidate_budget, "candidate_budget")
        if not 1 <= budget <= grid * grid:
            raise ValueError("candidate_budget must be between 1 and grid_size ** 2")
        object.__setattr__(self, "weights", weights)

    @property
    def pad_radius_m(self) -> float:
        """Pad contact radius ``D / 2`` in metres."""
        return self.pad_diameter_m / 2.0

    @property
    def neighborhood_diameter_m(self) -> float:
        """Stage 4 window diameter; documented to be at least ``D``."""
        return 2.0 * self.neighborhood_radius_m

    @property
    def edge_margin_mm(self) -> float:
        """Distance-transform edge margin, ``max(factor * D, floor)``."""
        return (
            max(
                self.edge_margin_factor * self.pad_diameter_m,
                0.001 * self.min_edge_margin_mm,
            )
            * 1000.0
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "pad_diameter_m": float(self.pad_diameter_m),
            "pad_radius_m": float(self.pad_radius_m),
            "height_percentile": float(self.height_percentile),
            "min_height_m": float(self.min_height_m),
            "neighborhood_radius_m": float(self.neighborhood_radius_m),
            "neighborhood_diameter_m": float(self.neighborhood_diameter_m),
            "min_valid_points": int(self.min_valid_points),
            "min_pad_contact_coverage": float(self.min_pad_contact_coverage),
            "max_normal_variance_deg": float(self.max_normal_variance_deg),
            "edge_margin_factor": float(self.edge_margin_factor),
            "edge_margin_mm": float(self.edge_margin_mm),
            "min_edge_margin_mm": float(self.min_edge_margin_mm),
            "max_step_mm": float(self.max_step_mm),
            "max_hole_fraction": float(self.max_hole_fraction),
            "min_depth_confidence": float(self.min_depth_confidence),
            "min_valid_depth_ratio": float(self.min_valid_depth_ratio),
            "min_local_valid_ratio": float(self.min_local_valid_ratio),
            "min_contact_area_ratio": float(self.min_contact_area_ratio),
            "max_grasp_height_m": float(self.max_grasp_height_m),
            "max_height_deviation_m": float(self.max_height_deviation_m),
            "max_tilt_rad": float(self.max_tilt_rad),
            "approach_clearance_m": float(self.approach_clearance_m),
            "corridor_radius_margin_m": float(self.corridor_radius_margin_m),
            "weights": [float(value) for value in self.weights],
            "min_ttg_for_adjust_timing_ms": float(self.min_ttg_for_adjust_timing_ms),
            "candidate_grid_size": int(self.candidate_grid_size),
            "candidate_budget": int(self.candidate_budget),
        }


# ---------------------------------------------------------------------------
# OBB footprint (stage 1/4 input)
# ---------------------------------------------------------------------------


def _polygon_area(points: np.ndarray) -> float:
    x = points[:, 0]
    y = points[:, 1]
    return float(abs(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))) / 2.0


@dataclass(frozen=True)
class ObbFootprint:
    """Four pixel corners of an oriented bounding box in polygon order."""

    corners_px: tuple[tuple[float, float], ...]

    def __post_init__(self) -> None:
        corners = tuple(self.corners_px)
        if len(corners) != 4:
            raise ValueError("an OBB footprint requires exactly four corners")
        resolved: list[tuple[float, float]] = []
        for corner in corners:
            if len(corner) != 2:
                raise ValueError("each OBB corner must contain two coordinates")
            resolved.append(
                (
                    _require_finite(corner[0], "OBB corner u"),
                    _require_finite(corner[1], "OBB corner v"),
                )
            )
        if _polygon_area(np.asarray(resolved, dtype=np.float64)) <= _EPS:
            raise ValueError("OBB corners must enclose a non-zero area")
        object.__setattr__(self, "corners_px", tuple(resolved))

    @property
    def center_px(self) -> tuple[float, float]:
        """Geometric centre - a stage 4 search seed only, never a fallback."""
        points = np.asarray(self.corners_px, dtype=np.float64)
        centre = points.mean(axis=0)
        return (float(centre[0]), float(centre[1]))

    @property
    def area_px(self) -> float:
        return _polygon_area(np.asarray(self.corners_px, dtype=np.float64))

    def as_array(self) -> np.ndarray:
        return np.asarray(self.corners_px, dtype=np.float64)

    @classmethod
    def from_normalized_corners(
        cls, corners: Sequence[float], width: int, height: int
    ) -> ObbFootprint:
        if len(corners) != 8:
            raise ValueError("normalized OBB corners must contain eight values")
        if width <= 0 or height <= 0:
            raise ValueError("image width and height must be positive")
        values = np.asarray(corners, dtype=np.float64).reshape(4, 2)
        if not np.all(np.isfinite(values)):
            raise ValueError("normalized OBB corners must be finite")
        pixels = values * np.array([float(width), float(height)], dtype=np.float64)
        return cls(tuple((float(u), float(v)) for u, v in pixels))

    @classmethod
    def from_mask(cls, mask: np.ndarray) -> ObbFootprint:
        mask_array = np.asarray(mask)
        if mask_array.ndim != 2:
            raise ValueError("mask must be a 2-D array")
        rows, columns = np.nonzero(mask_array.astype(bool))
        if rows.size < 3:
            raise ValueError("mask must contain at least three pixels for an OBB")
        points = np.column_stack((columns, rows)).astype(np.float32)
        (centre, size, angle) = cv2.minAreaRect(points)
        box = cv2.boxPoints((centre, size, angle))
        return cls(tuple((float(u), float(v)) for u, v in np.asarray(box)))

    def to_dict(self) -> dict[str, object]:
        return {
            "corners_px": [[float(u), float(v)] for u, v in self.corners_px],
            "center_px": [float(self.center_px[0]), float(self.center_px[1])],
            "area_px": float(self.area_px),
        }


# ---------------------------------------------------------------------------
# Stage 1 helper: metric belt frame
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class BeltFrame:
    """Orthonormal metric belt frame recovered from the D21 calibration."""

    origin_m: tuple[float, float, float]
    x_axis: tuple[float, float, float]
    y_axis: tuple[float, float, float]
    z_axis: tuple[float, float, float]

    def __post_init__(self) -> None:
        origin = _require_vector3(self.origin_m, "origin_m")
        x_axis = _require_unit_vector(self.x_axis, "x_axis")
        y_axis = _require_unit_vector(self.y_axis, "y_axis")
        z_axis = _require_unit_vector(self.z_axis, "z_axis")
        for first, second, name in (
            (x_axis, y_axis, "x/y"),
            (x_axis, z_axis, "x/z"),
            (y_axis, z_axis, "y/z"),
        ):
            if abs(math.fsum(a * b for a, b in zip(first, second))) > 1e-6:
                raise ValueError(f"belt frame axes {name} must be orthogonal")
        object.__setattr__(self, "origin_m", origin)
        object.__setattr__(self, "x_axis", x_axis)
        object.__setattr__(self, "y_axis", y_axis)
        object.__setattr__(self, "z_axis", z_axis)

    def as_matrix(self) -> np.ndarray:
        return np.asarray([self.x_axis, self.y_axis, self.z_axis], dtype=np.float64)

    def camera_to_belt(self, points: np.ndarray) -> np.ndarray:
        array = np.asarray(points, dtype=np.float64)
        if array.ndim == 1:
            array = array.reshape(1, 3)
        if array.ndim != 2 or array.shape[1] != 3:
            raise ValueError("points must be an (N, 3) array")
        if not np.all(np.isfinite(array)):
            raise ValueError("points must be finite")
        origin = np.asarray(self.origin_m, dtype=np.float64)
        return (array - origin) @ self.as_matrix().T

    def belt_to_camera(self, points: np.ndarray) -> np.ndarray:
        array = np.asarray(points, dtype=np.float64)
        if array.ndim == 1:
            array = array.reshape(1, 3)
        if array.ndim != 2 or array.shape[1] != 3:
            raise ValueError("points must be an (N, 3) array")
        if not np.all(np.isfinite(array)):
            raise ValueError("points must be finite")
        origin = np.asarray(self.origin_m, dtype=np.float64)
        return array @ self.as_matrix() + origin

    def to_dict(self) -> dict[str, object]:
        return {
            "frame_id": BELT_FRAME_ID,
            "origin_m": [float(value) for value in self.origin_m],
            "x_axis": [float(value) for value in self.x_axis],
            "y_axis": [float(value) for value in self.y_axis],
            "z_axis": [float(value) for value in self.z_axis],
        }


def _pixel_ray(camera: CameraIntrinsics, u: float, v: float) -> np.ndarray:
    return np.array(
        [
            (_require_finite(u, "pixel u") - camera.cx) / camera.fx,
            (_require_finite(v, "pixel v") - camera.cy) / camera.fy,
            1.0,
        ],
        dtype=np.float64,
    )


def _intersect_plane(
    camera: CameraIntrinsics, plane: ConveyorPlane, u: float, v: float
) -> np.ndarray:
    """Intersect the camera ray of one pixel with the calibrated belt plane."""
    direction = _pixel_ray(camera, u, v)
    normal = np.asarray(plane.unit_normal(), dtype=np.float64)
    denominator = float(np.dot(normal, direction))
    if abs(denominator) < 1e-9:
        raise ValueError("pixel ray is parallel to the conveyor plane")
    distance = -float(plane.d) / denominator
    if distance <= 0.0:
        raise ValueError("pixel ray intersects the conveyor plane behind the camera")
    point = distance * direction
    if not np.all(np.isfinite(point)):
        raise ValueError("pixel ray intersection is not finite")
    return point


def build_belt_frame(
    camera: CameraIntrinsics,
    homography: PlanarHomographyCalibration,
    plane: ConveyorPlane,
    belt_length_m: float = BELT_LENGTH_M,
    belt_width_m: float = BELT_WIDTH_M,
) -> BeltFrame:
    """Recover the metric belt frame ``{B}`` from the D21 calibration."""
    if not isinstance(homography, PlanarHomographyCalibration):
        raise ValueError("homography must be a PlanarHomographyCalibration")
    if not isinstance(plane, ConveyorPlane):
        raise ValueError("plane must be a ConveyorPlane")
    length = _require_finite(belt_length_m, "belt_length_m")
    width = _require_finite(belt_width_m, "belt_width_m")
    if length <= 0.0 or width <= 0.0:
        raise ValueError("belt dimensions must be positive")

    origin = _intersect_plane(camera, plane, *homography.belt_to_pixel(0.0, 0.0))
    x_point = _intersect_plane(camera, plane, *homography.belt_to_pixel(length, 0.0))
    y_point = _intersect_plane(camera, plane, *homography.belt_to_pixel(0.0, width))

    x_direction = x_point - origin
    x_norm = float(np.linalg.norm(x_direction))
    if x_norm <= 1e-6:
        raise ValueError("belt corner projections are degenerate")
    x_axis = x_direction / x_norm

    plane_normal = np.asarray(plane.unit_normal(), dtype=np.float64)
    if float(np.dot(plane_normal, -origin)) < 0.0:
        plane_normal = -plane_normal

    x_axis = x_axis - float(np.dot(x_axis, plane_normal)) * plane_normal
    x_norm = float(np.linalg.norm(x_axis))
    if x_norm <= 1e-6:
        raise ValueError("belt X axis is parallel to the plane normal")
    x_axis = x_axis / x_norm
    y_axis = np.cross(plane_normal, x_axis)
    y_norm = float(np.linalg.norm(y_axis))
    if y_norm <= 1e-6:
        raise ValueError("belt Y axis is degenerate")
    y_axis = y_axis / y_norm
    if float(np.dot(y_point - origin, y_axis)) < 0.0:
        y_axis = -y_axis

    return BeltFrame(
        origin_m=(float(origin[0]), float(origin[1]), float(origin[2])),
        x_axis=(float(x_axis[0]), float(x_axis[1]), float(x_axis[2])),
        y_axis=(float(y_axis[0]), float(y_axis[1]), float(y_axis[2])),
        z_axis=(
            float(plane_normal[0]),
            float(plane_normal[1]),
            float(plane_normal[2]),
        ),
    )


# ---------------------------------------------------------------------------
# Stage 1 verification: reprojection accuracy audit
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ReprojectionGridReport:
    """``n x n`` belt-grid round-trip audit of the D21 homography."""

    grid_size: int
    sample_count: int
    errors_mm: tuple[float, ...]
    mean_error_mm: float
    max_error_mm: float
    accepted: bool
    reason: str

    def __post_init__(self) -> None:
        grid = _require_int(self.grid_size, "grid_size")
        if grid < 3:
            raise ValueError("grid_size must be at least three")
        count = _require_int(self.sample_count, "sample_count")
        if count != grid * grid:
            raise ValueError("sample_count must equal grid_size ** 2")
        errors = tuple(
            _require_finite(value, "reprojection error") for value in self.errors_mm
        )
        if len(errors) != count:
            raise ValueError("errors_mm must contain sample_count values")
        if any(value < 0.0 for value in errors):
            raise ValueError("reprojection errors must be non-negative")
        mean_error = _require_finite(self.mean_error_mm, "mean_error_mm")
        max_error = _require_finite(self.max_error_mm, "max_error_mm")
        if abs(mean_error - math.fsum(errors) / float(count)) > 1e-6:
            raise ValueError("mean_error_mm must equal the mean of errors_mm")
        if abs(max_error - max(errors)) > 1e-6:
            raise ValueError("max_error_mm must equal the maximum of errors_mm")
        if not isinstance(self.accepted, bool):
            raise ValueError("accepted must be a boolean")
        if not self.reason:
            raise ValueError("reason must not be empty")
        object.__setattr__(self, "errors_mm", errors)

    def to_dict(self) -> dict[str, object]:
        return {
            "grid_size": int(self.grid_size),
            "sample_count": int(self.sample_count),
            "errors_mm": [float(value) for value in self.errors_mm],
            "mean_error_mm": float(self.mean_error_mm),
            "max_error_mm": float(self.max_error_mm),
            "accepted": bool(self.accepted),
            "reason": self.reason,
        }


def verify_reprojection_grid(
    homography: PlanarHomographyCalibration,
    plane: ConveyorPlane,
    camera: CameraIntrinsics,
    grid_size: int = 3,
    belt_length_m: float = BELT_LENGTH_M,
    belt_width_m: float = BELT_WIDTH_M,
    frame: BeltFrame | None = None,
) -> ReprojectionGridReport:
    """Audit the D21 homography against the metric camera/plane geometry.

    Each grid belt point is mapped to a pixel by the homography and then back
    into the belt frame through the pinhole model and the calibrated plane. The
    two paths are independent, so the round-trip error is a genuine
    reprojection metric rather than an algebraic identity: a distorted
    homography displaces the grid samples and fails the Appendix I.1 gate.
    """
    if not isinstance(homography, PlanarHomographyCalibration):
        raise ValueError("homography must be a PlanarHomographyCalibration")
    if not isinstance(plane, ConveyorPlane):
        raise ValueError("plane must be a ConveyorPlane")
    if not isinstance(camera, CameraIntrinsics):
        raise ValueError("camera must be a CameraIntrinsics")
    grid = _require_int(grid_size, "grid_size")
    if grid < 3:
        raise ValueError("grid_size must be at least three")
    length = _require_finite(belt_length_m, "belt_length_m")
    width = _require_finite(belt_width_m, "belt_width_m")
    if length <= 0.0 or width <= 0.0:
        raise ValueError("belt dimensions must be positive")
    belt_frame = (
        build_belt_frame(camera, homography, plane, length, width)
        if frame is None
        else frame
    )

    errors: list[float] = []
    for row in range(grid):
        belt_y = (row + 0.5) / grid * width
        for column in range(grid):
            belt_x = (column + 0.5) / grid * length
            try:
                u, v = homography.belt_to_pixel(belt_x, belt_y)
                point_camera = _intersect_plane(camera, plane, u, v)
            except ValueError as error:
                raise ValueError(
                    "reprojection grid produced a non-invertible mapping"
                ) from error
            recovered = belt_frame.camera_to_belt(point_camera.reshape(1, 3))[0]
            error_mm = (
                math.hypot(float(recovered[0]) - belt_x, float(recovered[1]) - belt_y)
                * 1000.0
            )
            if not math.isfinite(error_mm):
                raise ValueError("reprojection error is not finite")
            errors.append(error_mm)

    mean_error = math.fsum(errors) / float(len(errors))
    max_error = max(errors)
    if mean_error >= REPROJECTION_MEAN_LIMIT_MM:
        accepted = False
        reason = (
            f"mean grid reprojection error {mean_error:.3f} mm exceeds "
            f"{REPROJECTION_MEAN_LIMIT_MM:.1f} mm"
        )
    elif max_error > REPROJECTION_MAX_LIMIT_MM:
        accepted = False
        reason = (
            f"max grid reprojection error {max_error:.3f} mm exceeds "
            f"{REPROJECTION_MAX_LIMIT_MM:.1f} mm"
        )
    else:
        accepted = True
        reason = "accepted"
    return ReprojectionGridReport(
        grid_size=grid,
        sample_count=len(errors),
        errors_mm=tuple(errors),
        mean_error_mm=mean_error,
        max_error_mm=max_error,
        accepted=accepted,
        reason=reason,
    )


def _failed_grid_report(reason: str, grid_size: int = 3) -> ReprojectionGridReport:
    """Build a rejected grid report when no calibration can be audited."""
    count = grid_size * grid_size
    return ReprojectionGridReport(
        grid_size=grid_size,
        sample_count=count,
        errors_mm=tuple(0.0 for _ in range(count)),
        mean_error_mm=0.0,
        max_error_mm=0.0,
        accepted=False,
        reason=reason,
    )


# ---------------------------------------------------------------------------
# Stage 5: local PCA surface normal
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SurfaceModel:
    """Local PCA surface descriptor for one candidate neighbourhood."""

    point_count: int
    centroid_m: tuple[float, float, float]
    normal: tuple[float, float, float]
    eigenvalues: tuple[float, float, float]
    flatness: float
    normal_variance_deg: float
    residual_rms_m: float

    def __post_init__(self) -> None:
        if _require_int(self.point_count, "point_count") < 3:
            raise ValueError("point_count must be at least three")
        centroid = _require_vector3(self.centroid_m, "centroid_m")
        normal = _require_unit_vector(self.normal, "normal")
        values = tuple(
            _require_finite(value, "eigenvalue") for value in self.eigenvalues
        )
        if len(values) != 3:
            raise ValueError("eigenvalues must contain three values")
        if any(value < 0.0 for value in values):
            raise ValueError("eigenvalues must be non-negative")
        if not (values[0] <= values[1] <= values[2]):
            raise ValueError("eigenvalues must be ordered ascending")
        _require_range(self.flatness, 0.0, 1.0, "flatness")
        _require_range(self.normal_variance_deg, 0.0, 90.0, "normal_variance_deg")
        if _require_finite(self.residual_rms_m, "residual_rms_m") < 0.0:
            raise ValueError("residual_rms_m must be non-negative")
        object.__setattr__(self, "centroid_m", centroid)
        object.__setattr__(self, "normal", normal)
        object.__setattr__(self, "eigenvalues", (values[0], values[1], values[2]))

    def to_dict(self) -> dict[str, object]:
        return {
            "point_count": int(self.point_count),
            "centroid_m": [float(value) for value in self.centroid_m],
            "normal": [float(value) for value in self.normal],
            "eigenvalues": [float(value) for value in self.eigenvalues],
            "flatness": float(self.flatness),
            "normal_variance_deg": float(self.normal_variance_deg),
            "residual_rms_m": float(self.residual_rms_m),
        }


def _quadrant_normal(points: np.ndarray, reference: np.ndarray) -> np.ndarray | None:
    """Sub-neighbourhood normal used to measure normal variance (creases)."""
    if points.shape[0] < 8:
        return None
    centered = points - points.mean(axis=0)
    covariance = centered.T @ centered / float(points.shape[0])
    try:
        values, vectors = np.linalg.eigh(covariance)
    except np.linalg.LinAlgError:  # pragma: no cover - symmetric 3x3
        return None
    if float(values[2]) <= _EPS:
        return None
    normal = vectors[:, 0]
    magnitude = float(np.linalg.norm(normal))
    if magnitude <= _EPS:
        return None
    normal = normal / magnitude
    if float(np.dot(normal, reference)) < 0.0:
        normal = -normal
    return normal


def _quadrant_normal_variance(
    centered: np.ndarray,
    vectors: np.ndarray,
    normal: np.ndarray,
    eigenvalues: np.ndarray,
) -> float:
    """Quadrant tilt spread: the crease/fold detector for stage 6 criterion (iii).

    Each quadrant centroid is projected onto the local plane normal; the tilt
    ``atan(|offset| / in-plane radius)`` of every usable quadrant is combined as
    an RMS angle. A planar patch yields near-zero spread, while a fold or seam
    puts two quadrant centroids on each facet and produces a large spread.
    """
    count = int(centered.shape[0])
    codes = ((centered @ vectors[:, 2]) > 0.0).astype(np.intp) * 2 + (
        (centered @ vectors[:, 1]) > 0.0
    ).astype(np.intp)
    indicators = np.zeros((4, count), dtype=np.float64)
    indicators[codes, np.arange(count)] = 1.0
    counts = indicators.sum(axis=1)
    usable = counts >= 8
    if int(np.count_nonzero(usable)) >= 2:
        safe_counts = np.maximum(counts, 1.0)
        means = (indicators @ centered) / safe_counts[:, None]
        offsets = means @ normal
        in_plane = means - offsets[:, None] * normal[None, :]
        radii = np.linalg.norm(in_plane, axis=1)
        angles = np.degrees(np.arctan2(np.abs(offsets), np.maximum(radii, _EPS)))[
            usable
        ]
        return float(np.sqrt(np.mean(np.square(angles))))
    ratio = float(eigenvalues[0]) / max(float(eigenvalues[1]), _EPS)
    return math.degrees(math.atan(math.sqrt(max(0.0, ratio))))


def fit_local_surface(
    points: np.ndarray,
    camera_origin: Sequence[float] = (0.0, 0.0, 0.0),
) -> SurfaceModel:
    """Estimate the local surface normal by PCA on a 3-D neighbourhood.

    ``C = (1/N) * sum((p_i - p_bar)(p_i - p_bar)^T)``; the eigenvector of the
    smallest eigenvalue is the surface normal, oriented toward ``camera_origin``
    (the camera/exterior side).
    """
    array = _points_array(points, "local surface points")
    origin = _require_vector3(camera_origin, "camera_origin")
    centroid = array.mean(axis=0)
    centered = array - centroid
    covariance = centered.T @ centered / float(array.shape[0])
    try:
        values, vectors = np.linalg.eigh(covariance)
    except np.linalg.LinAlgError as error:  # pragma: no cover - symmetric 3x3
        raise ValueError("local covariance is not decomposable") from error
    values = np.clip(values, 0.0, None)
    if float(values[2]) <= _EPS:
        raise ValueError("local points are coincident; PCA normal is undefined")
    normal = vectors[:, 0]
    magnitude = float(np.linalg.norm(normal))
    if magnitude <= _EPS:
        raise ValueError("local covariance has a degenerate normal")
    normal = normal / magnitude
    if float(np.dot(normal, np.asarray(origin) - centroid)) < 0.0:
        normal = -normal

    flatness = _clip01((values[1] - values[0]) / float(values[2]))

    normal_variance = min(
        90.0,
        max(
            0.0,
            _quadrant_normal_variance(centered, vectors, normal, values),
        ),
    )

    return SurfaceModel(
        point_count=int(array.shape[0]),
        centroid_m=(float(centroid[0]), float(centroid[1]), float(centroid[2])),
        normal=(float(normal[0]), float(normal[1]), float(normal[2])),
        eigenvalues=(float(values[0]), float(values[1]), float(values[2])),
        flatness=flatness,
        normal_variance_deg=normal_variance,
        residual_rms_m=math.sqrt(float(values[0])),
    )


# ---------------------------------------------------------------------------
# Stage 3: masked visible-surface point cloud
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ObjectPointCloud:
    """Stage 3 visible-surface cloud with belt points stripped."""

    object_id: int
    points_camera: np.ndarray
    points_belt: np.ndarray
    pixels: np.ndarray
    heights_m: np.ndarray
    valid_pixel_count: int
    footprint_pixel_count: int
    valid_depth_ratio: float
    min_height_m: float

    def __post_init__(self) -> None:
        if _require_int(self.object_id, "object_id") < 0:
            raise ValueError("object_id must be a non-negative integer")
        points_camera = np.asarray(self.points_camera, dtype=np.float64)
        points_belt = np.asarray(self.points_belt, dtype=np.float64)
        pixels = np.asarray(self.pixels, dtype=np.float64)
        heights = np.asarray(self.heights_m, dtype=np.float64)
        count = _require_int(self.valid_pixel_count, "valid_pixel_count")
        if points_camera.shape != (count, 3) or points_belt.shape != (count, 3):
            raise ValueError("point arrays must be (valid_pixel_count, 3)")
        if pixels.shape != (count, 2):
            raise ValueError("pixels must be (valid_pixel_count, 2)")
        if heights.shape != (count,):
            raise ValueError("heights_m must be (valid_pixel_count,)")
        for array, name in (
            (points_camera, "points_camera"),
            (points_belt, "points_belt"),
            (pixels, "pixels"),
            (heights, "heights_m"),
        ):
            if not np.all(np.isfinite(array)):
                raise ValueError(f"{name} must be finite")
        minimum_height = _require_finite(self.min_height_m, "min_height_m")
        if minimum_height <= 0.0:
            raise ValueError("min_height_m must be positive")
        if count > 0 and float(np.min(heights)) <= minimum_height:
            raise ValueError("every retained point must satisfy h(P) > min_height_m")
        footprint = _require_int(self.footprint_pixel_count, "footprint_pixel_count")
        if footprint < count:
            raise ValueError("footprint_pixel_count must be at least valid_pixel_count")
        _require_range(self.valid_depth_ratio, 0.0, 1.0, "valid_depth_ratio")
        object.__setattr__(self, "points_camera", points_camera)
        object.__setattr__(self, "points_belt", points_belt)
        object.__setattr__(self, "pixels", pixels)
        object.__setattr__(self, "heights_m", heights)

    @property
    def point_count(self) -> int:
        return int(self.points_camera.shape[0])

    def to_dict(self) -> dict[str, object]:
        return {
            "object_id": int(self.object_id),
            "valid_pixel_count": int(self.valid_pixel_count),
            "footprint_pixel_count": int(self.footprint_pixel_count),
            "valid_depth_ratio": float(self.valid_depth_ratio),
            "min_height_m": float(self.min_height_m),
            "height_range_m": [
                float(np.min(self.heights_m)) if self.point_count else 0.0,
                float(np.max(self.heights_m)) if self.point_count else 0.0,
            ],
        }


def extract_object_point_cloud(
    object_id: int,
    depth: np.ndarray,
    mask: np.ndarray,
    camera: CameraIntrinsics,
    plane: ConveyorPlane,
    frame: BeltFrame,
    config: SuctionGraspConfig | None = None,
    denoised: np.ndarray | None = None,
) -> ObjectPointCloud:
    """Back-project valid mask pixels and strip belt points with ``h(P) > h_min``.

    ``denoised`` lets a caller reuse one median-denoised frame for several
    stages instead of denoising the same ROI three times.
    """
    settings = SuctionGraspConfig() if config is None else config
    if not isinstance(settings, SuctionGraspConfig):
        raise ValueError("config must be a SuctionGraspConfig")
    if not isinstance(plane, ConveyorPlane):
        raise ValueError("plane must be a ConveyorPlane")
    if not isinstance(frame, BeltFrame):
        raise ValueError("frame must be a BeltFrame")
    depth_array, mask_array = _validate_depth_and_mask(depth, mask, camera)
    if mask_array is None:
        raise ValueError("stage 3 requires an object mask")
    if denoised is None:
        denoised_array = median_denoise_depth(depth_array, 3)
    else:
        denoised_array = np.asarray(denoised, dtype=np.float64)
        if denoised_array.shape != depth_array.shape:
            raise ValueError("denoised depth must match the depth image shape")

    points_camera, valid = back_project_depth(denoised_array, camera, mask=mask_array)
    rows, columns = np.nonzero(valid)
    if rows.size != points_camera.shape[0]:
        raise ValueError("back-projected point count does not match the valid mask")
    pixels = np.column_stack((columns, rows)).astype(np.float64)
    heights = (
        plane.height_of_points(points_camera)
        if points_camera.shape[0]
        else np.zeros(0, dtype=np.float64)
    )
    keep = heights > settings.min_height_m
    footprint = int(np.count_nonzero(mask_array))
    ratio = float(points_camera.shape[0] / footprint) if footprint > 0 else 0.0
    kept_points = points_camera[keep]
    kept_pixels = pixels[keep]
    kept_heights = heights[keep]
    points_belt = (
        frame.camera_to_belt(kept_points)
        if kept_points.shape[0]
        else np.zeros((0, 3), dtype=np.float64)
    )
    return ObjectPointCloud(
        object_id=object_id,
        points_camera=kept_points,
        points_belt=points_belt,
        pixels=kept_pixels,
        heights_m=kept_heights,
        valid_pixel_count=int(kept_points.shape[0]),
        footprint_pixel_count=footprint,
        valid_depth_ratio=min(1.0, max(0.0, ratio)),
        min_height_m=float(settings.min_height_m),
    )


# ---------------------------------------------------------------------------
# Object ROI: keep the per-object budget independent of the frame size
# ---------------------------------------------------------------------------


def _roi_camera(
    camera: CameraIntrinsics,
    column_offset: int,
    row_offset: int,
    width: int,
    height: int,
) -> CameraIntrinsics:
    """Shifted pinhole model for an object ROI crop."""
    return CameraIntrinsics(
        fx=camera.fx,
        fy=camera.fy,
        cx=camera.cx - column_offset,
        cy=camera.cy - row_offset,
        width=width,
        height=height,
        depth_scale=camera.depth_scale,
        min_depth_m=camera.min_depth_m,
        max_depth_m=camera.max_depth_m,
    )


def _roi_bounds(
    camera: CameraIntrinsics, rows: np.ndarray, columns: np.ndarray, padding: int = 2
) -> tuple[int, int, int, int]:
    """Mask bounding box padded by ``padding`` and kept camera-valid."""
    row_min = max(0, int(rows.min()) - padding)
    row_max = min(camera.height, int(rows.max()) + padding + 1)
    column_min = max(0, int(columns.min()) - padding)
    column_max = min(camera.width, int(columns.max()) + padding + 1)
    if not column_min <= camera.cx <= column_max:
        column_min = min(column_min, int(math.floor(camera.cx)))
        column_max = max(column_max, int(math.ceil(camera.cx)) + 1)
    if not row_min <= camera.cy <= row_max:
        row_min = min(row_min, int(math.floor(camera.cy)))
        row_max = max(row_max, int(math.ceil(camera.cy)) + 1)
    if column_max <= column_min or row_max <= row_min:
        return (0, camera.height, 0, camera.width)
    return (row_min, row_max, column_min, column_max)


# ---------------------------------------------------------------------------
# Stage 4: suction candidate generation
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Seed:
    """One deterministic stage 4 search seed."""

    pixel: tuple[float, float]
    source: CandidateSource


def _obb_grid_pixels(obb: ObbFootprint, grid: int) -> list[tuple[float, float]]:
    """Bilinear ``grid x grid`` interior seeds of the OBB (centre included)."""
    corners = obb.as_array()
    fractions = [(index + 1.0) / (grid + 1.0) for index in range(grid)]
    pixels: list[tuple[float, float]] = []
    for row_fraction in fractions:
        for column_fraction in fractions:
            weights = (
                (1.0 - column_fraction) * (1.0 - row_fraction),
                column_fraction * (1.0 - row_fraction),
                column_fraction * row_fraction,
                (1.0 - column_fraction) * row_fraction,
            )
            point: np.ndarray = np.zeros(2, dtype=np.float64)
            for weight, corner in zip(weights, corners):
                point = point + weight * corner
            pixels.append((float(point[0]), float(point[1])))
    return pixels


def _refine_to_distance_peak(
    distance: np.ndarray, pixel: tuple[float, float], radius_px: int
) -> tuple[float, float]:
    """Snap a seed to the widest-interior pixel inside its search window."""
    height, width = distance.shape
    column = min(width - 1, max(0, int(round(pixel[0]))))
    row = min(height - 1, max(0, int(round(pixel[1]))))
    row_start = max(0, row - radius_px)
    row_stop = min(height, row + radius_px + 1)
    column_start = max(0, column - radius_px)
    column_stop = min(width, column + radius_px + 1)
    window = distance[row_start:row_stop, column_start:column_stop]
    if window.size == 0:
        return (float(column), float(row))
    offset_row, offset_column = np.unravel_index(int(np.argmax(window)), window.shape)
    return (float(column_start + offset_column), float(row_start + offset_row))


def _candidate_seeds(
    obb: ObbFootprint,
    mask: np.ndarray,
    distance: np.ndarray,
    config: SuctionGraspConfig,
    camera: CameraIntrinsics,
    reference_depth_m: float,
) -> list[_Seed]:
    """Generate at most ``grid * grid`` stage 4 seeds inside the mask."""
    height, width = mask.shape
    centre_px = obb.center_px
    focal = 0.5 * (camera.fx + camera.fy)
    pad_radius_px = max(
        1.0, config.pad_radius_m * focal / max(1e-3, float(reference_depth_m))
    )
    window_px = max(1, int(round(pad_radius_px)))
    seeds: list[_Seed] = []
    seen: set[tuple[int, int]] = set()
    for pixel in _obb_grid_pixels(obb, config.candidate_grid_size):
        column = int(round(pixel[0]))
        row = int(round(pixel[1]))
        if not (0 <= column < width and 0 <= row < height):
            continue
        if not bool(mask[row, column]):
            continue
        refined = _refine_to_distance_peak(distance, pixel, min(2, window_px))
        key = (int(round(refined[0])), int(round(refined[1])))
        seed_dt = distance[min(height - 1, max(0, row)), min(width - 1, max(0, column))]
        if distance[key[1], key[0]] < seed_dt + 1.0:
            refined = pixel
            key = (column, row)
        if key in seen:
            continue
        seen.add(key)
        is_centre = (
            abs(refined[0] - centre_px[0]) <= 1.0
            and abs(refined[1] - centre_px[1]) <= 1.0
        )
        seeds.append(
            _Seed(
                pixel=refined,
                source=CandidateSource.OBB_CENTER
                if is_centre
                else CandidateSource.INTERIOR_MASK,
            )
        )
    seeds.sort(key=lambda seed: (seed.pixel[1], seed.pixel[0]))
    return seeds


# ---------------------------------------------------------------------------
# Stage 6/7 record: one evaluated suction candidate
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class GraspCandidate:
    """One stage 4-7 suction candidate with every rejection metric."""

    candidate_index: int
    source: CandidateSource
    pixel: tuple[float, float]
    point_camera: tuple[float, float, float]
    point_belt_mm: tuple[float, float, float]
    surface: SurfaceModel | None
    contact_coverage: float
    surface_flatness: float
    edge_distance_mm: float
    depth_confidence: float
    normal_variance_deg: float
    tilt_rad: float
    clearance_m: float
    usable_contact_area_mm2: float
    hole_fraction: float
    height_spread_mm: float
    height_mm: float
    score: float
    score_terms: tuple[float, ...]
    accepted: bool
    rejection_reasons: tuple[RejectionReason, ...]

    def __post_init__(self) -> None:
        if _require_int(self.candidate_index, "candidate_index") < 0:
            raise ValueError("candidate_index must be a non-negative integer")
        if not isinstance(self.source, CandidateSource):
            raise ValueError("source must be a CandidateSource")
        pixel = (
            _require_finite(self.pixel[0], "candidate pixel u"),
            _require_finite(self.pixel[1], "candidate pixel v"),
        )
        camera_point = _require_vector3(self.point_camera, "point_camera")
        belt_point = _require_vector3(self.point_belt_mm, "point_belt_mm")
        if self.surface is not None and not isinstance(self.surface, SurfaceModel):
            raise ValueError("surface must be a SurfaceModel or None")
        for value, low, high, name in (
            (self.contact_coverage, 0.0, 1.0, "contact_coverage"),
            (self.surface_flatness, 0.0, 1.0, "surface_flatness"),
            (self.depth_confidence, 0.0, 1.0, "depth_confidence"),
            (self.hole_fraction, 0.0, 1.0, "hole_fraction"),
            (self.normal_variance_deg, 0.0, 90.0, "normal_variance_deg"),
            (self.tilt_rad, 0.0, math.pi, "tilt_rad"),
            (self.score, 0.0, 1.0, "score"),
        ):
            _require_range(value, low, high, name)
        for value, name in (
            (self.edge_distance_mm, "edge_distance_mm"),
            (self.clearance_m, "clearance_m"),
            (self.usable_contact_area_mm2, "usable_contact_area_mm2"),
            (self.height_spread_mm, "height_spread_mm"),
            (self.height_mm, "height_mm"),
        ):
            if _require_finite(value, name) < 0.0:
                raise ValueError(f"{name} must be non-negative")
        terms = tuple(
            _require_finite(value, "score term") for value in self.score_terms
        )
        if len(terms) != 6:
            raise ValueError("score_terms must contain the six normalised terms")
        if any(value < 0.0 or value > 1.0 for value in terms):
            raise ValueError("score terms must lie in [0, 1]")
        reasons = tuple(self.rejection_reasons)
        if any(not isinstance(reason, RejectionReason) for reason in reasons):
            raise ValueError("rejection_reasons must contain RejectionReason values")
        if not isinstance(self.accepted, bool):
            raise ValueError("accepted must be a boolean")
        if self.accepted and reasons:
            raise ValueError("an accepted candidate cannot carry rejection reasons")
        if not self.accepted and not reasons:
            raise ValueError("a rejected candidate must name at least one criterion")
        object.__setattr__(self, "pixel", pixel)
        object.__setattr__(self, "point_camera", camera_point)
        object.__setattr__(self, "point_belt_mm", belt_point)
        object.__setattr__(self, "score_terms", terms)
        object.__setattr__(self, "rejection_reasons", reasons)

    def to_dict(self) -> dict[str, object]:
        return {
            "candidate_index": int(self.candidate_index),
            "source": self.source.value,
            "pixel": [float(self.pixel[0]), float(self.pixel[1])],
            "point_camera": [float(value) for value in self.point_camera],
            "point_belt_mm": [float(value) for value in self.point_belt_mm],
            "contact_coverage": float(self.contact_coverage),
            "surface_flatness": float(self.surface_flatness),
            "edge_distance_mm": float(self.edge_distance_mm),
            "depth_confidence": float(self.depth_confidence),
            "normal_variance_deg": float(self.normal_variance_deg),
            "tilt_rad": float(self.tilt_rad),
            "clearance_m": float(self.clearance_m),
            "usable_contact_area_mm2": float(self.usable_contact_area_mm2),
            "hole_fraction": float(self.hole_fraction),
            "height_spread_mm": float(self.height_spread_mm),
            "height_mm": float(self.height_mm),
            "score": float(self.score),
            "score_terms": [float(value) for value in self.score_terms],
            "accepted": bool(self.accepted),
            "rejection_reasons": [reason.value for reason in self.rejection_reasons],
        }


# ---------------------------------------------------------------------------
# Stage 6 metrics: pad disk, corridor and neighbour clearance
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _PadDiskMetrics:
    """Pixel-domain pad contact measurements for one candidate."""

    disk_pixels: int
    mask_disk_pixels: int
    valid_surface_pixels: int
    coverage: float
    hole_fraction: float
    pixel_area_mm2: float
    usable_area_mm2: float
    edge_distance_mm: float
    height_spread_mm: float


def _disk_kernel(radius_px: int) -> tuple[np.ndarray, np.ndarray]:
    """Return the cached integer ``(row, column)`` offsets of a pad disk."""
    radius = max(1, int(radius_px))
    cached = _DISK_KERNELS.get(radius)
    if cached is not None:
        return cached
    span = np.arange(-radius, radius + 1)
    rows, columns = np.meshgrid(span, span, indexing="ij")
    keep = (rows * rows + columns * columns) <= radius * radius
    kernel = (rows[keep].astype(np.intp), columns[keep].astype(np.intp))
    _DISK_KERNELS[radius] = kernel
    return kernel


@dataclass(frozen=True)
class _RoiMaps:
    """Precomputed full-ROI maps used by every pad-disk gather."""

    mask: np.ndarray
    surface: np.ndarray
    above: np.ndarray
    height: np.ndarray
    distance: np.ndarray
    padding: int


def _pad_disk_metrics(
    pixel: tuple[float, float],
    maps: _RoiMaps,
    settings: SuctionGraspConfig,
    pad_radius_px: float,
    pixel_area_mm2: float,
    mm_per_px: float,
) -> _PadDiskMetrics:
    """Measure pad coverage, holes, area and edge margin with one gather."""
    rows_offset, columns_offset = _disk_kernel(int(round(pad_radius_px)))
    height, width = maps.mask.shape
    column = min(width - 1, max(0, int(round(pixel[0]))))
    row = min(height - 1, max(0, int(round(pixel[1]))))
    rows = row + maps.padding + rows_offset
    columns = column + maps.padding + columns_offset
    inside = maps.mask[rows, columns]
    surface = maps.surface[rows, columns]
    above = maps.above[rows, columns]
    disk_pixels = int(rows_offset.size)
    mask_disk_pixels = int(np.count_nonzero(inside))
    valid_surface_pixels = int(np.count_nonzero(surface))
    if mask_disk_pixels > 0:
        coverage = float(valid_surface_pixels) / float(mask_disk_pixels)
        hole_fraction = float(np.count_nonzero(inside & ~above)) / float(
            mask_disk_pixels
        )
    else:
        coverage = 0.0
        hole_fraction = 1.0
    if valid_surface_pixels >= 4:
        values = maps.height[rows, columns][surface]
        lower, upper = np.percentile(values, (5.0, 95.0))
        spread_mm = float((upper - lower) * 1000.0)
    else:
        spread_mm = 0.0
    return _PadDiskMetrics(
        disk_pixels=disk_pixels,
        mask_disk_pixels=mask_disk_pixels,
        valid_surface_pixels=valid_surface_pixels,
        coverage=min(1.0, max(0.0, coverage)),
        hole_fraction=min(1.0, max(0.0, hole_fraction)),
        pixel_area_mm2=float(pixel_area_mm2),
        usable_area_mm2=float(valid_surface_pixels) * pixel_area_mm2,
        edge_distance_mm=max(0.0, float(maps.distance[row, column]) * mm_per_px),
        height_spread_mm=max(0.0, spread_mm),
    )


def _corridor_clearance(
    points_camera: np.ndarray,
    local: np.ndarray,
    point: np.ndarray,
    normal: np.ndarray,
    settings: SuctionGraspConfig,
) -> tuple[float, bool]:
    """Return the free approach-corridor clearance and the blocked flag."""
    others = ~local
    if not bool(np.any(others)):
        return (settings.approach_clearance_m, False)
    relative = points_camera[others] - point
    along = relative @ normal
    radial = np.linalg.norm(relative - along[:, None] * normal[None, :], axis=1)
    blocking = (
        (along > 5e-4)
        & (along < settings.approach_clearance_m)
        & (radial < settings.pad_radius_m + settings.corridor_radius_margin_m)
    )
    if not bool(np.any(blocking)):
        return (settings.approach_clearance_m, False)
    return (max(0.0, float(np.min(along[blocking]))), True)


def _neighbor_pad_overlap(
    pixel: tuple[float, float],
    pad_radius_px: float,
    neighbor_masks: Sequence[np.ndarray],
) -> bool:
    """Return true when a neighbouring item footprint intersects the pad disk."""
    radius = max(1, int(math.ceil(pad_radius_px)))
    column = int(round(pixel[0]))
    row = int(round(pixel[1]))
    for mask in neighbor_masks:
        array = np.asarray(mask, dtype=bool)
        height, width = array.shape
        row_start = max(0, row - radius)
        row_stop = min(height, row + radius + 1)
        column_start = max(0, column - radius)
        column_stop = min(width, column + radius + 1)
        if row_stop <= row_start or column_stop <= column_start:
            continue
        grid_rows, grid_columns = np.meshgrid(
            np.arange(row_start, row_stop),
            np.arange(column_start, column_stop),
            indexing="ij",
        )
        disk = (np.square(grid_rows - row) + np.square(grid_columns - column)) <= (
            pad_radius_px * pad_radius_px
        )
        if bool(np.any(disk & array[row_start:row_stop, column_start:column_stop])):
            return True
    return False


# ---------------------------------------------------------------------------
# Stage 5-7 evaluation helpers
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _SceneContext:
    """Immutable per-frame state shared by every candidate evaluation."""

    object_id: int
    cloud: ObjectPointCloud
    maps: _RoiMaps
    plane: ConveyorPlane
    camera: CameraIntrinsics
    frame: BeltFrame
    config: SuctionGraspConfig
    depth_confidence: float
    top_surface_height_m: float
    neighbor_masks: tuple[np.ndarray, ...]
    pixel_offset: tuple[float, float] = (0.0, 0.0)


def _nearest_cloud_point(
    cloud: ObjectPointCloud, pixel: tuple[float, float]
) -> tuple[int, float]:
    delta = cloud.pixels - np.asarray(pixel, dtype=np.float64)
    squared = np.square(delta[:, 0]) + np.square(delta[:, 1])
    index = int(np.argmin(squared))
    return index, math.sqrt(float(squared[index]))


def _score_terms(
    disk: _PadDiskMetrics,
    flatness: float,
    depth_confidence: float,
    clearance_m: float,
    tilt_rad: float,
    settings: SuctionGraspConfig,
) -> tuple[tuple[float, ...], float]:
    """Return the six normalised score terms and the composite score ``S``."""
    diameter_mm = settings.pad_diameter_m * 1000.0
    c_contact = _clip01(disk.coverage)
    c_flat = _clip01(flatness)
    c_depth = _clip01(depth_confidence)
    c_edge = _clip01(disk.edge_distance_mm / max(1e-6, 2.0 * diameter_mm))
    c_clearance = _clip01(
        clearance_m
        / max(1e-6, settings.pad_radius_m + settings.corridor_radius_margin_m)
    )
    c_tilt = _clip01(tilt_rad / settings.max_tilt_rad)
    w1, w2, w3, w4, w5, w6 = settings.weights
    score = _clip01(
        w1 * c_contact
        + w2 * c_flat
        + w3 * c_depth
        + w4 * c_edge
        + w5 * c_clearance
        - w6 * c_tilt
    )
    return ((c_contact, c_flat, c_depth, c_edge, c_clearance, c_tilt), score)


def _rejection_reasons(
    local_count: int,
    disk: _PadDiskMetrics,
    normal_variance_deg: float,
    tilt_rad: float,
    height_m: float,
    depth_confidence: float,
    corridor_blocked: bool,
    surface_available: bool,
    context: _SceneContext,
) -> tuple[RejectionReason, ...]:
    """Apply the nine stage 6 rejection criteria in a fixed order."""
    settings = context.config
    reasons: list[RejectionReason] = []
    if local_count < settings.min_valid_points:
        reasons.append(RejectionReason.INSUFFICIENT_POINTS)
    if disk.coverage < settings.min_pad_contact_coverage:
        reasons.append(RejectionReason.LOW_PAD_COVERAGE)
    if normal_variance_deg > settings.max_normal_variance_deg:
        reasons.append(RejectionReason.HIGH_NORMAL_VARIANCE)
    if disk.edge_distance_mm < settings.edge_margin_mm:
        reasons.append(RejectionReason.EDGE_MARGIN)
    if (
        disk.height_spread_mm > settings.max_step_mm
        or disk.hole_fraction > settings.max_hole_fraction
    ):
        reasons.append(RejectionReason.DISCONTINUITY)
    height_deviation = abs(height_m - context.top_surface_height_m)
    if (
        depth_confidence < settings.min_depth_confidence
        or disk.coverage < settings.min_local_valid_ratio
        or height_m <= settings.min_height_m
        or height_m > settings.max_grasp_height_m
        or height_deviation > settings.max_height_deviation_m
    ):
        reasons.append(RejectionReason.LOW_DEPTH_RELIABILITY)
    if corridor_blocked:
        reasons.append(RejectionReason.APPROACH_CORRIDOR_BLOCKED)
    if tilt_rad > settings.max_tilt_rad:
        reasons.append(RejectionReason.TILT_LIMIT)
    pad_area_mm2 = math.pi * (settings.pad_radius_m * 1000.0) ** 2
    if disk.usable_area_mm2 < settings.min_contact_area_ratio * pad_area_mm2:
        reasons.append(RejectionReason.INSUFFICIENT_CONTACT_AREA)
    if not surface_available:
        reasons.append(RejectionReason.DEGENERATE_LOCAL_SURFACE)
    return tuple(dict.fromkeys(reasons))


def _evaluate_candidate(
    index: int, seed: _Seed, context: _SceneContext
) -> GraspCandidate | None:
    """Stage 5-7 evaluation of one seed; ``None`` when no surface is measurable."""
    settings = context.config
    cloud = context.cloud
    camera = context.camera
    focal = 0.5 * (camera.fx + camera.fy)
    if cloud.point_count == 0:
        return None

    nearest, pixel_distance = _nearest_cloud_point(cloud, seed.pixel)
    point = cloud.points_camera[nearest]
    depth_m = float(point[2])
    if depth_m <= 0.0:
        return None
    pad_radius_px = settings.pad_radius_m * focal / depth_m
    search_px = settings.neighborhood_radius_m * focal / depth_m
    if pixel_distance > search_px:
        return None

    delta = cloud.pixels - np.asarray(seed.pixel, dtype=np.float64)
    squared_px = np.square(delta[:, 0]) + np.square(delta[:, 1])
    subset = np.flatnonzero(squared_px <= (search_px + 2.0) ** 2)
    if subset.size == 0:
        return None
    local_points = cloud.points_camera[subset]
    distances = np.sqrt(
        np.square(local_points[:, 0] - point[0])
        + np.square(local_points[:, 1] - point[1])
        + np.square(local_points[:, 2] - point[2])
    )
    local = distances <= settings.neighborhood_radius_m
    local_count = int(np.count_nonzero(local))
    if local_count < 3:
        return None
    try:
        surface = fit_local_surface(local_points[local])
    except ValueError:
        surface = None

    height_m = float(cloud.heights_m[nearest])
    depth_mm = depth_m * 1000.0
    pixel_area_mm2 = (depth_mm / camera.fx) * (depth_mm / camera.fy)
    disk = _pad_disk_metrics(
        seed.pixel,
        context.maps,
        settings,
        pad_radius_px,
        pixel_area_mm2,
        depth_mm / focal,
    )

    if surface is None:
        flatness = 0.0
        normal_variance_deg = 90.0
        tilt_rad = 0.5 * math.pi
        clearance_m = 0.0
        corridor_blocked = True
    else:
        flatness = surface.flatness
        normal_variance_deg = surface.normal_variance_deg
        normal = np.asarray(surface.normal, dtype=np.float64)
        belt_normal = np.asarray(context.frame.z_axis, dtype=np.float64)
        tilt_rad = _angle_between_rad(normal, belt_normal)
        clearance_m, corridor_blocked = _corridor_clearance(
            local_points, local, point, normal, settings
        )
    if _neighbor_pad_overlap(seed.pixel, pad_radius_px, context.neighbor_masks):
        corridor_blocked = True
        clearance_m = 0.0

    belt_point = np.asarray(context.frame.camera_to_belt(point.reshape(1, 3))[0])
    terms, score = _score_terms(
        disk, flatness, context.depth_confidence, clearance_m, tilt_rad, settings
    )
    reasons = _rejection_reasons(
        local_count,
        disk,
        normal_variance_deg,
        tilt_rad,
        height_m,
        context.depth_confidence,
        corridor_blocked,
        surface is not None,
        context,
    )
    return GraspCandidate(
        candidate_index=index,
        source=seed.source,
        pixel=(
            float(seed.pixel[0] + context.pixel_offset[0]),
            float(seed.pixel[1] + context.pixel_offset[1]),
        ),
        point_camera=(float(point[0]), float(point[1]), float(point[2])),
        point_belt_mm=(
            float(belt_point[0]) * 1000.0,
            float(belt_point[1]) * 1000.0,
            float(belt_point[2]) * 1000.0,
        ),
        surface=surface,
        contact_coverage=_clip01(disk.coverage),
        surface_flatness=_clip01(flatness),
        edge_distance_mm=disk.edge_distance_mm,
        depth_confidence=_clip01(context.depth_confidence),
        normal_variance_deg=min(90.0, max(0.0, normal_variance_deg)),
        tilt_rad=min(math.pi, max(0.0, tilt_rad)),
        clearance_m=max(0.0, clearance_m),
        usable_contact_area_mm2=max(0.0, disk.usable_area_mm2),
        hole_fraction=_clip01(disk.hole_fraction),
        height_spread_mm=disk.height_spread_mm,
        height_mm=max(0.0, height_m * 1000.0),
        score=score,
        score_terms=terms,
        accepted=not reasons,
        rejection_reasons=reasons,
    )


# ---------------------------------------------------------------------------
# Stage 7 output: 3-D grasp descriptor (schema v3.1)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class GraspPoseDescriptor:
    """Full suction grasp descriptor expressed in the metric belt frame ``{B}``."""

    object_id: int
    grasp_position_mm: tuple[float, float, float]
    grasp_normal: tuple[float, float, float]
    grasp_score: float
    contact_coverage: float
    surface_flatness: float
    edge_distance_mm: float
    depth_confidence: float
    frame_id: str = BELT_FRAME_ID
    candidate_source: CandidateSource = CandidateSource.INTERIOR_MASK
    candidate_index: int = 0

    def __post_init__(self) -> None:
        if _require_int(self.object_id, "object_id") < 0:
            raise ValueError("object_id must be a non-negative integer")
        position = _require_vector3(self.grasp_position_mm, "grasp_position_mm")
        normal = _require_unit_vector(self.grasp_normal, "grasp_normal")
        if not isinstance(self.frame_id, str) or not self.frame_id:
            raise ValueError("frame_id must be a non-empty string")
        if not isinstance(self.candidate_source, CandidateSource):
            raise ValueError("candidate_source must be a CandidateSource")
        if _require_int(self.candidate_index, "candidate_index") < 0:
            raise ValueError("candidate_index must be a non-negative integer")
        _require_range(self.grasp_score, 0.0, 1.0, "grasp_score")
        _require_range(self.contact_coverage, 0.0, 1.0, "contact_coverage")
        _require_range(self.surface_flatness, 0.0, 1.0, "surface_flatness")
        _require_range(self.depth_confidence, 0.0, 1.0, "depth_confidence")
        if _require_finite(self.edge_distance_mm, "edge_distance_mm") < 0.0:
            raise ValueError("edge_distance_mm must be non-negative")
        object.__setattr__(self, "grasp_position_mm", position)
        object.__setattr__(self, "grasp_normal", normal)

    def to_pick_fields(self) -> dict[str, object]:
        """Project the descriptor onto the schema v3.1 grasp fields."""
        return {
            "schema_version": D22_SCHEMA_VERSION,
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
            "grasp_score": float(self.grasp_score),
            "contact_coverage": float(self.contact_coverage),
            "surface_flatness": float(self.surface_flatness),
            "edge_distance_mm": float(self.edge_distance_mm),
            "depth_confidence": float(self.depth_confidence),
        }

    def to_dict(self) -> dict[str, object]:
        payload = self.to_pick_fields()
        payload["object_id"] = int(self.object_id)
        payload["frame_id"] = self.frame_id
        payload["candidate_source"] = self.candidate_source.value
        payload["candidate_index"] = int(self.candidate_index)
        return payload


# ---------------------------------------------------------------------------
# Stage 8 output: structured selection
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class GraspSelection:
    """Per-object stage 7/8 outcome; a rejected object never carries a pose."""

    object_id: int
    status: SelectionStatus
    descriptor: GraspPoseDescriptor | None
    candidates: tuple[GraspCandidate, ...]
    reprojection: ReprojectionGridReport
    top_surface_height_m: float
    valid_depth_ratio: float
    depth_confidence: float
    object_xy_m: tuple[float, float]
    rejection_code: str | None = None
    fallback_action: FallbackAction | None = None
    fallback_reason: str = ""

    def __post_init__(self) -> None:
        if _require_int(self.object_id, "object_id") < 0:
            raise ValueError("object_id must be a non-negative integer")
        if not isinstance(self.status, SelectionStatus):
            raise ValueError("status must be a SelectionStatus")
        if not isinstance(self.reprojection, ReprojectionGridReport):
            raise ValueError("reprojection must be a ReprojectionGridReport")
        if self.descriptor is not None and not isinstance(
            self.descriptor, GraspPoseDescriptor
        ):
            raise ValueError("descriptor must be a GraspPoseDescriptor or None")
        candidates = tuple(self.candidates)
        if any(not isinstance(candidate, GraspCandidate) for candidate in candidates):
            raise ValueError("candidates must contain GraspCandidate values")
        _require_range(self.valid_depth_ratio, 0.0, 1.0, "valid_depth_ratio")
        _require_range(self.depth_confidence, 0.0, 1.0, "depth_confidence")
        if _require_finite(self.top_surface_height_m, "top_surface_height_m") < 0.0:
            raise ValueError("top_surface_height_m must be non-negative")
        object.__setattr__(
            self,
            "object_xy_m",
            (
                _require_finite(self.object_xy_m[0], "object X"),
                _require_finite(self.object_xy_m[1], "object Y"),
            ),
        )
        object.__setattr__(self, "candidates", candidates)
        if self.status is SelectionStatus.SELECTED:
            if self.descriptor is None:
                raise ValueError("a selected object requires a descriptor")
            if not any(candidate.accepted for candidate in candidates):
                raise ValueError("a selected object requires an accepted candidate")
            if self.descriptor.object_id != self.object_id:
                raise ValueError("descriptor object_id must match the selection")
            if self.fallback_action is not None:
                raise ValueError("a selected object cannot carry a fallback action")
        else:
            if self.descriptor is not None:
                raise ValueError("a rejected object cannot carry a descriptor")
            if not isinstance(self.fallback_action, FallbackAction):
                raise ValueError("a rejected object requires a FallbackAction")
            if not self.rejection_code:
                raise ValueError("a rejected object requires a rejection code")
            if not self.fallback_reason:
                raise ValueError("a rejected object requires a fallback reason")

    @property
    def accepted_candidate_count(self) -> int:
        return sum(1 for candidate in self.candidates if candidate.accepted)

    @property
    def rejected_candidate_count(self) -> int:
        return sum(1 for candidate in self.candidates if not candidate.accepted)

    def to_dict(self) -> dict[str, object]:
        return {
            "object_id": int(self.object_id),
            "status": self.status.value,
            "rejection_code": self.rejection_code,
            "fallback_action": None
            if self.fallback_action is None
            else self.fallback_action.value,
            "fallback_reason": self.fallback_reason,
            "top_surface_height_m": float(self.top_surface_height_m),
            "valid_depth_ratio": float(self.valid_depth_ratio),
            "depth_confidence": float(self.depth_confidence),
            "object_xy_m": [float(self.object_xy_m[0]), float(self.object_xy_m[1])],
            "accepted_candidate_count": int(self.accepted_candidate_count),
            "rejected_candidate_count": int(self.rejected_candidate_count),
            "reprojection": self.reprojection.to_dict(),
            "descriptor": None
            if self.descriptor is None
            else self.descriptor.to_dict(),
            "candidates": [candidate.to_dict() for candidate in self.candidates],
        }


# ---------------------------------------------------------------------------
# Stage 8: fallback recommendation
# ---------------------------------------------------------------------------


def recommend_fallback_action(
    *,
    valid_point_count: int,
    valid_depth_ratio: float,
    depth_confidence: float,
    reprojection_accepted: bool,
    ttg_ms: float | None,
    config: SuctionGraspConfig | None = None,
) -> tuple[FallbackAction, str]:
    """Choose the stage 8 fallback action by documented precedence.

    An unusable frame re-evaluates the next frame, a usable frame with belt time
    left re-times the capture, everything else bypasses to residue. The OBB
    centre is never an option.
    """
    settings = SuctionGraspConfig() if config is None else config
    if not isinstance(settings, SuctionGraspConfig):
        raise ValueError("config must be a SuctionGraspConfig")
    count = _require_int(valid_point_count, "valid_point_count")
    if count < 0:
        raise ValueError("valid_point_count must be non-negative")
    ratio = _require_range(valid_depth_ratio, 0.0, 1.0, "valid_depth_ratio")
    confidence = _require_range(depth_confidence, 0.0, 1.0, "depth_confidence")
    if not isinstance(reprojection_accepted, bool):
        raise ValueError("reprojection_accepted must be a boolean")
    if ttg_ms is not None:
        if _require_finite(ttg_ms, "ttg_ms") < 0.0:
            raise ValueError("ttg_ms must be non-negative")

    if not reprojection_accepted:
        return (
            FallbackAction.RE_EVALUATE_NEXT_FRAME,
            "reprojection audit rejected the calibration; re-evaluate the next frame",
        )
    if (
        count == 0
        or ratio < settings.min_valid_depth_ratio
        or confidence < settings.min_depth_confidence
    ):
        return (
            FallbackAction.RE_EVALUATE_NEXT_FRAME,
            f"depth frame unusable (points={count}, ratio={ratio:.2f}, "
            f"confidence={confidence:.2f}); re-evaluate the next frame",
        )
    if ttg_ms is None or ttg_ms >= settings.min_ttg_for_adjust_timing_ms:
        return (
            FallbackAction.ADJUST_TIMING,
            "no valid candidate on a usable frame with belt time remaining; "
            "adjust the capture timing",
        )
    return (
        FallbackAction.ROUTE_TO_RESIDUE_BYPASS,
        "no valid candidate and insufficient belt time; route the item to residue",
    )


# ---------------------------------------------------------------------------
# Unified engine
# ---------------------------------------------------------------------------


class SuctionGraspEngine:
    """Eight-stage RGB-D / PCA suction pose selection over one D21 calibration."""

    def __init__(
        self,
        camera: CameraIntrinsics,
        homography: PlanarHomographyCalibration,
        plane: ConveyorPlane,
        config: SuctionGraspConfig | None = None,
        frame: BeltFrame | None = None,
    ) -> None:
        if not isinstance(camera, CameraIntrinsics):
            raise ValueError("camera must be a CameraIntrinsics")
        if not isinstance(homography, PlanarHomographyCalibration):
            raise ValueError("homography must be a PlanarHomographyCalibration")
        if not isinstance(plane, ConveyorPlane):
            raise ValueError("plane must be a ConveyorPlane")
        settings = SuctionGraspConfig() if config is None else config
        if not isinstance(settings, SuctionGraspConfig):
            raise ValueError("config must be a SuctionGraspConfig")
        if frame is not None and not isinstance(frame, BeltFrame):
            raise ValueError("frame must be a BeltFrame or None")
        self.camera = camera
        self.homography = homography
        self.plane = plane
        self.config = settings
        self._frame = frame
        self._reprojection: ReprojectionGridReport | None = None

    @property
    def frame(self) -> BeltFrame:
        if self._frame is None:
            self._frame = build_belt_frame(self.camera, self.homography, self.plane)
        return self._frame

    @property
    def reprojection(self) -> ReprojectionGridReport:
        if self._reprojection is None:
            self._reprojection = verify_reprojection_grid(
                self.homography, self.plane, self.camera, frame=self.frame
            )
        return self._reprojection

    def verify_reprojection(self, grid_size: int = 3) -> ReprojectionGridReport:
        if grid_size == 3 and self._reprojection is not None:
            return self._reprojection
        report = verify_reprojection_grid(
            self.homography,
            self.plane,
            self.camera,
            grid_size=grid_size,
            frame=self.frame,
        )
        if grid_size == 3:
            self._reprojection = report
        return report

    def _rejected(
        self,
        object_id: int,
        candidates: Sequence[GraspCandidate],
        reprojection: ReprojectionGridReport,
        top_surface_height_m: float,
        valid_depth_ratio: float,
        depth_confidence: float,
        object_xy_m: tuple[float, float],
        rejection_code: str,
        fallback_action: FallbackAction,
        fallback_reason: str,
    ) -> GraspSelection:
        return GraspSelection(
            object_id=object_id,
            status=SelectionStatus.REJECTED,
            descriptor=None,
            candidates=tuple(candidates),
            reprojection=reprojection,
            top_surface_height_m=max(0.0, float(top_surface_height_m)),
            valid_depth_ratio=min(1.0, max(0.0, float(valid_depth_ratio))),
            depth_confidence=min(1.0, max(0.0, float(depth_confidence))),
            object_xy_m=object_xy_m,
            rejection_code=rejection_code,
            fallback_action=fallback_action,
            fallback_reason=fallback_reason,
        )

    def _unusable_frame(
        self,
        object_id: int,
        reprojection: ReprojectionGridReport,
        ttg_ms: float | None,
        object_xy: tuple[float, float],
        code: str,
        message: str,
    ) -> GraspSelection:
        action, reason = recommend_fallback_action(
            valid_point_count=0,
            valid_depth_ratio=0.0,
            depth_confidence=0.0,
            reprojection_accepted=code != REJECTION_CODE_REPROJECTION,
            ttg_ms=ttg_ms,
            config=self.config,
        )
        return self._rejected(
            object_id,
            (),
            reprojection,
            0.0,
            0.0,
            0.0,
            object_xy,
            code,
            action,
            f"{message}; {reason}",
        )

    def select_grasp(
        self,
        object_id: int,
        depth: np.ndarray,
        mask: np.ndarray,
        obb: ObbFootprint | None = None,
        neighbor_masks: Sequence[np.ndarray] = (),
        ttg_ms: float | None = None,
    ) -> GraspSelection:
        """Run all eight stages for one object; never force an OBB-centre pick."""
        if _require_int(object_id, "object_id") < 0:
            raise ValueError("object_id must be a non-negative integer")
        settings = self.config
        depth_array, mask_array = _validate_depth_and_mask(depth, mask, self.camera)
        if mask_array is None:
            raise ValueError("select_grasp requires an object mask")
        if obb is not None and not isinstance(obb, ObbFootprint):
            raise ValueError("obb must be an ObbFootprint or None")
        neighbor_tuple = tuple(np.asarray(item, dtype=bool) for item in neighbor_masks)
        for item in neighbor_tuple:
            if item.shape != mask_array.shape:
                raise ValueError("neighbor mask shape must match the depth image")
        if ttg_ms is not None:
            if _require_finite(ttg_ms, "ttg_ms") < 0.0:
                raise ValueError("ttg_ms must be non-negative")

        try:
            frame = self.frame
            report = self.reprojection
        except ValueError as error:
            return self._unusable_frame(
                object_id,
                _failed_grid_report(f"belt frame could not be recovered ({error})"),
                ttg_ms,
                (0.0, 0.0),
                REJECTION_CODE_REPROJECTION,
                f"belt frame could not be recovered ({error})",
            )
        if not report.accepted:
            return self._unusable_frame(
                object_id,
                report,
                ttg_ms,
                (0.0, 0.0),
                REJECTION_CODE_REPROJECTION,
                f"reprojection audit rejected the calibration ({report.reason})",
            )

        try:
            seed_obb = ObbFootprint.from_mask(mask_array) if obb is None else obb
        except ValueError as error:
            return self._rejected(
                object_id,
                (),
                report,
                0.0,
                0.0,
                0.0,
                (0.0, 0.0),
                NO_VALID_GRASP_CANDIDATE,
                FallbackAction.ROUTE_TO_RESIDUE_BYPASS,
                f"object footprint is degenerate ({error}); route to residue",
            )
        centre_px = seed_obb.center_px
        try:
            object_xy = self.homography.pixel_to_belt(*centre_px)
        except ValueError:
            object_xy = (0.0, 0.0)

        rows_all, columns_all = np.nonzero(mask_array)
        if rows_all.size == 0:
            return self._rejected(
                object_id,
                (),
                report,
                0.0,
                0.0,
                0.0,
                object_xy,
                NO_VALID_GRASP_CANDIDATE,
                FallbackAction.ROUTE_TO_RESIDUE_BYPASS,
                "object mask contains no pixels; route to residue",
            )
        row_start, row_stop, column_start, column_stop = _roi_bounds(
            self.camera, rows_all, columns_all
        )
        depth_roi = depth_array[row_start:row_stop, column_start:column_stop]
        mask_roi = mask_array[row_start:row_stop, column_start:column_stop]
        neighbor_roi = tuple(
            item[row_start:row_stop, column_start:column_stop]
            for item in neighbor_tuple
        )
        roi_camera = _roi_camera(
            self.camera,
            column_start,
            row_start,
            column_stop - column_start,
            row_stop - row_start,
        )
        pixel_offset = (float(column_start), float(row_start))
        denoised_roi = median_denoise_depth(depth_roi, 3)

        try:
            cloud = extract_object_point_cloud(
                object_id,
                depth_roi,
                mask_roi,
                roi_camera,
                self.plane,
                frame,
                settings,
                denoised=denoised_roi,
            )
        except ValueError as error:
            return self._unusable_frame(
                object_id,
                report,
                ttg_ms,
                object_xy,
                NO_VALID_GRASP_CANDIDATE,
                f"masked point-cloud extraction failed ({error})",
            )

        if cloud.point_count < settings.min_valid_points:
            action, reason = recommend_fallback_action(
                valid_point_count=cloud.point_count,
                valid_depth_ratio=cloud.valid_depth_ratio,
                depth_confidence=0.0,
                reprojection_accepted=True,
                ttg_ms=ttg_ms,
                config=settings,
            )
            return self._rejected(
                object_id,
                (),
                report,
                0.0,
                cloud.valid_depth_ratio,
                0.0,
                object_xy,
                NO_VALID_GRASP_CANDIDATE,
                action,
                f"only {cloud.point_count} surface points survive h > h_min; {reason}",
            )

        # Stage 2 on the belt-stripped surface cloud: the roadmap's top-surface
        # elevation percentile with the D21 spread-based confidence formula.
        surface_heights = cloud.heights_m
        top_surface, upper_height, lower_height = (
            float(value)
            for value in np.percentile(
                surface_heights,
                (settings.height_percentile, 90.0, 10.0),
            )
        )
        surface_spread = float(max(0.0, upper_height - lower_height))
        depth_confidence = float(
            min(
                1.0,
                max(
                    0.0,
                    cloud.valid_depth_ratio * math.exp(-surface_spread / 0.05),
                ),
            )
        )
        if (
            cloud.valid_depth_ratio < settings.min_valid_depth_ratio
            or depth_confidence < settings.min_depth_confidence
        ):
            action, reason = recommend_fallback_action(
                valid_point_count=cloud.point_count,
                valid_depth_ratio=cloud.valid_depth_ratio,
                depth_confidence=depth_confidence,
                reprojection_accepted=True,
                ttg_ms=ttg_ms,
                config=settings,
            )
            return self._rejected(
                object_id,
                (),
                report,
                top_surface,
                cloud.valid_depth_ratio,
                depth_confidence,
                object_xy,
                NO_VALID_GRASP_CANDIDATE,
                action,
                reason,
            )

        distance = cv2.distanceTransform(
            np.ascontiguousarray(mask_roi.astype(np.uint8)), cv2.DIST_L2, 5
        )
        metres = denoised_roi * float(roi_camera.depth_scale)
        valid_roi = (
            np.isfinite(denoised_roi)
            & (denoised_roi > 0.0)
            & (metres >= float(roi_camera.min_depth_m))
            & (metres <= float(roi_camera.max_depth_m))
        )
        roi_height = np.zeros_like(metres)
        if bool(np.any(valid_roi)):
            roi_rows, roi_columns = np.nonzero(valid_roi)
            roi_points = roi_camera.back_project_batch(
                roi_columns.astype(np.float64),
                roi_rows.astype(np.float64),
                metres[valid_roi],
            )
            roi_height[valid_roi] = self.plane.height_of_points(roi_points)
        above = valid_roi & (roi_height > settings.min_height_m)
        pad = _DISK_PADDING_PX
        maps = _RoiMaps(
            mask=np.pad(mask_roi, pad, constant_values=False),
            surface=np.pad(mask_roi & above, pad, constant_values=False),
            above=np.pad(above, pad, constant_values=False),
            height=np.pad(roi_height, pad, constant_values=0.0),
            distance=distance,
            padding=pad,
        )
        centre_roi = (
            centre_px[0] - pixel_offset[0],
            centre_px[1] - pixel_offset[1],
        )
        reference_index, _ = _nearest_cloud_point(cloud, centre_roi)
        reference_depth = float(cloud.points_camera[reference_index][2])
        seed_obb_roi = ObbFootprint(
            tuple(
                (u - pixel_offset[0], v - pixel_offset[1])
                for u, v in seed_obb.corners_px
            )
        )
        seeds = _candidate_seeds(
            seed_obb_roi,
            mask_roi,
            distance,
            settings,
            roi_camera,
            reference_depth,
        )
        if len(seeds) > settings.candidate_budget:
            seeds = sorted(
                seeds,
                key=lambda seed: (
                    -float(
                        distance[
                            min(
                                distance.shape[0] - 1,
                                max(0, int(round(seed.pixel[1]))),
                            ),
                            min(
                                distance.shape[1] - 1,
                                max(0, int(round(seed.pixel[0]))),
                            ),
                        ]
                    ),
                    seed.pixel[1],
                    seed.pixel[0],
                ),
            )[: settings.candidate_budget]
            seeds.sort(key=lambda seed: (seed.pixel[1], seed.pixel[0]))
        context = _SceneContext(
            object_id=object_id,
            cloud=cloud,
            maps=maps,
            plane=self.plane,
            camera=roi_camera,
            frame=frame,
            config=settings,
            depth_confidence=depth_confidence,
            top_surface_height_m=top_surface,
            neighbor_masks=neighbor_roi,
            pixel_offset=pixel_offset,
        )
        evaluated: list[GraspCandidate] = []
        for index, seed in enumerate(seeds):
            candidate = _evaluate_candidate(index, seed, context)
            if candidate is not None:
                evaluated.append(candidate)
        candidates = tuple(evaluated)
        accepted = tuple(candidate for candidate in candidates if candidate.accepted)

        if not accepted:
            action, reason = recommend_fallback_action(
                valid_point_count=cloud.point_count,
                valid_depth_ratio=cloud.valid_depth_ratio,
                depth_confidence=depth_confidence,
                reprojection_accepted=True,
                ttg_ms=ttg_ms,
                config=settings,
            )
            return self._rejected(
                object_id,
                candidates,
                report,
                top_surface,
                cloud.valid_depth_ratio,
                depth_confidence,
                object_xy,
                NO_VALID_GRASP_CANDIDATE,
                action,
                reason,
            )

        winner = max(
            accepted,
            key=lambda candidate: (candidate.score, -candidate.candidate_index),
        )
        if winner.surface is None:  # pragma: no cover - accepted candidates have one
            return self._rejected(
                object_id,
                candidates,
                report,
                top_surface,
                cloud.valid_depth_ratio,
                depth_confidence,
                object_xy,
                NO_VALID_GRASP_CANDIDATE,
                FallbackAction.ROUTE_TO_RESIDUE_BYPASS,
                "winning candidate lost its surface model; route to residue",
            )
        normal_belt = frame.as_matrix() @ np.asarray(
            winner.surface.normal, dtype=np.float64
        )
        norm = float(np.linalg.norm(normal_belt))
        if norm <= 1e-9:  # pragma: no cover - orthonormal frame cannot collapse
            normal_belt = np.array([0.0, 0.0, 1.0])
        else:
            normal_belt = normal_belt / norm
        if float(normal_belt[2]) < 0.0:
            normal_belt = -normal_belt

        descriptor = GraspPoseDescriptor(
            object_id=object_id,
            grasp_position_mm=winner.point_belt_mm,
            grasp_normal=(
                float(normal_belt[0]),
                float(normal_belt[1]),
                float(normal_belt[2]),
            ),
            grasp_score=winner.score,
            contact_coverage=winner.contact_coverage,
            surface_flatness=winner.surface_flatness,
            edge_distance_mm=winner.edge_distance_mm,
            depth_confidence=winner.depth_confidence,
            frame_id=BELT_FRAME_ID,
            candidate_source=winner.source,
            candidate_index=winner.candidate_index,
        )
        return GraspSelection(
            object_id=object_id,
            status=SelectionStatus.SELECTED,
            descriptor=descriptor,
            candidates=candidates,
            reprojection=report,
            top_surface_height_m=top_surface,
            valid_depth_ratio=cloud.valid_depth_ratio,
            depth_confidence=depth_confidence,
            object_xy_m=object_xy,
        )


def tool_rotation_from_grasp(
    obb_theta_rad: float, normal: Sequence[float]
) -> np.ndarray:
    """Return an SO(3) rotation matrix aligning tool Z anti-parallel to the PCA surface normal
    and rotating yaw from obb_theta_rad in the belt frame.

    Never passes raw image theta directly to J6; constructs an orthonormal rotation matrix
    with determinant +1.
    """
    try:
        theta = float(obb_theta_rad)
    except (TypeError, ValueError) as error:
        raise ValueError("obb_theta_rad must be a finite number") from error
    if not math.isfinite(theta):
        raise ValueError("obb_theta_rad must be a finite number")

    n = np.asarray(normal, dtype=np.float64)
    if n.shape != (3,) or not np.all(np.isfinite(n)):
        raise ValueError("normal must be a valid 3-element vector")
    norm = float(np.linalg.norm(n))
    if norm <= 1e-9:
        n_unit = np.array([0.0, 0.0, 1.0], dtype=np.float64)
    else:
        n_unit = n / norm

    z_tool = -n_unit
    c, s = math.cos(theta), math.sin(theta)
    v_ref = np.array([c, s, 0.0], dtype=np.float64)
    if abs(float(np.dot(v_ref, z_tool))) > 0.99:
        v_ref = np.array([0.0, 1.0, 0.0], dtype=np.float64)

    x_raw = v_ref - float(np.dot(v_ref, z_tool)) * z_tool
    x_norm = float(np.linalg.norm(x_raw))
    if x_norm <= 1e-9:
        x_tool = np.array([1.0, 0.0, 0.0], dtype=np.float64)
    else:
        x_tool = x_raw / x_norm

    y_tool = np.cross(z_tool, x_tool)
    y_norm = float(np.linalg.norm(y_tool))
    if y_norm > 1e-9:
        y_tool = y_tool / y_norm

    R = np.column_stack((x_tool, y_tool, z_tool))
    U, _, Vt = np.linalg.svd(R)
    R_ortho = U @ Vt
    if float(np.linalg.det(R_ortho)) < 0.0:
        U[:, -1] *= -1.0
        R_ortho = U @ Vt
    return R_ortho


def select_suction_grasp(
    object_id: int,
    depth: np.ndarray,
    mask: np.ndarray,
    camera: CameraIntrinsics,
    homography: PlanarHomographyCalibration,
    plane: ConveyorPlane,
    config: SuctionGraspConfig | None = None,
    obb: ObbFootprint | None = None,
    neighbor_masks: Sequence[np.ndarray] = (),
    ttg_ms: float | None = None,
) -> GraspSelection:
    """Convenience wrapper that runs all eight stages in one call."""
    engine = SuctionGraspEngine(camera, homography, plane, config=config)
    return engine.select_grasp(
        object_id,
        depth,
        mask,
        obb=obb,
        neighbor_masks=neighbor_masks,
        ttg_ms=ttg_ms,
    )
