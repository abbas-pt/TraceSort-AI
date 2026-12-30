# Phase 1 Data Model - Task D21 Calibration

**Feature**: `013-rgbd-conveyor-calibration` | **Date**: 2026-12-16

Implementation module: `simulation/rgbd_calibration.py`. All dataclasses are frozen and validate in `__post_init__`. Numpy arrays are converted to immutable tuples before storage so values are JSON/YAML-serializable and hashing/equality behave predictably.

## CameraIntrinsics

| Field | Type | Default | Validation |
|---|---|---|---|
| `fx` | float | required | finite, `> 0` |
| `fy` | float | required | finite, `> 0` |
| `cx` | float | required | finite, `0 <= cx <= width` |
| `cy` | float | required | finite, `0 <= cy <= height` |
| `width` | int | required | `> 0` |
| `height` | int | required | `> 0` |
| `depth_scale` | float | `1.0` | finite, `> 0`; raw depth multiplied by this |
| `min_depth_m` | float | `0.05` | finite, `>= 0` |
| `max_depth_m` | float | `10.0` | finite, `> min_depth_m` |

Methods: `back_project(u, v, depth_m) -> (x, y, z)`, `back_project_batch(u, v, depth_m) -> ndarray (N,3)`.

## MarkerSpec / MarkerCornerObservation

- **MarkerSpec**: `marker_id: int >= 0`, `corners_belt: tuple[tuple[float, float], ...]` exactly four finite points in ArUco order TL, TR, BR, BL.
- **MarkerCornerObservation**: `marker_id`, `corner_index in 0..3`, `image_point: (u, v)` finite, `belt_point: (X_B, Y_B)` finite.

`standard_marker_layout(marker_size_m=0.06, inset_m=0.15, belt_length_m=1.8, belt_width_m=0.5) -> tuple[MarkerSpec, ...]` places DICT_4X4_50 ids 0-3 near the four belt corners, inset from the ends, with corners expressed in the D02 belt frame `X in [0, 1.8]`, `Y in [0, 0.5]`.

## HomographyAudit

| Field | Type | Meaning |
|---|---|---|
| `errors_mm` | tuple[float, ...] | per-corner belt-space error in millimetres |
| `mean_error_mm` | float | arithmetic mean |
| `max_error_mm` | float | maximum |
| `rms_pixel_error` | float | diagnostic pixel-space RMS |
| `accepted` | bool | `mean < 1.0 and max <= 2.0` |
| `reason` | str | `"accepted"` or the threshold that failed |

## PlanarHomographyCalibration

| Field | Type | Notes |
|---|---|---|
| `homography` | tuple[3][3] float | pixel `(u,v)` -> belt `(X_B,Y_B)`; `H[2][2]` normalized to 1 when possible |
| `belt_corners` | tuple[4] (X,Y) | the `1.8 m x 0.5 m` conveyor rectangle |
| `audit` | HomographyAudit | acceptance evidence |
| `correspondence_count` | int | number used in the fit |

Methods: `pixel_to_belt(u, v)`, `belt_to_pixel(x, y)`, `pixel_to_belt_batch(points)`, `as_matrix()` (read-only NumPy view), `to_dict()`. Mapping raises `ValueError` when the homogeneous denominator is below `1e-12`. No height `Z` is produced.

## ConveyorPlane

| Field | Type | Validation |
|---|---|---|
| `a, b, c, d` | float | finite; `sqrt(a^2+b^2+c^2) = 1` within `1e-9` |
| `inlier_count` | int | `>= 0` |
| `sample_count` | int | `>= inlier_count` |
| `inlier_ratio` | float | `[0, 1]`, equals `inlier_count / sample_count` when samples exist |
| `rms_error_m` | float | finite, `>= 0` |
| `confidence` | float | `[0, 1]`; combines inlier ratio and residual |

Methods: `height_of_point((x,y,z))`, `height_of_points(points)`, `unit_normal()`, `to_dict()`. `height_of_point` returns `|a x + b y + c z + d| / sqrt(a^2+b^2+c^2)`.

## PlaneFitConfig

