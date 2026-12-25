"""D21 ArUco planar homography and RGB-D conveyor reference-plane calibration.

Stage 1 maps image pixels to conveyor coordinates ``(X, Y)`` on the horizontal
belt plane and deliberately never infers a height ``Z`` from the homography.
Stage 2 back-projects valid RGB-D depth samples, fits the conveyor reference
plane ``pi_b: a*x + b*y + c*z + d = 0`` and estimates plane-relative object
heights. The calibrated values are exported as a deterministic
``CalibrationArtifact`` for ``config.yaml`` validation in D22.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import cv2
import numpy as np

BELT_LENGTH_M = 1.8
BELT_WIDTH_M = 0.5
HOMOGRAPHY_MEAN_ERROR_LIMIT_MM = 1.0
HOMOGRAPHY_MAX_ERROR_LIMIT_MM = 2.0
ARTIFACT_SCHEMA_VERSION = "1.0"

_ARUCO_DICTIONARIES = {
    "DICT_4X4_50": cv2.aruco.DICT_4X4_50,
    "DICT_4X4_100": cv2.aruco.DICT_4X4_100,
    "DICT_4X4_250": cv2.aruco.DICT_4X4_250,
    "DICT_4X4_1000": cv2.aruco.DICT_4X4_1000,
    "DICT_5X5_50": cv2.aruco.DICT_5X5_50,
    "DICT_6X6_50": cv2.aruco.DICT_6X6_50,
    "DICT_7X7_50": cv2.aruco.DICT_7X7_50,
}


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


def _parse_finite_value(value: object, name: str) -> float:
    if value is None or not isinstance(value, (int, float, str)):
        raise ValueError(f"{name} must be a finite number")
    return _require_finite(float(value), name)


def _parse_finite_float(
    mapping: Mapping[str, object], key: str, name: str | None = None
) -> float:
    return _parse_finite_value(mapping.get(key), name or key)


def _as_float_array(values: Sequence[Sequence[float]] | np.ndarray) -> np.ndarray:
    array = np.asarray(values, dtype=np.float64)
    if not np.all(np.isfinite(array)):
        raise ValueError("calibration coordinates must be finite")
    return array


def _validate_belt_corners(
    corners: Sequence[Sequence[float]] | None,
) -> tuple[tuple[float, float], ...]:
    raw = (
        (
            (0.0, 0.0),
            (BELT_LENGTH_M, 0.0),
            (BELT_LENGTH_M, BELT_WIDTH_M),
            (0.0, BELT_WIDTH_M),
        )
        if corners is None
        else corners
    )
    if len(raw) != 4:
        raise ValueError("the conveyor belt requires exactly four corners")
    resolved: list[tuple[float, float]] = []
    for point in raw:
        if len(point) != 2:
            raise ValueError("each belt corner must contain two coordinates")
        x = _require_finite(point[0], "belt corner x")
        y = _require_finite(point[1], "belt corner y")
        resolved.append((x, y))
    return tuple(resolved)


@dataclass(frozen=True)
class CameraIntrinsics:
    """Pinhole RGB-D camera intrinsics with metric depth bounds."""

    fx: float
    fy: float
    cx: float
    cy: float
    width: int
    height: int
    depth_scale: float = 1.0
    min_depth_m: float = 0.05
    max_depth_m: float = 10.0

    def __post_init__(self) -> None:
        fx = _require_finite(self.fx, "fx")
        fy = _require_finite(self.fy, "fy")
        cx = _require_finite(self.cx, "cx")
        cy = _require_finite(self.cy, "cy")
        if fx <= 0.0 or fy <= 0.0:
            raise ValueError("focal lengths fx and fy must be positive")
        if not isinstance(self.width, int) or self.width <= 0:
            raise ValueError("image width must be a positive integer")
        if not isinstance(self.height, int) or self.height <= 0:
            raise ValueError("image height must be a positive integer")
        if not 0.0 <= cx <= float(self.width):
            raise ValueError("principal point cx must lie inside the image")
        if not 0.0 <= cy <= float(self.height):
            raise ValueError("principal point cy must lie inside the image")
        depth_scale = _require_finite(self.depth_scale, "depth_scale")
        if depth_scale <= 0.0:
            raise ValueError("depth_scale must be positive")
        min_depth = _require_finite(self.min_depth_m, "min_depth_m")
        max_depth = _require_finite(self.max_depth_m, "max_depth_m")
        if min_depth < 0.0:
            raise ValueError("min_depth_m must be non-negative")
        if max_depth <= min_depth:
            raise ValueError("max_depth_m must be greater than min_depth_m")

    def back_project(
        self, u: float, v: float, depth_m: float
    ) -> tuple[float, float, float]:
        z = _require_finite(depth_m, "depth_m")
        if z <= 0.0:
            raise ValueError("depth_m must be positive")
        u_value = _require_finite(u, "u")
        v_value = _require_finite(v, "v")
        x = (u_value - self.cx) / self.fx * z
        y = (v_value - self.cy) / self.fy * z
        return (x, y, z)

    def back_project_batch(
        self, u: np.ndarray, v: np.ndarray, depth_m: np.ndarray
    ) -> np.ndarray:
        u_array = np.asarray(u, dtype=np.float64)
        v_array = np.asarray(v, dtype=np.float64)
        z_array = np.asarray(depth_m, dtype=np.float64)
        if u_array.shape != v_array.shape or u_array.shape != z_array.shape:
            raise ValueError("u, v and depth arrays must share the same shape")
        if not np.all(np.isfinite(u_array)) or not np.all(np.isfinite(v_array)):
            raise ValueError("pixel coordinates must be finite")
        if not np.all(np.isfinite(z_array)):
            raise ValueError("depth samples must be finite")
        if np.any(z_array <= 0.0):
            raise ValueError("depth samples must be positive")
        x = (u_array - self.cx) / self.fx * z_array
        y = (v_array - self.cy) / self.fy * z_array
        return np.stack((x, y, z_array), axis=-1)

    def to_dict(self) -> dict[str, float | int]:
        return {
            "fx": float(self.fx),
            "fy": float(self.fy),
            "cx": float(self.cx),
            "cy": float(self.cy),
            "width": int(self.width),
            "height": int(self.height),
            "depth_scale": float(self.depth_scale),
            "min_depth_m": float(self.min_depth_m),
            "max_depth_m": float(self.max_depth_m),
        }


@dataclass(frozen=True)
class MarkerSpec:
    """One ArUco marker and its four known corners on the conveyor plane."""

    marker_id: int
    corners_belt: tuple[tuple[float, float], ...]

    def __post_init__(self) -> None:
        if not isinstance(self.marker_id, int) or self.marker_id < 0:
            raise ValueError("marker_id must be a non-negative integer")
        if len(self.corners_belt) != 4:
            raise ValueError("each ArUco marker requires exactly four belt corners")
        resolved: list[tuple[float, float]] = []
        for point in self.corners_belt:
            if len(point) != 2:
                raise ValueError("each marker corner must contain two coordinates")
            resolved.append(
                (
                    _require_finite(point[0], "marker corner x"),
                    _require_finite(point[1], "marker corner y"),
                )
            )
        object.__setattr__(self, "corners_belt", tuple(resolved))


@dataclass(frozen=True)
class MarkerCornerObservation:
    """One detected (or explicitly supplied) ArUco corner correspondence."""

    marker_id: int
    corner_index: int
    image_point: tuple[float, float]
    belt_point: tuple[float, float]

    def __post_init__(self) -> None:
        if not isinstance(self.marker_id, int) or self.marker_id < 0:
            raise ValueError("marker_id must be a non-negative integer")
        if not isinstance(self.corner_index, int) or not 0 <= self.corner_index <= 3:
            raise ValueError("corner_index must be between 0 and 3")
        if len(self.image_point) != 2 or len(self.belt_point) != 2:
            raise ValueError("observation points must contain two coordinates")
        _require_finite(self.image_point[0], "image_point u")
        _require_finite(self.image_point[1], "image_point v")
        _require_finite(self.belt_point[0], "belt_point x")
        _require_finite(self.belt_point[1], "belt_point y")


def standard_marker_layout(
    marker_size_m: float = 0.06,
    inset_m: float = 0.15,
    belt_length_m: float = BELT_LENGTH_M,
    belt_width_m: float = BELT_WIDTH_M,
) -> tuple[MarkerSpec, ...]:
    """Place DICT_4X4_50 ids 0-3 near the four corners of the conveyor belt."""
    marker_size = _require_finite(marker_size_m, "marker_size_m")
    inset = _require_finite(inset_m, "inset_m")
    length = _require_finite(belt_length_m, "belt_length_m")
    width = _require_finite(belt_width_m, "belt_width_m")
    if marker_size <= 0.0 or inset <= 0.0 or length <= 0.0 or width <= 0.0:
        raise ValueError("marker size, inset and belt dimensions must be positive")
    if inset - marker_size / 2.0 < 0.0:
        raise ValueError("inset_m must place the marker fully on the belt")
    if 2.0 * inset + marker_size >= length or 2.0 * inset + marker_size >= width:
        raise ValueError("markers do not fit inside the requested belt dimensions")

    half = marker_size / 2.0
    centers = (
        (inset, inset),
        (length - inset, inset),
        (length - inset, width - inset),
        (inset, width - inset),
    )
    offsets = ((-half, -half), (half, -half), (half, half), (-half, half))
    return tuple(
        MarkerSpec(
            marker_id=marker_id,
            corners_belt=tuple(
                (center_x + offset_x, center_y + offset_y)
                for offset_x, offset_y in offsets
            ),
        )
        for marker_id, center in enumerate(centers)
        for center_x, center_y in (center,)
    )


def _aruco_dictionary(dictionary_name: str) -> cv2.aruco.Dictionary:
    if dictionary_name not in _ARUCO_DICTIONARIES:
        raise ValueError(
            f"unsupported ArUco dictionary '{dictionary_name}'; "
            f"choose one of {sorted(_ARUCO_DICTIONARIES)}"
        )
    return cv2.aruco.getPredefinedDictionary(_ARUCO_DICTIONARIES[dictionary_name])


def detect_aruco_corners(
    image: np.ndarray,
    layout: Sequence[MarkerSpec],
    dictionary_name: str = "DICT_4X4_50",
    refine_subpixel: bool = True,
) -> tuple[MarkerCornerObservation, ...]:
    """Detect layout markers in an image and return their four corners each."""
    image_array = np.asarray(image)
    if image_array.ndim not in (2, 3):
        raise ValueError("image must be a 2-D grayscale or 3-D colour array")
    specs = tuple(layout)
    if not specs:
        raise ValueError("at least one MarkerSpec is required for detection")
    layout_by_id = {spec.marker_id: spec for spec in specs}

    parameters = cv2.aruco.DetectorParameters()
    if refine_subpixel:
        parameters.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX
    detector = cv2.aruco.ArucoDetector(_aruco_dictionary(dictionary_name), parameters)
    corners, ids, _ = detector.detectMarkers(image_array)
    if ids is None:
        return ()

    observations: list[MarkerCornerObservation] = []
    for marker_corners, marker_id in zip(corners, ids.flatten()):
        spec = layout_by_id.get(int(marker_id))
        if spec is None:
            continue
        points = np.asarray(marker_corners, dtype=np.float64).reshape(-1, 2)
        if points.shape[0] != 4:
            continue
        for index in range(4):
            observations.append(
                MarkerCornerObservation(
                    marker_id=int(marker_id),
                    corner_index=index,
                    image_point=(float(points[index, 0]), float(points[index, 1])),
                    belt_point=spec.corners_belt[index],
                )
            )
    observations.sort(
        key=lambda observation: (observation.marker_id, observation.corner_index)
    )
    return tuple(observations)


def _matrix_from_rows(
    rows: Sequence[Sequence[float]] | np.ndarray,
) -> np.ndarray:
    matrix = np.asarray(rows, dtype=np.float64)
    if matrix.shape != (3, 3):
        raise ValueError("a homography must be a 3 x 3 matrix")
    if not np.all(np.isfinite(matrix)):
        raise ValueError("homography values must be finite")
    return matrix


def _homography_row(
    row: Sequence[float] | np.ndarray,
) -> tuple[float, float, float]:
    return (float(row[0]), float(row[1]), float(row[2]))


def _normalize_homography(matrix: np.ndarray) -> tuple[tuple[float, float, float], ...]:
    normalized = np.array(matrix, dtype=np.float64, copy=True)
    if normalized.shape != (3, 3) or not np.all(np.isfinite(normalized)):
        raise ValueError("homography values must be a finite 3 x 3 matrix")
    pivot = normalized[2, 2]
    if abs(pivot) > 1e-12:
        normalized = normalized / pivot
    else:
        magnitude = float(np.linalg.norm(normalized))
        if magnitude <= 0.0:
            raise ValueError("homography cannot be zero")
        normalized = normalized / magnitude
        if normalized[2, 2] < 0.0:
            normalized = -normalized
    return tuple(_homography_row(row) for row in normalized)


def _apply_to_points(matrix: np.ndarray, points: np.ndarray) -> np.ndarray:
    points_array = np.asarray(points, dtype=np.float64)
    if points_array.ndim != 2 or points_array.shape[1] != 2:
        raise ValueError("points must be an (N, 2) array")
    if points_array.shape[0] == 0:
        raise ValueError("at least one point is required")
    if not np.all(np.isfinite(points_array)):
        raise ValueError("point coordinates must be finite")
    homogeneous = np.column_stack((points_array, np.ones(points_array.shape[0])))
    mapped = homogeneous @ matrix.T
    denominator = mapped[:, 2]
    if np.any(np.abs(denominator) < 1e-12):
        raise ValueError("point projects to infinity")
    return mapped[:, :2] / denominator[:, None]


def _points_are_degenerate(points: np.ndarray) -> bool:
    centered = points - points.mean(axis=0)
    return bool(np.linalg.matrix_rank(centered) < 2)


def estimate_homography(
    image_points: Sequence[Sequence[float]] | np.ndarray,
    belt_points: Sequence[Sequence[float]] | np.ndarray,
) -> tuple[tuple[float, float, float], ...]:
    """Estimate the planar homography from pixel to belt coordinates."""
    if len(image_points) != len(belt_points):
        raise ValueError("image and belt point counts must match")
    if len(image_points) < 4:
        raise ValueError("at least four image points and four belt points are required")
    source = _as_float_array(image_points).reshape(-1, 2)
    destination = _as_float_array(belt_points).reshape(-1, 2)
    if _points_are_degenerate(source) or _points_are_degenerate(destination):
        raise ValueError("calibration points do not define a stable homography")
    matrix, _ = cv2.findHomography(source, destination, 0)
    if matrix is None:
        raise ValueError("calibration points do not define a stable homography")
    return _normalize_homography(matrix)


@dataclass(frozen=True)
class HomographyAudit:
    """Reprojection evidence for one planar homography calibration."""

    errors_mm: tuple[float, ...]
    mean_error_mm: float
    max_error_mm: float
    rms_pixel_error: float
    accepted: bool
    reason: str

    def __post_init__(self) -> None:
        if not self.errors_mm:
            raise ValueError("homography audit requires at least one error sample")
        object.__setattr__(
            self,
            "errors_mm",
            tuple(
                _require_finite(value, "reprojection error") for value in self.errors_mm
            ),
        )
        mean_error = _require_finite(self.mean_error_mm, "mean_error_mm")
        max_error = _require_finite(self.max_error_mm, "max_error_mm")
        rms_error = _require_finite(self.rms_pixel_error, "rms_pixel_error")
        if mean_error < 0.0 or max_error < 0.0 or rms_error < 0.0:
            raise ValueError("reprojection errors must be non-negative")
        if not self.reason:
            raise ValueError("homography audit reason must not be empty")

    def to_dict(self) -> dict[str, object]:
        return {
            "errors_mm": [float(value) for value in self.errors_mm],
            "mean_error_mm": float(self.mean_error_mm),
            "max_error_mm": float(self.max_error_mm),
            "rms_pixel_error": float(self.rms_pixel_error),
            "accepted": bool(self.accepted),
            "reason": self.reason,
        }


def _build_homography_audit(
    image_points: np.ndarray,
    belt_points: np.ndarray,
    homography: tuple[tuple[float, float, float], ...],
) -> HomographyAudit:
    matrix = _matrix_from_rows(homography)
    mapped_belt = _apply_to_points(matrix, image_points)
    errors_mm = np.linalg.norm(mapped_belt - belt_points, axis=1) * 1000.0
    inverse = np.linalg.inv(matrix)
    mapped_pixels = _apply_to_points(inverse, belt_points)
    pixel_errors = np.linalg.norm(mapped_pixels - image_points, axis=1)
    mean_error = float(np.mean(errors_mm))
    max_error = float(np.max(errors_mm))
    rms_pixel_error = float(np.sqrt(np.mean(np.square(pixel_errors))))
    if mean_error >= HOMOGRAPHY_MEAN_ERROR_LIMIT_MM:
        accepted = False
        reason = (
            f"mean reprojection error {mean_error:.3f} mm exceeds "
            f"{HOMOGRAPHY_MEAN_ERROR_LIMIT_MM:.1f} mm"
        )
    elif max_error > HOMOGRAPHY_MAX_ERROR_LIMIT_MM:
        accepted = False
        reason = (
            f"max reprojection error {max_error:.3f} mm exceeds "
            f"{HOMOGRAPHY_MAX_ERROR_LIMIT_MM:.1f} mm"
        )
    else:
        accepted = True
        reason = "accepted"
    return HomographyAudit(
        errors_mm=tuple(float(value) for value in errors_mm),
        mean_error_mm=mean_error,
        max_error_mm=max_error,
        rms_pixel_error=rms_pixel_error,
        accepted=accepted,
        reason=reason,
    )


@dataclass(frozen=True)
class PlanarHomographyCalibration:
    """Planar pixel/belt calibration; never carries a height coordinate."""

    homography: tuple[tuple[float, float, float], ...]
    belt_corners: tuple[tuple[float, float], ...]
    audit: HomographyAudit
    correspondence_count: int

    def __post_init__(self) -> None:
        matrix = _matrix_from_rows(self.homography)
        object.__setattr__(
            self,
            "homography",
            tuple(_homography_row(row) for row in matrix),
        )
        object.__setattr__(
            self, "belt_corners", _validate_belt_corners(self.belt_corners)
        )
        if not isinstance(self.audit, HomographyAudit):
            raise ValueError("audit must be a HomographyAudit")
        if (
            not isinstance(self.correspondence_count, int)
            or self.correspondence_count < 4
        ):
            raise ValueError("a calibration requires at least four correspondences")

    def as_matrix(self) -> np.ndarray:
        return _matrix_from_rows(self.homography)

    def pixel_to_belt_batch(self, pixels: np.ndarray) -> np.ndarray:
        points = np.asarray(pixels, dtype=np.float64)
        if points.ndim == 1:
            if points.size != 2:
                raise ValueError("pixel points must contain two coordinates")
            points = points.reshape(1, 2)
        return _apply_to_points(self.as_matrix(), points)

    def pixel_to_belt(self, u: float, v: float) -> tuple[float, float]:
        mapped = self.pixel_to_belt_batch(np.array([[u, v]], dtype=np.float64))[0]
        return (float(mapped[0]), float(mapped[1]))

    def belt_to_pixel(self, x: float, y: float) -> tuple[float, float]:
        try:
            inverse = np.linalg.inv(self.as_matrix())
        except np.linalg.LinAlgError as error:
            raise ValueError("homography is singular and cannot be inverted") from error
        mapped = _apply_to_points(inverse, np.array([[x, y]], dtype=np.float64))[0]
        return (float(mapped[0]), float(mapped[1]))

    def to_dict(self) -> dict[str, object]:
        return {
            "homography": [list(row) for row in self.homography],
            "belt_corners": [list(corner) for corner in self.belt_corners],
            "audit": self.audit.to_dict(),
            "correspondence_count": int(self.correspondence_count),
        }


def calibrate_homography(
    correspondences: Sequence[MarkerCornerObservation],
    belt_corners: Sequence[Sequence[float]] | None = None,
) -> PlanarHomographyCalibration:
    """Fit and audit the planar homography from corner correspondences."""
    observations = tuple(correspondences)
    if len(observations) < 4:
        raise ValueError("at least four marker corner correspondences are required")
    image_points = np.asarray(
        [observation.image_point for observation in observations], dtype=np.float64
    )
    belt_points = np.asarray(
        [observation.belt_point for observation in observations], dtype=np.float64
    )
    homography = estimate_homography(image_points, belt_points)
    audit = _build_homography_audit(image_points, belt_points, homography)
    return PlanarHomographyCalibration(
        homography=homography,
        belt_corners=_validate_belt_corners(belt_corners),
        audit=audit,
        correspondence_count=len(observations),
    )


def calibrate_from_aruco(
    image: np.ndarray,
    layout: Sequence[MarkerSpec] | None = None,
    dictionary_name: str = "DICT_4X4_50",
    belt_corners: Sequence[Sequence[float]] | None = None,
) -> PlanarHomographyCalibration:
    """Detect the layout markers and calibrate the pixel-to-belt homography."""
    specs = standard_marker_layout() if layout is None else tuple(layout)
    observations = detect_aruco_corners(image, specs, dictionary_name)
    if len(observations) < 4:
        raise ValueError(
            f"ArUco detection produced {len(observations)} corners; "
            "at least four are required"
        )
    return calibrate_homography(observations, belt_corners)


@dataclass(frozen=True)
class PlaneFitConfig:
    """Robustness parameters for the conveyor reference-plane fit."""

    median_kernel: int = 3
    ransac_iterations: int = 200
    inlier_threshold_m: float = 0.01
    min_points: int = 50
    min_inlier_ratio: float = 0.5
    rng_seed: int = 0

    def __post_init__(self) -> None:
        if not isinstance(self.median_kernel, int) or self.median_kernel < 1:
            raise ValueError("median_kernel must be a positive integer")
        if self.median_kernel % 2 == 0:
            raise ValueError("median_kernel must be odd")
        if not isinstance(self.ransac_iterations, int) or self.ransac_iterations < 1:
            raise ValueError("ransac_iterations must be a positive integer")
        threshold = _require_finite(self.inlier_threshold_m, "inlier_threshold_m")
        if threshold <= 0.0:
            raise ValueError("inlier_threshold_m must be positive")
        if not isinstance(self.min_points, int) or self.min_points < 3:
            raise ValueError("min_points must be at least three")
        ratio = _require_finite(self.min_inlier_ratio, "min_inlier_ratio")
        if not 0.0 <= ratio <= 1.0:
            raise ValueError("min_inlier_ratio must be between 0 and 1")
        if not isinstance(self.rng_seed, int) or self.rng_seed < 0:
            raise ValueError("rng_seed must be a non-negative integer")


def _depth_metres(
    depth: np.ndarray,
    intrinsics: CameraIntrinsics,
    mask: np.ndarray | None = None,
    max_depth_m: float | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    depth_array = np.asarray(depth)
    if depth_array.ndim != 2:
        raise ValueError("depth must be a 2-D array")
    expected = (intrinsics.height, intrinsics.width)
    if depth_array.shape != expected:
        raise ValueError(
            f"depth shape {depth_array.shape} does not match camera shape {expected}"
        )
    maximum = intrinsics.max_depth_m
    if max_depth_m is not None:
        maximum = _require_finite(max_depth_m, "max_depth_m")
        if maximum <= intrinsics.min_depth_m:
            raise ValueError("max_depth_m must be greater than min_depth_m")

    raw = depth_array.astype(np.float64, copy=True)
    with np.errstate(invalid="ignore", over="ignore"):
        metres = raw * float(intrinsics.depth_scale)
    valid = np.isfinite(raw) & (raw > 0.0) & np.isfinite(metres)
    valid &= (metres >= float(intrinsics.min_depth_m)) & (metres <= maximum)
    if mask is not None:
        mask_array = np.asarray(mask)
        if mask_array.shape != depth_array.shape:
            raise ValueError("depth mask shape must match the depth image")
        valid &= mask_array.astype(bool)
    metres = np.where(valid, metres, 0.0)
    return metres, valid


def median_denoise_depth(depth: np.ndarray, kernel: int = 3) -> np.ndarray:
    """Median-denoise a depth image while preserving invalid samples as zero."""
    depth_array = np.asarray(depth)
    if depth_array.ndim != 2:
        raise ValueError("depth must be a 2-D array")
    if not isinstance(kernel, int) or kernel < 1 or kernel % 2 == 0:
        raise ValueError("median kernel must be a positive odd integer")
    raw = depth_array.astype(np.float64, copy=True)
    valid = np.isfinite(raw) & (raw > 0.0)
    if kernel == 1:
        return np.where(valid, raw, 0.0)
    safe = np.where(valid, raw, 0.0).astype(np.float32)
    if kernel in (3, 5):
        filtered = cv2.medianBlur(safe, kernel).astype(np.float64)
    else:
        pad = kernel // 2
        padded = np.pad(safe.astype(np.float64), pad, mode="edge")
        windows = np.lib.stride_tricks.sliding_window_view(padded, (kernel, kernel))
        filtered = np.median(windows, axis=(-1, -2))
    return np.where(valid, filtered, 0.0)


def back_project_depth(
    depth: np.ndarray,
    intrinsics: CameraIntrinsics,
    mask: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Back-project valid depth pixels into 3-D camera coordinates."""
    metres, valid = _depth_metres(depth, intrinsics, mask)
    rows, columns = np.nonzero(valid)
    depths = metres[valid]
    x = (columns.astype(np.float64) - intrinsics.cx) / intrinsics.fx * depths
    y = (rows.astype(np.float64) - intrinsics.cy) / intrinsics.fy * depths
    points = np.column_stack((x, y, depths))
    return points, valid


