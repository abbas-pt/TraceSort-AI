# Research: Task D23 - ByteTrack Multi-Object State Filter & Metric Conveyor Tracking

**Feature**: `015-d23-bytetrack-filter` | **Phase 0 output**

## Decision 1 - Confidence bucketing

- **Decision**: Split each frame into a high-confidence bucket (`conf >= tau_high`, default `0.50`) and a low-confidence bucket (`tau_low <= conf < tau_high`, default floor `0.15`). Detections below `tau_low` are discarded.
- **Rationale**: This is the ByteTrack premise: low-score boxes are usually real objects under blur/partial occlusion, not noise, so they are the second association chance rather than garbage. `0.50` matches the roadmap stream-bypass sensitivity, and `0.15` keeps detections well above the noise floor of the residue routing threshold.
- **Rejected**: A single-threshold tracker drops items the moment confidence collapses and re-mints an id when confidence returns, producing a second `track_id` for one physical item — unacceptable for a `track_id`-keyed v3.1 command contract.

## Decision 2 - Stage 1 association

- **Decision**: Build the Euclidean cost matrix between Kalman-predicted track centres and high-confidence detection centres in the metric belt frame, gate at `0.35 m`, and solve it with a deterministic greedy one-to-one assignment (`np.argsort` over the cost matrix, take the cheapest unused pair while inside the gate).
- **Rationale**: At 10-30 items per frame the greedy solver is effectively exact (costs are well separated), deterministic and SciPy-free (SciPy is not installed in `D:\TraceSort-Data\.venv`). Working in metres keeps the gate physically meaningful at every belt position.
- **Rejected**: `scipy.optimize.linear_sum_assignment` (dependency not installed); IoU-only cost (an OBB whose centre moves but keeps overlap can beat the correct track, and pixel IoU is scale-dependent across the homography); pure nearest-neighbour without a one-to-one constraint (two tracks can steal one detection).

## Decision 3 - Stage 2 recovery

- **Decision**: For tracks left unmatched by stage 1, run the same cost logic against the low-confidence bucket with a tighter `0.25 m` gate, correcting the Kalman state with the low-confidence measurement.
- **Rationale**: A blurred or partially occluded item moves less than a gate width between frames, so the tighter gate is safe and stops a low-score false positive from hijacking a lost track.
- **Rejected**: Re-minting a track for the low-confidence detection (defeats D24's deadline scheduling, which is keyed on `track_id`); ignoring low-confidence detections entirely (an item blurred for several frames is removed after `max_time_lost`, then re-minted with a new id).

## Decision 4 - Kalman formulation and belt-speed anchor

- **Decision**: Two independent 2-state constant-velocity filters, one for `(X_B, v_x)` and one for `(Y_B, v_y)`, each carrying covariance parameters `[p00, p01, p11]` and scalar math. Process noise `2.5e-4 m^2` (position) and `1.0e-2 (m/s)^2` (velocity), measurement noise `1.0e-3 m^2`. Every prediction applies `v_x += 0.05 * (v_b - v_x)` and `v_y += 0.05 * (0 - v_y)`, anchoring the conveyor axis to `v_b = 0.25 m/s`.
- **Rationale**: The axes are physically independent (the belt constrains X transport, Y is lateral drift), so a separable filter is mathematically equivalent to the full 4x4 filter for diagonal noise models while costing a handful of scalar operations per track — decisive for the `< 2.0 ms` budget. The weak prior on `v_x` is the roadmap's "anchored near nominal belt speed" rule and stabilises the estimate when measurements are sparse.
- **Rejected**: A full 4x4 matrix filter (numpy overhead per track, roughly 10-20x slower for identical results); a static position smoother with finite-difference velocity (noisy, and the roadmap requires an estimate anchored to `v_b`).

## Decision 5 - Lifecycle and retirement

- **Decision**: `NEW` on creation, `TRACKED` on any successful measurement, `LOST` when `time_since_update_frames > 0`, and `REMOVED` when `time_since_update_frames > max_time_lost` (default `30`) or when `X_B > 0.90 m`. New ids are minted only for high-confidence detections.
- **Rationale**: The `0.90 m` cut is the roadmap's discharge boundary on the 1.8 m belt; `30` frames at 30 FPS is one second of tolerance, long enough for a blur event and short enough to bound ghost tracks.
- **Rejected**: Removing a track on the first missed frame (breaks the two-stage recovery premise); keeping discharged tracks alive (they would flood the event bus and steal D24 urgency slots).


## Decision 6 - Record schema

- **Decision**: Emit a frozen `TrackedObjectState` dataclass with `track_id`, `class_id`, `operational_stream`, `confidence`, `position_mm {x, y, z}`, `velocity_mps {vx, vy}`, `obb_theta_rad`, `track_age_frames`, `hits`, `time_since_update_frames`, `state`, and optional `grasp_descriptor`, plus a `to_dict()` that produces JSON-safe primitives.
- **Rationale**: Exactly the fields D24 needs (`X_B` in mm and `v_x` in m/s close the deadline equation) and the fields Reza's event bus needs (identity, stream, confidence, pose, height), with millimetres/metres matching the v3.1 grasp fields.
- **Rejected**: Emitting numpy arrays or nested dataclasses (not JSON-serializable, breaks the IPC bridge); emitting the internal tracklet (leaks mutable state and exposes implementation-only covariance terms).

## Decision 7 - Projection reuse

- **Decision**: Reuse the accepted D21 `PlanarHomographyCalibration.pixel_to_belt_batch`, batching all corner points of a frame into one call and reshaping to per-detection centroids.
- **Rationale**: A single source of truth for the pixel-to-belt mapping keeps the Gate 5 homography audit valid, and batching keeps projection overhead at one call per confidence bucket instead of one per detection.
- **Rejected**: A private second homography (would silently diverge from the audited D21 calibration); per-detection projection calls (measurably slower inside the 2 ms budget).

## Decision 8 - Latency strategy

- **Decision**: Keep the per-frame hot path in a small number of vectorised NumPy calls plus scalar Kalman arithmetic; measure a warmed 30-frame window with 10 tracks in `pytest` and require a mean `< 2.0 ms` per frame.
- **Rationale**: The roadmap targets a `<= 50 ms` end-to-end pipeline; 2 ms of tracking leaves the remainder for D22 grasp selection and D24 scheduling. Warm measurement matches the D16/D21/D22 conventions and excludes interpreter start-up.
- **Rejected**: Per-track Python loops around numpy 4x4 products (dominates the budget); unmeasured "it should be fast" claims (not verifiable).

## Open boundaries

- Thresholds, gates, `max_time_lost` and the Kalman noise levels are initial defaults; the roadmap's empirical tuning item (Open Item #3) covers the D22 grasp weights and belongs to D22/D47, not D23.
- `ttg_ms` urgency scheduling (D24) and the integrated `>= 20 FPS` mid-point run (D25) consume this module but are out of scope here.
