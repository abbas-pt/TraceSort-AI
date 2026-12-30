# Tasks: Task D29 - 100-Item Ingestion Burst (Gate 6 Burst Test Runner)

**Input**: Design documents from `/specs/022-d29-100-item-burst/`

**Prerequisites**: `plan.md`, `spec.md`, `research.md`, `data-model.md`, `contracts/burst_runner_api.md`, `quickstart.md`

**Tests**: REQUIRED. The roadmap mandates `pytest` for D29; test tasks precede implementation for every user story.

**Organization**: Tasks are grouped by user story (US1-US4) so the clean 100-item burst, the drop/deadlock detection, the repeated-burst memory window and the deterministic evidence artifacts are independently verifiable.

**Status**: Implemented - all T001-T039 completed; `tests/test_d29_burst.py` holds the D29 suite (19 passed), `simulation/reports/d29_burst_report.md` and the git-ignored `runs/burst/d29_burst_report.json` are generated from a real `run_burst_probe()` result.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files or independent test regions)
- **[Story]**: US1, US2, US3, US4
- Exact file paths are included in every task.

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Add the D29 module, test scaffolding and artifact paths without touching any D01-D28 file.

- [x] T001 Create `simulation/burst_runner.py` with the module docstring, `from __future__ import annotations`, the standard-library imports (`dataclasses`, `hashlib`, `json`, `math`, `pathlib`, `typing`), the read-only imports (`simulation.bytetrack_filter.TrackedObjectState`, `simulation.deadline_scheduler`, `simulation.memory_profile`) and the constants `D29_BURST_SCHEMA_VERSION`, `DEFAULT_BURST_ITEM_COUNT`, `DEFAULT_BURST_STREAMS`, `DEFAULT_BURST_BELT_SPEED_MPS`, `DEFAULT_BURST_RELEASE_HEADWAY_M`, `DEFAULT_BURST_TICK_S`, `DEFAULT_BURST_PICK_DURATION_S`, `DEFAULT_BURST_INFEED_X_M`, `DEFAULT_BURST_MEMORY_CYCLES`, `DEFAULT_BURST_MEMORY_WARMUP_CYCLES`, `BURST_MAX_GROWTH_BYTES`, `BURST_WORKLOAD`, `BURST_JSON_PATH`, `BURST_REPORT_PATH`, `BURST_VERDICT_PASS`, `BURST_VERDICT_FAIL` and `__all__`.
- [x] T002 [P] Create `tests/test_d29_burst.py` with the shared helpers: receipt/result/probe key-order constants, fixed result builders for serialisation tests and the default/dense/deadlock burst configuration helpers.
- [x] T003 [P] Confirm the module imports no PyBullet, opens no database, adds no third-party dependency, and that the protected files (`simulation/train_obb.py`, `d13_yolo11_obb_colab.ipynb`, `simulation/paths.py`, `simulation/robot_daemon.py`, `simulation/sim_pause.py`, `simulation/memory_profile.py`, `simulation/deadline_scheduler.py`, `tests/test_d26_security.py`, `tests/test_d27_pause.py`, `tests/test_d28_memory_profile.py`, `simulation/reports/d26_security_binding.md`, `simulation/reports/d27_safe_pause_report.md`, `simulation/reports/d28_memory_profile_report.md`) stay byte-identical.

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Validated configuration, burst items, receipts, result types and the JSON writer - used by every user story.

**CRITICAL**: US1-US4 depend on this phase.

- [x] T004 Implement `BurstConfig` with the validated `item_count`, `streams`, `belt_speed_mps`, `release_headway_m`, `tick_s`, `pick_duration_s`, `infeed_x_m` and `max_ticks` fields from `data-model.md` (`BurstConfig.item_count`, `.streams`, `.belt_speed_mps`, `.release_headway_m`, `.tick_s`, `.pick_duration_s`, `.infeed_x_m`, `.max_ticks`), including the `infeed_x_m < BELT_DISCHARGE_X_M` guard.
- [x] T005 Implement `BurstItem`, `build_burst_items(item_count=100, *, streams=DEFAULT_BURST_STREAMS)` and `BurstReceipt` (`to_dict()` with the fixed key order from `data-model.md` / `contracts/burst_runner_api.md`).
- [x] T006 Implement `BurstResult` and `BurstProbeResult` (`to_dict()`, `to_json()`, `receipts_sha256` = SHA-256 of the compact JSON of the receipt dict list) with the documented key orders and `schema_version == "1.0"`.
- [x] T007 Implement the repository-root path resolver and `write_burst_json(result, path=BURST_JSON_PATH)` with deterministic output (compact JSON + one trailing newline), directory creation, `ValueError` for a wrong result type and `OSError` for unwritable/directory destinations.