`median_kernel: int = 3` (odd, `>= 1`), `ransac_iterations: int = 200`, `inlier_threshold_m: float = 0.01`, `min_points: int = 50`, `min_inlier_ratio: float = 0.5`, `rng_seed: int = 0`. Invalid values raise `ValueError`. A fit that cannot meet `min_points` or `min_inlier_ratio` raises `ValueError` with a structured message (no `NaN` plane).

## DepthFrame (validated depth input)

The module consumes a validated depth input rather than storing a separate frame object; `_depth_metres`, `back_project_depth`, `fit_conveyor_plane`, and `estimate_object_height` enforce this contract.

| Input | Type | Validation |
|---|---|---|
| `depth` | ndarray float | 2-D, shape must equal `(CameraIntrinsics.height, CameraIntrinsics.width)` |
| `intrinsics` | CameraIntrinsics | required; supplies focal lengths, principal point and depth bounds |
| `mask` | ndarray bool or None | same shape as `depth`; `None` means all pixels are considered |
| `depth_scale` | float or None | from `intrinsics.depth_scale`; raw depth is multiplied by it to obtain metres |

## ObjectHeightEstimate

| Field | Type | Validation |
|---|---|---|
| `object_id` | int | `>= 0` |
| `x_m`, `y_m` | float or None | belt coordinates when a homography is available |
| `estimated_height_m` | float | finite, `>= 0` |
| `top_surface_height_m` | float | finite, `>= 0`, percentile elevation |
| `depth_confidence` | float | `[0, 1]` |
| `valid_depth_ratio` | float | `[0, 1]` |
| `low_confidence` | bool | true when ratio `< min_valid_depth_ratio` or no points |
| `valid_point_count` | int | `>= 0` |
| `percentile` | float | the percentile actually used |

Methods: `to_dict()`. When no valid points exist: both heights `0.0`, both ratios `0.0`, `low_confidence = True`.

## CalibrationArtifact

| Field | Type | Notes |
|---|---|---|
| `schema_version` | str | `"1.0"` |
| `calibration_id` | str | non-empty, caller-supplied (e.g. `"belt-rgbd-2026-12-16"`) |
| `created_utc` | str | caller-supplied deterministic ISO-8601 text |
| `camera` | CameraIntrinsics | intrinsics |
| `homography` | tuple[3][3] | pixel-to-belt matrix |
| `belt_corners` | tuple[4] | conveyor rectangle |
| `plane` | ConveyorPlane | `pi_b` coefficients plus fit statistics |
| `audit` | HomographyAudit | reprojection evidence |

Methods: `to_dict()`, `to_json(indent=2)`, `to_yaml()`, `from_dict(mapping)`, `from_json(text)`. Serialization validates every float is finite (`ValueError` otherwise). JSON uses `allow_nan=False`; YAML quotes every string with JSON escaping so identifiers cannot be reinterpreted.

### Serialized schema

```yaml
schema_version: "1.0"
calibration_id: "belt-rgbd-2026-12-16"
created_utc: "2026-12-16T00:00:00Z"
camera:
  fx: 800.0
  fy: 800.0
  cx: 640.0
  cy: 360.0
  width: 1280
  height: 720
  depth_scale: 1.0
  min_depth_m: 0.05
  max_depth_m: 10.0
homography:
  h00: 1.0
  h01: 0.0
  h02: 0.0
  h10: 0.0
  h11: 1.0
  h12: 0.0
  h20: 0.0
  h21: 0.0
  h22: 1.0
belt_corners:
  - [0.0, 0.0]
  - [1.8, 0.0]
  - [1.8, 0.5]
  - [0.0, 0.5]
plane:
  a: 0.0
  b: 0.0
  c: 1.0
  d: -1.0
  inlier_count: 1000
  sample_count: 1050
  inlier_ratio: 0.9523809523809523
  rms_error_m: 0.001
  confidence: 0.95
reprojection:
  mean_error_mm: 0.2
  max_error_mm: 0.4
  rms_pixel_error: 0.1
  accepted: true
  reason: "accepted"
  correspondence_count: 16
```

## Relationships

`RGBDCalibrationEngine` composes one `CameraIntrinsics`, one `PlanarHomographyCalibration` and one `ConveyorPlane`, then emits `CalibrationArtifact` and `ObjectHeightEstimate` records. The engine is the only stateful object; all records are immutable. No database entity is introduced.