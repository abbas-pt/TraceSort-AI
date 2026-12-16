# Data Model: Task D22 - Reprojection Audit & 8-Stage PCA Suction Pose Selection

**Feature**: `014-d22-reprojection-pca-grasp` | **Date**: 2026-12-16

All entities are frozen dataclasses with `__post_init__` validation. Invalid arguments raise `ValueError`; no entity can hold `NaN` or `Inf`.

## SuctionGraspConfig

| Field | Type | Default | Validation |
|---|---|---|---|
| `pad_diameter_m` | float | `0.020` | finite, `> 0` |
| `height_percentile` | float | `95.0` | `90.0 <= value <= 95.0` (roadmap window) |
| `min_height_m` | float | `0.003` | finite, `> 0` (belt-stripping `h_min`) |
| `neighborhood_radius_m` | float | `0.015` | finite, `>= pad_diameter_m / 2` |
| `min_valid_points` | int | `12` | `>= 3` |
| `min_pad_contact_coverage` | float | `0.55` | `[0, 1]` |
| `max_normal_variance_deg` | float | `8.0` | `(0, 90]` |
| `edge_margin_factor` | float | `0.75` | `(0, 2]`, margin `= factor * D` |
| `min_edge_margin_mm` | float | `8.0` | finite, `>= 0` |
| `max_step_mm` | float | `4.0` | finite, `> 0` |
| `max_hole_fraction` | float | `0.35` | `[0, 1]` |
| `min_depth_confidence` | float | `0.30` | `[0, 1]` |
| `min_valid_depth_ratio` | float | `0.5` | `[0, 1]` |
| `min_local_valid_ratio` | float | `0.5` | `[0, 1]` |
| `min_contact_area_ratio` | float | `0.35` | `[0, 1]` |
| `max_grasp_height_m` | float | `0.30` | finite, `> min_height_m` |
| `max_height_deviation_m` | float | `0.015` | finite, `> 0` |
| `max_tilt_rad` | float | `0.5236` | `(0, pi]`, matches `GripperConfig.max_tilt_rad` |
| `approach_clearance_m` | float | `0.050` | finite, `> 0` |
| `corridor_radius_margin_m` | float | `0.002` | finite, `>= 0` |
| `weights` | tuple[float, ...] | `(0.30, 0.25, 0.15, 0.15, 0.10, 0.05)` | exactly six finite `>= 0` values |
| `min_ttg_for_adjust_timing_ms` | float | `150.0` | finite, `>= 0` |
| candidate_grid_size | int | 3 | odd, >= 3 |
| candidate_budget | int | 3 | 1 <= budget <= grid_size ** 2 |

Derived properties: `pad_radius_m = D / 2`, `edge_margin_mm = max(edge_margin_factor * D, min_edge_margin_mm) * 1000`, `neighborhood_diameter_m = 2 * neighborhood_radius_m` (documented to be `>= D`).

## BeltFrame

| Field | Type | Validation |
|---|---|---|
| `origin_m` | tuple[float, float, float] | finite |
| `x_axis` / `y_axis` / `z_axis` | tuple[float, float, float] | unit length (within `1e-9`), mutually orthonormal |

Methods: `camera_to_belt(points) -> np.ndarray (N, 3)`, `belt_to_camera(points) -> np.ndarray (N, 3)`, `to_dict()`.

`build_belt_frame(camera, homography, plane) -> BeltFrame` intersects the pixel rays of belt corners `(0, 0)`, `(L, 0)` and `(0, W)` with the calibrated plane. Failure cases (ray parallel to the plane, intersection behind the camera, degenerate `x_axis`) raise `ValueError`.

## ReprojectionGridReport

| Field | Type | Validation |
|---|---|---|
| `grid_size` | int | `>= 3` |
| `sample_count` | int | equals `grid_size ** 2` |
| `errors_mm` | tuple[float, ...] | finite, `>= 0`, length `sample_count` |
| `mean_error_mm` / `max_error_mm` | float | finite, `>= 0`, consistent with `errors_mm` |
| `accepted` | bool | true only when `mean < 1.0` and `max <= 2.0` |
| `reason` | str | non-empty |

`verify_reprojection_grid(homography, grid_size=3)` samples the belt at `(i + 0.5) / n * L` and `(j + 0.5) / n * W`, maps `belt -> pixel -> belt`, and measures the displacement in millimetres.

## ObjectPointCloud

| Field | Type | Validation |
|---|---|---|
| `object_id` | int | `>= 0` |
| `points_camera` | np.ndarray `(N, 3)` | finite |
| `points_belt` | np.ndarray `(N, 3)` | finite |
| `pixels` | np.ndarray `(N, 2)` | finite, `(u, v)` |
| `heights_m` | np.ndarray `(N,)` | finite, all `> min_height_m` |
| `valid_pixel_count` | int | equals `N` |
| `footprint_pixel_count` | int | `>= valid_pixel_count` |
| `valid_depth_ratio` | float | `[0, 1]` |

## SurfaceModel

| Field | Type | Validation |
|---|---|---|
| `point_count` | int | `>= 1` |

## GraspCandidate

