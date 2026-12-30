# Feature Specification: Task D22 - Reprojection Accuracy Audit & 8-Stage RGB-D / Point-Cloud PCA Suction Pose Selection

**Feature Branch**: `014-d22-reprojection-pca-grasp`

**Created**: 2026-12-16

**Status**: Implemented - D22 verification complete (`250/250` project tests: `244` existing D01-D21 plus `6` new D22 tests, zero failures). Reprojection accuracy (`mean < 1.0 mm`, `max <= 2.0 mm`) and the 8-stage RGB-D/PCA suction pose selection pipeline are verified; Open Item #3 (empirical tuning of the height percentile, edge threshold and scoring weights) is initialised only, D23-D25 remain out of scope.

**Input**: User description: "Task D22 - Reprojection accuracy audit (`< 1.0 mm` mean, `<= 2.0 mm` max) plus the 8-stage RGB-D height, masked point-cloud extraction, local PCA surface normal and 9-point candidate rejection/composite scoring suction pose selection pipeline in `simulation/pca_grasp.py`, integrated with the D21 `simulation/rgbd_calibration.py` module, with `pytest` verification, an evidence report at `simulation/reports/d22_reprojection_pca_report.md`, and zero regressions to all 244 existing D01-D21 tests. Single picking arm only, zero SQLite databases. Do not implement D23-D25."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Reprojection accuracy audit over a 9-point validation grid (Priority: P1)

The D21 homography maps pixels to conveyor coordinates. Before any grasp pose is emitted, D22 must re-verify that mapping independently of the calibration correspondences: a deterministic `3 x 3` validation grid spanning the `1.8 m x 0.5 m` belt is projected `belt -> pixel -> belt`, and the round-trip error must satisfy the Appendix I.1 gate (mean `< 1.0 mm`, max `<= 2.0 mm`). The audit result is attached to the D22 report and is a hard precondition for grasp selection.

**Why this priority**: A grasp pose that is geometrically displaced by more than a millimetre is indistinguishable from a suction failure. Gate 5 signs off on homography accuracy, so D22 owns the independent verification evidence, not just the D21 self-audit over its own markers.

**Independent Test**: Build the D21 calibration from synthetic correspondences with known pixel noise, run `verify_reprojection_grid` at grid sizes `3` and `5`, and assert the reported mean and maximum errors satisfy the thresholds and that the sample count equals `grid_size ** 2`.

**Acceptance Scenarios**:

1. **Given** an accepted D21 `PlanarHomographyCalibration`, **When** the 9-point grid audit runs, **Then** it returns nine samples with `mean_error_mm < 1.0`, `max_error_mm <= 2.0` and `accepted is True`.
2. **Given** a corrupted homography whose grid error exceeds either threshold, **When** the audit runs, **Then** `accepted is False` with a reason naming the failing threshold, and the grasp engine refuses to emit a descriptor.
3. **Given** any grid size `n >= 3`, **When** the audit runs, **Then** it produces exactly `n * n` samples, all finite and non-negative.

---

### User Story 2 - 8-stage RGB-D / PCA suction pose selection (Priority: P2)

For a detected item the engine must localise it in `(X, Y)` on the belt (stage 1), recover its plane-relative height from the 90th-95th percentile of valid depth samples (stage 2), extract the masked visible-surface point cloud with belt points stripped (`h(P) > h_min`, stage 3), generate candidates seeded at the OBB geometric centre plus interior mask candidates evaluated over a local window at least as wide as the suction pad diameter `D` (stage 4), estimate a local PCA surface normal with normal variance and flatness metrics (stage 5), apply the 9-point rejection filter (stage 6), rank survivors with the composite score `S = w1*C_contact + w2*C_flat + w3*C_depth + w4*C_edge + w5*C_clearance - w6*C_tilt` and emit the `GraspPoseDescriptor` (stage 7), and emit a structured rejection when nothing survives (stage 8).

**Why this priority**: This is the perception half of the suction pick and the direct producer of the v3.1 `grasp_position_mm`, `grasp_normal`, `grasp_score`, `contact_coverage`, `surface_flatness`, `edge_distance_mm` and `depth_confidence` fields that Reza's daemon consumes.

**Independent Test**: Synthesise a tilted-camera RGB-D frame containing a flat box on the belt, run the engine, and assert the reported normal matches the known box top normal within `2 deg`, the reported height matches the known box height, and a descriptor is produced with every v3.1 field populated. Then synthesise a tilted ramp and a creased/holed surface and assert the recovered normals and the rejection behaviour.

**Acceptance Scenarios**:

