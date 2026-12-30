# Tasks: Task D27 - Safe Sim Pause Hook (Clean State Suspend/Resume)

**Input**: Design documents from `/specs/020-d27-safe-sim-pause/`

**Prerequisites**: `plan.md`, `spec.md`, `research.md`, `data-model.md`, `contracts/sim_pause_api.md`, `quickstart.md`

**Tests**: REQUIRED. The roadmap mandates `pytest` for D27; test tasks precede implementation for every user story.

**Organization**: Tasks are grouped by user story (US1-US4) so state integrity, D09 IPC compatibility, pause-aware deadlines and the evidence artifacts are independently verifiable.

**Status**: Implemented - all T001-T033 completed; `tests/test_d27_pause.py` holds the D27 suite (26 passed with `tests/test_d25_gate5_pipeline.py`).

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files or independent test regions)
- **[Story]**: US1, US2, US3, US4
- Exact file paths are included in every task.

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Add the D27 module and test scaffolding without touching any D01-D26 file.

- [x] T001 Create `simulation/sim_pause.py` with the module docstring, `from __future__ import annotations`, the standard-library imports (`dataclasses`, `enum`, `json`, `math`, `threading`, `time`, `pathlib`, `typing`) and the constants `D27_PAUSE_SCHEMA_VERSION`, `DEFAULT_MAX_PAUSE_DURATION_S`, `PAUSE_TELEMETRY_PATH`, `PAUSE_REPORT_PATH`, `PAUSE_TIMEOUT_ERROR_CODE`.
- [x] T002 [P] Create `tests/test_d27_pause.py` with the shared fake-clock helper, the deterministic stepping probe and the pause/resume fixtures.
- [x] T003 [P] Confirm the module imports no PyBullet, opens no database, adds no third-party dependency, and that `simulation/robot_daemon.py` stays byte-identical.

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Validated configuration, the pause state machine and the delegating proxy - used by every user story.

**CRITICAL**: US1-US4 depend on this phase.

- [x] T004 Implement `SimulationPauseConfig` with the validated `max_pause_duration_s`, `clock`, `emit_telemetry` and `telemetry_path` fields from `data-model.md`.
- [x] T005 Implement `SimulationPauseState` and `SimulationPauseController` (`pause`, `resume`, `toggle`, `is_paused`, `paused_duration_s`, `current_pause_s`, `pause_count`, `timed_out`, `skipped_steps`, `should_step`, `wait_if_paused`, `extend_deadline`, `snapshot`) under one `threading.RLock`.
- [x] T006 Implement `PausableWorkcell` (`step` no-op while paused, `close` resumes first, `__getattr__` forwarding, `controller`, `is_paused`, `skipped_steps`) with the `ValueError` guard for a missing `step()`.
- [x] T007 Implement `PauseEvent` and the deterministic JSONL writer (fixed key order, `OSError` when the directory cannot be created).

**Checkpoint**: Configuration, the state machine and the proxy are ready; all four stories can be built.

---

## Phase 3: User Story 1 - Pause and resume without corrupting simulation state (Priority: P1) MVP

**Goal**: `step()` is a complete no-op while paused, the state is identical before and after, and the resumed trace equals the uninterrupted baseline.

**Independent Test**: 20 steps, pause, 30 skipped steps, resume, 20 steps; compare snapshots and the step trace against an uninterrupted 40-step baseline.

### Tests for User Story 1

- [x] T008 [P] [US1] Add `test_pause_skips_workcell_steps_and_preserves_state` (`tests/test_d27_pause.py`) asserting the wrapped step counter, `pick_state`, `state_steps`, `commanded_pick`, `command_result`, `attachment_id` and the recorded poses are unchanged across the pause window.
- [x] T009 [P] [US1] Add `test_resumed_trace_matches_uninterrupted_baseline` asserting step-for-step equality with `K` pause windows of arbitrary length.
- [x] T010 [P] [US1] Add `test_pause_and_resume_are_idempotent_and_thread_safe` (repeated calls return the documented booleans; concurrent callers stay consistent).
- [x] T011 [P] [US1] Add `test_pausable_workcell_forwards_attributes_and_resumes_before_close` (`arm`, `config`, `client_id`, `start_commanded_pick`, `commanded_pick`, `command_result` forward unchanged; `close()` resumes first).

### Implementation for User Story 1

- [x] T012 [US1] Implement the `step()` gate in `PausableWorkcell.step()` using `controller.should_step()` and the skipped-step accounting.
- [x] T013 [US1] Implement `pause()`/`resume()`/`toggle()` transitions with the idempotency and `ValueError` reason guard, and the `close()` resume-then-delegate behaviour.

**Checkpoint**: The simulation can be suspended and resumed with a provably identical state.

---

## Phase 4: User Story 2 - The pause hook keeps the D09 IPC contract intact (Priority: P2)

**Goal**: A paused daemon still serves the unchanged v3.1 IPC surface and executes an accepted command after `resume()`.

**Independent Test**: A real `RobotDaemon` on `port=0` with the pause proxy answers a valid v3.1 `PICK_AND_PLACE` packet while paused with the unchanged `accepted` receipt, rejects a second in-flight packet with `BUSY`, and completes the accepted command after `resume()`.

### Tests for User Story 2

- [x] T014 [P] [US2] Add `test_paused_daemon_accepts_v31_command_and_completes_after_resume` using `DaemonConfig(port=0)`, `RobotDaemon(workcell=PausableWorkcell(probe, controller), pick_handler=...)` and a real loopback socket; assert the receipt keys are exactly the D09 set and `schema_version == "3.1"`.
- [x] T015 [P] [US2] Add `test_paused_daemon_rejects_second_inflight_command_with_busy` asserting the D09 `BUSY` code is unchanged.
- [x] T016 [P] [US2] Add `test_pause_does_not_block_owner_or_listener_threads` asserting the owner loop keeps ticking and the listener keeps accepting while paused.