def _fit_plane_svd(points: np.ndarray) -> tuple[np.ndarray, float]:
    if points.shape[0] < 3:
        raise ValueError("at least three 3-D points are required to fit a plane")
    centroid = points.mean(axis=0)
    _, _, right_vectors = np.linalg.svd(points - centroid, full_matrices=False)
    normal = right_vectors[-1]
    magnitude = float(np.linalg.norm(normal))
    if magnitude <= 1e-12:
        raise ValueError("depth samples do not define a stable plane")
    normal = normal / magnitude
    offset = float(-normal @ centroid)
    return normal, offset


def _orient_plane(normal: np.ndarray, offset: float) -> tuple[np.ndarray, float]:
    dominant = int(np.argmax(np.abs(normal)))
    if normal[dominant] < 0.0:
        return -normal, -offset
    return normal, offset


@dataclass(frozen=True)
class ConveyorPlane:
    """Calibrated conveyor reference plane with unit-normal coefficients."""

    a: float
    b: float
    c: float
    d: float
    inlier_count: int
    sample_count: int
    inlier_ratio: float
    rms_error_m: float
    confidence: float

    def __post_init__(self) -> None:
        a = _require_finite(self.a, "plane a")
        b = _require_finite(self.b, "plane b")
        c = _require_finite(self.c, "plane c")
        d = _require_finite(self.d, "plane d")
        magnitude = math.sqrt(a * a + b * b + c * c)
        if abs(magnitude - 1.0) > 1e-9:
            raise ValueError("plane coefficients must have a unit normal")
        if not isinstance(self.inlier_count, int) or self.inlier_count < 0:
            raise ValueError("inlier_count must be a non-negative integer")
        if (
            not isinstance(self.sample_count, int)
            or self.sample_count < self.inlier_count
        ):
            raise ValueError("sample_count must be at least inlier_count")
        ratio = _require_finite(self.inlier_ratio, "inlier_ratio")
        if not 0.0 <= ratio <= 1.0:
            raise ValueError("inlier_ratio must be between 0 and 1")
        if self.sample_count > 0:
            expected = self.inlier_count / self.sample_count
            if abs(ratio - expected) > 1e-9:
                raise ValueError("inlier_ratio must equal inlier_count / sample_count")
        rms_error = _require_finite(self.rms_error_m, "rms_error_m")
        if rms_error < 0.0:
            raise ValueError("rms_error_m must be non-negative")
        confidence = _require_finite(self.confidence, "confidence")
        if not 0.0 <= confidence <= 1.0:
            raise ValueError("confidence must be between 0 and 1")

    def unit_normal(self) -> tuple[float, float, float]:
        return (float(self.a), float(self.b), float(self.c))

    def height_of_point(self, point: tuple[float, float, float]) -> float:
        if len(point) != 3:
            raise ValueError("a 3-D point requires three coordinates")
        x = _require_finite(point[0], "point x")
        y = _require_finite(point[1], "point y")
        z = _require_finite(point[2], "point z")
        numerator = abs(self.a * x + self.b * y + self.c * z + self.d)
        denominator = math.sqrt(self.a * self.a + self.b * self.b + self.c * self.c)
        return numerator / denominator

    def height_of_points(self, points: np.ndarray) -> np.ndarray:
        points_array = np.asarray(points, dtype=np.float64)
        if points_array.ndim != 2 or points_array.shape[1] != 3:
            raise ValueError("points must be an (N, 3) array")
        if points_array.shape[0] == 0:
            raise ValueError("at least one point is required")
        if not np.all(np.isfinite(points_array)):
            raise ValueError("points must be finite")
        plane = np.array([self.a, self.b, self.c], dtype=np.float64)
        numerator = np.abs(points_array @ plane + self.d)
        denominator = float(np.linalg.norm(plane))
        return numerator / denominator

    def to_dict(self) -> dict[str, float | int]:
        return {
            "a": float(self.a),
            "b": float(self.b),
            "c": float(self.c),
            "d": float(self.d),
            "inlier_count": int(self.inlier_count),
            "sample_count": int(self.sample_count),
            "inlier_ratio": float(self.inlier_ratio),
            "rms_error_m": float(self.rms_error_m),
            "confidence": float(self.confidence),
        }