1. **Given** a flat horizontal box on the calibrated belt, **When** the pipeline runs, **Then** the local PCA normal is within `2 deg` of the true upward normal, the descriptor height is within `5 mm` of the true box height, and the descriptor is emitted with `grasp_score in [0, 1]`.
2. **Given** a ramp tilted by a known angle, **When** the pipeline runs, **Then** the recovered PCA normal is within `2 deg` of the true ramp normal, or the candidate is rejected with a structured reason when the tilt exceeds the configured gripper bound.
3. **Given** a scene whose visible point cloud contains belt points, **When** stage 3 runs, **Then** every retained point satisfies `h(P) > h_min`, the belt contributes zero points, and no occluded geometry is invented.
4. **Given** a candidate point, **When** stage 4 runs, **Then** the local neighbourhood window used for PCA and metrics spans at least the suction pad contact diameter `D`, and the OBB centre is only one candidate among the interior candidates.


---

### User Story 3 - 9-point rejection filter and Stage 8 structured fallback (Priority: P3)

Nine independent rejection criteria guard every candidate: minimum valid point count, pad contact coverage, maximum normal variance, mask distance-transform edge margin scaled to `D`, gap/hole/seam/sharp-fold discontinuity, depth and height reliability, collision-free approach corridor against belt and neighbouring items, gripper tilt bound compatibility, and minimum usable contact area. When the OBB centre lies on a hole, seam, edge or steep crease the pipeline must move to an off-centre flat candidate; when no candidate survives it must never force an OBB-centre pick and must instead emit `NO_VALID_GRASP_CANDIDATE` with a recommended fallback action.

**Why this priority**: The roadmap forbids a forced OBB-centre fallback because a blind pick on a hole or seam guarantees a seal failure and a dropped item. A structured rejection is what lets D23/D24 re-time the capture or bypass the item to residue.

**Independent Test**: Run the pipeline on four synthetic scenes - OBB centre on a hole, on a step/seam, on a narrow strip edge, and on a steep crease - and assert that either an off-centre flat candidate is selected with a documented source tag, or the selection is rejected with `NO_VALID_GRASP_CANDIDATE` and a fallback action, and that in no case is the OBB centre silently returned.

**Acceptance Scenarios**:

1. **Given** an OBB centre that falls on a depth hole but a flat off-centre top surface inside the mask, **When** the pipeline runs, **Then** the reported candidate source is an interior candidate (not the OBB centre) and every rejection reason recorded for the centre candidate names the failing criterion.
2. **Given** an item too narrow for the pad edge margin on every axis, **When** the pipeline runs, **Then** no descriptor is emitted, the status is `REJECTED`, and `rejection_code` is `NO_VALID_GRASP_CANDIDATE`.
3. **Given** a rejected object, **When** the fallback action is requested, **Then** it is one of `RE_EVALUATE_NEXT_FRAME`, `ADJUST_TIMING` or `ROUTE_TO_RESIDUE_BYPASS`, chosen by documented precedence and never `OBB_CENTER`.
4. **Given** a depth frame whose valid ratio is below the configured minimum, **When** the pipeline runs, **Then** it short-circuits to `NO_VALID_GRASP_CANDIDATE` with `RE_EVALUATE_NEXT_FRAME` and never evaluates a guess.

---

### User Story 4 - v3.1 schema compatibility and per-object latency (Priority: P4)

The descriptor must expose exactly the schema v3.1 grasp fields so Reza's daemon can build a `PICK_AND_PLACE` command without reinterpretation, and one object's grasp selection must complete in `< 5.0 ms` so the `<= 50 ms` end-to-end budget survives nine candidates per object.

**Why this priority**: A field-name mismatch silently breaks the handoff, and a slow candidate loop destroys the latency budget that Gate 5/9 verify.

**Independent Test**: Convert the descriptor fields into `simulation.contracts.PickAndPlaceCommand`, validate the command, and time a warmed per-object selection over repeated frames.

**Acceptance Scenarios**:

1. **Given** a selected descriptor, **When** `to_pick_fields()` is consumed, **Then** it contains `grasp_position_mm {x, y, z}`, `grasp_normal {nx, ny, nz}`, `grasp_score`, `contact_coverage`, `surface_flatness`, `edge_distance_mm` and `depth_confidence`, all finite, with the score-like fields in `[0, 1]` and the distances in millimetres.
2. **Given** the descriptor fields, **When** a v3.1 `PickAndPlaceCommand` is constructed and validated, **Then** validation passes with `schema_version == "3.1"`.
3. **Given** a warmed engine, **When** a representative object is processed repeatedly, **Then** the mean per-object grasp selection latency is below `5.0 ms`.

---

### Edge Cases