### Implementation for User Story 2

- [x] T017 [US2] Ensure the proxy and controller add no receipt/packet key, no command type and no error-code remapping, and that `should_step()` is a lock-protected boolean read with no allocation (so the owner loop cadence and the `< 2 ms` IPC budget are unaffected).
- [x] T018 [US2] Verify the D09 integration path is `RobotDaemon(workcell=PausableWorkcell(...))` with `simulation/robot_daemon.py` unmodified, and document the ownership rule (the host closes the proxy).

**Checkpoint**: The D09/D26 IPC contract is provably unchanged under a pause.

---

## Phase 5: User Story 3 - Pause-aware deadlines and a bounded safety cap (Priority: P3)

**Goal**: Paused time does not consume the command budget, and an over-long pause fails a pending operation with `PAUSE_TIMEOUT` without resuming motion.

**Independent Test**: With an injected clock, a 1500 ms pause extends a 2000 ms deadline by exactly 1500 ms and the operation survives; a pause past `max_pause_duration_s` sets `timed_out`, emits one `pause_timeout` event and fails the pending operation with `PAUSE_TIMEOUT`.

### Tests for User Story 3

- [x] T019 [P] [US3] Add `test_pause_extends_active_deadline_by_exact_paused_duration` (injected clock; `extend_deadline()` and `extend_active_deadline(daemon, ...)`).
- [x] T020 [P] [US3] Add `test_genuine_deadline_miss_still_reports_deadline_expired_after_resume`.
- [x] T021 [P] [US3] Add `test_pause_cap_sets_timed_out_and_fails_pending_operation_with_pause_timeout` asserting no implicit auto-resume and exactly one `pause_timeout` event.
- [x] T022 [P] [US3] Add `test_pause_configuration_and_reason_validation` covering the `ValueError` matrix from `data-model.md`.

### Implementation for User Story 3

- [x] T023 [US3] Implement the accumulated `paused_duration_s`, `timed_out`, `should_step()` cap check and `extend_deadline()` in `SimulationPauseController`.
- [x] T024 [US3] Implement `extend_active_deadline(daemon, extension_s)` (one lock-guarded update of the daemon's active-operation deadline) and the `PAUSE_TIMEOUT` failure path for a pending operation.
- [x] T025 [US3] Implement the `wait_if_paused(timeout=...)` condition wait with the timeout validation and the cap wake-up.

**Checkpoint**: Pause-aware deadlines and the bounded-pause safety rule are proven.

---

## Phase 6: User Story 4 - Auditable pause evidence (Priority: P4)

**Goal**: Deterministic JSONL pause events plus the D27 Markdown report.

**Independent Test**: Two probe runs with the same clock produce byte-identical JSONL; `simulation/reports/d27_safe_pause_report.md` exists with the verdicts and pytest counts.

- [x] T026 [P] [US4] Add `test_pause_telemetry_jsonl_is_deterministic_and_schema_v1` (one record per transition, documented keys, identical bytes on a repeat run).
- [x] T027 [P] [US4] Add `test_run_pause_probe_reports_state_preservation_and_deadline_extension`.
- [x] T028 [P] [US4] Add `test_pause_report_exists_with_evidence` asserting the report sections and the recorded numbers.
- [x] T029 [US4] Implement `run_pause_probe(...)`, `PauseProbeResult`, `write_pause_report(...)` and generate `simulation/reports/d27_safe_pause_report.md`.

**Checkpoint**: The D27 evidence can be handed to Reza.

---

## Phase 7: Polish & Cross-Cutting Concerns

- [x] T030 [P] Run `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest tests/test_d27_pause.py -q` and record the exact D27 pass count.
- [x] T031 Run `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q` and confirm the D27 tests pass and that the pre-existing baseline is unchanged: at specification time `300` tests were collected with `298 passed, 2 failed` (`test_d25_reports_exist_with_gate5_evidence` heading mismatch and the load-sensitive `test_d18_prediction_and_window_latency_budgets` budget). D27 must add its new passing tests and no new failure.
- [x] T032 [P] Regenerate `simulation/reports/d27_safe_pause_report.md` with the measured evidence and the pytest counts.
- [x] T033 Audit scope: `simulation/robot_daemon.py`, `tests/test_d26_security.py`, `simulation/reports/d26_security_binding.md`, `simulation/train_obb.py`, `d13_yolo11_obb_colab.ipynb` and `simulation/paths.py` are byte-identical; no SQLite database, no second picking arm, no new dependency, no D28+ code and no Pylance/type diagnostics in the new module or test.

---

## Dependencies & Execution Order

- **Setup (Phase 1)**: starts immediately.
- **Foundational (Phase 2)**: blocks every user story.
- **US1 (Phase 3)**: MVP; blocks the proxy-based tests of US2 and the probe of US4.
- **US2 (Phase 4)**: depends on US1 (needs the working proxy).
- **US3 (Phase 5)**: depends on US1 (needs the controller clock accounting).
- **US4 (Phase 6)**: depends on US1-US3 (report fields and telemetry events).
- **Polish (Phase 7)**: depends on all stories.

## Notes

- [P] tasks touch different files or independent test regions.
- All `D01-D26` modules stay byte-identical; D27 is additive (`simulation/sim_pause.py`, `tests/test_d27_pause.py`, `simulation/reports/d27_safe_pause_report.md`).
- No existing test may be modified.
- D28 (sim memory profiling) and D29 (100-item ingestion burst) are not started by this task set.
