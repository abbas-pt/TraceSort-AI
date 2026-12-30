# Tasks: Task D22 - Reprojection Accuracy Audit & 8-Stage PCA Suction Pose Selection

**Input**: Design documents from `/specs/014-d22-reprojection-pca-grasp/`

**Prerequisites**: `plan.md`, `spec.md`, `research.md`, `data-model.md`, `contracts/pca_grasp_api.md`, `quickstart.md`

**Tests**: REQUIRED. The roadmap mandates `pytest` verification for D22; test tasks precede implementation for every user story.

**Organization**: Tasks are grouped by user story (US1-US4) so the reprojection audit, the 8-stage pipeline, the rejection/fallback logic and the schema/latency contract are independently verifiable.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files or independent test regions)
- **[Story]**: US1, US2, US3, US4
- Exact file paths are included in every task.

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Add the D22 module and test scaffolding without touching D01-D21.

- [X] T001 Create the `simulation/pca_grasp.py` module shell with docstring, `from __future__ import annotations`, NumPy/OpenCV imports and the constants `D22_SCHEMA_VERSION`, `NO_VALID_GRASP_CANDIDATE`, `BELT_FRAME_ID`, `REPROJECTION_MEAN_LIMIT_MM`, `REPROJECTION_MAX_LIMIT_MM`, `DEFAULT_PAD_DIAMETER_M`, `DEFAULT_WEIGHTS`.
- [X] T002 [P] Create `tests/test_d22_pca_grasp.py` with imports, the synthetic camera pose, seeded RNG and scene-builder helper signatures.
- [X] T003 [P] Confirm the D22 module consumes `simulation.rgbd_calibration` (D21), `simulation.contracts` (v3.1) and `simulation.sim_gripper` read-only and introduces no new dependency.

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Validated configuration, belt frame and shared geometry used by every stage.

**CRITICAL**: US1-US4 depend on this phase.

- [X] T004 Implement `SuctionGraspConfig` in `simulation/pca_grasp.py` with every field and bound in `data-model.md`, including `pad_radius_m`, `edge_margin_mm` and `neighborhood_diameter_m` derived properties.
- [X] T005 Implement `ObbFootprint` (`corners_px`, `center_px`, `from_normalized_corners`, `from_mask`, `area_px`) with `ValueError` for malformed, non-finite or degenerate corners.
- [X] T006 Implement `BeltFrame` and `build_belt_frame` in `simulation/pca_grasp.py`, intersecting belt-corner pixel rays with the D21 plane and rejecting parallel/behind-camera/degenerate rays.
- [X] T007 [P] Implement the finite-number, unit-vector and image-shape helpers (`_require_finite`, `_require_unit_vector`, `_validate_depth_and_mask`) in `simulation/pca_grasp.py`.

**Checkpoint**: Configuration, frame and validation contracts are ready; all eight stages can be built.

---

## Phase 3: User Story 1 - Reprojection accuracy audit (Priority: P1) MVP

**Goal**: Independent `n x n` belt-grid reprojection audit of the D21 homography.

**Independent Test**: Calibrate from synthetic correspondences, run `verify_reprojection_grid` for `n = 3` and `n = 5`, assert `mean < 1.0 mm`, `max <= 2.0 mm`, `accepted`, `sample_count == n * n`, and assert a corrupted homography is rejected.

### Tests for User Story 1


---

## Phase 4: User Story 2 - 8-stage RGB-D / PCA suction pose selection (Priority: P2)

**Goal**: Stages 1-5 and 7 for a pickable item: localise, height, masked cloud with belt stripping, candidates, PCA normal, composite score and descriptor.

**Independent Test**: Flat box scene -> descriptor within `2 deg` normal and `5 mm` height of ground truth; tilted ramp -> `2 deg`; belt points stripped; window diameter `>= D`; descriptor fields populated.

### Tests for User Story 2

