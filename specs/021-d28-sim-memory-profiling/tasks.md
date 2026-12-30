# Tasks: Task D28 - Sim Memory Profiling (Zero Memory Leaks)

**Input**: Design documents from `/specs/021-d28-sim-memory-profiling/`

**Prerequisites**: `plan.md`, `spec.md`, `research.md`, `data-model.md`, `contracts/memory_profile_api.md`, `quickstart.md`

**Tests**: REQUIRED. The roadmap mandates `pytest` for D28; test tasks precede implementation for every user story.

**Organization**: Tasks are grouped by user story (US1-US4) so bounded clean cycles, intentional leak detection, deterministic evidence artifacts and scope preservation are independently verifiable.

**Status**: Implemented - all T001-T034 completed; `tests/test_d28_memory_profile.py` holds the D28 suite (16 passed), `simulation/reports/d28_memory_profile_report.md` and the git-ignored `runs/memory/d28_memory_profile.json` are generated from a real `run_memory_probe()` result.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files or independent test regions)
- **[Story]**: US1, US2, US3, US4
- Exact file paths are included in every task.

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Add the D28 module, test scaffolding and report path without touching any D01-D27 file.

- [x] T001 Create `simulation/memory_profile.py` with the module docstring, `from __future__ import annotations`, the standard-library imports (`array`, `dataclasses`, `gc`, `json`, `math`, `pathlib`, `tracemalloc`, `typing`) and the constants `D28_MEMORY_SCHEMA_VERSION`, `DEFAULT_MAX_GROWTH_BYTES`, `DEFAULT_PROFILE_CYCLES`, `DEFAULT_WARMUP_CYCLES`, `DEFAULT_PROBE_ITEMS_PER_CYCLE`, `DEFAULT_PROBE_STEPS_PER_ITEM`, `DEFAULT_LEAKY_CONTROL_CYCLES`, `DEFAULT_LEAKY_CONTROL_ITEMS_PER_CYCLE`, `DEFAULT_LEAKY_CONTROL_PAYLOAD_BYTES`, `LEAKY_CONTROL_MAX_GROWTH_BYTES`, `MEMORY_JSON_PATH`, `MEMORY_REPORT_PATH`, `MEMORY_VERDICT_PASS`, `MEMORY_VERDICT_FAIL` and `__all__`.
- [x] T002 [P] Create `tests/test_d28_memory_profile.py` with the shared clean/leaky workload helpers, the result-key constants and the deterministic fixed-result builder.
- [x] T003 [P] Confirm the module imports no PyBullet, opens no database, adds no third-party dependency, and that the protected D13/D15/D26/D27 files stay byte-identical.

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Validated configuration, result types, the tracemalloc profiler and the deterministic JSON writer - used by every user story.

**CRITICAL**: US1-US4 depend on this phase.

- [x] T004 Implement `MemoryProfileConfig` with the validated `cycles`, `warmup_cycles`, `max_growth_bytes` and `gc_collect` fields from `data-model.md` (`MemoryProfileConfig.cycles`, `MemoryProfileConfig.warmup_cycles`, `MemoryProfileConfig.max_growth_bytes`, `MemoryProfileConfig.gc_collect`).
- [x] T005 Implement `MemoryProfileResult` (`to_dict`, `to_json`, arithmetic fields `net_growth_bytes`, `peak_growth_bytes`, `growth_per_cycle_bytes`, `max_single_cycle_growth_bytes`, `cycle_samples_bytes`, `leak_detected`, `verdict` from `data-model.md`) and `MemoryProbeResult` (`to_dict`, `to_json`).
- [x] T006 Implement `SimulationMemoryProfiler` (`config`, `profile(cycle, *, workload=...)`) with the warmup/baseline/reset_peak/window/final sequence, the preallocated `array("q")` samples, and the tracemalloc start/stop state preservation from `research.md` Decisions 2, 3 and 8.
- [x] T007 Implement the repository-root path resolver and `write_memory_json(result, path=MEMORY_JSON_PATH)` with deterministic output, directory creation, `ValueError` for a wrong result type and `OSError` for unwritable/directory destinations.

**Checkpoint**: Configuration, result types, the profiler and the JSON writer are ready; all four stories can be built.

## Phase 3: User Story 1 - Prove repeated clean simulation cycles stay bounded (Priority: P1) MVP

**Goal**: A bounded spawn/step/cleanup workload stays within the configured net-growth threshold with a `PASS` verdict, and peak vs net growth is reported consistently.

**Independent Test**: Profile `SimulationCycleProbe` for 30 cycles after 3 warmup cycles against the 64 KiB threshold; assert `leak_detected is False`, `verdict == "PASS"`, bounded live items and exact result arithmetic.

### Tests for User Story 1

