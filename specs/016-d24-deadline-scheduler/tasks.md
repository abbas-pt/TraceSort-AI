# Tasks: Task D24 - Velocity-Based Interception Deadline Equations & Deterministic Priority Queue Scoring

**Input**: Design documents from `/specs/016-d24-deadline-scheduler/`

**Prerequisites**: `plan.md`, `spec.md`, `research.md`, `data-model.md`, `contracts/deadline_scheduler_api.md`, `quickstart.md`

**Tests**: REQUIRED. The roadmap mandates `pytest` for D24; test tasks precede implementation for every user story.

**Organization**: Tasks are grouped by user story (US1-US4) so the deadline math, feasibility gating, deterministic ranking and v3.1/latency contract are independently verifiable.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files or independent test regions)
- **[Story]**: US1, US2, US3, US4
- Exact file paths are included in every task.

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Add the D24 module and test scaffolding without touching D01-D23.

- [X] T001 Create `simulation/deadline_scheduler.py` with docstring, `from __future__ import annotations`, D17/D18/D23 read-only imports and the constants `D24_SCHEMA_VERSION`, `DEFAULT_EXECUTION_TIME_MIN_MS`, `DEFAULT_SAFETY_MARGIN_MS`, `DEFAULT_URGENCY_HORIZON_MS`, `DEFAULT_DEADLINE_WEIGHT`, `DEFAULT_GRASP_WEIGHT`, `DEFAULT_DEPTH_WEIGHT`, `DEFAULT_VELOCITY_EPSILON_MPS`.
- [X] T002 [P] Create `tests/test_d24_deadline_scheduler.py` with imports, `_state(...)` builder and `_grasp_descriptor(...)` helper.
- [X] T003 [P] Confirm the module consumes D23 `TrackedObjectState`, D17 `workspace` and D18 `moving_frame` read-only and introduces no new dependency.

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Validated configuration and shared helpers used by every user story.

**CRITICAL**: US1-US4 depend on this phase.

- [X] T004 Implement `DeadlineSchedulerConfig` with every validated field from `data-model.md` (belt band, epsilon, `T_exec_min`, `T_margin`, horizon, three weights, belt half-width, discharge, reach radius, base mount).
- [X] T005 Implement finite-number helpers, descriptor extraction (mapping or `to_pick_fields()`), `clamp01` and `ScheduleRejectionReason`.
- [X] T006 Implement `InterceptionDeadline` with `time_to_grasp_ms` alias and `to_dict()`.

**Checkpoint**: Configuration and record contracts are ready; all four stories can be built.

---

## Phase 3: User Story 1 - Exact deadline equations (Priority: P1) MVP

**Goal**: `dX_rem`, `X_exit`, `ttg_ms` and `slack_ms` exactly per `data-model.md`.

**Independent Test**: Deadline across `v_x in [0.15, 0.35] m/s` matches the closed form; monotone tightening; stall/reversal uses nominal.

### Tests for User Story 1

- [X] T007 [P] [US1] Add `test_d24_analytic_ttg_and_slack_across_belt_speeds` asserting `ttg_ms = 1000 * 0.70 / v_x` to `1e-6 ms`, `slack_ms = ttg_ms - 250 - 100`, and strict monotonicity.
- [X] T008 [P] [US1] Add `test_d24_stalled_or_reversed_velocity_uses_nominal_safeguard` asserting finite `ttg_ms` for `v_x = 0` and `v_x < 0` equal to the nominal result.

### Implementation for User Story 1

- [X] T009 [US1] Implement `_x_exit_m`, `_effective_velocity_mps` and `compute_deadline` in `simulation/deadline_scheduler.py`.
- [X] T010 [US1] Implement `deadline_from_window` converting a D18 `InterceptionWindow` to `InterceptionDeadline` (`ttg_ms = 1000 * window.end_time_s`).

**Checkpoint**: The analytic deadline is verified and the D18 integration is exposed.

---

## Phase 4: User Story 2 - Feasibility gating (Priority: P2)

**Goal**: Structured rejection for residue, negative slack, overshoot, lateral unreachability and missing grasp.

**Independent Test**: One mixed frame yields exactly one queued item and the expected reason code on every other track.

### Tests for User Story 2

