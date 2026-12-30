# Feature Specification: Task D23 - ByteTrack Multi-Object State Filter & Metric Conveyor Tracking

**Feature Branch**: `015-d23-bytetrack-filter`

**Created**: 2026-12-16

**Status**: Implemented - D23 verification complete (`257/257` project tests: `250` existing D01-D22 plus `7` new D23 tests, zero failures). The two-stage ByteTrack association, persistent `track_id` continuity, metric `(X_B, Y_B, Z)` estimation with conveyor-axis velocity, track lifecycle retirement (discharge boundary `X_B > 0.90 m`, `max_time_lost`), and the `< 2.0 ms` per-frame budget for 10 simultaneous items are verified. D24 (velocity-based interception deadline / `ttg_ms` urgency queue) and D25 (mid-point integrated FPS run / Gate 5 report) remain out of scope.

**Input**: User description: "Implement Task D23 (`ByteTrack Two-Stage Association State Filter` + `Metric Conveyor State Estimation (X_B, Y_B, Z, v_x, v_y) via D21/D22` + `Track Lifecycle & Persistent track_id Assignment for v3.1 Event Bus`) strictly according to `tracesort_ai_abbas_coding_agent_roadmap_v3_4.md`, with Spec-Kit artifacts under `specs/015-d23-bytetrack-filter/`, a `simulation/bytetrack_filter.py` module, `tests/test_d23_bytetrack_filter.py`, and zero regressions to the existing tests. Single picking arm only, zero SQLite databases. Do not implement D24 or D25."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Persistent `track_id` continuity at belt speed (Priority: P1)

Every item entering the `1.8 m x 0.5 m` belt must receive exactly one integer `track_id` that survives the whole transport at the nominal belt speed `v_b = 0.25 m/s` (`±2%`). Non-overlapping items never exchange ids, and a new id is minted only for a genuinely new item, so Reza's schema v3.1 event bus can key every `PICK_AND_PLACE` command on a stable `track_id`.

**Why this priority**: The v3.1 command contract is keyed by `track_id`; an id switch silently redirects a pick to the wrong item and is a guaranteed Gate 5 failure.

**Independent Test**: Feed 20 synthetic frames containing two separated items moving at `v_b` through the D21 homography; assert exactly two ids exist across all frames, no id switch occurs, and no third id is minted.

**Acceptance Scenarios**:

1. **Given** two non-overlapping items on the belt, **When** 20 frames are processed at `33.3 ms` spacing with each item translated by `v_b * dt`, **Then** the id set is constant, both tracks report `state == "TRACKED"` and `hits == 20`.
2. **Given** the same sequence, **When** the states are inspected, **Then** every `operational_stream` is `1`-`4` (or `0` for residue) and no track is duplicated.

---

### User Story 2 - Two-stage low-confidence recovery (Priority: P2)

When an item's detection confidence temporarily collapses below `tau_high = 0.50` — for example `0.28` under motion blur or a brief partial occlusion — the tracker must not drop the item or spawn a duplicate. Stage 1 associates high-confidence detections (`conf >= 0.50`); stage 2 re-associates the remaining unmatched tracks against the low-confidence bucket (`0.15 <= conf < 0.50`), so the original `track_id` is retained and the item stays `TRACKED` while its confidence is updated.

**Why this priority**: Occlusion and blur are the normal operating condition on a moving belt; a duplicate id after every blur event defeats tracking and corrupts the deadline scheduler in D24.

**Independent Test**: Run 3 high-confidence frames (`0.90`), 5 low-confidence frames (`0.28`), then 4 recovery frames (`0.88`) for one item; assert the id never changes, `tracker.track_count == 1`, `hits == 12`, and confidence follows the measurement.

**Acceptance Scenarios**:

1. **Given** a tracked item, **When** five consecutive frames arrive with `conf = 0.28`, **Then** each frame produces exactly one state with the original `track_id`, `state == "TRACKED"` and `time_since_update_frames == 0`.
2. **Given** the dip ends, **When** confidence returns to `0.88`, **Then** the same `track_id` continues and no duplicate track is created.
3. **Given** a detection below `tau_low = 0.15`, **When** a frame is processed, **Then** it is discarded and cannot create a track.

---

### User Story 3 - Metric conveyor state filtering and clean retirement (Priority: P3)

