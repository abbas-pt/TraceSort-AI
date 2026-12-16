# Tasks: Task D21 - ArUco Planar Homography & RGB-D Conveyor Plane Calibration

**Input**: Design documents from `/specs/013-rgbd-conveyor-calibration/`

**Prerequisites**: `plan.md`, `spec.md`, `research.md`, `data-model.md`, `contracts/rgbd_calibration_api.md`, `quickstart.md`

**Tests**: REQUIRED. The specification and roadmap mandate `pytest` verification; test tasks precede implementation for every user story.

**Organization**: Tasks are grouped by user story (US1-US4) so each calibration stage is independently testable.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies)
- **[Story]**: US1, US2, US3, US4
- Exact file paths are included in every task.

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Add the D21 module and test scaffolding without touching D01-D20.

- [X] T001 Create the `simulation/rgbd_calibration.py` module shell with module docstring, `from __future__ import annotations`, NumPy/OpenCV imports, constants `BELT_LENGTH_M = 1.8`, `BELT_WIDTH_M = 0.5`, `HOMOGRAPHY_MEAN_ERROR_LIMIT_MM = 1.0`, `HOMOGRAPHY_MAX_ERROR_LIMIT_MM = 2.0`, `ARTIFACT_SCHEMA_VERSION = "1.0"`.
- [X] T002 [P] Create `tests/test_d21_rgbd_calibration.py` with imports, seeded RNG fixtures, and synthetic-scene helper signatures.
- [X] T003 [P] Confirm in `tests/test_d21_rgbd_calibration.py` that `cv2.aruco` is importable and that `cv2.findHomography` is used through the public module; do not add a third-party dependency.

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Shared camera and numeric infrastructure required by both calibration stages.

**CRITICAL**: US1-US4 depend on this phase.

- [X] T004 Implement `CameraIntrinsics` in `simulation/rgbd_calibration.py` with `CameraIntrinsics.fx`, `CameraIntrinsics.fy`, `CameraIntrinsics.cx`, `CameraIntrinsics.cy`, `CameraIntrinsics.width`, `CameraIntrinsics.height`, `CameraIntrinsics.depth_scale`, `CameraIntrinsics.min_depth_m`, `CameraIntrinsics.max_depth_m` validated per `data-model.md`; add `back_project` and `to_dict`.
- [X] T005 Implement shared finite-number and matrix helpers in `simulation/rgbd_calibration.py`: `_require_finite`, `_require_int`, `_normalize_homography`, `_matrix_from_rows`, `_apply_to_points`, `_points_are_degenerate`; invalid or non-finite values raise `ValueError`.
- [X] T006 Add validated depth-input checks in `simulation/rgbd_calibration.py` via `_depth_metres` and `back_project_depth` (2-D depth shape equal to the camera `width x height`, optional boolean mask with the same shape, `depth_scale`, and near/far validity) per the `DepthFrame` input contract in `data-model.md`.

**Checkpoint**: Camera and numeric contracts are ready; both stages can be built.

---

## Phase 3: User Story 1 - 4-corner ArUco planar homography (Priority: P1) MVP

**Goal**: Detect four ArUco markers or accept four-corner correspondences, fit `H`, and audit `(X, Y)` reprojection within Appendix I.1.

**Independent Test**: Render synthetic markers, detect/calibrate, assert `mean_error_mm < 1.0` and `max_error_mm <= 2.0`; reject noisy/degenerate calibrations; round-trip mapping.

### Tests for User Story 1

- [X] T007 [P] [US1] Add a synthetic ArUco renderer helper to `tests/test_d21_rgbd_calibration.py` that composites DICT_4X4_50 markers onto a belt-colored image through a known belt-to-image projective transform.
- [X] T008 [US1] Add `test_d21_synthetic_aruco_calibration_meets_appendix_i1_thresholds` to `tests/test_d21_rgbd_calibration.py`; it must fail before T011-T015 and then prove `HomographyAudit.mean_error_mm < 1.0`, `HomographyAudit.max_error_mm <= 2.0`, `HomographyAudit.accepted is True`.
- [X] T009 [US1] Add `test_d21_noisy_and_degenerate_calibrations_are_rejected` to `tests/test_d21_rgbd_calibration.py`; assert `HomographyAudit.accepted is False` when either threshold is exceeded and `ValueError` for fewer than four or collinear correspondences.
- [X] T010 [US1] Add `test_d21_pixel_belt_mapping_round_trips_without_height` to `tests/test_d21_rgbd_calibration.py`; assert forward/inverse round trip within `0.5 px` and that no API returns `Z`.

### Implementation for User Story 1