**Checkpoint**: Configuration, items, receipts, result types and the JSON writer are ready; all four stories can be built.

## Phase 3: User Story 1 - A 100-item ingestion burst is processed cleanly end to end (Priority: P1) MVP

**Goal**: The default 100-item burst is ingested in full and completes with 100 deterministic receipts, zero drops, zero rejections, no deadlock and verdict `PASS`.

**Independent Test**: `run_burst()` -> `ingested_count == 100`, `completed_count == 100`, `dropped_count == 0`, `rejected_count == 0`, `deadlock_detected is False`, `verdict == "PASS"`, `len(receipts) == 100`, unique `command_id`s, `target_bin == operational_stream`.

### Tests for User Story 1

- [x] T008 [P] [US1] Add `test_100_item_burst_completes_without_drops_or_deadlock` (`tests/test_d29_burst.py`) asserting the default burst counters, verdict, receipt count, unique command ids, stream/bin mapping and `throughput_items_per_s > 0`.
- [x] T009 [P] [US1] Add `test_build_burst_items_is_deterministic_and_covers_all_streams` asserting `sequence == track_id == 1..100`, stream cycling, `target_bin == operational_stream`, deterministic scores in range, `command_id` format and equality of two builds.
- [x] T010 [P] [US1] Add `test_burst_ingestion_accepts_all_valid_items_in_order` asserting `ingest(build_burst_items(100)) == 100`, `ingested_count == 100`, order preserved and `receipts` empty before `run()`.
- [x] T011 [P] [US1] Add `test_burst_metrics_arithmetic_and_receipts_ordering` asserting `ingested_count == completed_count + dropped_count`, `simulated_time_s == round(ticks * tick_s, 6)`, `throughput_items_per_s == round(completed / simulated_time, 3)`, `max_queue_depth >= 1`, receipt completion ordering and unique ids.
- [x] T012 [P] [US1] Add `test_burst_receipts_reflect_d24_queue_rank_and_positive_slack` asserting every receipt has `queue_rank == 1`, `slack_ms >= 0`, `pick_duration_s` equal to `max(1, ceil(pick_duration_s / tick_s)) * tick_s`, and that the receipt `ttg_ms`/`slack_ms` agree with the D24 `DeadlineScheduler.compute_deadline` for the same position.

### Implementation for User Story 1

- [x] T013 [US1] Implement `BurstTestRunner.__init__`, `config`, `ingested_count`, `receipts` and `ingest(items)` with `BurstItem` validation, unique `track_id`/`sequence`, ordered intake and the accepted count.
- [x] T014 [US1] Implement the deterministic tick loop in `BurstTestRunner.run()` (advance belt -> complete active pick -> `scheduler.schedule_frame` on live `TrackedObjectState` records -> remove D24 rejects -> update `max_queue_depth` -> claim rank-1 when idle -> release at most one intake item when the infeed is clear -> stop when empty).
- [x] T015 [US1] Implement `run_burst(...)`, receipt construction (rounded values, `pick_sequence`), `receipts_sha256` and the `BurstResult` verdict rule from `data-model.md`.

**Checkpoint**: The 100-item burst completes cleanly with deterministic receipts and metrics.

---

## Phase 4: User Story 2 - The runner is a real test, not a rubber stamp (Priority: P2)

**Goal**: A dense burst loses items and fails; an exhausted tick budget is reported as a deadlock and fails; invalid configuration/usage raises the documented errors.

**Independent Test**: `run_burst(release_headway_m=0.01)` -> `rejected_count > 0`, `dropped_count > 0`, `verdict == "FAIL"`; `run_burst(max_ticks=3)` -> `deadlock_detected is True`, `verdict == "FAIL"`; the validation matrix raises the documented `ValueError`/`RuntimeError`.

### Tests for User Story 2

- [x] T016 [P] [US2] Add `test_dense_burst_drops_items_and_fails_verdict` asserting `rejected_count > 0`, `dropped_count > 0`, `completed_count < 100`, `verdict == "FAIL"` and `ingested_count == completed_count + dropped_count`.
- [x] T017 [P] [US2] Add `test_burst_runner_detects_deadlock_when_tick_budget_is_exhausted` asserting `deadlock_detected is True`, `ticks == max_ticks`, `dropped_count == ingested_count - completed_count`, `verdict == "FAIL"`.
- [x] T018 [P] [US2] Add `test_configuration_and_input_validation_matrix` covering every `ValueError` row in `data-model.md` (`BurstConfig` fields, `build_burst_items` arguments).
- [x] T019 [P] [US2] Add `test_runner_usage_errors` covering non-`BurstConfig` config, non-`DeadlineScheduler` scheduler, non-iterable/non-`BurstItem` ingest, duplicate `track_id`/`sequence`, `run()` with no items, second `run()` and `ingest()` after `run()`.