Tracked detections are projected into metric conveyor coordinates `(X_B, Y_B)` through the accepted D21 `PlanarHomographyCalibration`; plane-relative height `Z` and the D21/D22 grasp descriptor ride along with the detection. Position and velocity are smoothed by a constant-velocity Kalman filter whose conveyor-axis velocity is anchored near `v_b = 0.25 m/s`, so `v_x` converges on the belt speed while `v_y` stays near zero. A track is retired once it crosses the discharge boundary `X_B > 0.90 m` or exceeds `max_time_lost` frames without a measurement.

**Why this priority**: D24 derives interception deadlines from `(X_B, v_x)`; a biased velocity or a never-retired ghost track breaks both the deadline math and the memory budget.

**Independent Test**: Drive one item 15 frames at `v_b` and assert `X_B` matches the closed-form ground truth within `5 mm`, `v_x` within `0.03 m/s` of `0.25`, then continue until `X_B > 0.90 m` and assert the track disappears; separately, starve a track of detections and assert removal only after `max_time_lost`.

**Acceptance Scenarios**:

1. **Given** a 15-frame constant-velocity sequence, **When** states are emitted, **Then** `position_mm.x` matches `x0 + v_b * t` within `5 mm`, `position_mm.y` matches the lateral OBB centre within `5 mm`, `position_mm.z` carries the plane-relative height in millimetres, and `velocity_mps.vx ≈ 0.25`.
2. **Given** a track whose `X_B` exceeds `0.90 m`, **When** the frame is processed, **Then** no state is emitted for it and `track_count` drops to zero even if detections keep arriving beyond the boundary.
3. **Given** a track with no detections, **When** `max_time_lost = 5` frames pass, **Then** the track reports `state == "LOST"` for frames 1-5 and is removed on frame 6.

---

### User Story 4 - v3.1 event-bus record contract and latency budget (Priority: P4)

Every update returns deterministic, JSON-serializable `TrackedObjectState` records carrying `track_id`, `class_id`, `operational_stream`, `confidence`, `position_mm (x, y, z)`, `velocity_mps (vx, vy)`, `obb_theta_rad`, `track_age_frames`, `hits`, `time_since_update_frames`, `state`, and the optional `grasp_descriptor` for D24 and Reza's event bus. One frame with 10 simultaneous tracks must complete association plus state update in `< 2.0 ms`.

**Why this priority**: A field-name or unit mismatch silently breaks the handoff, and a slow frame destroys the `<= 50 ms` end-to-end budget that Gate 5/9 verify.

**Independent Test**: Serialize a state with `json.dumps(state.to_dict())`, re-load it, and assert every contract field and unit; then time 30 warmed frames with 10 tracks and assert the mean per-frame latency is below `2.0 ms`.

**Acceptance Scenarios**:

1. **Given** a live state, **When** `to_dict()` is JSON round-tripped, **Then** all fields survive with positions in millimetres and velocities in `m/s`, and `grasp_descriptor` is passed through unchanged.
2. **Given** a detection declaring `stream_id = 0`, **When** the state is emitted, **Then** `operational_stream == 0` (residue).
3. **Given** a warmed tracker with 10 tracks, **When** 30 frames are timed, **Then** the mean per-frame association and update latency is `< 2.0 ms`.

---

### Edge Cases