- [X] T011 [US1] Implement `MarkerSpec` (`MarkerSpec.marker_id`, `MarkerSpec.corners_belt`) and `standard_marker_layout` in `simulation/rgbd_calibration.py` for the `1.8 m x 0.5 m` belt.
- [X] T012 [US1] Implement `MarkerCornerObservation` and `detect_aruco_corners` in `simulation/rgbd_calibration.py` using `cv2.aruco` with optional `CORNER_REFINE_SUBPIX`; return only observed layout markers.
- [X] T013 [US1] Implement `HomographyAudit` (`errors_mm`, `mean_error_mm`, `max_error_mm`, `rms_pixel_error`, `accepted`, `reason`) and `estimate_homography` in `simulation/rgbd_calibration.py` using `cv2.findHomography` plus deterministic normalization.
- [X] T014 [US1] Implement `PlanarHomographyCalibration` (`homography`, `belt_corners`, `audit`, `correspondence_count`) with `pixel_to_belt`, `belt_to_pixel`, `pixel_to_belt_batch`, `as_matrix`, `to_dict` in `simulation/rgbd_calibration.py`.
- [X] T015 [US1] Implement `calibrate_homography` and `calibrate_from_aruco` in `simulation/rgbd_calibration.py`, returning rejected calibrations with `accepted=False` and raising `ValueError` when detection yields fewer than four correspondences.

**Checkpoint**: `(X, Y)` calibration is independently verified. No height logic exists yet.

---

## Phase 4: User Story 2 - RGB-D plane `pi_b` and plane-relative height `Z` (Priority: P2)

**Goal**: Fit the empty-belt plane from noisy tilted-camera depth and recover known box heights.

**Independent Test**: Fit a synthetic plane; compare normal/offset to ground truth; recover known-height boxes via `h(P)` and the 90th-95th percentile elevation.

### Tests for User Story 2

- [X] T016 [P] [US2] Add synthetic RGB-D fixture helpers (tilted pinhole ray-plane depth generator, Gaussian depth noise, box top-surface regions) to `tests/test_d21_rgbd_calibration.py`.
- [X] T017 [US2] Add `test_d21_plane_fit_matches_tilted_camera_ground_truth` to `tests/test_d21_rgbd_calibration.py`; assert unit normal (`sqrt(a^2+b^2+c^2) = 1` within `1e-9`), normal angle `<= 2 deg`, offset error `<= 5 mm`, and reported `ConveyorPlane.inlier_ratio`.
- [X] T018 [US2] Add `test_d21_plane_relative_height_recovers_known_boxes` to `tests/test_d21_rgbd_calibration.py`; assert `ConveyorPlane.height_of_point` and `ObjectHeightEstimate.estimated_height_m` / `top_surface_height_m` recover known heights within `5 mm`.

### Implementation for User Story 2

- [X] T019 [US2] Implement `PlaneFitConfig` (`median_kernel`, `ransac_iterations`, `inlier_threshold_m`, `min_points`, `min_inlier_ratio`, `rng_seed`) and `median_denoise_depth` in `simulation/rgbd_calibration.py` per `data-model.md`.
- [X] T020 [US2] Implement `back_project_depth` in `simulation/rgbd_calibration.py`, excluding zero, `NaN`, `Inf`, below-`min_depth_m` and above-`max_depth_m` samples.
- [X] T021 [US2] Implement seeded RANSAC plus SVD plane fitting in `fit_conveyor_plane` in `simulation/rgbd_calibration.py`; normalize coefficients, orient the largest-magnitude coefficient positive, and raise `ValueError` when `min_points`/`min_inlier_ratio` cannot be met.
- [X] T022 [US2] Implement `ConveyorPlane` (`a`, `b`, `c`, `d`, `inlier_count`, `sample_count`, `inlier_ratio`, `rms_error_m`, `confidence`) with `height_of_point`, `height_of_points`, `unit_normal`, `to_dict` in `simulation/rgbd_calibration.py`.
- [X] T023 [US2] Implement `ObjectHeightEstimate` (`object_id`, `x_m`, `y_m`, `estimated_height_m`, `top_surface_height_m`, `depth_confidence`, `valid_depth_ratio`, `low_confidence`, `valid_point_count`, `percentile`) and `estimate_object_height` in `simulation/rgbd_calibration.py`, including percentile validation in `[0, 100]` with the roadmap's 90th-95th window documented and defaulted to the 95th percentile.

**Checkpoint**: Plane calibration and height recovery are independently verified.

---

## Phase 5: User Story 3 - Low-confidence and missing-depth handling (Priority: P3)

**Goal**: Never emit `NaN`/`Inf` heights and flag sparse or empty footprints.

**Independent Test**: Run 0%, 5%, 40% and 100% valid-depth footprints; verify ratios, confidence and flags.

### Tests for User Story 3

- [X] T024 [P] [US3] Add `test_d21_low_confidence_depth_is_flagged_and_finite` to `tests/test_d21_rgbd_calibration.py`; assert `ObjectHeightEstimate.valid_depth_ratio` tracks coverage, `ObjectHeightEstimate.depth_confidence` is in `[0, 1]`, low coverage yields `ObjectHeightEstimate.low_confidence is True`, and every float is finite.
- [X] T025 [US3] Add `test_d21_empty_depth_returns_zero_fallback` to `tests/test_d21_rgbd_calibration.py`; assert height `0.0`, both ratios `0.0`, `low_confidence is True`, never `NaN`/`Inf`.

### Implementation for User Story 3