### Implementation for User Story 2

- [x] T020 [US2] Implement the tick budget (`max_ticks == 0` auto budget + explicit override), the deadlock flag, `dropped_count = ingested_count - completed_count` and the `rejected_count` D24-subset accounting so the invariant holds for every outcome.
- [x] T021 [US2] Implement the full `ValueError`/`RuntimeError` contract (config, runner, ingest) from `contracts/burst_runner_api.md`, including the `infeed_x_m < BELT_DISCHARGE_X_M` guard.

**Checkpoint**: Drops and deadlocks are detected and reported as `FAIL`; invalid inputs fail loudly.

---

## Phase 5: User Story 3 - Repeated 100-item bursts stay within bounded memory growth (Priority: P3)

**Goal**: The D28 profiler measures repeated full 100-item burst cycles within the growth threshold; the probe verdict requires both the burst and the memory verdict.

**Independent Test**: Profile 2 burst cycles after 1 warmup -> `leak_detected is False`, verdict `PASS`, `len(cycle_samples_bytes) == 2`; `run_burst_probe()` -> `verdict_passed is True`; a dense burst probe -> `verdict_passed is False`; a retaining burst cycle -> `leak_detected is True`.

### Tests for User Story 3

- [x] T022 [P] [US3] Add `test_repeated_100_item_burst_cycles_stay_within_bounded_memory_growth` using `SimulationMemoryProfiler(MemoryProfileConfig(cycles=2, warmup_cycles=1))` around `run_burst(...)` and asserting `leak_detected is False`, `verdict == "PASS"`, `net_growth_bytes <= max_growth_bytes`, `len(cycle_samples_bytes) == 2` and the D28 arithmetic.
- [x] T023 [P] [US3] Add `test_run_burst_probe_passes_and_reports_burst_and_memory_verdicts` asserting `verdict_passed is True`, `burst.verdict == "PASS"`, `completed_count == 100`, `memory.verdict == "PASS"`, `memory.workload == BURST_WORKLOAD`, `memory.leak_detected is False`, `burst_cycles`/`burst_warmup_cycles` echo and JSON-serialisable `to_dict()`.
- [x] T024 [P] [US3] Add `test_burst_probe_fails_when_burst_drops_items` (`release_headway_m=0.01`) asserting `burst.verdict == "FAIL"`, `dropped_count > 0` and `verdict_passed is False`.
- [x] T025 [P] [US3] Add `test_burst_memory_window_detects_retained_burst_results` profiling a cycle that appends every `BurstResult` to a retained list and asserting `leak_detected is True` / `FAIL` (then clearing the list), plus the D28 window-parameter `ValueError` propagation.

### Implementation for User Story 3

- [x] T026 [US3] Implement `run_burst_probe(...)`: one reference `run_burst(...)`, the repeated-burst cycle callable (fresh runner + ingest + run per cycle), the `SimulationMemoryProfiler`/`MemoryProfileConfig` window with `workload=BURST_WORKLOAD` and the `BurstProbeResult.verdict_passed` rule from `data-model.md`.
- [x] T027 [US3] Ensure `simulation/burst_runner.py` never calls `tracemalloc` directly and delegates all memory measurement to `simulation.memory_profile` (caller tracing state preserved by D28).

**Checkpoint**: The Gate 6 "100-item burst without memory leaks" clause is proven.

---

## Phase 6: User Story 4 - Deterministic evidence for Reza's queue and untouched existing contracts (Priority: P4)

**Goal**: Deterministic result JSON and Markdown report, a checked-in D29 evidence report, and an additive module boundary.

**Independent Test**: Two `run_burst()` calls -> identical `to_dict()`, `receipts_sha256` and `to_json()`; two `write_burst_json`/`write_burst_report` calls -> byte-identical; `simulation/reports/d29_burst_report.md` exists with the recorded values and `PASS`; AST import check passes.

### Tests for User Story 4

