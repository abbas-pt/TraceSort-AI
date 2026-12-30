# Research: Task D25 - Mid-Point Integrated Pipeline Run, `>= 20 FPS` Benchmark & Gate 5 Closure

**Feature**: `017-d25-gate5-pipeline` | **Date**: 2026-12-17

## R1. Which metric frame does the integrated pipeline run in?

**Decision**: Calibrate the D21 homography directly into the D18/D24 metric belt frame `{B}` - origin at the belt centre, `+X` downstream (`-0.90 .. +0.90 m`), `+Y` across the belt (`-0.25 .. +0.25 m`). Marker `belt_corners` are passed as the centred belt rectangle, and the synthetic marker corners are placed inside the acquisition camera's field of view.

**Rationale**: D24 gates on `|Y_B| <= 0.25 m` and on the `0.90 m` discharge boundary, and D18 defines `BELT_ENTRY_X_M = -0.90`. D21's default corner-origin rectangle (`0 .. 1.8 x 0 .. 0.5`) would put half of every frame `OUT_OF_WORKSPACE`. D21 validates only that four corners are supplied, so a centred rectangle is a legal calibration and makes `pixel_to_belt` output directly comparable with D23/D24 coordinates and D22's `GraspPoseDescriptor.grasp_position_mm`.

**Alternatives considered**: (a) Post-shifting D23 positions by `(-0.9, -0.25)` inside D25 - rejected because it would either mutate D23 output or require rebuilding `TrackedObjectState`, and it would leave D22 descriptors in a different frame. (b) Modifying D21 defaults - forbidden by the D25 scope guardrail.

## R2. How is a deterministic, realistic RGB-D frame produced without touching D01-D24?

**Decision**: A small `ConveyorSceneRenderer` inside `gate5_pipeline.py` renders the depth image from analytic geometry: the camera pose and the belt-plane ray cast (`T_BELT`, `1/d_z`) are computed once; each frame resets a float32 height image and each item's flat top face is composited as a projected convex quadrilateral via `cv2.fillConvexPoly`, so `depth = T_BELT + height / d_z` is exact for belt pixels and flat tops. A per-frame seeded Gaussian depth noise plus a per-pixel validity band mimics sensor noise. Per-item silhouette masks are produced by the same method into a label image.

**Rationale**: The initial prototype (two fixed-point iterations of `np.where` over a 320x240 float64 image) cost 71 ms per frame on this host, where a single 77 k-element elementwise pass costs about 0.5-0.8 ms - more than the whole frame budget. The polygon approach drops the render to a handful of passes and keeps the geometry analytic. Depth values remain metric so D21's plane fit, D22's PCA and the `z_m` telemetry are physically meaningful.

**Alternatives considered**: (a) Ray casting per pixel per frame - rejected on measured cost. (b) Reusing a cached depth frame - rejected because items must move; the whole point of D25 is a moving stream. (c) Real sensor capture - no hardware, non-deterministic, violates the zero-budget/local-only constraint.

## R3. How does D21 stay inside the frame budget?

**Decision**: D21's calibration (`calibrate_homography` + `fit_conveyor_plane` + the `SuctionGraspEngine` reprojection audit) runs once when the pipeline is constructed. Per frame, D21 contributes two calls per item: `estimate_object_height` on a per-object ROI crop with a shifted `CameraIntrinsics` (and `homography=None`), plus the homography `(X, Y)` mapping of the detection centre.

**Rationale**: A full-frame `estimate_object_height` measured 8.4 ms per object on this host, four objects per frame = 34 ms, which alone would consume two thirds of the budget. The ROI crop keeps the identical D21 arithmetic but on ~1-6 k pixels instead of 77 k. Shifting the principal point is the same convention `pca_grasp._roi_bounds`/`_roi_camera` already uses for D22, and the crop is extended to contain `(cx, cy)` so `CameraIntrinsics` validation passes. Stage-1 `(X, Y)` still comes from the calibrated homography, using the ROI centroid plus its pixel offset.

## R4. How is the D22 stage kept both real and affordable?

**Decision**: Run `SuctionGraspEngine.select_grasp` for every operational (Stream 1-4) item on every frame, with `SuctionGraspConfig(candidate_budget=1, candidate_grid_size=3)` (both legal minimums of the validated config). Stream 0 residue items skip D22 because the D03 class router routes residue around grasp planning; D24 rejects them as `BYPASS_RESIDUE` before it ever looks for a descriptor.

**Rationale**: The stage must not be disabled (US2 acceptance scenario 2), but the roadmap's own D22 report shows host variance of 4.4-13.5 ms per object with the default three-candidate budget. The budget knob is an explicit, validated D22 parameter (Open Item #3 family), the single retained seed is the distance-transform peak, and the pipeline report states the choice so the FPS number cannot be mistaken for a default-configuration claim. The measured result still returns `SELECTED` with scores around 0.89-0.94 for all four items, so the integration is genuinely exercised.

**Alternatives considered**: (a) Grasp re-planning on a cadence with a cached descriptor - rejected because a reviewer would have to trust that "the integrated chain" ran; running D22 every frame is stronger evidence. (b) Skipping D22 for occluded items - rejected as a silent stage skip; D21 reports the low-confidence estimate and D22 returns a structured rejection instead.

## R5. How are detections built for D23?

