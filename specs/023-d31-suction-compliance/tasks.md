# Tasks: Task D31 - Suction Compliance Model (Surface-Quality Telemetry & Slip Logic)

**Input**: Design documents from `/specs/023-d31-suction-compliance/`

**Prerequisites**: `plan.md`, `spec.md`, `research.md`, `data-model.md`, `contracts/suction_compliance_api.md`, `quickstart.md`

**Tests**: REQUIRED. The roadmap mandates `pytest` for D31; test tasks precede implementation for every user story.

**Organization**: Tasks are grouped by user story (US1-US3) so the probabilistic surface-quality gate, the slip logic and the deterministic telemetry/evidence artifacts are independently verifiable.

**Status**: Implemented - all T001-T040 completed; `tests/test_d31_suction_compliance.py` holds the D31 suite, `simulation/reports/d31_suction_compliance_report.md` and the git-ignored `runs/suction/d31_suction_compliance.json` are generated from a real `run_compliance_probe()` result.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files or independent test regions)
- **[Story]**: US1, US2, US3
- Exact file paths are included in every task.

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Add the D31 module, the test scaffolds and the artifact paths without touching any D01-D30 file.

- [x] T001 Complete `specs/023-d31-suction-compliance/spec.md` (the first session stopped after User Story 1's acceptance scenarios): append User Stories 2-3, Edge Cases, Functional Requirements FR-001..FR-017, Key Entities, Success Criteria SC-001..SC-006, Assumptions, Out of Scope and Dependencies.
- [x] T002 [P] Create `simulation/suction_compliance.py` skeleton: module docstring, `from __future__ import annotations`, standard-library imports (`dataclasses`, `hashlib`, `json`, `math`, `pathlib`, `random`, `typing`), the read-only import `from simulation.sim_gripper import GripperConfig, SurfaceQualityInput, SuctionGripper`, the D31 constants (`D31_COMPLIANCE_SCHEMA_VERSION`, the ten `GATE_REASON_*` constants, the five `EVENT_*` constants, `COMPLIANCE_EVENTS`, `RECORD_FIELD_ORDER`, `SUCTION_COMPLIANCE_JSON_PATH`, `SUCTION_COMPLIANCE_REPORT_PATH`, `DEFAULT_PROBE_SEED`, `PERFECT_SEAL_STEPS`, `DEFAULT_SLIP_DT_S`, `COMPLIANCE_VERDICT_PASS`, `COMPLIANCE_VERDICT_FAIL`) and `__all__`.
- [x] T003 [P] Create `tests/test_d31_suction_compliance.py` scaffolding: the `physics_client` `bullet.DIRECT` fixture (mirroring `tests/test_d08_gripper.py`), a deterministic in-process anchor backend, a failing anchor backend and the record/payload key-order constants.
- [x] T004 [P] Confirm the module imports no `pybullet` directly, opens no database, adds no third-party dependency, and that the protected files (`simulation/sim_gripper.py`, `simulation/train_obb.py`, `d13_yolo11_obb_colab.ipynb`, `simulation/paths.py`, `simulation/robot_daemon.py`, `simulation/reports/d26_security_binding.md` .. `d29_burst_report.md`) stay unmodified.

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Validated configuration, the assessment entity, the telemetry record and the digest/summary helpers - used by every user story.

**CRITICAL**: US1-US3 depend on this phase.

- [x] T005 Implement `ComplianceConfig` (`gripper: GripperConfig = field(default_factory=GripperConfig)`) with the `ValueError` type guard from `data-model.md` section 3.
- [x] T006 Implement `SurfaceAssessment` (frozen dataclass with `C_flat`, `C_tilt_rad`, `C_tilt`, `attachment_probability`, `passes_hard_gate`, `gate_reason` and `to_dict()` in that key order).
- [x] T007 Implement `ComplianceTelemetryRecord` with all 18 fields of `RECORD_FIELD_ORDER` and a `to_dict()` that emits exactly that key order.
- [x] T008 Implement `AttachResult`, `SlipEvent`, `ComplianceSummary` (`to_dict()`), `CompliancePayload` (`to_dict()`, `to_json()`) and the module-level `telemetry_digest(records)` (SHA-256 of the compact JSON of the record list) and `summarize_records(records)`.
- [x] T009 Implement the private input validators (`_require_quality`, `_require_object_id`, `_require_sim_time`, `_require_dt`, `_require_seed`) producing the `TypeError`/`ValueError` matrix of `contracts/suction_compliance_api.md` section 6.

**Checkpoint**: Config, assessment, record, summary, payload and validators are ready; all three stories can be built.

## Phase 3: User Story 1 - A grasp is accepted or rejected by surface quality before any constraint is created (Priority: P1) MVP

**Goal**: `SuctionComplianceModel` assesses `(C_flat, C_tilt_rad)` with named hard-gate reasons, the D08 probability identity and one seeded uniform seal sample, then anchors through the injected D08 `SuctionGripper.try_attach(object_id, 1.0, 0.0)`.

**Independent Test**: Perfect surface -> `attachment_probability == 1.0`, `gate_reason == "ACCEPTED"`, attaches and anchors; `C_flat = 0.60` -> `FLATNESS_BELOW_MIN`; `C_tilt_rad = 0.5236` -> `TILT_ABOVE_MAX`; a rejected sample -> `SEAL_SAMPLE_FAILED`; a failing backend -> `ANCHOR_FAILED`; the live `bullet.DIRECT` constraint count moves 0 -> 1.

### Tests for User Story 1

- [x] T010 [P] [US1] Add `test_assess_accepts_perfect_surface_with_unit_probability` and `test_assess_reports_clipped_tilt_cost` (`tests/test_d31_suction_compliance.py`).
- [x] T011 [P] [US1] Add the boundary/rejection matrix tests (`C_flat == 0.60`, `C_flat == 0.55`, `C_tilt_rad == 0.5236`, `C_tilt_rad == 0.70`, `C_tilt == 1.0` clipping, `passes_hard_gate is False`, `attachment_probability == 0.0`).
- [x] T012 [P] [US1] Add `test_attachment_probability_matches_d08_static_formula` over a `10x10` grid and three configurations, and `test_attachment_probability_is_monotonic_in_flatness_and_tilt`.
- [x] T013 [P] [US1] Add `test_seal_sample_failure_records_sample_and_probability`, `test_anchor_failure_is_reported`, `test_backend_exception_is_reported_as_anchor_failure` and `test_backend_without_constraint_id_records_none`.
- [x] T014 [P] [US1] Add the live PyBullet tests `test_model_anchors_real_d08_constraint_in_direct_client` and `test_model_release_removes_the_pybullet_constraint` (`getNumConstraints()` 1 -> 0).

### Implementation for User Story 1

- [x] T015 [US1] Implement `SuctionComplianceModel.__init__` (backend protocol validation, config/backend `GripperConfig` consistency check, seeded RNG, empty telemetry) plus `is_attached`, `held_object_id`, `telemetry` and the private `_new_record` helper.
- [x] T016 [US1] Implement `assess(quality)` (D08 hard gate, `C_tilt` clipping, D08 probability identity, named reasons, no RNG draw).
- [x] T017 [US1] Implement `attempt_attach(object_id, quality, *, sim_time_s=0.0)` with the documented ordering (duplicate-attach guard, hard gate, one seal sample, single probability-1.0 backend call, `ANCHOR_FAILED` handling, hold state).
- [x] T018 [US1] Implement the private `_call_anchor` (backend exception boundary) and `_constraint_id_of` helpers.

**Checkpoint**: The gate and the anchoring path work end to end, including the live PyBullet constraint.

## Phase 4: User Story 2 - A held item slips only when the probabilistic slip hazard fires, and the anchor is then removed (Priority: P1)

**Goal**: `step(dt)` applies the timestep-normalised hazard `1 - exp(-slip_hazard_per_s * (1 - p) * dt)` with one seeded sample, removes the PyBullet constraint through the backend on a slip, never slips at zero hazard and detects an externally lost anchor.

**Independent Test**: Perfect seal -> 200 steps without a slip; degraded seal -> the slip occurs on the step predicted by the pre-computed probability sequence, the backend `release()` is called once and exactly one `SLIP` record exists; detached `step` draws nothing; an external `release()` is reported as `ANCHOR_LOST`.

### Tests for User Story 2

- [x] T019 [P] [US2] Add `test_perfect_seal_never_slips_over_many_steps` (200 steps, zero `SLIP` records, still attached).
- [x] T020 [P] [US2] Add `test_degraded_seal_slips_on_predicted_step` (replays the seeded sample stream to predict the slip step, then asserts the model slipped on exactly that step and the record's `slip_probability` equals `-expm1(-hazard * dt)`).
- [x] T021 [P] [US2] Add `test_slip_removes_constraint_and_clears_attachment`, `test_zero_hazard_config_never_slips` and `test_tiny_timestep_never_slips` edge-case tests.
- [x] T022 [P] [US2] Add `test_step_when_detached_returns_none_without_consuming_rng` and the `dt` validation matrix (`0.0`, `-0.1`, `nan`, `inf` -> `ValueError` while attached; a non-numeric `dt` -> `TypeError`).
- [x] T023 [P] [US2] Add `test_external_release_is_detected_as_anchor_lost` (backend released outside the model -> `ANCHOR_LOST` record, `is_attached is False`, hold cleared, no second record).
- [x] T024 [P] [US2] Add the live PyBullet slip test `test_slip_on_real_d08_gripper_removes_pybullet_constraint` (`getNumConstraints()` 1 -> 0 after the slip).

### Implementation for User Story 2

- [x] T025 [US2] Implement `step(dt, *, sim_time_s=0.0)` with the detached early return, anchor-loss reconciliation, `dt` validation, hazard/`-expm1` sampling, backend release and `SlipEvent` construction.
- [x] T026 [US2] Implement `release(*, sim_time_s=0.0)` (idempotent no-op when detached, backend release + `RELEASE` record when holding) and the private `_release_backend` exception boundary.
- [x] T027 [US2] Implement the private `_append_anchor_lost_record` used by both `step` and `attempt_attach`.

**Checkpoint**: Slip logic, constraint removal and anchor-loss detection are complete and deterministic.

## Phase 5: User Story 3 - Surface-quality telemetry is deterministic and handoff-ready for Reza's D31 DB log (Priority: P2)

**Goal**: One fixed-key, schema `1.0` record per event, a deterministic summary and a `telemetry_sha256` digest over a compact JSON payload.

**Independent Test**: Replay the same seeded script twice -> byte-identical `to_json()` and identical `telemetry_sha256`; a different seed changes the digest but not the gate reasons; the summary counts agree with the records; the record key order equals `RECORD_FIELD_ORDER`; rejected calls append nothing.

### Tests for User Story 3

- [x] T028 [P] [US3] Add `test_record_surface_quality_appends_assess_record` and `test_attempt_telemetry_record_key_order_and_sequence` (`RECORD_FIELD_ORDER`, monotonic `sequence` starting at `1`).
- [x] T029 [P] [US3] Add `test_summary_counts_match_records` (attempts, anchored, the four rejection reasons, slips, releases, anchor loss).
- [x] T030 [P] [US3] Add `test_payload_is_byte_identical_for_same_seed` and `test_seed_changes_digest_but_not_gate_reasons`, plus `test_payload_json_is_compact_with_schema_version`.
- [x] T031 [P] [US3] Add `test_rejected_calls_append_no_telemetry` (invalid `quality`/`object_id`/`sim_time_s`, duplicate attach) and `test_release_is_idempotent_and_records_once`.
- [x] T032 [P] [US3] Add `test_probe_verdict_and_criteria_are_pass` and `test_probe_is_deterministic_across_runs`.

### Implementation for User Story 3

- [x] T033 [US3] Implement `record_surface_quality`, the `ASSESS`/`RELEASE`/`ANCHOR_LOST` record construction and `telemetry_digest`/`payload()` wiring on the model.
- [x] T034 [US3] Implement `ComplianceSummary` accumulation in `summarize_records` with the fixed `to_dict()` key order and the four rejection buckets.

**Checkpoint**: The telemetry stream, summary and digest are deterministic, schema `1.0` and handoff-ready.

## Phase 6: Probe, Evidence & Regression (Polish)

**Goal**: The deterministic compliance probe, the two artifact writers, the tracked report and the protected-file regression run.

- [x] T035 Implement the private `_ProbeAnchorBackend` (deterministic in-process stand-in for the anchor protocol) and `_probe_run(seed)` (ASSESS + perfect + flatness boundary/below + tilt boundary/beyond + marginal + degraded-with-slip matrix, `PERFECT_SEAL_STEPS` and `DEFAULT_SLIP_DT_S`).
- [x] T036 Implement `run_compliance_probe(seed=...)` with the eleven `ProbeCriterion` checks of `contracts/suction_compliance_api.md` section 5 and the `PASS`/`FAIL` verdict.
- [x] T037 Implement `write_compliance_json` (repository-root guard, directory creation, compact bytes) and `write_compliance_report` (deterministic Markdown with the documented sections and optional pytest counts).
- [x] T038 [P] Add `test_write_compliance_json_and_report_are_deterministic`, `test_writers_reject_paths_outside_the_repository` and `test_report_contains_schema_and_verdict`.
- [x] T039 [P] Generate `simulation/reports/d31_suction_compliance_report.md` and the git-ignored `runs/suction/d31_suction_compliance.json` from a real `run_compliance_probe()` result, and record the exact pytest count.
- [x] T040 [P] Run `python -m pytest tests/test_d31_suction_compliance.py -q` and the full-suite regression check; confirm no protected file changed and no `git commit`/`git push` was run.

**Checkpoint**: D31 is complete: model, tests, probe and evidence artifacts all verified.

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: no dependencies - can start immediately (T002-T004 are parallel).
- **Foundational (Phase 2)**: depends on Phase 1 - BLOCKS all user stories.
- **US1 (Phase 3)**: depends on Phase 2; T010-T014 (tests) precede T015-T018 (implementation).
- **US2 (Phase 4)**: depends on US1 (`attempt_attach` produces the hold state that `step` consumes).
- **US3 (Phase 5)**: depends on Phase 2 and shares the record construction with US1/US2; its determinism tests require both attach and slip paths.
- **Polish (Phase 6)**: depends on US1-US3.

### Within Each User Story

- Tests are written first and fail before the implementation lands.
- Dataclasses and validators precede the model methods.
- Core implementation precedes the probe and artifact writers.

### Parallel Opportunities

- T002/T003/T004 (module skeleton, test scaffolding, protected-file audit) are independent.
- T010-T014, T019-T024, T028-T032 and T038-T040 are test-only and can be written in parallel per story.
- The probe (T035/T036) and the report/JSON writers (T037) are independent of each other.

### Implementation Strategy

1. Finish `spec.md`/`plan.md`/`tasks.md` (T001) so the lifecycle artifacts exist before code.
2. Build Phase 2 (config, assessment, record, summary, payload, validators).
3. Deliver US1 (gate + anchoring) -> verify with the live PyBullet test.
4. Deliver US2 (slip + anchor loss) -> verify the deterministic slip step.
5. Deliver US3 (telemetry + digest) -> verify byte-identical payloads.
6. Finish the probe and writers, generate the report/JSON, run `pytest` once and record the count.

## Notes

- `[P]` tasks touch different files or non-overlapping test functions.
- No task modifies `simulation/sim_gripper.py`, `simulation/paths.py`, `simulation/robot_daemon.py`, `simulation/train_obb.py`, `d13_yolo11_obb_colab.ipynb` or any D26-D30 artifact.
- No task creates `simulation/reports/week_07_summary.md` or any D32-D35 artifact; no `git commit`/`git push` is performed.