def fit_conveyor_plane(
    depth: np.ndarray,
    intrinsics: CameraIntrinsics,
    mask: np.ndarray | None = None,
    config: PlaneFitConfig | None = None,
) -> ConveyorPlane:
    """Robustly fit the empty-belt reference plane from RGB-D depth samples."""
    fit_config = PlaneFitConfig() if config is None else config
    if not isinstance(fit_config, PlaneFitConfig):
        raise ValueError("config must be a PlaneFitConfig")
    denoised = median_denoise_depth(depth, fit_config.median_kernel)
    points, _ = back_project_depth(denoised, intrinsics, mask)
    sample_count = int(points.shape[0])
    if sample_count < fit_config.min_points:
        raise ValueError(
            f"plane fit requires at least {fit_config.min_points} valid depth "
            f"samples; found {sample_count}"
        )

    generator = np.random.default_rng(fit_config.rng_seed)
    best_count = -1
    best_normal: np.ndarray | None = None
    best_offset = 0.0
    threshold = float(fit_config.inlier_threshold_m)
    for _ in range(fit_config.ransac_iterations):
        indices = generator.choice(sample_count, size=3, replace=False)
        triple = points[indices]
        normal = np.cross(triple[1] - triple[0], triple[2] - triple[0])
        magnitude = float(np.linalg.norm(normal))
        if magnitude <= 1e-9:
            continue
        normal = normal / magnitude
        offset = float(-normal @ triple[0])
        count = int(np.count_nonzero(np.abs(points @ normal + offset) <= threshold))
        if count > best_count:
            best_count = count
            best_normal = normal
            best_offset = offset

    if best_normal is None or best_count < 3:
        raise ValueError("valid depth samples do not define a stable plane")

    normal = best_normal
    offset = best_offset
    inliers = np.abs(points @ normal + offset) <= threshold
    for _ in range(2):
        inlier_points = points[inliers]
        if inlier_points.shape[0] < 3:
            raise ValueError("valid depth samples do not define a stable plane")
        normal, offset = _fit_plane_svd(inlier_points)
        normal, offset = _orient_plane(normal, offset)
        inliers = np.abs(points @ normal + offset) <= threshold

    inlier_count = int(np.count_nonzero(inliers))
    if inlier_count < 3:
        raise ValueError("valid depth samples do not define a stable plane")
    inlier_ratio = inlier_count / sample_count
    if inlier_ratio < fit_config.min_inlier_ratio:
        raise ValueError(
            f"plane fit inlier ratio {inlier_ratio:.3f} is below required "
            f"{fit_config.min_inlier_ratio:.3f}"
        )
    residuals = np.abs(points[inliers] @ normal + offset)
    rms_error = float(np.sqrt(np.mean(np.square(residuals))))
    confidence = float(
        min(
            1.0,
            max(
                0.0,
                inlier_ratio * math.exp(-rms_error / max(threshold, 1e-9)),
            ),
        )
    )
    return ConveyorPlane(
        a=float(normal[0]),
        b=float(normal[1]),
        c=float(normal[2]),
        d=float(offset),
        inlier_count=inlier_count,
        sample_count=sample_count,
        inlier_ratio=inlier_ratio,
        rms_error_m=rms_error,
        confidence=confidence,
    )


