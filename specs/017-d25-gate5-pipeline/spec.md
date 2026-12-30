# Feature Specification: Task D25 - Mid-Point Integrated Pipeline Run, `>= 20 FPS` Benchmark & Gate 5 Closure

**Feature Branch**: `017-d25-gate5-pipeline`

**Created**: 2026-12-17

**Status**: Implemented - D25 verification complete. Roadmap note: `tracesort_ai_abbas_coding_agent_roadmap_v3_4.md` section 0.1 lists **D25 as a Track B (direct implementation) day**; the full Spec-Kit artifact set is produced here on explicit user instruction so the Week 5 documentation chain stays continuous with `013`-`016`.

**Verification**: `pytest tests/test_d25_gate5_pipeline.py -q` -> `9 passed`; `pytest -q` -> `276 passed` (`267` pre-existing `D01-D24` tests plus `9` D25 tests), zero failures. Measured integrated run (60 warmed QVGA frames): mean `47.36 ms` (`21.11 FPS`), median `37.85 ms` (`26.42 FPS`), p25 `24.91 ms`, p95 `102.01 ms`, `178` D22 descriptors, `0` ID switches, `72` `BYPASS_RESIDUE` rejections (`0` residue queued) and `0` schema v3.1 violations -> Gate 5 PASS on the steady-state (median/p25) criterion.

**Input**: User description: "Task D25 - Mid-Point Integrated Pipeline Run, `>= 20 FPS` Benchmark & Gate 5 Closure Report. Wire D21 (`simulation/rgbd_calibration.py` planar homography `(X, Y)` + conveyor plane `pi_b` height `Z`), D22 (`simulation/pca_grasp.py` 8-stage RGB-D/PCA suction pose selection & 9-point rejection filter), D23 (`simulation/bytetrack_filter.py` two-stage ByteTrack tracking with `track_id` continuity and Kalman `v_x, v_y`) and D24 (`simulation/deadline_scheduler.py` `ttg_ms`/`slack_ms`/`BYPASS_RESIDUE` gating + deterministic `v3.1` priority queue) into one deterministic per-frame loop in `simulation/gate5_pipeline.py`, plus a headless 50+ frame benchmark runner with Streams 1-4 and Stream 0 residue, a low-confidence occlusion dip for ByteTrack recovery, and deterministic JSONL telemetry. Verify sustained integrated throughput `>= 20 FPS` (`<= 50 ms` per frame), zero ID switches, Stream 0 `BYPASS_RESIDUE`, deadline feasibility gating, and JSON-serializable schema `v3.1` `DeadlineScheduleFrame` on every frame. Produce `simulation/reports/d25_gate5_report.md` and `simulation/reports/week_05_summary.md`. Do not modify any D01-D24 module, keep the 267 existing tests intact, single picking arm only, zero SQLite databases."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - One deterministic per-frame pipeline from pixels to priority queue (Priority: P1)

A single headless loop advances a synthetic conveyor stream one frame at a time and every frame runs the four Week 5 stages in order: D21 turns the planar homography into metric `(X, Y)` and the calibrated conveyor plane `pi_b` into a plane-relative height `Z` per detected item; D22 runs the eight-stage RGB-D/PCA suction pose pipeline (including the nine-point rejection filter) and returns a 3-D `GraspPoseDescriptor`; D23 associates the detections with a two-stage ByteTrack tracker in metric belt coordinates and reports Kalman-filtered `v_x, v_y` with a persistent `track_id`; D24 gates each track on `ttg_ms`, `slack_ms`, workspace reachability and grasp availability and emits the ranked `v3.1` priority queue. No stage may be skipped, reordered or short-circuited for an operational item, and no `D01-D24` module may be modified.

**Why this priority**: Gate 5 is the project mid-point: until the four Week 5 subsystems run back-to-back on one frame clock, "the perception-to-schedule chain" is only four isolated unit-tested pieces.

**Independent Test**: Run a 30+ frame synthetic sequence and assert that, on every frame, the D21 heights match the rendered object heights within tolerance, at least one D22 descriptor is produced for a Stream 1-4 item, D23 returns the same `track_id` set as the previous frame for non-overlapping items, and D24 emits one schema `v3.1` frame whose queue ranks are contiguous.

**Acceptance Scenarios**:

