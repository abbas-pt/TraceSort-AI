# Tasks: Task D25 - Mid-Point Integrated Pipeline Run, `>= 20 FPS` Benchmark & Gate 5 Closure

**Input**: Design documents from `/specs/017-d25-gate5-pipeline/`

**Prerequisites**: `plan.md`, `spec.md`, `research.md`, `data-model.md`, `contracts/gate5_pipeline_api.md`, `quickstart.md`

**Tests**: REQUIRED. The roadmap mandates `pytest` for D25; test tasks precede implementation for every user story.

**Organization**: Tasks are grouped by user story (US1-US4) so the integrated chain, the FPS benchmark, the stream-level identity/residue evidence and the telemetry/report contract are independently verifiable.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files or independent test regions)
- **[Story]**: US1, US2, US3, US4
- Exact file paths are included in every task.

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Add the D25 module and test scaffolding without touching D01-D24.

- [X] T001 Create `simulation/gate5_pipeline.py` with the module docstring, `from __future__ import annotations`, the read-only imports of `simulation.rgbd_calibration`, `simulation.pca_grasp`, `simulation.bytetrack_filter` and `simulation.deadline_scheduler`, and the constants `GATE5_SCHEMA_VERSION`, `GATE5_FPS_TARGET`, `GATE5_FRAME_BUDGET_MS`, `GATE5_REPORT_PATH`, `GATE5_WEEK_SUMMARY_PATH`, `DEFAULT_TELEMETRY_PATH`.
- [X] T002 [P] Create `tests/test_d25_gate5_pipeline.py` with imports, the shared `_report()` fixture accessor and the stream helpers.
- [X] T003 [P] Confirm the module consumes D21-D24 read-only, introduces no new dependency, imports no PyBullet and opens no database.

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Validated configuration, the synthetic acquisition model and the D21 calibration - used by every user story.

**CRITICAL**: US1-US4 depend on this phase.

- [X] T004 Implement `ConveyorItemSpec` and `Gate5PipelineConfig` with every validated field from `data-model.md` (`frame_count`, `frame_period_ms`, `belt_speed_mps`, `warmup_frames`, `depth_noise_m`, `candidate_budget`, `scenario`).
- [X] T005 Implement `DEFAULT_SCENARIO` (four operational items on Streams 1-4, two Stream 0 residue items, one five-frame low-confidence dip) and `default_scenario(...)`.
- [X] T006 Implement `ConveyorSceneRenderer` (`simulation/gate5_pipeline.py`): cached ray lattice, `cv2.fillConvexPoly` top-face compositing, per-frame seeded depth noise, label-derived masks, projected corners and `VisibleItem` truth records.
- [X] T007 Implement `calibrate_gate5_scene` with the synthetic marker observations, `calibrate_homography` on the centred `{B}` rectangle, `fit_conveyor_plane` and the D22 `verify_reprojection_grid` audit, returning `Gate5Calibration`.
- [X] T008 Implement the ROI helper used by the D21 height path (shifted `CameraIntrinsics` whose principal point stays inside the crop) and the `Gate5Calibration` accessors.

**Checkpoint**: Configuration, scene renderer and calibration are ready; all four stories can be built.

---

## Phase 3: User Story 1 - Deterministic per-frame D21 -> D24 chain (Priority: P1) MVP

**Goal**: Every frame runs D21, D22, D23 and D24 exactly once, in order, on the rendered scene.

**Independent Test**: 30+ frame sequence: D21 heights match truth within tolerance, D22 selects a descriptor per operational item, D23 keeps its id set, D24 emits schema `v3.1` frames with contiguous ranks.

### Tests for User Story 1


---

## Phase 4: User Story 2 - `>= 20 FPS` benchmark runner (Priority: P2)

**Goal**: A warmed headless benchmark that reports mean/median/p25/p95 frame time, FPS and per-stage cost.

**Independent Test**: Two benchmark runs report mean and median `<= 50 ms`, all four stage timings `> 0`, and identical non-timing telemetry.

### Tests for User Story 2

- [X] T013 [P] [US2] Add `test_d25_benchmark_sustains_twenty_fps_with_all_stages_busy` in `tests/test_d25_gate5_pipeline.py`.
- [X] T014 [P] [US2] Add `test_d25_benchmark_is_deterministic_apart_from_timing`.

### Implementation for User Story 2

- [X] T015 [US2] Implement `run_gate5_benchmark` with warm-up, per-frame timing, stage aggregation, JSONL writing and `Gate5BenchmarkReport` statistics.
- [X] T016 [US2] Implement the `Gate5GateCheck` verdicts (`throughput`, `stage_coverage`, `id_stability`, `residue_bypass`, `schema_v31`) and `gate5_passed`.

