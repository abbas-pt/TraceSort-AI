# Public API Contract - `simulation.rgbd_calibration` (D21)

**Version**: 1.0 | **Consumers**: D22 grasp pipeline, Reza's D22 `config.yaml` validation, D25 integration.

The module is import-safe without PyBullet. It uses NumPy and OpenCV only.

## Module constants

- `HOMOGRAPHY_MEAN_ERROR_LIMIT_MM: float = 1.0`
- `HOMOGRAPHY_MAX_ERROR_LIMIT_MM: float = 2.0`
- `BELT_LENGTH_M: float = 1.8`, `BELT_WIDTH_M: float = 0.5`
- `ARTIFACT_SCHEMA_VERSION: str = "1.0"`

## Camera

```python
@dataclass(frozen=True)
class CameraIntrinsics:
    fx: float; fy: float; cx: float; cy: float
    width: int; height: int
    depth_scale: float = 1.0
    min_depth_m: float = 0.05
    max_depth_m: float = 10.0

    def back_project(self, u: float, v: float, depth_m: float) -> tuple[float, float, float]: ...
    def to_dict(self) -> dict[str, float | int]: ...
```

Contract: invalid intrinsics raise `ValueError`. `back_project` requires finite `depth_m > 0`.

## Stage 1 - ArUco planar homography

```python
@dataclass(frozen=True)
class MarkerSpec:
    marker_id: int
    corners_belt: tuple[tuple[float, float], ...]  # TL, TR, BR, BL

def standard_marker_layout(
    marker_size_m: float = 0.06, inset_m: float = 0.15,
    belt_length_m: float = BELT_LENGTH_M, belt_width_m: float = BELT_WIDTH_M,
) -> tuple[MarkerSpec, ...]: ...

def detect_aruco_corners(
    image: np.ndarray,
    layout: Sequence[MarkerSpec],
    dictionary_name: str = "DICT_4X4_50",
    refine_subpixel: bool = True,
) -> tuple[MarkerCornerObservation, ...]: ...

def estimate_homography(
    image_points: Sequence[tuple[float, float]],
    belt_points: Sequence[tuple[float, float]],
) -> tuple[tuple[float, float, float], ...]: ...

def calibrate_homography(
    correspondences: Sequence[MarkerCornerObservation],
    belt_corners: Sequence[tuple[float, float]] | None = None,
) -> PlanarHomographyCalibration: ...

def calibrate_from_aruco(
    image: np.ndarray,
    layout: Sequence[MarkerSpec] | None = None,
    dictionary_name: str = "DICT_4X4_50",
    belt_corners: Sequence[tuple[float, float]] | None = None,
) -> PlanarHomographyCalibration: ...
```

Contract:

- `detect_aruco_corners` returns observations for markers present in both the image and the layout; it never fabricates corners.
- `estimate_homography` requires at least four finite, non-collinear correspondences and raises `ValueError` otherwise.
- `calibrate_homography` returns a `PlanarHomographyCalibration` whose `audit.accepted` is `mean < 1.0 mm and max <= 2.0 mm`. A rejected calibration is still returned (with `accepted=False` and a reason) so callers can inspect and log it; callers must check `audit.accepted` before use.
- `calibrate_from_aruco` raises `ValueError` when detection yields fewer than four correspondences.
- Mapping is strictly planar: `pixel_to_belt`/`belt_to_pixel` never return `Z`.

## Stage 2 - RGB-D conveyor plane and height