- [X] T012 [P] [US2] Add the ray-cast depth-scene helpers (`_height_field_depth`, `_box_height_field`, `_ramp_height_field`) to `tests/test_d22_pca_grasp.py`.
- [X] T013 [US2] Add `test_d22_pca_normal_and_height_recover_flat_box_and_ramp` to `tests/test_d22_pca_grasp.py`; assert normal angular error `< 2.0 deg` for the flat box and the known ramp, height within `5 mm`, belt points stripped and the descriptor emitted.
- [X] T014 [US2] Add `test_d22_stage3_strips_belt_points_and_respects_window` to `tests/test_d22_pca_grasp.py`; assert every retained `h(P) > h_min`, no belt pixel survives, and the configured window diameter is `>= D`.

### Implementation for User Story 2

- [X] T015 [US2] Implement stages 1-2 (`_localize_object`, percentile height via `estimate_object_height`) in `simulation/pca_grasp.py`, rejecting low-confidence frames.
- [X] T016 [US2] Implement stage 3 `ObjectPointCloud` / `extract_object_point_cloud` in `simulation/pca_grasp.py` with median denoise, mask back-projection and `h(P) > h_min` stripping.
- [X] T017 [US2] Implement stage 4 candidate generation in `simulation/pca_grasp.py`: OBB centre seed plus `3 x 3` interior grid, distance-transform refinement, deterministic de-duplication and pixel-to-cloud matching.
- [X] T018 [US2] Implement stage 5 `SurfaceModel` / `fit_local_surface` in `simulation/pca_grasp.py` with centroid, covariance, smallest-eigenvalue normal, camera orientation, quadrant normal variance, flatness and residual RMS.
- [X] T019 [US2] Implement stage 7 composite scoring and `GraspPoseDescriptor` (with `to_pick_fields`, `to_dict`) in `simulation/pca_grasp.py`.

**Checkpoint**: Geometry, PCA and scoring are verified on pickable items.

---

## Phase 5: User Story 3 - 9-point rejection filter and structured fallback (Priority: P3)

**Goal**: All nine rejection criteria plus the Stage 8 rejection with fallback action.

**Independent Test**: Hole, seam/step, narrow-edge and crease scenes select an off-centre candidate or reject with `NO_VALID_GRASP_CANDIDATE` and a valid fallback action; `recommend_fallback_action` covers all three actions; an empty depth frame short-circuits.

### Tests for User Story 3

- [X] T020 [P] [US3] Add hole/seam/crease/narrow-strip scene helpers to `tests/test_d22_pca_grasp.py`.
- [X] T021 [US3] Add `test_d22_rejection_filter_selects_offcentre_or_rejects` to `tests/test_d22_pca_grasp.py`; assert off-centre selection on the hole/seam scenes, clean rejection on the narrow strip, no forced OBB-centre descriptor, and the fallback action set.
- [X] T022 [US3] Add `test_d22_fallback_actions_and_empty_frame_are_structured` to `tests/test_d22_pca_grasp.py`; assert the three fallback actions by precedence and the empty-frame short circuit.

### Implementation for User Story 3

- [X] T023 [US3] Implement the nine rejection checks and `RejectionReason` recording in `simulation/pca_grasp.py` (points, coverage, normal variance, edge margin, discontinuity, depth/height reliability, corridor, tilt, contact area).
- [X] T024 [US3] Implement `recommend_fallback_action` and the Stage 8 rejection path in `simulation/pca_grasp.py`, guaranteeing that no descriptor is emitted without an accepted candidate.

**Checkpoint**: Rejection and fallback behaviour are verified; a blind OBB-centre pick is impossible.

---

## Phase 6: User Story 4 - v3.1 schema compatibility and latency (Priority: P4)

**Goal**: Exact v3.1 field projection and `< 5.0 ms` warmed per-object selection.

**Independent Test**: Build a `PickAndPlaceCommand` from `to_pick_fields()` and validate it; time warmed repeated selections and assert the mean is `< 5.0 ms`.

### Tests for User Story 4

