# Requirements Checklist: Task D22 - Reprojection Audit & 8-Stage PCA Suction Pose Selection

**Feature**: `014-d22-reprojection-pca-grasp` | **Date**: 2026-12-16

## Scope discipline

- [x] Spec, plan and tasks are limited to D22 only; D23 ByteTrack, D24 deadline equations and D25 integration are explicitly excluded.
- [x] Exactly one picking arm; no second picking arm assets, code or configuration are added.
- [x] No SQLite database or file is created or touched; the only artifact is a Markdown report.
- [x] D01-D21 modules stay byte-identical; D22 imports them read-only.

## Reprojection accuracy

- [x] `verify_reprojection_grid` audits the homography on a deterministic `n x n` belt grid (default `3 x 3` = nine points).
- [x] `mean_error_mm < 1.0` and `max_error_mm <= 2.0` gate the `accepted` flag.
- [x] A rejected audit blocks grasp selection with a structured `NO_VALID_GRASP_CANDIDATE` outcome.
- [x] Errors are reported in millimetres, never in normalised units.

## 8-stage pipeline

- [x] Stage 1 uses `PlanarHomographyCalibration` for `(X, Y)` only and never infers `Z`.
- [x] Stage 2 uses `ConveyorPlane` plane-relative height with a percentile inside `[90, 95]`.
- [x] Stage 3 keeps only valid mask pixels with `h(P) > h_min`, never hallucinating occluded geometry.
- [x] Stage 4 uses the OBB centre only as a seed and additionally generates interior mask candidates.
- [x] Stage 4 evaluates each candidate over a local window whose diameter is at least the pad diameter `D`.
- [x] Stage 5 computes centroid, `3 x 3` covariance, smallest-eigenvalue eigenvector, camera-oriented normal, normal variance and flatness.
- [x] Stage 6 implements all nine rejection criteria with structured reason codes.
- [x] Stage 7 scores with `S = w1*C_contact + w2*C_flat + w3*C_depth + w4*C_edge + w5*C_clearance - w6*C_tilt`.
- [x] Stage 8 emits `NO_VALID_GRASP_CANDIDATE` with `RE_EVALUATE_NEXT_FRAME`, `ADJUST_TIMING` or `ROUTE_TO_RESIDUE_BYPASS`.
- [x] The OBB centre is never used as a forced fallback grasp.

## Schema and performance

- [x] `GraspPoseDescriptor.to_pick_fields()` exposes `grasp_position_mm {x, y, z}`, `grasp_normal {nx, ny, nz}`, `grasp_score`, `contact_coverage`, `surface_flatness`, `edge_distance_mm`, `depth_confidence`.
- [x] The fields round-trip into a validated schema v3.1 `PickAndPlaceCommand`.
- [x] Every emitted number is finite; score-like values are inside `[0, 1]`; distances are non-negative millimetres.
- [x] Warmed per-object grasp selection is `< 5.0 ms`.

## Verification

- [x] `tests/test_d22_pca_grasp.py` covers the reprojection gate, PCA normals on flat/ramp scenes, belt stripping, the 9-point rejection filter, the Stage 8 fallback and the v3.1 schema/latency contract.
- [x] The full pytest suite passes with zero failures (`250` tests: `244` D01-D21 plus `6` D22).
- [x] `simulation/reports/d22_reprojection_pca_report.md` records the measured evidence.
- [x] No Pylance/type diagnostics remain in the new module or the new test module.