@dataclass(frozen=True)
class ObjectHeightEstimate:
    """Per-object plane-relative height with depth-quality flags."""

    object_id: int
    x_m: float | None
    y_m: float | None
    estimated_height_m: float
    top_surface_height_m: float
    depth_confidence: float
    valid_depth_ratio: float
    low_confidence: bool
    valid_point_count: int
    percentile: float

    def __post_init__(self) -> None:
        if not isinstance(self.object_id, int) or self.object_id < 0:
            raise ValueError("object_id must be a non-negative integer")
        if (self.x_m is None) != (self.y_m is None):
            raise ValueError("x_m and y_m must both be provided or both be None")
        if self.x_m is not None and self.y_m is not None:
            _require_finite(self.x_m, "x_m")
            _require_finite(self.y_m, "y_m")
        estimated = _require_finite(self.estimated_height_m, "estimated_height_m")
        top_surface = _require_finite(self.top_surface_height_m, "top_surface_height_m")
        if estimated < 0.0 or top_surface < 0.0:
            raise ValueError("plane-relative heights must be non-negative")
        confidence = _require_finite(self.depth_confidence, "depth_confidence")
        ratio = _require_finite(self.valid_depth_ratio, "valid_depth_ratio")
        if not 0.0 <= confidence <= 1.0:
            raise ValueError("depth_confidence must be between 0 and 1")
        if not 0.0 <= ratio <= 1.0:
            raise ValueError("valid_depth_ratio must be between 0 and 1")
        if not isinstance(self.valid_point_count, int) or self.valid_point_count < 0:
            raise ValueError("valid_point_count must be a non-negative integer")
        percentile = _require_finite(self.percentile, "percentile")
        if not 0.0 <= percentile <= 100.0:
            raise ValueError("percentile must be between 0 and 100")

    def to_dict(self) -> dict[str, float | int | bool | None]:
        return {
            "object_id": int(self.object_id),
            "X": None if self.x_m is None else float(self.x_m),
            "Y": None if self.y_m is None else float(self.y_m),
            "estimated_height_m": float(self.estimated_height_m),
            "top_surface_height_m": float(self.top_surface_height_m),
            "depth_confidence": float(self.depth_confidence),
            "valid_depth_ratio": float(self.valid_depth_ratio),
            "low_confidence": bool(self.low_confidence),
            "valid_point_count": int(self.valid_point_count),
            "percentile": float(self.percentile),
        }