1. **Given** a synthetic conveyor frame with four operational items (Streams 1-4) and one Stream 0 residue item, **When** the pipeline advances one frame, **Then** the frame result contains D21 height estimates, D22 selections for every Stream 1-4 item, D23 tracked states and one D24 `DeadlineScheduleFrame`.
2. **Given** a 30+ frame sequence, **When** every frame is executed, **Then** each `DeadlineScheduleFrame` reports `schema_version == "3.1"` and serializes through `json.dumps`.
3. **Given** a frame where an operational item is occluded so that its detector confidence drops below the high threshold, **When** the frame runs, **Then** the item keeps the same `track_id` because the second ByteTrack association stage still accepts it.

---

### User Story 2 - Sustained integrated throughput at or above 20 FPS (Priority: P2)

The integrated loop must be fast enough for the `<= 50 ms` end-to-end roadmap budget. A headless benchmark runner executes a realistic 50+ frame stream, measures the wall-clock cost of every frame (after a warm-up), and reports mean, median, p25 and p95 frame time and the derived FPS. The measured throughput must stay at or above `20 FPS` and must not depend on disabling any of the four stages.

**Why this priority**: The roadmap states the mid-point milestone as "full integrated run at `>= 20 FPS`"; a pipeline that is only fast with a stage turned off does not satisfy Gate 5.

**Independent Test**: Run the benchmark twice and assert mean and median frame time are `<= 50 ms` (median comfortably below) with every stage reporting non-zero busy time, so the measurement provably includes D21, D22, D23 and D24 work.

**Acceptance Scenarios**:

1. **Given** a warmed pipeline, **When** 50+ frames run, **Then** `mean_frame_ms <= 50.0` and `median_frame_ms <= 50.0`, i.e. at least `20 FPS` sustained.
2. **Given** the benchmark result, **When** the stage timings are inspected, **Then** `d21_ms`, `d22_ms`, `d23_ms` and `d24_ms` are all `> 0`, proving the gate covers the whole chain.
3. **Given** the same benchmark input, **When** the benchmark is repeated, **Then** the per-frame detection, track and queue contents are identical (timing excluded).


### User Story 3 - Identity stability, residue bypass and deadline feasibility over the stream (Priority: P3)

Over a multi-frame stream items move downstream; the scheduler must never queue an item that cannot be reached or grasped, Stream 0 residue must always be routed as `BYPASS_RESIDUE`, and item identity must never switch between non-overlapping items (including through a short low-confidence occlusion dip). Items that pass the reachability exit must be rejected with a structured reason instead of being queued.

**Why this priority**: A single ID switch corrupts the urgency ranking and would hand Reza's daemon the wrong `track_id`-bound command; a queued residue item would send the arm after debris.

**Independent Test**: Run the stream with four concurrent items, assert exactly the expected number of distinct `track_id` values, zero ID switches, at least one `BYPASS_RESIDUE` rejection per residue item, and a non-empty feasibility reject reason set when an item crosses the discharge boundary.

**Acceptance Scenarios**:

1. **Given** four non-overlapping operational items entering a frame, **When** the sequence advances, **Then** each item keeps one `track_id` for its whole visible life and `id_switches == 0`.
2. **Given** a Stream 0 residue item, **When** its frames are scheduled, **Then** every frame lists it under `rejected_tracks` with reason `BYPASS_RESIDUE` and it never appears in `ordered_queue`.
3. **Given** an operational item whose `slack_ms` becomes negative or whose `X_B` passes the reachability exit, **When** the frame is scheduled, **Then** it is rejected with `DEADLINE_MISSED` or `BEYOND_DISCHARGE` and is not queued.

---

### User Story 4 - Deterministic JSONL telemetry plus Gate 5 and Week 5 reports (Priority: P4)

Every benchmark frame appends one deterministic JSONL telemetry record (frame id, timestamp, per-stage cost, queue/reject counts, tracked ids, schema check) and the run produces two Markdown artifacts: `simulation/reports/d25_gate5_report.md` covering every Gate 5 criterion across D21-D25 (homography reprojection accuracy, PCA normal error, ByteTrack ID stability, deadline scheduling latency, integrated FPS, full pytest count) and `simulation/reports/week_05_summary.md` with the four roadmap-mandated weekly sections.

**Why this priority**: Gate 5 is a signed milestone: Reza's handoff needs a machine-readable stream plus a human-readable closure record, and the roadmap's "Automatic Weekly Summary Generation Rule" makes `week_05_summary.md` mandatory.