- [X] T011 [P] [US2] Add `test_d24_deadline_gating_and_residue_bypass` covering `BYPASS_RESIDUE`, `DEADLINE_MISSED`, `BEYOND_DISCHARGE`, `OUT_OF_WORKSPACE`, `NO_VALID_GRASP`.
- [X] T012 [P] [US2] Add `test_d24_duplicate_track_id_and_invalid_configuration_raise` covering `ValueError` paths.

### Implementation for User Story 2

- [X] T013 [US2] Implement `_classify` gating precedence and `RejectedTrack` in `simulation/deadline_scheduler.py`.
- [X] T014 [US2] Implement residue `bypassed_tracks` view on `DeadlineScheduleFrame`.

**Checkpoint**: Every unpickable track is explained; residue never queues.

## Phase 5: User Story 3 - Deterministic composite urgency ranking (Priority: P3)

**Goal**: Bounded composite score + total-order tie-breaking.

**Independent Test**: Five equal-score items rank by ascending `ttg_ms`; two equal items rank by `track_id` and repeat byte-identically.

### Tests for User Story 3

- [X] T015 [P] [US3] Add `test_d24_priority_queue_orders_by_deadline_across_speeds` with 5-6 simultaneous items at different `X_B`/`v_x`.
- [X] T016 [P] [US3] Add `test_d24_deterministic_tie_breaking_is_repeatable` asserting smaller `track_id` first and equal `to_json()` on repeats.

### Implementation for User Story 3

- [X] T017 [US3] Implement `score_candidate` and the `(-urgency_score, ttg_ms, track_id)` sort in `schedule_frame`.
- [X] T018 [US3] Implement `ScheduledCandidate` with rank assignment and diagnostics.

**Checkpoint**: Queue order is earliest-deadline-first and reproducible.

---

## Phase 6: User Story 4 - v3.1 payload and latency (Priority: P4)

**Goal**: JSON-serializable schema v3.1 payload and `< 1.0 ms` for 15 tracks.

**Independent Test**: `json.dumps`/`json.loads` round-trip, required keys present, warmed median latency `< 1.0 ms`.

### Tests for User Story 4

- [X] T019 [P] [US4] Add `test_d24_payload_is_v31_json_serializable` asserting all required candidate fields and `schema_version == "3.1"`.
- [X] T020 [P] [US4] Add `test_d24_fifteen_object_scheduling_latency_under_one_ms`.

### Implementation for User Story 4

- [X] T021 [US4] Implement `DeadlineScheduleFrame.to_dict`/`to_json`, `ScheduledCandidate.to_dict` and `RejectedTrack.to_dict` with JSON-native types only.
- [X] T022 [US4] Implement the module-level `schedule_deadlines` helper and keep the hot path allocation-free (no NumPy, no JSON).

**Checkpoint**: Handoff schema and latency budget are verified.

---

## Phase 7: Polish & Cross-Cutting Concerns

- [X] T023 [P] Run `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q tests/test_d24_deadline_scheduler.py` and record the exact D24 pass count.
- [X] T024 Run `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q` and confirm all 257 pre-existing tests plus all D24 tests pass with zero failures.
- [X] T025 [P] Write `simulation/reports/d24_deadline_scheduler_report.md` with the measured deadline, gating, ordering, JSON and latency evidence.
- [X] T026 Audit scope: confirm no D01-D23 module was modified, no SQLite database or file was created, no second picking arm and no D25 code were added, and no Pylance/type diagnostics remain in the new module or test.

---

## Dependencies & Execution Order

- **Setup (Phase 1)**: starts immediately.
- **Foundational (Phase 2)**: blocks every user story.
- **US1 (Phase 3)**: MVP; blocks the gating and scoring stories.
- **US2 (Phase 4)**: depends on US1 deadlines.
- **US3 (Phase 5)**: depends on US1 and US2 feasible filtering.
- **US4 (Phase 6)**: depends on US3 candidates.
- **Polish (Phase 7)**: depends on all stories.

## Notes

- [P] tasks touch different files or independent test regions.
- All D01-D23 modules must remain byte-identical; D24 only imports them.
- Do not implement D25 (integrated `>= 20 FPS` benchmark or Gate 5 week summary).