def estimate_object_height(
    object_id: int,
    depth: np.ndarray,
    intrinsics: CameraIntrinsics,
    plane: ConveyorPlane,
    mask: np.ndarray | None = None,
    homography: PlanarHomographyCalibration | None = None,
    percentile: float = 95.0,
    min_valid_depth_ratio: float = 0.5,
    max_depth_m: float | None = None,
) -> ObjectHeightEstimate:
    """Estimate a robust plane-relative top-surface height for one object."""
    if not isinstance(object_id, int) or object_id < 0:
        raise ValueError("object_id must be a non-negative integer")
    if not isinstance(plane, ConveyorPlane):
        raise ValueError("plane must be a ConveyorPlane")
    percentile_value = _require_finite(percentile, "percentile")
    if not 0.0 <= percentile_value <= 100.0:
        raise ValueError("percentile must be between 0 and 100")
    minimum_ratio = _require_finite(min_valid_depth_ratio, "min_valid_depth_ratio")
    if not 0.0 <= minimum_ratio <= 1.0:
        raise ValueError("min_valid_depth_ratio must be between 0 and 1")

    denoised = median_denoise_depth(depth, 3)
    metres, valid = _depth_metres(
        denoised, intrinsics, mask=None, max_depth_m=max_depth_m
    )
    if mask is None:
        footprint = np.ones_like(valid, dtype=bool)
    else:
        footprint_array = np.asarray(mask)
        if footprint_array.shape != valid.shape:
            raise ValueError("object mask shape must match the depth image")
        footprint = footprint_array.astype(bool)
    footprint_pixels = int(np.count_nonzero(footprint))
    selected = valid & footprint
    valid_count = int(np.count_nonzero(selected))
    ratio = float(valid_count / footprint_pixels) if footprint_pixels > 0 else 0.0

    if valid_count == 0:
        return ObjectHeightEstimate(
            object_id=object_id,
            x_m=None,
            y_m=None,
            estimated_height_m=0.0,
            top_surface_height_m=0.0,
            depth_confidence=0.0,
            valid_depth_ratio=0.0,
            low_confidence=True,
            valid_point_count=0,
            percentile=percentile_value,
        )

    rows, columns = np.nonzero(selected)
    depths = metres[selected]
    points = intrinsics.back_project_batch(
        columns.astype(np.float64), rows.astype(np.float64), depths
    )
    heights = plane.height_of_points(points)
    if not np.all(np.isfinite(heights)):
        raise ValueError("plane-relative heights must be finite")

    top_surface = float(np.percentile(heights, percentile_value))
    if not math.isfinite(top_surface):
        raise ValueError("top-surface height estimation produced a non-finite value")
    spread = float(
        max(
            0.0,
            float(np.percentile(heights, 90.0)) - float(np.percentile(heights, 10.0)),
        )
    )
    confidence = float(min(1.0, max(0.0, ratio * math.exp(-spread / 0.05))))
    low_confidence = ratio < minimum_ratio

    x_m: float | None = None
    y_m: float | None = None
    if homography is not None:
        x_m, y_m = homography.pixel_to_belt(
            float(np.mean(columns)), float(np.mean(rows))
        )

    return ObjectHeightEstimate(
        object_id=object_id,
        x_m=x_m,
        y_m=y_m,
        estimated_height_m=top_surface,
        top_surface_height_m=top_surface,
        depth_confidence=confidence,
        valid_depth_ratio=ratio,
        low_confidence=low_confidence,
        valid_point_count=valid_count,
        percentile=percentile_value,
    )