- [x] T008 [P] [US1] Add `test_clean_simulation_cycles_stay_within_bounded_growth_threshold` (`tests/test_d28_memory_profile.py`) asserting `net_growth_bytes <= max_growth_bytes`, `leak_detected is False`, `verdict == "PASS"` and `cycles`/`warmup_cycles` echo the config.
- [x] T009 [P] [US1] Add `test_result_arithmetic_is_consistent_and_samples_match_cycles` asserting `net_growth_bytes == final_bytes - baseline_bytes`, `peak_growth_bytes >= 0`, `growth_per_cycle_bytes == round(net / cycles, 3)` and `len(cycle_samples_bytes) == cycles`.
- [x] T010 [P] [US1] Add `test_released_peak_buffer_is_reported_but_not_a_leak` using a per-cycle temporary buffer that is released at cycle end (`peak_growth_bytes > 0`, net within threshold, verdict `PASS`).
- [x] T011 [P] [US1] Add `test_simulation_cycle_probe_spawns_steps_and_cleans_up_items` asserting the bounded live-item invariant `spawned_total == completed_total + dropped_total + len(live_items)` and `len(live_items) <= max_live_items` after each cycle.

### Implementation for User Story 1

- [x] T012 [US1] Implement `SimulationCycleProbe` (`items_per_cycle`, `steps_per_item`, `max_live_items`, `conveyor_speed_m_s`, `time_step_s`, `cycle()`) with the spawn -> step -> complete/release -> cap sequence and counters-only persistence from `data-model.md`.
- [x] T013 [US1] Implement the result computation and verdict logic in `SimulationMemoryProfiler.profile()` and the convenience `profile_memory_growth(cycle, *, config=None, workload="cycle")`.

**Checkpoint**: The clean repeated simulation workload is provably bounded with a consistent result.

---

## Phase 4: User Story 2 - Detect an intentional unbounded leak reliably (Priority: P2)

**Goal**: An intentional leak flips the verdict to `FAIL`; the probe's leaky negative control must be detected; invalid config and tracing-state edge cases behave as documented.

**Independent Test**: Profile a retaining workload against a small threshold -> `leak_detected is True`, `verdict == "FAIL"`; `run_memory_probe()` -> `verdict_passed is True` with clean `PASS` and control `FAIL`; validation matrix raises `ValueError`; tracing state is preserved/restored.

### Tests for User Story 2

- [x] T014 [P] [US2] Add `test_intentional_leak_is_detected_and_fails_verdict` (retaining workload appended to every cycle; `net_growth_bytes > max_growth_bytes`, `leak_detected is True`, `verdict == "FAIL"`).
- [x] T015 [P] [US2] Add `test_leak_below_configured_threshold_passes` (same retaining workload with a large threshold -> `PASS`), proving the threshold is configurable and respected.
- [x] T016 [P] [US2] Add `test_configuration_and_cycle_validation_matrix` covering every `ValueError` row in `data-model.md` (`MemoryProfileConfig` fields, `SimulationMemoryProfiler` config guard, non-callable `cycle`, blank `workload`, probe argument validation).
- [x] T017 [P] [US2] Add `test_profiler_preserves_tracemalloc_state_and_restores_on_exception` (starts and stops tracing when inactive; leaves it on when already active; restores after a raising cycle).

### Implementation for User Story 2

- [x] T018 [US2] Implement `LeakyCycleProbe` (`items_per_cycle`, `payload_bytes`, `retained`, `cycle()`).
- [x] T019 [US2] Implement `run_memory_probe(...)` profiling the clean probe and the leaky control in separate tracing sessions and computing `MemoryProbeResult.verdict_passed`.
- [x] T020 [US2] Implement the full validation/error contract (`ValueError` messages, `workload` guard, tracing-state preservation on exception) from `contracts/memory_profile_api.md`.

**Checkpoint**: Leak detection and the negative control are proven, and invalid inputs fail loudly.

---

## Phase 5: User Story 3 - Deterministic JSON and Markdown evidence for Reza (Priority: P3)

**Goal**: Deterministic fixed-key-order JSON (`to_json`/`write_memory_json`), a deterministic Markdown report (`write_memory_report`) and the checked-in D28 report.

**Independent Test**: Serialise the same result twice -> byte-identical JSON and Markdown; `simulation/reports/d28_memory_profile_report.md` exists with methodology, measured values, PASS verdict and pytest counts.

### Tests for User Story 3