- Empty or all-zero depth frame, or a mask with no overlapping pixel: short-circuit to `NO_VALID_GRASP_CANDIDATE` with `RE_EVALUATE_NEXT_FRAME`; never raise `NaN` or produce a descriptor.
- Mask footprint smaller than one pixel or outside the image: structured rejection, not an exception.
- Fewer than the minimum number of surface points after belt stripping (`h(P) > h_min`): structured rejection with the measured point count.
- OBB corners supplied in normalized `[0, 1]` image coordinates instead of pixels: normalised by explicit `ObbFootprint.from_normalized_corners`; an OBB with fewer than four corners raises `ValueError`.
- Degenerate OBB (zero area, collinear corners): `ValueError` from the footprint contract.
- Pad diameter larger than the object, or `pad_diameter_m <= 0`, or `min_pad_contact_coverage` outside `[0, 1]`: `ValueError` from `SuctionGraspConfig`.
- Weights `w1..w6` negative or not finite: `ValueError`; the score is clamped to `[0, 1]` after the signed tilt penalty.
- Candidate whose PCA covariance is degenerate (all points coincident): rejection reason `DEGENERATE_LOCAL_SURFACE`, not an exception.
- Neighbour item overlapping the pad footprint: rejection reason `APPROACH_CORRIDOR_BLOCKED`.
- Belt points above `h_min` because of depth noise specks: they are isolated points that fail the minimum valid point count or the pad coverage criterion, never a valid grasp.
- The OBB centre is never used as a fallback grasp; a `descriptor` may only be emitted for a candidate that passed all nine criteria.
- Latency measured on a cold interpreter (first call) is excluded from the budget; the measurement is warmed, as with the D16/D21 budgets.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The implementation MUST provide `simulation/pca_grasp.py` as the unified D22 engine integrating `simulation/rgbd_calibration.py`, with the public API documented in `contracts/pca_grasp_api.md`.
- **FR-002**: The engine MUST provide `verify_reprojection_grid` producing an `n x n` (default `3 x 3`) belt-grid reprojection audit with `mean_error_mm`, `max_error_mm`, per-sample errors and an `accepted` flag that is true only when mean `< 1.0 mm` and max `<= 2.0 mm`.
- **FR-003**: The engine MUST refuse to select a grasp when the reprojection audit is rejected, returning a structured `NO_VALID_GRASP_CANDIDATE` selection.
- **FR-004**: Stage 1/2 MUST localise the object using `PlanarHomographyCalibration` `(X, Y)` and `ConveyorPlane` plane-relative height, MUST estimate the top-surface elevation from a percentile inside the 90th-95th window, and MUST reject frames whose `valid_depth_ratio` or `depth_confidence` is below the configured minimum.
- **FR-005**: Stage 3 MUST back-project only valid depth pixels inside the mask and keep only points with `h(P) > h_min`, removing conveyor-belt points and never extrapolating occluded geometry.
- **FR-006**: Stage 4 MUST use the OBB geometric centre strictly as an initial search seed and MUST additionally generate interior mask candidates, evaluating each candidate over a local 3D window whose diameter is at least the suction pad contact diameter `D`.
- **FR-007**: Stage 5 MUST compute the neighbourhood centroid and the `3 x 3` covariance `C = (1/N) * sum((p_i - p_bar)(p_i - p_bar)^T)`, MUST select the eigenvector of the smallest eigenvalue as the surface normal, MUST orient it toward the camera/exterior, and MUST report the normal variance, flatness and residual metrics.
- **FR-008**: Stage 6 MUST implement all nine rejection criteria (valid point count, pad contact coverage, normal variance, edge margin scaled to `D`, discontinuity, depth/height reliability, approach corridor, gripper tilt bound, usable contact area) and MUST record the failing criterion code on the candidate.
- **FR-009**: Stage 7 MUST score survivors with `S = w1*C_contact + w2*C_flat + w3*C_depth + w4*C_edge + w5*C_clearance - w6*C_tilt`, MUST clamp the score to `[0, 1]`, and MUST emit the `GraspPoseDescriptor` with `grasp_position_mm`, `grasp_normal`, `grasp_score`, `contact_coverage`, `surface_flatness`, `edge_distance_mm` and `depth_confidence`.
- **FR-010**: Stage 8 MUST emit `NO_VALID_GRASP_CANDIDATE` with a `FallbackAction` in `{RE_EVALUATE_NEXT_FRAME, ADJUST_TIMING, ROUTE_TO_RESIDUE_BYPASS}` when no candidate survives, MUST never fall back to the OBB centre, and MUST NOT raise for a rejected object.
- **FR-011**: The descriptor MUST expose the schema v3.1 grasp fields (`grasp_position_mm {x, y, z}`, `grasp_normal {nx, ny, nz}`, `grasp_score`, `contact_coverage`, `surface_flatness`, `edge_distance_mm`, `depth_confidence`) and MUST construct a valid `PickAndPlaceCommand` through the existing `simulation/contracts.py` contract.
- **FR-012**: All scoring weights, the height percentile, the edge-margin factor and the pad diameter MUST be explicit, validated, documented configuration values representing the initial (not empirically finalised) Open Item #3 values.
- **FR-013**: A warmed per-object grasp selection MUST complete in `< 5.0 ms` on the local CPU.
- **FR-014**: The implementation MUST NOT modify the D01-D21 modules or their behavior, MUST NOT introduce a second picking arm, MUST NOT create or touch a SQLite database, and MUST NOT implement D23 (ByteTrack), D24 (deadline equations) or D25 work. Invalid arguments raise `ValueError`.