def _yaml_scalar(value: object) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("YAML export cannot contain non-finite numbers")
        return repr(value)
    if isinstance(value, str):
        return json.dumps(value)
    raise ValueError(f"unsupported YAML scalar type: {type(value).__name__}")


def _is_yaml_scalar(value: object) -> bool:
    return value is None or isinstance(value, (bool, int, float, str))


def _yaml_lines(value: object, indent: int) -> list[str]:
    prefix = " " * indent
    if isinstance(value, Mapping):
        lines: list[str] = []
        for key, item in value.items():
            if not isinstance(key, str):
                raise ValueError("YAML mapping keys must be strings")
            if isinstance(item, Mapping):
                if item:
                    lines.append(f"{prefix}{key}:")
                    lines.extend(_yaml_lines(item, indent + 2))
                else:
                    lines.append(f"{prefix}{key}: {{}}")
            elif isinstance(item, (list, tuple)):
                if item:
                    lines.append(f"{prefix}{key}:")
                    lines.extend(_yaml_lines(item, indent + 2))
                else:
                    lines.append(f"{prefix}{key}: []")
            else:
                lines.append(f"{prefix}{key}: {_yaml_scalar(item)}")
        return lines
    if isinstance(value, (list, tuple)):
        lines: list[str] = []
        for item in value:
            if isinstance(item, Mapping):
                lines.append(f"{prefix}-")
                lines.extend(_yaml_lines(item, indent + 2))
            elif isinstance(item, (list, tuple)):
                if all(_is_yaml_scalar(element) for element in item):
                    rendered = ", ".join(_yaml_scalar(element) for element in item)
                    lines.append(f"{prefix}- [{rendered}]")
                else:
                    lines.append(f"{prefix}-")
                    lines.extend(_yaml_lines(item, indent + 2))
            else:
                lines.append(f"{prefix}- {_yaml_scalar(item)}")
        return lines
    raise ValueError("YAML export requires a mapping or sequence at the root")


