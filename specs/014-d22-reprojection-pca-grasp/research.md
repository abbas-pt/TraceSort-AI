# Research: Task D22 - Reprojection Audit & 8-Stage PCA Suction Pose Selection

**Feature**: `014-d22-reprojection-pca-grasp` | **Date**: 2026-12-16

## Decision 1 - Metric frame for `grasp_position_mm`

**Decision**: Build an orthonormal belt frame `{B}` from the D21 calibration: origin at belt corner `(0, 0)`, `+X` along the `1.8 m` length, `+Y` across the `0.5 m` width, `+Z` along the outward plane normal (oriented toward the camera). Every 3D point is `(x, y, z) = ((P - O) . e_x, (P - O) . e_y, (P - O) . e_z)`.

**Rationale**: The D21 homography defines belt coordinates with an origin at the belt corner, while the UR5 frame `{R1}` is mounted at world `(0.48, -0.37, 0.10)` with axes parallel to world axes. Deriving `{B}` from the calibration keeps D22 free of an invented extrinsic, gives a right-handed metric frame for PCA, and makes the height axis identical to the plane-relative `Z` that Stage 2 estimates. The `{B} -> {R1}` mounting transform remains a D06/D18 workcell constant that the engine exposes rather than guesses.

**Alternatives rejected**: (a) reporting camera-frame coordinates - unusable for the daemon and inconsistent with the v3.1 frame contract; (b) assuming `{B} == {R1}` - silently wrong by the belt-corner offset; (c) fitting a new extrinsic in D22 - out of scope and duplicates D21.

## Decision 2 - Belt-point stripping and visible-surface-only reconstruction

**Decision**: Median-denoise the depth frame with the D21 `median_denoise_depth(kernel=3)`, back-project only valid mask pixels with `back_project_depth`, compute `h(P)` with `ConveyorPlane.height_of_points`, and keep only `h(P) > h_min` (default `3 mm`).

**Rationale**: `h_min` above the belt noise floor removes belt points without discarding thin items. Because every retained point comes from a measured pixel, occluded geometry is never hallucinated, which the roadmap requires explicitly.

**Alternatives rejected**: (a) range-cropping by camera depth - fails for a tilted belt; (b) mesh/hull completion - invents geometry that the suction seal cannot verify; (c) using the raw (non-denoised) depth - single-pixel speckle survives `h_min` and corrupts local covariance.

## Decision 3 - Candidate seeding

**Decision**: Seed the candidate set with the OBB geometric centre plus eight interior points on a `3 x 3` grid spanning `25%..75%` of both OBB axes, then deterministically refine each seed to the local maximum of the mask distance transform inside the pad-radius window and de-duplicate identical pixels. The result is at most nine candidates, tagged `OBB_CENTER` or `INTERIOR_MASK`.

**Rationale**: The roadmap forbids the OBB centre as a forced fallback but explicitly allows it as an initial search seed. A `3 x 3` interior grid guarantees that a flat region exists off a centred hole, seam or crease, and the distance-transform refinement pulls seeds onto the widest interior area. A bounded candidate count is what keeps the `< 5.0 ms` budget predictable.

**Alternatives rejected**: (a) dense raster scan - unbounded candidate count and latency; (b) random sampling - non-deterministic tests; (c) centre-only - violates the OBB-centre rule.

## Decision 4 - Local PCA formulation

**Decision**: For the neighbourhood points inside a sphere of radius `r = 0.75 * D` (window diameter `1.5 * D >= D`), compute `p_bar`, `C = (1/N) * sum (p_i - p_bar)(p_i - p_bar)^T`, take the eigenvector of the smallest eigenvalue as the normal, and flip it when `n . (camera_origin - p_bar) < 0`.


## Decision 6 - Contact coverage, edge margin and usable contact area