- [X] T026 [US3] Implement `valid_depth_ratio` and clamped `depth_confidence` in `estimate_object_height` in `simulation/rgbd_calibration.py`, including the `min_valid_depth_ratio` low-confidence flag and finite `0.0` no-point fallback.
- [X] T027 [US3] Ensure `fit_conveyor_plane` and `estimate_object_height` return structured `ValueError` messages for insufficient valid depth, shape mismatches, and invalid percentile/ratio arguments in `simulation/rgbd_calibration.py`.

**Checkpoint**: Depth robustness is verified; no non-finite value can escape.

---

## Phase 6: User Story 4 - Deterministic export and per-frame latency (Priority: P4)

**Goal**: Produce byte-identical JSON/YAML `CalibrationArtifact` for `config.yaml` and meet `< 2.0 ms` warmed projection.

**Independent Test**: Export twice, compare bytes, round-trip JSON, and time a warmed 1,000-pixel batch.

### Tests for User Story 4

- [X] T028 [P] [US4] Add `test_d21_artifact_export_is_deterministic_and_round_trips` to `tests/test_d21_rgbd_calibration.py`; assert byte-identical JSON and YAML, `json.loads` validity, required keys (`schema_version`, `calibration_id`, `created_utc`, `camera`, `homography`, `belt_corners`, `plane`, `reprojection`), and `CalibrationArtifact.from_json` reconstruction within `1e-9`.
- [X] T029 [US4] Add `test_d21_warmed_projection_latency_is_under_two_milliseconds` to `tests/test_d21_rgbd_calibration.py`; warm the engine, time repeated 1,000-pixel frames, and assert per-frame `< 2.0 ms` with finite coordinates.

### Implementation for User Story 4

- [X] T030 [US4] Implement `CalibrationArtifact` (`schema_version`, `calibration_id`, `created_utc`, `camera`, `homography`, `belt_corners`, `plane`, `audit`) with `to_dict` and `to_json` in `simulation/rgbd_calibration.py`, rejecting non-finite values.
- [X] T031 [US4] Implement the deterministic YAML emitter and `CalibrationArtifact.to_yaml` in `simulation/rgbd_calibration.py` using JSON-quoted strings and shortest round-trip floats.
- [X] T032 [US4] Implement `CalibrationArtifact.from_dict` and `CalibrationArtifact.from_json` in `simulation/rgbd_calibration.py` per `data-model.md`.
- [X] T033 [US4] Implement `RGBDCalibrationEngine` in `simulation/rgbd_calibration.py` with `pixel_to_belt`, `belt_to_pixel`, vectorized `pixel_to_belt_batch`, `plane_height`, `estimate_object_height`, and `build_artifact`; reject a calibration whose `audit.accepted` is false.

**Checkpoint**: Handoff artifact and latency budget are verified.

---

## Phase 7: Polish & Cross-Cutting Concerns

- [X] T034 [P] Run `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q tests/test_d21_rgbd_calibration.py` and record the exact D21 pass count.
- [X] T035 Run `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q` and confirm all 235 pre-existing D01-D20 tests plus all D21 tests pass with zero failures (re-run the scheduler-sensitive D16 latency test if a single Windows spike occurs).
- [X] T036 [P] Execute the `quickstart.md` validation scenarios and confirm the documented thresholds, export keys and latency.
- [X] T037 Audit scope: run `git diff --stat`, confirm no D01-D20 module was modified, no SQLite database or file was created, no second picking arm or D22-D25 code was added, and no Pylance/type diagnostics remain in `simulation/rgbd_calibration.py` and `tests/test_d21_rgbd_calibration.py`.

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: Starts immediately.
- **Foundational (Phase 2)**: Depends on Setup; blocks all user stories.
- **US1 (Phase 3)**: Depends on Foundational. MVP.
- **US2 (Phase 4)**: Depends on Foundational; integrates with US1 only for `ObjectHeightEstimate.x_m`/`y_m`.
- **US3 (Phase 5)**: Depends on US2 height estimation.
- **US4 (Phase 6)**: Depends on US1 + US2 artifacts.
- **Polish (Phase 7)**: Depends on all stories.

### Within Each User Story

Tests are written first and must fail, then implementation proceeds from models to services, then the checkpoint is validated.

### Parallel Opportunities

- T002/T003 in setup; T016 synthetic RGB-D fixtures can be written alongside US1 tests.
- T028 and T029 can be authored together.
- T034/T036 can run after their dependencies.

## Implementation Strategy

### MVP First (US1)

1. Complete Setup + Foundational.
2. Complete US1 and validate the Appendix I.1 thresholds independently.
3. Stop and review the homography audit before adding depth.

### Incremental Delivery

1. US1 -> validate `(X, Y)`.
2. US2 -> validate `pi_b` and `Z`.
3. US3 -> validate robustness flags.
4. US4 -> validate export and latency, then run the full regression suite.

## Notes

- [P] tasks touch different files or independent test regions.
- `simulation/calibration.py` and all D01-D20 modules must remain byte-identical.
- Do not implement D22 8-stage PCA scoring, D23 ByteTrack, D24 deadline equations or D25 integration.
- The weekly `week_05_summary.md` is generated at D25, not D21.