def _require_mapping(value: object, name: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise ValueError(f"{name} must be a mapping")
    return value


def _require_list(value: object, name: str) -> Sequence[object]:
    if not isinstance(value, (list, tuple)):
        raise ValueError(f"{name} must be a sequence")
    return value


@dataclass(frozen=True)
class CalibrationArtifact:
    """Deterministic calibration export for Reza's D22 ``config.yaml``."""

    schema_version: str
    calibration_id: str
    created_utc: str
    camera: CameraIntrinsics
    homography: tuple[tuple[float, float, float], ...]
    belt_corners: tuple[tuple[float, float], ...]
    plane: ConveyorPlane
    audit: HomographyAudit

    def __post_init__(self) -> None:
        if not isinstance(self.schema_version, str) or not self.schema_version:
            raise ValueError("schema_version must be a non-empty string")
        if not isinstance(self.calibration_id, str) or not self.calibration_id:
            raise ValueError("calibration_id must be a non-empty string")
        if not isinstance(self.created_utc, str) or not self.created_utc:
            raise ValueError("created_utc must be a non-empty string")
        if not isinstance(self.camera, CameraIntrinsics):
            raise ValueError("camera must be CameraIntrinsics")
        object.__setattr__(
            self,
            "homography",
            tuple(_homography_row(row) for row in _matrix_from_rows(self.homography)),
        )
        object.__setattr__(
            self, "belt_corners", _validate_belt_corners(self.belt_corners)
        )
        if not isinstance(self.plane, ConveyorPlane):
            raise ValueError("plane must be a ConveyorPlane")
        if not isinstance(self.audit, HomographyAudit):
            raise ValueError("audit must be a HomographyAudit")

    def to_dict(self) -> dict[str, object]:
        homography = {
            f"h{row}{column}": float(self.homography[row][column])
            for row in range(3)
            for column in range(3)
        }
        reprojection = self.audit.to_dict()
        reprojection["correspondence_count"] = len(self.audit.errors_mm)
        return {
            "schema_version": self.schema_version,
            "calibration_id": self.calibration_id,
            "created_utc": self.created_utc,
            "camera": self.camera.to_dict(),
            "homography": homography,
            "belt_corners": [list(corner) for corner in self.belt_corners],
            "plane": self.plane.to_dict(),
            "reprojection": reprojection,
        }

    def to_json(self, indent: int = 2) -> str:
        if not isinstance(indent, int) or indent < 0:
            raise ValueError("indent must be a non-negative integer")
        return json.dumps(
            self.to_dict(), indent=indent, sort_keys=False, allow_nan=False
        )

    def to_yaml(self) -> str:
        return "\n".join(_yaml_lines(self.to_dict(), 0))

    @classmethod
    def from_dict(cls, payload: Mapping[str, object]) -> CalibrationArtifact:
        root = _require_mapping(payload, "artifact")
        for name in ("schema_version", "calibration_id", "created_utc"):
            value = root.get(name)
            if not isinstance(value, str) or not value:
                raise ValueError(f"{name} must be a non-empty string")
        return cls(
            schema_version=str(root["schema_version"]),
            calibration_id=str(root["calibration_id"]),
            created_utc=str(root["created_utc"]),
            camera=_camera_from_dict(_require_mapping(root.get("camera"), "camera")),
            homography=_homography_from_dict(
                _require_mapping(root.get("homography"), "homography")
            ),
            belt_corners=_belt_corners_from_dict(
                _require_list(root.get("belt_corners"), "belt_corners")
            ),
            plane=_plane_from_dict(_require_mapping(root.get("plane"), "plane")),
            audit=_audit_from_dict(
                _require_mapping(root.get("reprojection"), "reprojection")
            ),
        )

    @classmethod
    def from_json(cls, text: str) -> CalibrationArtifact:
        if not isinstance(text, str):
            raise ValueError("artifact JSON must be a string")
        try:
            payload = json.loads(text)
        except json.JSONDecodeError as error:
            raise ValueError("artifact JSON is invalid") from error
        return cls.from_dict(_require_mapping(payload, "artifact"))


def _camera_from_dict(payload: Mapping[str, object]) -> CameraIntrinsics:
    return CameraIntrinsics(
        fx=_parse_finite_float(payload, "fx", "camera fx"),
        fy=_parse_finite_float(payload, "fy", "camera fy"),
        cx=_parse_finite_float(payload, "cx", "camera cx"),
        cy=_parse_finite_float(payload, "cy", "camera cy"),
        width=_require_int(payload.get("width"), "camera width"),
        height=_require_int(payload.get("height"), "camera height"),
        depth_scale=_parse_finite_float(payload, "depth_scale", "camera depth_scale"),
        min_depth_m=_parse_finite_float(payload, "min_depth_m", "camera min_depth_m"),
        max_depth_m=_parse_finite_float(payload, "max_depth_m", "camera max_depth_m"),
    )


def _homography_from_dict(
    payload: Mapping[str, object],
) -> tuple[tuple[float, float, float], ...]:
    if "h00" in payload:
        return tuple(
            (
                _parse_finite_float(payload, f"h{row}0", f"homography h{row}0"),
                _parse_finite_float(payload, f"h{row}1", f"homography h{row}1"),
                _parse_finite_float(payload, f"h{row}2", f"homography h{row}2"),
            )
            for row in range(3)
        )
    rows = _require_list(payload, "homography")
    if len(rows) != 3:
        raise ValueError("homography must contain three rows")
    resolved: list[tuple[float, float, float]] = []
    for row in rows:
        values = _require_list(row, "homography row")
        if len(values) != 3:
            raise ValueError("each homography row must contain three values")
        resolved.append(
            (
                _parse_finite_value(values[0], "homography value"),
                _parse_finite_value(values[1], "homography value"),
                _parse_finite_value(values[2], "homography value"),
            )
        )
    return (resolved[0], resolved[1], resolved[2])


def _belt_corners_from_dict(
    values: Sequence[object],
) -> tuple[tuple[float, float], ...]:
    if len(values) != 4:
        raise ValueError("belt_corners must contain four corners")
    corners: list[tuple[float, float]] = []
    for corner in values:
        pair = _require_list(corner, "belt corner")
        if len(pair) != 2:
            raise ValueError("each belt corner must contain two coordinates")
        corners.append(
            (
                _parse_finite_value(pair[0], "belt corner x"),
                _parse_finite_value(pair[1], "belt corner y"),
            )
        )
    return (corners[0], corners[1], corners[2], corners[3])


def _plane_from_dict(payload: Mapping[str, object]) -> ConveyorPlane:
    return ConveyorPlane(
        a=_parse_finite_float(payload, "a", "plane a"),
        b=_parse_finite_float(payload, "b", "plane b"),
        c=_parse_finite_float(payload, "c", "plane c"),
        d=_parse_finite_float(payload, "d", "plane d"),
        inlier_count=_require_int(payload.get("inlier_count"), "inlier_count"),
        sample_count=_require_int(payload.get("sample_count"), "sample_count"),
        inlier_ratio=_parse_finite_float(payload, "inlier_ratio", "inlier_ratio"),
        rms_error_m=_parse_finite_float(payload, "rms_error_m", "rms_error_m"),
        confidence=_parse_finite_float(payload, "confidence", "confidence"),
    )


def _audit_from_dict(payload: Mapping[str, object]) -> HomographyAudit:
    errors = _require_list(payload.get("errors_mm"), "errors_mm")
    accepted = payload.get("accepted")
    if not isinstance(accepted, bool):
        raise ValueError("reprojection accepted must be a boolean")
    reason = payload.get("reason")
    if not isinstance(reason, str) or not reason:
        raise ValueError("reprojection reason must be a non-empty string")
    return HomographyAudit(
        errors_mm=tuple(
            _parse_finite_value(value, "reprojection error") for value in errors
        ),
        mean_error_mm=_parse_finite_float(payload, "mean_error_mm", "mean_error_mm"),
        max_error_mm=_parse_finite_float(payload, "max_error_mm", "max_error_mm"),
        rms_pixel_error=_parse_finite_float(
            payload, "rms_pixel_error", "rms_pixel_error"
        ),
        accepted=accepted,
        reason=reason,
    )


_estimate_object_height = estimate_object_height


class RGBDCalibrationEngine:
    """Unified D21 engine composing the planar homography and RGB-D plane."""

    def __init__(
        self,
        camera: CameraIntrinsics,
        homography: PlanarHomographyCalibration,
        plane: ConveyorPlane,
        calibration_id: str,
        created_utc: str = "1970-01-01T00:00:00Z",
    ) -> None:
        if not isinstance(camera, CameraIntrinsics):
            raise ValueError("camera must be CameraIntrinsics")
        if not isinstance(homography, PlanarHomographyCalibration):
            raise ValueError("homography must be a PlanarHomographyCalibration")
        if not homography.audit.accepted:
            raise ValueError(
                f"homography calibration is not accepted: {homography.audit.reason}"
            )
        if not isinstance(plane, ConveyorPlane):
            raise ValueError("plane must be a ConveyorPlane")
        if not isinstance(calibration_id, str) or not calibration_id:
            raise ValueError("calibration_id must be a non-empty string")
        if not isinstance(created_utc, str) or not created_utc:
            raise ValueError("created_utc must be a non-empty string")
        self.camera = camera
        self.homography = homography
        self.plane = plane
        self.calibration_id = calibration_id
        self.created_utc = created_utc

    def pixel_to_belt(self, u: float, v: float) -> tuple[float, float]:
        return self.homography.pixel_to_belt(u, v)

    def belt_to_pixel(self, x: float, y: float) -> tuple[float, float]:
        return self.homography.belt_to_pixel(x, y)

    def pixel_to_belt_batch(self, pixels: np.ndarray) -> np.ndarray:
        return self.homography.pixel_to_belt_batch(pixels)

    def plane_height(self, point: tuple[float, float, float]) -> float:
        return self.plane.height_of_point(point)

    def estimate_object_height(
        self,
        object_id: int,
        depth: np.ndarray,
        mask: np.ndarray | None = None,
        percentile: float = 95.0,
        min_valid_depth_ratio: float = 0.5,
    ) -> ObjectHeightEstimate:
        return _estimate_object_height(
            object_id=object_id,
            depth=depth,
            intrinsics=self.camera,
            plane=self.plane,
            mask=mask,
            homography=self.homography,
            percentile=percentile,
            min_valid_depth_ratio=min_valid_depth_ratio,
        )

    def build_artifact(self) -> CalibrationArtifact:
        return CalibrationArtifact(
            schema_version=ARTIFACT_SCHEMA_VERSION,
            calibration_id=self.calibration_id,
            created_utc=self.created_utc,
            camera=self.camera,
            homography=self.homography.homography,
            belt_corners=self.homography.belt_corners,
            plane=self.plane,
            audit=self.homography.audit,
        )
