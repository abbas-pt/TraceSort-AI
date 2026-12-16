# D23 Evidence Report - ByteTrack Multi-Object State Filter & Metric Conveyor Tracking

**Task**: D23 | **Feature**: `specs/015-d23-bytetrack-filter` | **Date**: 2026-12-16
**Module**: `simulation/bytetrack_filter.py` | **Tests**: `tests/test_d23_bytetrack_filter.py`
**Verification command**: `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q`

## 1. Scope Delivered

- Two-stage ByteTrack association: high-confidence bucket (`conf >= 0.50`) in stage 1, low-confidence bucket (`0.15 <= conf < 0.50`) in stage 2.
- Persistent integer `track_id` per physical item, including across brief blur/occlusion dips and never re-minted for a live item.
- Metric conveyor state `(X_B, Y_B)` projected through the D21 `PlanarHomographyCalibration`, plane-relative height `Z` carried from the D21/D22 detection metadata, and constant-velocity Kalman smoothing of `(X_B, Y_B)` with velocity `(v_x, v_y)` anchored near `v_b = 0.25 m/s`.
- ByteTrack lifecycle `NEW -> TRACKED -> LOST -> REMOVED`, retirement at `time_since_update_frames > max_time_lost` (`30`) or `X_B > 0.90 m`.
- Deterministic, JSON-serializable `TrackedObjectState` records for D24 deadline scheduling and Reza's schema v3.1 event bus.

Out of scope and untouched: D24 (`ttg_ms` urgency queue), D25 (integrated FPS run / Gate 5 report), every D01-D22 module, the SQLite schema, and the arm count (single picking arm only).

## 2. Test Evidence

| Test | Verifies | Result |
|---|---|---|
| `test_d23_persistent_track_ids_with_zero_id_switches` | 20 frames, two items at `v_b = 0.25 m/s`: constant id set, `hits == 20`, `vx` within `0.03 m/s` of `0.25` | PASS |
| `test_d23_stage_two_recovers_low_confidence_detections` | 3 high-confidence frames + 5 frames at `conf = 0.28` + 4 recovery frames on one id, `track_count == 1`, `hits == 12` | PASS |
| `test_d23_metric_position_velocity_and_discharge_retirement` | `X_B` within `5 mm` of `x0 + v_b*t`, `Y_B` within `5 mm`, `Z` in mm, retirement at `X_B > 0.90 m` | PASS |
| `test_d23_lost_track_retirement_after_max_time_lost` | `LOST` for frames 1-5, removed on frame 6 with `max_time_lost = 5` | PASS |
| `test_d23_association_and_update_latency_under_2ms` | 10 tracks, warmed 30-frame window, mean per-frame latency `< 2.0 ms` | PASS |
| `test_d23_tracked_object_state_contract_and_json_serialization` | JSON round-trip of every v3.1 event-bus field, `operational_stream == 0` residue, `grasp_descriptor` passthrough | PASS |
| `test_d23_threshold_validation` | `ValueError` on ordered-threshold, `max_time_lost`, boundary violations | PASS |

Full-suite regression: `257 passed in 114.56s` (`250` existing D01-D22 tests + `7` D23 tests, zero failures, zero errors).

## 3. Measured Numbers

- Per-frame association + state update, 10 simultaneous tracks, 30 warmed frames x 5 repetitions:
  `0.693 / 0.864 / 1.310 / 0.974 / 1.014 ms` (best `0.693`, worst `1.310`, mean `0.971 ms`) - inside the `< 2.0 ms` budget.
- Metric accuracy on a constant-velocity sequence at `v_b`: `|X_B - (x0 + v_b*t)| <= 5 mm`, `|Y_B - 230 mm| <= 5 mm`, `|vx - 0.25| <= 0.03 m/s`.
- Id continuity: 2 ids over 20 frames; 1 id over 12 frames spanning a 5-frame `conf = 0.28` dip.
- Retirement: track disappears the frame after `X_B` crosses `900 mm`; a starved track is removed on frame `max_time_lost + 1`.

## 4. Contracts Ready for Handoff to Reza (v3.1 Event Bus)

- `TrackedObjectState.to_dict()` payload (verified JSON round-trip):
  `track_id`, `class_id`, `operational_stream` (`0..4`), `confidence`, `position_mm {x, y, z}` (millimetres), `velocity_mps {vx, vy}` (`m/s`), `obb_theta_rad`, `track_age_frames`, `hits`, `time_since_update_frames`, `state`, optional `grasp_descriptor`.
- `ByteTrackConveyorTracker.update(detections, timestamp_ms) -> list[TrackedObjectState]` with stable, monotonically minted `track_id`s.
- Readiness statement: the record contract and the module API are ready for the D24 priority queue and the event bus; no integration or handoff has been exercised with Reza's backend in this task.

## 5. Open Boundaries Deferred

- D24 velocity-based interception deadline scheduling and the `ttg_ms` urgency queue.
- D25 mid-point integrated run at `>= 20 FPS` and the Gate 5 report.
- Empirical tuning of the association gates, confidence thresholds, `max_time_lost` and Kalman noise levels (initial defaults only; Open Item #3 covers D22 weights and is not claimed resolved here).
- Real RGB-D/YOLO stream integration: D23 is verified on synthetic OBB frames through the D21 homography only.