- [x] T028 [P] [US4] Add `test_burst_result_json_is_deterministic_and_schema_v1` asserting the `BurstResult.to_dict()` key order, the `BurstReceipt` key order, `schema_version == "1.0"`, identical `to_json()` on a repeated run and identical `receipts_sha256`.
- [x] T029 [P] [US4] Add `test_write_burst_json_is_deterministic` (two writes byte-identical, trailing newline, compact separators, nested probe JSON round-trips, key order for `burst`/`memory`).
- [x] T030 [P] [US4] Add `test_write_burst_report_is_deterministic_and_contains_verdicts` (two renders byte-identical, sections/methodology/burst table/memory table/receipt digest/PASS/FAIL/pytest counts present, `json_path` row rendered, invalid inputs raise `ValueError`).
- [x] T031 [P] [US4] Add `test_d29_burst_report_exists_with_evidence` asserting the checked-in report headings, the recorded burst/memory values (recomputed from `run_burst_probe()`), the `PASS` verdict and a `**N passed** out of **N collected**` line.
- [x] T032 [P] [US4] Add `test_burst_runner_module_import_boundary_is_additive` asserting via AST that `simulation/burst_runner.py` imports only the standard library plus `simulation.bytetrack_filter`, `simulation.deadline_scheduler` and `simulation.memory_profile`, with no `pybullet`, `sqlite3`, `numpy` or third-party module, and no `tracemalloc` direct use.
- [x] T033 [P] [US4] Add `test_invalid_writer_inputs_and_paths_raise` covering `write_burst_json`/`write_burst_report` `ValueError` rows and `OSError` for a directory destination / uncreatable parent directory.

### Implementation for User Story 4

- [x] T034 [US4] Implement `write_burst_report(result, path=BURST_REPORT_PATH, *, json_path=None, pytest_pass_count=None, pytest_total=None)` and generate `simulation/reports/d29_burst_report.md` plus `runs/burst/d29_burst_report.json` from a real `run_burst_probe()` result.
- [x] T035 [US4] Audit the protected files (`simulation/train_obb.py`, `d13_yolo11_obb_colab.ipynb`, `simulation/paths.py`, `simulation/robot_daemon.py`, `simulation/sim_pause.py`, `simulation/memory_profile.py`, `simulation/deadline_scheduler.py`, `tests/test_d26_security.py`, `tests/test_d27_pause.py`, `tests/test_d28_memory_profile.py`, `simulation/reports/d26_security_binding.md`, `simulation/reports/d27_safe_pause_report.md`, `simulation/reports/d28_memory_profile_report.md`) and confirm no new dependency, database, second arm or D30 scope.

**Checkpoint**: The D29 evidence can be handed to Reza and every existing contract is untouched.

---

## Phase 7: Polish & Cross-Cutting Concerns

- [x] T036 [P] Run `python -m pytest tests/test_d29_burst.py -q` and record the exact D29 pass count.
- [x] T037 Run `python -m pytest -q` and confirm the D29 tests pass and that the pre-existing baseline is unchanged: `333` tests were collected before D29 (`300` D01-D26 + `17` D27 + `16` D28). D29 must add its new passing tests and no new failure.
- [x] T038 [P] Regenerate `simulation/reports/d29_burst_report.md` and `runs/burst/d29_burst_report.json` with the measured evidence and the exact D29 pytest counts.
- [x] T039 Audit scope: the protected files are byte-identical; no SQLite database, no second picking arm, no new dependency, no D30 code, no Pylance/type diagnostics in the new module or test; no `git commit`/`git push`.

---

## Dependencies & Execution Order

- **Setup (Phase 1)**: starts immediately.
- **Foundational (Phase 2)**: blocks every user story.
- **US1 (Phase 3)**: MVP; blocks the drop/deadlock tests of US2, the probe of US3 and the evidence of US4.
- **US2 (Phase 4)**: depends on US1 (needs the working loop and metrics).
- **US3 (Phase 5)**: depends on US1 (needs a working burst cycle) and on the D28 profiler (read-only).
- **US4 (Phase 6)**: depends on US1-US3 (report renders burst + memory results).
- **Polish (Phase 7)**: depends on all stories.

## Notes

- [P] tasks touch different files or independent test regions.
- All `D01-D28` modules stay byte-identical; D29 is additive (`simulation/burst_runner.py`, `tests/test_d29_burst.py`, `simulation/reports/d29_burst_report.md`, git-ignored `runs/burst/d29_burst_report.json`).
- No existing test may be modified.
- D30 (Weekly Gate 6 review / Week 6 summary) is not started by this task set.
- No `git commit` or `git push` is run; all Week 6 changes are pushed together after D30.