```python
@dataclass(frozen=True)
class PlaneFitConfig:
    median_kernel: int = 3
    ransac_iterations: int = 200
    inlier_threshold_m: float = 0.01
    min_points: int = 50
    min_inlier_ratio: float = 0.5
    rng_seed: int = 0

@dataclass(frozen=True)
class ConveyorPlane:
    a: float; b: float; c: float; d: float
    inlier_count: int; sample_count: int
    inlier_ratio: float; rms_error_m: float; confidence: float

    def height_of_point(self, point: tuple[float, float, float]) -> float: ...
    def height_of_points(self, points: np.ndarray) -> np.ndarray: ...

def fit_conveyor_plane(
    depth: np.ndarray,
    intrinsics: CameraIntrinsics,
    mask: np.ndarray | None = None,
    config: PlaneFitConfig | None = None,
) -> ConveyorPlane: ...

def median_denoise_depth(depth: np.ndarray, kernel: int = 3) -> np.ndarray: ...

def back_project_depth(
    depth: np.ndarray, intrinsics: CameraIntrinsics, mask: np.ndarray | None = None
) -> tuple[np.ndarray, np.ndarray]: ...  # (N,3) points, (H,W) valid mask

@dataclass(frozen=True)
class ObjectHeightEstimate:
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
) -> ObjectHeightEstimate: ...
```

Contract:

- `fit_conveyor_plane` raises `ValueError` for shape mismatches, invalid config, insufficient valid points, or an inlier ratio below `min_inlier_ratio`. It never returns a non-finite coefficient.
- Coefficients satisfy `sqrt(a^2+b^2+c^2) = 1` within `1e-9`; `inlier_ratio = inlier_count / sample_count`.
- `estimate_object_height` requires `0 <= percentile <= 100` and `0 <= min_valid_depth_ratio <= 1`; invalid values raise `ValueError`.
- When `mask` is `None`, the whole image is the footprint. The function reports plane-relative distances of valid points inside the mask.
- When no valid points exist, `estimated_height_m = top_surface_height_m = 0.0`, ratios `0.0`, `low_confidence = True`; never `NaN`/`Inf`.
- `x_m`/`y_m` are populated only when a homography is supplied.

## Artifact and engine composition

```python
@dataclass(frozen=True)
class CalibrationArtifact:
    schema_version: str
    calibration_id: str
    created_utc: str
    camera: CameraIntrinsics
    homography: tuple[tuple[float, float, float], ...]
    belt_corners: tuple[tuple[float, float], ...]
    plane: ConveyorPlane
    audit: HomographyAudit

    def to_dict(self) -> dict[str, object]: ...
    def to_json(self, indent: int = 2) -> str: ...
    def to_yaml(self) -> str: ...
    @classmethod
    def from_dict(cls, payload: Mapping[str, object]) -> CalibrationArtifact: ...
    @classmethod
    def from_json(cls, text: str) -> CalibrationArtifact: ...

class RGBDCalibrationEngine:
    def __init__(self, camera, homography, plane, calibration_id,
                 created_utc="1970-01-01T00:00:00Z") -> None: ...
    def pixel_to_belt(self, u: float, v: float) -> tuple[float, float]: ...
    def belt_to_pixel(self, x: float, y: float) -> tuple[float, float]: ...
    def pixel_to_belt_batch(self, pixels: np.ndarray) -> np.ndarray: ...
    def plane_height(self, point: tuple[float, float, float]) -> float: ...
    def estimate_object_height(self, object_id, depth, mask=None,
                               percentile=95.0, min_valid_depth_ratio=0.5) -> ObjectHeightEstimate: ...
    def build_artifact(self) -> CalibrationArtifact: ...
```

Contract:

- `RGBDCalibrationEngine` rejects a calibration whose `audit.accepted` is false with `ValueError` (a rejected calibration must not be exported as ready).
- `build_artifact` is pure: identical engine state produces byte-identical JSON and YAML. It contains the homography, intrinsics, plane coefficients and reprojection metrics required by `config.yaml`.
- `pixel_to_belt_batch` accepts an `(N, 2)` array and returns `(N, 2)`; non-finite input raises `ValueError`. Warmed latency over 1,000 pixels must be `< 2.0 ms`.
- No method writes files, opens sockets, touches PyBullet, or creates a database.

## Exceptions

`ValueError` for all invalid inputs and unrecoverable calibration geometry. Accuracy shortfalls are not exceptions in `calibrate_homography`; they are represented by `audit.accepted = False`. The engine and artifact builders treat a rejected audit as invalid input.

## Explicitly out of scope

D22 8-stage PCA surface normal and suction candidate scoring, D23 ByteTrack, D24 deadline equations, D25 integration, a second picking arm, and SQLite persistence.