| Field | Type | Meaning |
|---|---|---|
| `candidate_index` | int | deterministic index in the generated set |
| `source` | `CandidateSource` | `OBB_CENTER` or `INTERIOR_MASK` |
| `pixel` | tuple[float, float] | candidate `(u, v)` |
| `point_camera` | tuple[float, float, float] | nearest measured surface point |
| `point_belt_mm` | tuple[float, float, float] | same point in `{B}`, millimetres |
| `surface` | `SurfaceModel` | stage 5 result for this candidate |
| `contact_coverage` | float | `[0, 1]` pad disk coverage |
| `surface_flatness` | float | `[0, 1]` from PCA |
| `edge_distance_mm` | float | `>= 0` mask distance-transform margin |
| `depth_confidence` | float | `[0, 1]` frame-level confidence |
| `normal_variance_deg` | float | `[0, 90]` |
| `tilt_rad` | float | `[0, pi]` angle between normal and belt normal |
| `clearance_m` | float | `>= 0` corridor clearance |
| `usable_contact_area_mm2` | float | `>= 0` |
| `hole_fraction` | float | `[0, 1]` invalid depth inside the mask-covered pad disk |
| `height_spread_mm` | float | `>= 0` robust `p95 - p5` of local plane residuals |
| `height_mm` | float | plane-relative candidate height |
| `score` | float | `[0, 1]` composite score |
| `score_terms` | tuple[float, ...] | the six normalised terms `C_contact..C_tilt` |
| `accepted` | bool | true only when `rejection_reasons` is empty |
| `rejection_reasons` | tuple[`RejectionReason`, ...] | every failed criterion |

`RejectionReason` is a `str` enum with values `INSUFFICIENT_POINTS`, `LOW_PAD_COVERAGE`, `HIGH_NORMAL_VARIANCE`, `EDGE_MARGIN`, `DISCONTINUITY`, `LOW_DEPTH_RELIABILITY`, `APPROACH_CORRIDOR_BLOCKED`, `TILT_LIMIT`, `INSUFFICIENT_CONTACT_AREA`, `DEGENERATE_LOCAL_SURFACE`.

## GraspPoseDescriptor

| Field | Type | Validation |
|---|---|---|
| `object_id` | int | `>= 0` |
| `grasp_position_mm` | tuple[float, float, float] | finite |
| `grasp_normal` | tuple[float, float, float] | finite, unit length |
| `grasp_score` | float | `[0, 1]` |
| `contact_coverage` | float | `[0, 1]` |
| `surface_flatness` | float | `[0, 1]` |
| `edge_distance_mm` | float | `>= 0` |
| `depth_confidence` | float | `[0, 1]` |
| `frame_id` | str | non-empty (`belt_plane_frame`) |
| `candidate_source` | `CandidateSource` | provenance |

`to_pick_fields()` returns the schema v3.1 keys: `grasp_position_mm` as `{x, y, z}`, `grasp_normal` as `{nx, ny, nz}`, plus `grasp_score`, `contact_coverage`, `surface_flatness`, `edge_distance_mm`, `depth_confidence` and `schema_version = "3.1"`. `to_dict()` returns the full record including provenance.

## GraspSelection

| Field | Type | Meaning |
|---|---|---|
| `object_id` | int | tracked item id |
| `status` | `SelectionStatus` | `SELECTED` or `REJECTED` |
| `descriptor` | `GraspPoseDescriptor | None` | present only when `status == SELECTED` |
| `candidates` | tuple[`GraspCandidate`, ...] | every evaluated candidate, accepted or not |
| `rejection_code` | str | `NO_VALID_GRASP_CANDIDATE` when rejected |
| `fallback_action` | `FallbackAction | None` | set exactly when rejected |
| `fallback_reason` | str | non-empty when rejected |
| `reprojection` | `ReprojectionGridReport` | audit evidence used by the selection |
| `top_surface_height_m` | float | stage 2 percentile estimate |
| `valid_depth_ratio` | float | stage 2 frame ratio |
| `depth_confidence` | float | stage 2 confidence |
| `object_xy_m` | tuple[float, float] | stage 1 belt localisation |

`to_dict()` produces a JSON-safe record for logging and for the D22 evidence report.

## Stage contracts

| Stage | Input | Output | Failure handling |
|---|---|---|---|
| 1 | mask/OBB, `PlanarHomographyCalibration` | belt `(X, Y)` | `ValueError` only for malformed OBB |
| 2 | depth, mask, `ConveyorPlane` | `ObjectHeightEstimate` | low confidence -> stage 8 rejection |
| 3 | depth, mask, `CameraIntrinsics`, `ConveyorPlane` | `ObjectPointCloud` | too few points -> stage 8 rejection |
| 4 | cloud, OBB, mask | candidate seeds | none pass -> stage 8 rejection |
| 5 | candidate neighbourhood | `SurfaceModel` | degenerate -> criterion (i)/(iii) rejection |
| 6 | candidate metrics | `rejection_reasons` | never raises |
| 7 | accepted candidates | `GraspPoseDescriptor` | highest score wins; ties break by candidate index |
| 8 | zero accepted candidates | `GraspSelection` rejected | emits code + fallback action |

| `centroid_m` | tuple[float, ...] | 3 finite values |
| `normal` | tuple[float, ...] | 3 finite values, unit length, `n . (camera - centroid) > 0` |
| `eigenvalues` | tuple[float, float, float] | ascending, finite, `>= 0` |
| `flatness` | float | `[0, 1]` |
| `normal_variance_deg` | float | `[0, 90]` |
| `residual_rms_m` | float | `>= 0` |

`fit_local_surface(points, camera_origin=(0, 0, 0)) -> SurfaceModel` raises `ValueError` for fewer than three points or non-finite coordinates.