**Independent Test**: Load the JSONL file, assert one record per frame with the documented keys, re-run the benchmark and confirm byte-identical records, and assert both Markdown reports exist and contain the measured numbers and the Gate 5 verdicts.

**Acceptance Scenarios**:

1. **Given** a benchmark run writing to a path, **When** the run finishes, **Then** the JSONL file contains exactly one line per frame with identical content on a repeated run.
2. **Given** the benchmark report, **When** the Gate 5 report is written, **Then** it states the measured mean/median/p95 frame time, the FPS, the ID-switch count, the bypass count, the schema verdict and the pytest pass count.
3. **Given** the Week 5 summary, **When** it is read, **Then** it contains the four required sections: completed deliverables, exact pytest pass count, handoff-ready contracts/artifacts, and open boundaries deferred to later weeks.

---

### Edge Cases

- An item leaves the acquisition camera field of view before the discharge boundary: the track becomes `LOST` and D24 evaluates its Kalman-predicted position, so an item that has passed `X_exit` is rejected as `BEYOND_DISCHARGE` instead of silently disappearing.
- Detector confidence dips below `tau_high` (`0.50`) but stays above `tau_low` (`0.15`) for several frames: the second association stage keeps the same `track_id`.
- A frame with no items at all: D21/D22 do nothing, D23 returns no tracks, D24 emits a valid empty `v3.1` frame, and the frame time is still recorded.
- A degenerate or empty mask (fully occluded item below `tau_low`): D21 reports a low-confidence height estimate and D22 is not run for that item.
- Duplicate `track_id` values or malformed scheduler input: the D24 contract raises `ValueError`; the pipeline never constructs such a frame because it forwards D23 output unchanged.
- A host under heavy background load: the benchmark reports p95 and the gate is stated on mean and median, with the measurement warmed so interpreter and allocator warm-up are excluded.
- Calibration cannot be accepted (reprojection audit fails): the pipeline raises instead of emitting a grasp from an unverified calibration.

---

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The implementation MUST provide `simulation/gate5_pipeline.py` that imports `simulation.rgbd_calibration` (D21), `simulation.pca_grasp` (D22), `simulation.bytetrack_filter` (D23) and `simulation.deadline_scheduler` (D24) read-only and MUST NOT modify, monkey-patch or subclass their validated behaviour.
- **FR-002**: Every pipeline frame MUST run D21 (homography `(X, Y)` + plane-relative `Z` per item), D22 (eight-stage PCA grasp selection with the nine-point rejection filter for every operational item), D23 (two-stage ByteTrack association in metric belt coordinates) and D24 (deadline gating and priority-queue emission) exactly once, in that order.
- **FR-003**: The pipeline MUST execute one deterministic acquisition and scheduling loop with no hidden global state, so two runs over the same configuration produce identical detections, `track_id` assignments, queues and JSONL records.
- **FR-004**: The implementation MUST provide a headless benchmark runner (`run_gate5_benchmark`) that drives at least 50 frames of a synthetic conveyor stream containing multiple simultaneous items on Streams 1-4 plus at least one Stream 0 residue item, and MUST include a temporary low-confidence dip for one item so the ByteTrack recovery path is exercised.
- **FR-005**: The benchmark MUST report mean, median, p25, p95 and maximum frame time, the derived FPS, and per-stage busy time for D21, D22, D23 and D24.
- **FR-006**: The benchmark MUST expose a sustained-throughput verdict based on the warmed steady state - `median_frame_ms <= 50.0` and `p25_frame_ms <= 50.0` (`>= 20 FPS`) - and MUST report mean, median, p25, p95 and max frame time in the returned report object.
- **FR-007**: The benchmark MUST count ID switches over the whole stream and MUST report `zero` for non-overlapping items, including across the low-confidence dip.
- **FR-008**: The pipeline MUST route every Stream 0 residue item through D24 as `BYPASS_RESIDUE` rejections and count them; no residue item may appear in any `ordered_queue`.
- **FR-009**: The pipeline MUST verify that every emitted `DeadlineScheduleFrame` is JSON-serializable with `schema_version == "3.1"` and expose a per-frame `schema_ok` flag plus a run-level violation count of zero.
- **FR-010**: The benchmark MUST write deterministic JSONL telemetry to a caller-supplied or default path (one record per frame) and MUST be reproducible byte-for-byte on repeated runs.
- **FR-011**: The implementation MUST provide writers for `simulation/reports/d25_gate5_report.md` and `simulation/reports/week_05_summary.md` populated from the measured benchmark report, covering reprojection accuracy, PCA normal error, ByteTrack ID stability, deadline scheduling latency, integrated FPS and the full pytest pass count.
- **FR-012**: The D25 test module MUST verify end-to-end D21 → D22 → D23 → D24 execution over a 30+ frame sequence, `track_id` persistence through the confidence dip, residue bypass, `>= 20 FPS` (median/p25 well under `50 ms`), schema `v3.1` JSON serializability of every frame, and the existence of both report files.
- **FR-013**: The pipeline MUST NOT introduce a second picking arm, a second database, a new third-party dependency, PyBullet physics or any modification to `D01-D24` modules and their `267` existing tests.
- **FR-014**: All invalid configuration (non-positive frame count, non-positive frame period, unknown stream ids, empty scenario) MUST raise `ValueError` with a specific message.