**Checkpoint**: Throughput evidence is measured and gated.

---

## Phase 5: User Story 3 - Identity stability, residue bypass and deadline feasibility (Priority: P3)

**Goal**: Zero ID switches over the stream (including the confidence dip), guaranteed `BYPASS_RESIDUE` for Stream 0, structured feasibility rejections.

**Independent Test**: Assert distinct id count, `id_switches == 0`, `dip_stable`, bypass counts and the presence of feasibility reason codes.

### Tests for User Story 3

- [X] T017 [P] [US3] Add `test_d25_track_ids_survive_low_confidence_dip_and_residue_bypasses` in `tests/test_d25_gate5_pipeline.py`.
- [X] T018 [P] [US3] Add `test_d25_residue_never_enters_priority_queue` asserting every frame's queue excludes Stream 0 ids.

### Implementation for User Story 3

- [X] T019 [US3] Implement ID-switch accounting (per-frame id sets, dip window tracking, `dip_track_id`/`dip_stable`) and residue bookkeeping in `run_gate5_benchmark`.
- [X] T020 [US3] Implement per-frame `rejected_reasons` collection and the residue/bypass counters.

**Checkpoint**: Stream-level identity and gating behaviour is proven.

---

## Phase 6: User Story 4 - Telemetry, Gate 5 report and Week 5 summary (Priority: P4)

**Goal**: Deterministic JSONL telemetry, `d25_gate5_report.md`, `week_05_summary.md`.

**Independent Test**: One JSONL record per frame, both reports exist, contain the measured numbers and the Gate 5 verdict table.

### Tests for User Story 4

- [X] T021 [P] [US4] Add `test_d25_every_frame_is_v31_json_serializable_with_telemetry_record` in `tests/test_d25_gate5_pipeline.py`.
- [X] T022 [P] [US4] Add `test_d25_reports_exist_with_gate5_evidence` in `tests/test_d25_gate5_pipeline.py`.

### Implementation for User Story 4

- [X] T023 [US4] Implement `Gate5FrameResult.schema_ok` verification and the deterministic JSONL record builder/writer.
- [X] T024 [US4] Implement `write_gate5_report`, `write_week5_summary` and the `main` CLI; generate both Markdown artifacts from the measured benchmark run.

**Checkpoint**: Handoff telemetry and closure reports are verified.

---

## Phase 7: Polish & Cross-Cutting Concerns

- [X] T025 [P] Run `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest tests/test_d25_gate5_pipeline.py -q` and record the exact D25 pass count.
- [X] T026 Run `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q` and confirm all 267 pre-existing tests plus all D25 tests pass with zero failures.
- [X] T027 [P] Regenerate `simulation/reports/d25_gate5_report.md` and `simulation/reports/week_05_summary.md` with the measured evidence and the pytest counts.
- [X] T028 Audit scope: no D01-D24 module modified, no SQLite database created, no second picking arm, no D26+ code, and no Pylance/type diagnostics in the new module or test.

---

## Dependencies & Execution Order

- **Setup (Phase 1)**: starts immediately.
- **Foundational (Phase 2)**: blocks every user story.
- **US1 (Phase 3)**: MVP; blocks the benchmark and stream evidence.
- **US2 (Phase 4)**: depends on US1.
- **US3 (Phase 5)**: depends on US1/US2 measurements.
- **US4 (Phase 6)**: depends on US1-US3 report fields.
- **Polish (Phase 7)**: depends on all stories.

## Notes

- [P] tasks touch different files or independent test regions.
- All D01-D24 modules must remain byte-identical; D25 only imports them.
- No existing test may be modified; the D25 test module is additive.

- [X] T009 [P] [US1] Add `test_d25_end_to_end_chain_runs_every_stage_over_thirty_plus_frames` in `tests/test_d25_gate5_pipeline.py`.
- [X] T010 [P] [US1] Add `test_d25_pipeline_rejects_invalid_configuration_and_scenario` covering the `ValueError` paths.

### Implementation for User Story 1

- [X] T011 [US1] Implement `Gate5Pipeline.run_frame` stage 1-2: D21 `estimate_object_height` per ROI + homography `(X, Y)`, building the D23 detections.
- [X] T012 [US1] Implement `Gate5Pipeline.run_frame` stage 3-4: D22 `select_grasp` per operational item, D23 `ByteTrackConveyorTracker.update`, D24 `DeadlineScheduler.schedule_frame`, returning `Gate5FrameResult` with per-stage timings.

**Checkpoint**: The integrated chain is verified end-to-end.

