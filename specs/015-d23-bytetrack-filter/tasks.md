# Tasks: Task D23 - ByteTrack Multi-Object State Filter & Metric Conveyor Tracking

**Feature**: `015-d23-bytetrack-filter` | **Input**: [spec.md](./spec.md) + [plan.md](./plan.md)

## Phase 0 - Research (`research.md`)

- [x] T001 Record the eight algorithmic decisions and rejected alternatives (thresholds, stage-1 gate/assignment, stage-2 recovery, Kalman anchor, lifecycle/retirement, record schema, projection reuse, latency strategy).

## Phase 1 - Design (`data-model.md`, `contracts/`, `quickstart.md`)

- [x] T002 Document `TrackedObjectState`, `ByteTrackConveyorTracker` and `_Tracklet` with validation rules and metric/Kalman formulas.
- [x] T003 Publish the public API contract `contracts/bytetrack_filter_api.md` (signatures, units, error contract).
- [x] T004 Publish the runnable `quickstart.md` validation guide.

## Phase 2 - Implementation (`simulation/bytetrack_filter.py`)

- [x] T005 Add module constants (`DEFAULT_TAU_HIGH = 0.50`, `DEFAULT_TAU_LOW = 0.15`, `DEFAULT_MAX_TIME_LOST = 30`, `NOMINAL_BELT_SPEED_MPS = 0.25`, `DISCHARGE_BOUNDARY_M = 0.90`, `STAGE1_GATING_M = 0.35`, `STAGE2_GATING_M = 0.25`) and the frozen JSON-serializable `TrackedObjectState` with `to_dict()`.
- [x] T006 Implement the internal `_Tracklet` (metric position/velocity, per-axis 1-D Kalman covariance `[p00, p01, p11]`, lifecycle counters, OBB angle/height/descriptor).
- [x] T007 Implement `_kalman_predict_axis` / `_kalman_update_axis` (constant-velocity model, position/velocity process noise, measurement noise, belt-speed prior on `v_x`).
- [x] T008 Implement `ByteTrackConveyorTracker.__init__` with full configuration validation (`ValueError` on ordered-threshold, `max_time_lost`, belt-speed and boundary violations).
- [x] T009 Implement batched OBB projection to `(X_B, Y_B)` through the D21 `PlanarHomographyCalibration` (`corners`, `box`, or `u/v` centre input).
- [x] T010 Implement stage 1: vectorised Euclidean cost matrix plus deterministic greedy one-to-one gated assignment against high-confidence detections.
- [x] T011 Implement stage 2: remaining unmatched tracks against the low-confidence bucket with the tighter `0.25 m` gate.
- [x] T012 Mint new ids only for unmatched high-confidence detections; mark unmatched tracks `LOST`; retire `REMOVED` tracks past `max_time_lost` or `X_B > 0.90 m`.
- [x] T013 Emit deterministic `TrackedObjectState` records for every live track.

## Phase 3 - Verification (`tests/test_d23_bytetrack_filter.py`)

- [x] T014 Test persistent `track_id` continuity with zero id switches over 20 frames at `v_b = 0.25 m/s` for two non-overlapping items.
- [x] T015 Test two-stage low-confidence recovery (5 frames at `conf = 0.28` between high-confidence frames) keeping the original id with no duplicate track.
- [x] T016 Test metric position/velocity accuracy (`X_B` within `5 mm`, `v_x` within `0.03 m/s` of `0.25`) and retirement at `X_B > 0.90 m`.
- [x] T017 Test `max_time_lost` retirement (`LOST` for 5 frames, removed on frame 6).
- [x] T018 Test `< 2.0 ms` per-frame association plus state update latency for 10 simultaneous tracks.
- [x] T019 Test the v3.1 record contract and JSON round-trip (millimetre positions, `m/s` velocities, `operational_stream = 0` residue, `grasp_descriptor` passthrough).
- [x] T020 Test configuration validation (`ValueError` cases).
- [x] T021 Run `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q`; confirm `250` existing tests plus the new D23 tests pass (`257/257`, zero failures).
- [x] T022 Record the evidence report `simulation/reports/d23_bytetrack_report.md`.

## Dependencies

- T005-T013 depend on T001-T004.
- T014-T020 depend on T013.
- T021 depends on T020; T022 depends on T021.

## Out of Scope

- D24 velocity-based interception deadline scheduling and the `ttg_ms` urgency queue.
- D25 mid-point integrated FPS run and the Gate 5 report.
- Any change to D01-D22 modules, the SQLite schema, or the arm count.