- Empty detection list: no new tracks, existing tracks age into `LOST` and are removed after `max_time_lost`; no exception, no `NaN`.
- Detections below `tau_low`: ignored entirely (cannot create or refresh a track).
- Detections supplied as four corners, as an axis-aligned `box`, or as a single `u/v` centre: all three shapes project through the same helper; no shape is required.
- A detection exactly at `tau_high` belongs to stage 1; exactly at `tau_low` belongs to stage 2 (inclusive floors).
- Two items closer than the `0.35 m` stage-1 gate: a one-to-one greedy assignment still yields at most one match per track and per detection.
- A track that is predicted past `0.90 m` by the Kalman prediction is retired on that same frame, even without a measurement.
- Two frames with identical or decreasing timestamps: the update falls back to the nominal `1/30 s` step instead of dividing by zero.
- Invalid configuration (`tau_low >= tau_high`, `max_time_lost < 0`, `discharge_boundary_m <= 0`, non-`PlanarHomographyCalibration`): `ValueError`.
- Latency measured on a cold interpreter is excluded; the budget is warmed, as with the D16/D21/D22 budgets.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The implementation MUST provide `simulation/bytetrack_filter.py` with `ByteTrackConveyorTracker` and `TrackedObjectState`, documented in `contracts/bytetrack_filter_api.md`.
- **FR-002**: The tracker MUST split each frame into high-confidence (`conf >= tau_high`, default `0.50`) and low-confidence (`tau_low <= conf < tau_high`, default floor `0.15`) buckets.
- **FR-003**: Stage 1 MUST associate live tracks with high-confidence detections using a Euclidean gated cost matrix in the metric belt frame and a one-to-one linear-sum assignment.
- **FR-004**: Stage 2 MUST associate the tracks left unmatched by stage 1 with low-confidence detections so that occluded/blurred items keep their `track_id`.
- **FR-005**: New tracks MUST be minted only for high-confidence detections left unmatched by stage 1.
- **FR-006**: Every detection MUST be projected to `(X_B, Y_B)` through the D21 `PlanarHomographyCalibration`; no second homography, camera model or database may be introduced.
- **FR-007**: Position and velocity MUST be smoothed by a constant-velocity Kalman filter with the conveyor-axis velocity anchored near `v_b = 0.25 m/s`; `v_y` is anchored at zero.
- **FR-008**: Tracks MUST follow the ByteTrack lifecycle `NEW -> TRACKED -> LOST -> REMOVED`.
- **FR-009**: A track MUST be retired when `time_since_update_frames > max_time_lost` (default `30`) or when `X_B > 0.90 m`.
- **FR-010**: Emitted `TrackedObjectState` records MUST contain `track_id`, `class_id`, `operational_stream`, `confidence`, `position_mm`, `velocity_mps`, `obb_theta_rad`, `track_age_frames`, `hits`, `time_since_update_frames`, `state` and optional `grasp_descriptor`, and MUST be JSON-serializable via `to_dict()`.
- **FR-011**: `update(detections, timestamp_ms)` MUST return every live track after the frame, in deterministic creation order.
- **FR-012**: Invalid configuration MUST raise `ValueError`; a frame MUST never raise on empty or partially malformed input it can project.
- **FR-013**: The module MUST NOT import PyBullet, MUST NOT create a database and MUST NOT modify any D01-D22 module.

### Key Entities

- **`TrackedObjectState`**: frozen dataclass, the only externally visible record; JSON-serializable mirror of one live track.
- **`ByteTrackConveyorTracker`**: stateful filter owning the tracks, thresholds, belt-speed anchor and discharge boundary.
- **`_Tracklet`**: internal mutable track state (metric position, velocity, 1-D Kalman covariances, counters, lifecycle state, OBB angle/height/descriptor).

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: All `250` existing D01-D22 tests keep passing, plus at least `5` new D23 tests (observed: `257/257`).
- **SC-002**: Zero `track_id` switches across a 20-frame, two-item sequence at `v_b = 0.25 m/s`.
- **SC-003**: A 5-frame confidence dip to `0.28` recovers with the original `track_id` and no duplicate track.
- **SC-004**: `X_B` error `<= 5 mm`, `v_x` error `<= 0.03 m/s` on a constant-velocity sequence; retirement at `X_B > 0.90 m` and after `max_time_lost` both verified.
- **SC-005**: Mean per-frame association and state update latency `< 2.0 ms` for 10 simultaneous tracks.
- **SC-006**: `json.loads(json.dumps(state.to_dict()))` round-trips every contract field with millimetre and `m/s` units.

## Assumptions

- The D21 `PlanarHomographyCalibration` is accepted (mean `< 1.0 mm`, max `<= 2.0 mm`) and is the single pixel-to-belt mapping; the D23 tests use the identity-scale fixture `1 px = 1 mm`.
- Detections arrive with the schema v3.1 stream id key (`stream_id`, with `operational_stream` also accepted) and an optional `grasp_descriptor` produced by D22.
- The frame rate of the synthetic tests is `30 FPS` (`33.3 ms`), matching the integrated D25 run; the filter uses the measured timestamp delta when it is positive.
- Thresholds `tau_high = 0.50`, `tau_low = 0.15`, gates `0.35 m`/`0.25 m`, `max_time_lost = 30`, discharge boundary `0.90 m` and the Kalman noise levels are documented initial defaults (the empirical tuning item of the roadmap belongs to D22/D47), not claimed field-optimised values.
- D24 (`ttg_ms` urgency scheduling) and D25 (integrated FPS run / Gate 5 report) are explicitly out of scope.