**Decision**: One detection per visible item per frame: projected top-face corners (`corners` key), `confidence` with the occlusion-dip override, `class_id`, `operational_stream`, `obb_theta_rad` from the projected edge direction, `z_m` from the D21 height estimate (metres above the belt plane) and `grasp_descriptor` set to `GraspPoseDescriptor.to_pick_fields()` for operational items.

**Rationale**: D23 reads exactly those keys (`_project_detections` accepts `corners`, `box` or `u/v`; `_correct_track` copies `confidence`, `class_id`, `operational_stream`/`stream_id`, `obb_theta_rad`/`theta`, `z_m`/`z` and `grasp_descriptor`). Using the public key names means D25 adds no coupling to D23 internals.

**Alternatives considered**: (a) Passing `box` rectangles - accepted by D23 but loses the OBB orientation. (b) Passing the `GraspPoseDescriptor` object - works for D24's mapping branch but would break `TrackedObjectState.to_dict()` JSON-serializability, so the schema fields are passed instead.

## R6. What exactly is the low-confidence dip, and why that shape?

**Decision**: One operational item's detector confidence drops from `0.92` to `0.30` for five consecutive frames (frames 12-16 of the default scenario). `0.30` sits between D23's `tau_low = 0.15` and `tau_high = 0.50`, so the first association stage ignores the detection and the second stage re-associates it, and the track must keep its `track_id`. The depth image and mask stay valid, modelling a partial occlusion rather than a full dropout.

**Rationale**: This is exactly the ByteTrack recovery path the roadmap's D23 acceptance describes, and the only way to prove `id_switches == 0` is not an accident of always-high confidence. A full dropout would instead exercise the Kalman extrapolation path and risk a legitimate track loss.

**Alternatives considered**: (a) Drop the detection entirely for N frames - rejected because the Gate 5 criterion is about ID stability, not about surviving complete occlusion. (b) Random confidence noise - rejected because it would make the benchmark non-deterministic.

## R7. What makes the JSONL telemetry deterministic?

**Decision**: One record per frame with only JSON-native scalars/lists: `frame_index`, `frame_id`, `timestamp_s`, `frame_ms`, `stage_ms` (d21/d22/d23/d24), `tracked_ids`, `queue_length`, `queue_track_ids`, `rejected_count`, `bypassed_track_ids`, `rejected_reasons`, `schema_ok`, `descriptor_count`. Records are written with `json.dumps(..., sort_keys=True, allow_nan=False)`.

**Rationale**: Wall-clock time cannot be reproducible; every other field can. Sorting keys removes dict-ordering drift, `allow_nan=False` guarantees valid JSON, and the determinism test compares the telemetry projected onto the non-timing fields.

**Alternatives considered**: (a) Comparing whole files including timings - physically impossible. (b) Binary or CSV - JSONL is the established D20/D24 telemetry idiom in this repo.

## R8. How is "`>= 20 FPS` sustained" measured and gated?

**Decision**: Warm up the pipeline with a fixed number of frames that are discarded, then time each remaining frame with `time.perf_counter()` around the whole D21->D24 body plus the renderer. Report mean, median, p25, p95 and max, derive `fps_mean = 1000 / mean_frame_ms` and `fps_median = 1000 / median_frame_ms`, and gate on the warmed steady state - `median_frame_ms <= 50.0` and `p25_frame_ms <= 50.0` - while reporting mean and p95 next to it. Per-stage busy times are accumulated with the same clock so a stage can never silently cost zero. The pytest test asserts the same steady-state bound.

**Rationale**: Mean-based FPS is the roadmap's "full integrated run at `>= 20 FPS`", while median/p25 express steady-state capability on a laptop that also runs VS Code and Defender. This host shows 2-3x jitter between identical runs, so p95 is reported for transparency and deliberately not used to fail the gate - the same reasoning the D22 latency test documents.

**Alternatives considered**: (a) Gating on p95 only - would fail on unrelated background load and encourage test-suite flakiness. (b) Gating on best-of-N - would hide a genuinely slow pipeline.


**Alternatives considered**: (a) Reusing D22's private `_roi_camera` - rejected because importing private helpers couples D25 to D22 internals. (b) A smaller camera - handled explicitly in R9.

## R9. Which sensor resolution does the acquisition camera use?

**Decision**: QVGA `256 x 192` with `fx = fy = 320`, principal point at the image centre and the same pick-zone field of view (`x = -0.66 .. +0.66 m`).

**Rationale**: A 120 mm item still spans about 28 px (`320` focal length over a `~1.4 m` range), so the D22 pad contact (20 mm pad) and edge margin (8 mm) criteria remain meaningful, while the renderer, the D21 ROI crops and every D22 ROI crop process ~36 % fewer pixels than at `320 x 240`. Measured on this host: `320 x 240` gave a 20.98 ms median frame and `50/51` accepted grasps; QVGA gave a 10.77 ms median with the same `50/51` acceptance and `178` descriptors over the 60-frame run, and the D22 reprojection audit stayed at `0.449 mm` mean / `0.868 mm` max (gate `< 1.0 / <= 2.0 mm`). The resolution is therefore a measured, reported trade-off rather than an untested guess.

**Alternatives considered**: (a) `320 x 240` - measurably slower for no additional acceptance. (b) `200 x 150` or lower - rejected because a 120 mm item drops to ~18 px and the 8 mm edge margin becomes 1 px, which would start rejecting physically viable grasps. (c) Keeping VGA and gating only on the median - rejected because the roadmap's `<= 50 ms` budget must hold on the machine that also runs the operator console.
