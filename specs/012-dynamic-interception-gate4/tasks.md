# Tasks: Task D20 - Dynamic Interception & Final OBB Evaluation (Gate 4)

**Feature**: `specs/012-dynamic-interception-gate4`
**Input**: [spec.md](./spec.md), [plan.md](./plan.md), [research.md](./research.md), [data-model.md](./data-model.md), [contracts/dynamic_interception_api.md](./contracts/dynamic_interception_api.md)
**Tests**: Explicitly requested (TDD) - `tests/test_d20_dynamic_interception.py`

## Phase 1 - Setup

- [X] T001 Create the Spec-Kit artifacts (spec, plan, research, data model, contract, checklist, quickstart) under `specs/012-dynamic-interception-gate4/`.
- [X] T002 Audit the D18 predictor/window API, the D17 envelope, the D16 IK/FK API, the D19 planner API, the world/conveyor API, the D08 gripper, the D14 inference engine and the 214-test pytest baseline before adding D20 code.

## Phase 2 - Foundational

- [X] T003 Implement D20 constants (schema, physics rate, contact tolerance, discharge bound, pad geometry, lift/settle, evaluation thresholds) in `simulation/dynamic_interception.py` and `simulation/eval_obb_final.py`.
- [X] T004 Implement input validation helpers for config, belt speeds, jitter, capture poses, bins, telemetry paths and OBB boxes.
- [X] T005 Implement `InterceptionPhase`, `InterceptionRejectionReason`, `InterceptionConfig` with `to_dict()`.

## Phase 3 - US1: Headless dynamic interception

**Goal**: Plan and execute the D18 -> D17 -> D16 -> D19 chain against a moving box, touch it, grasp it and deposit it.
**Independent Test**: Nominal trial asserts contact distance, contact points, grasp, deposit and non-zero belt command.

- [X] T006 [US1] Implement `make_predictor`, `build_grasp_target`, `plan_dynamic_interception` and `InterceptionPlan`.
- [X] T007 [US1] Implement `DynamicInterceptionController.plan` with the D18 window, D17 gate, D16/D19 plan and structured rejections.
- [X] T008 [US1] Implement `DynamicInterceptionController.run`: headless workcell, suction pad body, 240 Hz loop, belt traction at the D18 profile, joint tracking, contact latch, suction attach, lift, transfer, deposit, JSONL telemetry.
- [X] T009 [US1] Verify the nominal and jitter trials end to end.

## Phase 4 - US2: Rejection and logging

**Goal**: Structured, logged rejection of unreachable, late-horizon and residue targets with zero arm motion.
**Independent Test**: Plan-only calls assert the reason codes and that no arm command or simulation step occurs.

- [X] T010 [US2] Implement discharge/envelope/residue/horizon/IK/infeasible rejections with detailed records.
- [X] T011 [US2] Implement rejection JSONL logging and verify zero arm commands.

## Phase 5 - US3: Final OBB evaluation

**Goal**: Rotated-IoU OBB harness, class-wise AP, overall `mAP@0.5`, real-weights path, deterministic fallback, gate logic.
**Independent Test**: Perfect predictions give `mAP = 1.0`; wrong/duplicate predictions reduce AP; gate passes only with real provenance; real weights run completes.

- [X] T012 [US3] Implement `ObbBox`, `rotated_iou`, `evaluate_obb_samples`/`evaluate_obb_predictions` and `ObbEvaluationReport`.
- [X] T013 [US3] Implement `load_obb_label_file`, `run_real_evaluation` (Ultralytics, CPU) and `build_deterministic_evaluation`.
- [X] T014 [US3] Implement `verify_gate` and `run_final_evaluation`; run the real evaluation on the `val` split.

## Phase 6 - US4: Gate 4 artifacts

**Goal**: Deterministic Gate 4 and weekly summary reports ready for Reza.
**Independent Test**: Writers produce complete, byte-identical Markdown into a temporary directory.

- [X] T015 [US4] Implement `write_gate4_report` and `write_week4_summary` with the mandatory sections, the gate decision, the measured `mAP@0.5`, provenance, touch evidence and the pytest count.
- [X] T016 [US4] Generate `simulation/reports/d20_gate4_report.md` and `simulation/reports/week_04_summary.md` from the real-run evidence (real weights, full `val` split, measured `mAP@0.5` and the honest gate decision).
- [X] T017 [US4] Verify the artifact writers and the generated reports.

## Phase 7 - Polish and verification

- [X] T018 Run `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q tests\test_d20_dynamic_interception.py` and confirm zero failures.
- [X] T019 Run the full `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q` suite and confirm the 214 D01-D19 tests plus the 21 D20 tests pass (235 passed, 0 failed).
- [X] T020 Confirm no SQLite files, no D01-D19 modifications, and no Pylance/type errors in the new modules and tests.
- [X] T021 Update the spec status and mark all D20 tasks complete.

## Dependencies

- Phase 2 blocks every user story.
- US1 (T006-T009) is the Gate 4 core and blocks the execution evidence in US4.
- US2 (T010-T011) depends on the plan records from US1.
- US3 (T012-T014) is independent of US1/US2 and can proceed in parallel.
- US4 (T015-T017) depends on US1 and US3 measurements.
- T018-T021 are the final gate.

## Implementation Strategy

1. Deliver US1 first (interception planning + execution).
2. Harden US2 rejections before the full regression run.
3. Deliver US3 metrics and run the real-weights evaluation.
4. Freeze the API, generate the Gate 4 artifacts, then run the full suite.
5. Modify no D01-D19 module, add no database, and do not start Week 5.