**Decision**: Measure coverage in the pixel domain: project the pad radius to pixels with `r_px = r_pad * f / depth`, count valid surface pixels (valid depth and `h(P) > h_min`) inside the disk divided by the disk pixels. Measure `edge_distance_mm` from `cv2.distanceTransform` of the mask at the candidate pixel, converted with `mm_per_px = depth * 1000 / f`. Compute `usable_contact_area_mm2 = n_valid * (depth * 1000 / fx) * (depth * 1000 / fy)`.

**Rationale**: Pixel-domain counting is exact, deterministic and O(window) per candidate, and it naturally penalises depth holes (missing data) in the same measurement that penalises mask edges. Metric conversion uses the local depth, so it is valid for the tilted camera.

**Alternatives rejected**: (a) 3D disk area from point density - sensitive to sampling anisotropy; (b) fixed pixel radius - wrong at different standoffs; (c) ignoring the mask - the pad would be allowed to overhang.

## Decision 7 - Discontinuity and approach-corridor tests

**Decision**: Discontinuity is rejected when the robust signed-distance spread (`p95 - p5` of the plane distances in the neighbourhood) exceeds `max_step_m` (default `4 mm`) or when the invalid-depth fraction inside the mask-covered pad disk exceeds `max_hole_fraction` (default `0.35`). The corridor test rejects when any cloud point outside the candidate's own neighbourhood lies inside a cylinder of radius `r_pad + 2 mm` between `+0.5 mm` and `50 mm` along the outward normal, or when a neighbour mask overlaps the pad disk.

**Rationale**: The spread test catches seams, steps and sharp folds; the hole fraction catches missing data that coverage alone might mask; the corridor test is the practical "collision-free approach" proxy for a top-down suction approach, and belt points never block because they were already stripped.

**Alternatives rejected**: (a) max-min range - one speckle destroys it; (b) full collision mesh - out of scope for D22; (c) ignoring neighbours - the roadmap explicitly lists belt/neighbour clearance.

## Decision 8 - Composite scoring

**Decision**: `C_contact = contact_coverage`, `C_flat = flatness`, `C_depth = depth_confidence`, `C_edge = min(1, edge_distance_mm / (2 * D_mm))`, `C_clearance = min(1, clearance_m / (r_pad + 2 mm))`, `C_tilt = tilt_rad / max_tilt_rad`, and `S = clamp(w1*C_contact + w2*C_flat + w3*C_depth + w4*C_edge + w5*C_clearance - w6*C_tilt, 0, 1)` with default weights `(0.30, 0.25, 0.15, 0.15, 0.10, 0.05)`.

**Rationale**: The formula is the roadmap's expression verbatim, every term is normalised to `[0, 1]`, and the tilt term is subtractive as specified. The defaults sum to `1.00`, so a perfect candidate scores `1.00` minus the tilt penalty.

**Alternatives rejected**: (a) hard-coded weights inside the function - Open Item #3 requires them to be configurable and documented; (b) unclamped score - a large tilt penalty could go negative and break the v3.1 `[0, 1]` field.

## Decision 9 - Stage 8 fallback precedence

**Decision**: Precedence is (1) `RE_EVALUATE_NEXT_FRAME` when the depth frame was unusable (no valid points, `valid_depth_ratio` or `depth_confidence` below the minimum, or reprojection audit rejected); (2) `ADJUST_TIMING` when the frame was usable but the item still has time on the belt (`ttg_ms` above the configured minimum) so an earlier/later capture may expose a better surface; (3) `ROUTE_TO_RESIDUE_BYPASS` otherwise, including items too narrow for the pad edge margin. The returned action is always one of the three enum values and never an OBB-centre pick.

**Rationale**: The roadmap names exactly these three actions. Ordering them by "cheapest recovery first" matches the pipeline: a bad frame is fixed by the next frame, a bad view by re-timing, and an unpickable item by residue bypass.

**Alternatives rejected**: (a) always bypass - wastes recoverable items; (b) always re-evaluate - an unpickable item would starve the queue; (c) raising an exception - Reza's queue needs a structured decision.

## Decision 10 - Verification fixtures