### Key Entities *(include if feature involves data)*

- **SuctionGraspConfig**: Validated D22 parameters - pad diameter `D`, height percentile inside the 90th-95th window, `h_min`, neighbourhood window size, the nine rejection thresholds, the six scoring weights and the gripper tilt bound.
- **BeltFrame**: Metric orthonormal belt frame recovered from the D21 homography and plane - origin at belt corner `(0, 0)`, `+X` along the `1.8 m` length, `+Y` across the `0.5 m` width, `+Z` along the outward plane normal toward the camera; converts camera-frame points to belt-frame metres.
- **ReprojectionGridReport**: `n x n` validation grid audit - per-sample errors in millimetres, mean, max, grid size, accepted flag and reason.
- **ObjectPointCloud**: Stage 3 output - belt-frame and camera-frame visible surface points, their pixels, plane-relative heights, valid pixel count, footprint pixel count and valid depth ratio.
- **SurfaceModel**: Stage 5 output - centroid, unit normal oriented toward the camera, eigenvalues, flatness, normal variance in degrees, planarity, residual RMS and supporting point count.
- **GraspCandidate**: One stage 4 candidate with source tag (`OBB_CENTER` or `INTERIOR_MASK`), pixel, belt-frame point, metrics for all nine criteria, composite score, accepted flag and rejection reason codes.
- **GraspPoseDescriptor**: Stage 7 result - `grasp_position_mm`, `grasp_normal`, `grasp_score`, `contact_coverage`, `surface_flatness`, `edge_distance_mm`, `depth_confidence`, frame id and winning candidate source, with a v3.1 field projection.
- **GraspSelection**: Per-object outcome - status, optional descriptor, all evaluated candidates, `NO_VALID_GRASP_CANDIDATE` code, fallback action, fallback reason and stage 1/2 diagnostics.



## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: The 9-point (and wider) reprojection grid audit reports `mean < 1.0 mm` and `max <= 2.0 mm` on the synthetic tilted-camera calibration, and rejects a corrupted homography.
- **SC-002**: Local PCA normals on flat and tilted synthetic surfaces are recovered within `2.0 deg` of ground truth, and the reported flatness/normal variance distinguish flat, tilted and creased surfaces.
- **SC-003**: Stage 3 removes every belt point (`h(P) <= h_min`) from the retained cloud and recovers the known box height within `5 mm`.
- **SC-004**: On hole, seam/step, edge and crease scenes the pipeline either selects an off-centre flat candidate or rejects with `NO_VALID_GRASP_CANDIDATE` plus a fallback action; a blind OBB-centre pick is impossible by construction and by test.
- **SC-005**: The emitted descriptor satisfies the v3.1 grasp field contract and round-trips into a valid `PickAndPlaceCommand`.
- **SC-006**: Warmed per-object grasp selection is `< 5.0 ms`.
- **SC-007**: The full project pytest suite (all `244` D01-D21 tests plus the `6` new D22 tests) passes with zero failures and no new Pylance/type diagnostics.
- **SC-008**: `simulation/reports/d22_reprojection_pca_report.md` records the measured reprojection, PCA, rejection and latency evidence from the executed verification run.

## Assumptions

- The D21 calibration (`PlanarHomographyCalibration`, `ConveyorPlane`, `CameraIntrinsics`) is accepted and available; D22 never re-fits or edits D21 behavior.
- Grasp poses are expressed in the belt frame `{B}` recovered from the D21 calibration. The `{B} -> {R1}` mounting transform is a fixed workcell constant owned by D06/D18 (`{R1}` is mounted at world `(0.48, -0.37, 0.10)` with axes parallel to world axes), so the engine exposes the frame explicitly instead of guessing it.
- Depth is metric, the camera is a pinhole RGB-D sensor with the D21 intrinsics, and the object's visible top surface is sufficient for PCA; occluded geometry is never reconstructed.
- The suction pad contact diameter `D`, the 90th-95th height percentile, the edge-distance margin factor and the weights `w1..w6` are D22 defaults only; empirical finalisation is Open Item #3 and remains open for D47.
- All work runs on the local Windows laptop, CPU only, offline, zero budget, with NumPy and OpenCV already installed.