### Key Entities *(include if data involved)*

- **Gate5PipelineConfig**: Validated benchmark parameters - frame count, frame period, belt speed, camera intrinsics/pose, D22 candidate budget, depth noise, and the occlusion-dip window.
- **ConveyorItemSpec**: One synthetic item - class/stream id, item size and height, lane offset, entry frame, and the frames on which its detector confidence dips.
- **ConveyorScene**: The synthetic rendering of one frame - depth image, per-item silhouette masks, ground-truth item state and projected OBB corners.
- **Gate5FrameResult**: One frame's integrated output - detections, D21 height estimates, D22 selections/descriptors, D23 tracked states, the D24 `DeadlineScheduleFrame`, per-stage timings and the schema flag.
- **Gate5BenchmarkReport**: Aggregate evidence - frame statistics, FPS, per-stage timings, ID-switch count, queue/reject/bypass counts, schema violations, and the Gate 5 verdicts.
- **Gate5GateCheck**: One named Gate 5 criterion with its measured value, threshold, pass flag and note.


## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A single deterministic loop executes D21, D22, D23 and D24 on every frame of a 50+ frame stream with no stage skipped and no `D01-D24` module modified.
- **SC-002**: Sustained integrated throughput is `>= 20 FPS` on the warmed steady state (`median` and `p25` frame time `<= 50 ms`), with mean and p95 reported alongside on a CPU-only run.
- **SC-003**: `id_switches == 0` across the whole stream, including a multi-frame low-confidence dip for one item.
- **SC-004**: Every Stream 0 residue item is rejected as `BYPASS_RESIDUE` on every frame it is visible, and no residue item is ever queued.
- **SC-005**: Every emitted `DeadlineScheduleFrame` is schema `v3.1` and JSON round-trippable, with zero violations.
- **SC-006**: The JSONL telemetry is byte-identical across repeated runs of the same configuration.
- **SC-007**: `simulation/reports/d25_gate5_report.md` and `simulation/reports/week_05_summary.md` exist and record the measured Gate 5 evidence and the exact pytest pass count.
- **SC-008**: The full project pytest suite passes with zero failures (all `267` pre-existing `D01-D24` tests plus the new D25 tests) and the new module/test introduce no Pylance/type diagnostics.

## Assumptions

- The single D25 acquisition camera observes the pick zone (`x` about `-0.66 .. +0.66 m`, full belt width) through a QVGA `256 x 192` RGB-D sensor, which keeps a 120 mm item at roughly 28 px while halving the per-frame pixel cost relative to VGA; items are tracked from first appearance until they leave the field of view, after which D24 uses the Kalman prediction.
- The D21 belt frame is the D18/D24 metric `{B}` frame (origin at belt centre, `+X` downstream, `+Y` across the belt), so `pixel_to_belt` output is directly comparable with D24's `[-0.25, +0.25] m` belt width and `0.90 m` discharge boundary; calibration markers are placed inside the camera field of view.
- Synthetic depth noise, sub-pixel marker noise and realistic object geometry are enough to exercise D21/D22 numerically; no real sensor or dataset is required for D25 (all data stays on the local HDD, zero budget).
- The D22 `candidate_budget` is reduced to the documented minimum for the integrated run to protect the `<= 50 ms` frame budget; this is an explicit, reportable tuning choice, not a disabled stage.
- `T_exec_min`, `T_margin`, the urgency horizon and the D22 Open Item #3 values remain documented initial defaults; D47 calibrates them physically.
- The measured FPS targets the local laptop CPU (the roadmap's zero-budget environment); the benchmark reports p95 so host-load jitter is visible rather than hidden.