**Decision**: The test module builds a physically consistent synthetic scene: an explicit camera pose relative to the belt frame, marker-corner correspondences projected through that pose and fed to `calibrate_homography`, a plane fitted from the same pose, ray-cast depth from a belt-frame height field (flat box, tilted ramp, roof crease, step seam, depth hole), and seeded Gaussian depth/pixel noise.

**Rationale**: Ray casting from a height field gives depth that is exactly consistent with the belt frame and the plane, so PCA normals, heights and candidate metrics can be asserted against analytic ground truth instead of against another approximation. Using explicit correspondences (a documented D21 input path) avoids brittle ArUco rendering while still exercising the real homography estimator.

**Alternatives rejected**: (a) rendering ArUco images again - duplicates D21 coverage and adds brittleness; (b) hand-written depth arrays - cannot exercise the tilted camera consistently; (c) mocking the calibration - would not verify the D21 integration.

**Rationale**: This is exactly the Section 6.5 formulation. Orientation toward the camera is needed so the approach corridor and the tilt term have a stable sign. `r = 0.75 * D` satisfies the "window at least the pad diameter" rule while staying smaller than typical item footprints.

**Alternatives rejected**: (a) plane RANSAC per candidate - slower and unnecessary for a 15 mm window; (b) normal from the depth gradient - biased at depth discontinuities; (c) unsigned orientation - an ambiguous tilt term.


## Final implementation notes (post-implementation reconciliation)

- **Reprojection audit path**: the 9-point grid audit compares the D21 homography
  against the metric camera/plane geometry (`belt -> pixel -> plane ray -> {B}`).
  A pure `H`/`H^-1` round trip is algebraically exact, so it could never fail; the
  geometry cross-check is what makes `mean < 1.0 mm` / `max <= 2.0 mm` meaningful.
- **Object ROI execution**: stages 1-7 run on a mask-bounded crop with a shifted
  principal point (`_roi_bounds` / `_roi_camera`), and one median-denoised ROI is
  shared by stage 2, stage 3 and the pad-disk maps. This is what keeps the
  per-object latency inside the `5.0 ms` budget on a CPU-only laptop.
- **Stage 2 placement**: the percentile/confidence pass is folded into the stage 3
  surface cloud (belt points already stripped), using the D21
  `ratio * exp(-spread / 0.05)` formula; the plane-relative geometry still comes
  from `ConveyorPlane`.
- **Candidate budget**: the `3 x 3` seed set is ranked by mask distance-transform
  depth and only `candidate_budget` (default `3`) seeds are evaluated, so nine seeds
  can never blow the latency budget while the OBB centre remains just one seed.
- **Depth-confidence gate**: `min_depth_confidence` defaults to `0.30` because the
  D21 spread includes the visible side band of an oblique view; the per-candidate
  coverage/hole/edge criteria enforce the actual seal quality.
- **Quadrant normal variance**: implemented from quadrant centroid tilt
  (`atan(|offset| / in-plane radius)`) rather than four extra per-quadrant
  eigendecompositions, which keeps the crease detector cheap and deterministic.

## Decision 5 - Normal variance and flatness metrics

**Decision**: Split the neighbourhood into four quadrants in the fitted plane basis, compute a sub-normal for each quadrant with at least three points, and report the RMS angular deviation from the main normal as `normal_variance_deg`. When fewer than two quadrants are usable, fall back to `atan(sqrt(lambda_min / lambda_mid))`. Report `flatness = clamp((lambda_mid - lambda_min) / lambda_max, 0, 1)` and `residual_rms = sqrt(lambda_min)`.

**Rationale**: A crease or fold is invisible to a single covariance normal but obvious in quadrant sub-normals. The eigenvalue fallback keeps the metric defined for sparse windows, and the planarity ratio is the standard surface-flatness measure reused by the D08 suction gate.

**Alternatives rejected**: (a) residual RMS alone - a crease can have a small residual; (b) curvature from a local quadric fit - more coefficients than 15 mm windows support.