- [x] T021 [P] [US3] Add `test_result_json_is_deterministic_and_schema_v1` asserting `MemoryProfileResult.to_dict()` key order equals the `data-model.md` contract, `to_json()` parses and is byte-identical on repeat, and `schema_version == "1.0"`.
- [x] T022 [P] [US3] Add `test_write_memory_json_is_deterministic` (two writes byte-identical, trailing newline, compact separators, nested probe JSON round-trips).
- [x] T023 [P] [US3] Add `test_probe_result_json_is_deterministic` asserting `MemoryProbeResult.to_dict()` key order (`clean`/`leaky_control` nested), `verdict_passed` and byte-identical `to_json()`.
- [x] T024 [P] [US3] Add `test_write_memory_report_is_deterministic_and_contains_verdicts` (two renders byte-identical, sections/methodology/measured values/PASS/FAIL/pytest counts present, `json_path` row rendered, invalid inputs raise `ValueError`).
- [x] T025 [P] [US3] Add `test_run_memory_probe_reports_clean_pass_and_leaky_control_detection` asserting `clean.verdict == "PASS"`, `leaky_control.verdict == "FAIL"`, `leaky_control.leak_detected is True`, `verdict_passed is True`, and `to_dict()` is JSON-serialisable.
- [x] T026 [P] [US3] Add `test_d28_memory_profile_report_exists_with_evidence` asserting the checked-in report headings, recorded probe values, `PASS` verdict and the D28 pytest count line.

### Implementation for User Story 3

- [x] T027 [US3] Implement `write_memory_report(result, path=MEMORY_REPORT_PATH, *, json_path=None, pytest_pass_count=None, pytest_total=None)` and generate `simulation/reports/d28_memory_profile_report.md` plus `runs/memory/d28_memory_profile.json` from a real `run_memory_probe(...)` result.

**Checkpoint**: The D28 evidence can be handed to Reza.

---

## Phase 6: User Story 4 - Lightweight, additive profiling with untouched existing contracts (Priority: P4)

**Goal**: stdlib-only imports, no PyBullet/database/third-party dependency, no protected-file modification, and clean writer error handling.

**Independent Test**: Import `simulation.memory_profile` and assert only stdlib modules are pulled in; protected paths are byte-identical; writer input/path errors raise the documented exceptions.

### Tests for User Story 4

- [x] T028 [P] [US4] Add `test_memory_profile_module_uses_stdlib_only` (`tests/test_d28_memory_profile.py`) asserting `pybullet`, `sqlite3` and third-party modules are absent from the module's imports after import.
- [x] T029 [P] [US4] Add `test_invalid_writer_inputs_and_paths_raise` covering `write_memory_json`/`write_memory_report` `ValueError` rows and `OSError` for a directory destination / uncreatable parent directory.
- [x] T030 [US4] Audit the protected files (`simulation/train_obb.py`, `d13_yolo11_obb_colab.ipynb`, `simulation/paths.py`, `simulation/robot_daemon.py`, `simulation/sim_pause.py`, `tests/test_d26_security.py`, `tests/test_d27_pause.py`, `simulation/reports/d26_security_binding.md`, `simulation/reports/d27_safe_pause_report.md`) and confirm no new dependency, database, second arm or D29/D30 scope.

**Checkpoint**: The profiling module is lightweight, additive and leaves every existing contract untouched.

---

## Phase 7: Polish & Cross-Cutting Concerns

- [x] T031 [P] Run `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest tests/test_d28_memory_profile.py -q` and record the exact D28 pass count.
- [x] T032 Run `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q` and confirm the D28 tests pass and that the pre-existing baseline is unchanged: `317` tests were collected before D28 (`300` D01-D26 + `17` D27). D28 must add its new passing tests and no new failure.
- [x] T033 [P] Regenerate `simulation/reports/d28_memory_profile_report.md` and `runs/memory/d28_memory_profile.json` with the measured evidence and the exact pytest counts.
- [x] T034 Audit scope: `simulation/train_obb.py`, `d13_yolo11_obb_colab.ipynb`, `simulation/paths.py`, `simulation/robot_daemon.py`, `simulation/sim_pause.py`, `tests/test_d26_security.py`, `tests/test_d27_pause.py`, `simulation/reports/d26_security_binding.md` and `simulation/reports/d27_safe_pause_report.md` are byte-identical; no SQLite database, no second picking arm, no new dependency, no D29/D30 code and no Pylance/type diagnostics in the new module or test; no git commit/push.

---

## Dependencies & Execution Order

- **Setup (Phase 1)**: starts immediately.
- **Foundational (Phase 2)**: blocks every user story.
- **US1 (Phase 3)**: MVP; blocks the leak control of US2 and the probe/report of US3.
- **US2 (Phase 4)**: depends on US1 (needs the working profiler and clean probe).
- **US3 (Phase 5)**: depends on US1 and US2 (report renders both clean and control results).
- **US4 (Phase 6)**: depends on US1-US3 writers and the module import surface.
- **Polish (Phase 7)**: depends on all stories.

## Notes

- [P] tasks touch different files or independent test regions.
- All `D01-D27` modules stay byte-identical; D28 is additive (`simulation/memory_profile.py`, `tests/test_d28_memory_profile.py`, `simulation/reports/d28_memory_profile_report.md`, git-ignored `runs/memory/d28_memory_profile.json`).
- No existing test may be modified.
- D29 (100-item ingestion burst) and D30 (Weekly Gate 6 review / Week 6 summary) are not started by this task set.
- No `git commit` or `git push` is run; all Week 6 changes are pushed together after D30.