- [X] T025 [P] [US4] Add `test_d22_descriptor_matches_v31_schema_and_latency_budget` to `tests/test_d22_pca_grasp.py`; assert the required field names, finite values, `[0, 1]` ranges, a validated `PickAndPlaceCommand`, and a warmed mean latency `< 5.0 ms`.

### Implementation for User Story 4

- [X] T026 [US4] Implement `GraspPoseDescriptor.to_pick_fields` and `GraspSelection.to_dict` in `simulation/pca_grasp.py` using the exact schema v3.1 keys.
- [X] T027 [US4] Implement `SuctionGraspEngine.select_grasp` / `select_suction_grasp` orchestration with per-stage short circuits and no per-call re-allocation of the belt frame.

**Checkpoint**: Handoff schema and latency budget are verified.

- [X] T008 [P] [US1] Add `test_d22_reprojection_grid_meets_accuracy_gate` to `tests/test_d22_pca_grasp.py` covering the 9-point grid, a wider 25-point grid and the corrupted-homography rejection.
- [X] T009 [US1] Add the synthetic camera-pose fixture (`_belt_to_camera_pose`, `_project_belt_points`, `_calibrated_fixture`) to `tests/test_d22_pca_grasp.py`.

### Implementation for User Story 1


---

## Phase 7: Polish & Cross-Cutting Concerns

- [X] T028 [P] Run `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q tests/test_d22_pca_grasp.py` and record the exact D22 pass count.
- [X] T029 Run `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q` and confirm all 244 pre-existing D01-D21 tests plus all D22 tests pass with zero failures.
- [X] T030 [P] Execute the `quickstart.md` validation scenarios and confirm the documented thresholds.
- [X] T031 Write `simulation/reports/d22_reprojection_pca_report.md` with the measured reprojection, PCA, rejection and latency evidence.
- [X] T032 Audit scope: confirm no D01-D21 module was modified, no SQLite database or file was created, no second picking arm and no D23-D25 code were added, and no Pylance/type diagnostics remain in `simulation/pca_grasp.py` or `tests/test_d22_pca_grasp.py`.

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: starts immediately.
- **Foundational (Phase 2)**: depends on Setup; blocks every user story.
- **US1 (Phase 3)**: depends on Foundational. MVP.
- **US2 (Phase 4)**: depends on Foundational and consumes the US1 frame.
- **US3 (Phase 5)**: depends on US2 candidate evaluation.
- **US4 (Phase 6)**: depends on the US2 descriptor and the US3 acceptance path.
- **Polish (Phase 7)**: depends on all stories.

### Within Each User Story

Tests are written first and must fail, then implementation proceeds from models to engine orchestration, then the checkpoint is validated.

### Parallel Opportunities

- T002/T003 in setup; T007 validation helpers alongside `SuctionGraspConfig`.
- T008 and T009 can be authored together; T012 scene helpers serve US2 and US3.
- T028/T030/T031 can run after their dependencies.

## Implementation Strategy

### MVP First (US1)

1. Complete Setup + Foundational.
2. Complete US1 and validate the `mean < 1.0 mm` / `max <= 2.0 mm` gate independently.

### Incremental Delivery

1. US1 -> reprojection evidence.
2. US2 -> PCA normals, heights, belt stripping, descriptor.
3. US3 -> nine rejections and structured fallback.
4. US4 -> schema and latency, then the full regression run and the report.

## Notes

- [P] tasks touch different files or independent test regions.
- All D01-D21 modules must remain byte-identical; D22 only imports them.
- Do not implement D23 ByteTrack, D24 deadline equations or D25 integration.
- The weekly `week_05_summary.md` is generated at D25, not D22.

- [X] T010 [US1] Implement `ReprojectionGridReport` and `verify_reprojection_grid` in `simulation/pca_grasp.py` with millimetre errors and the Appendix I.1 acceptance rule.
- [X] T011 [US1] Wire the reprojection report into `SuctionGraspEngine.verify_reprojection` and make a rejected audit short-circuit grasp selection with `NO_VALID_GRASP_CANDIDATE`.

**Checkpoint**: Homography accuracy is independently verified before any grasp pose exists.
