# Tasks: Task D19 - Quintic Spline Planner (Jacobian-Mapped Joint-Space Trajectory Generation)

**Feature**: `specs/011-quintic-spline-planner`
**Input**: [spec.md](./spec.md), [plan.md](./plan.md), [research.md](./research.md), [data-model.md](./data-model.md), [contracts/quintic_planner_api.md](./contracts/quintic_planner_api.md)
**Tests**: Explicitly requested (TDD) - `tests/test_d19_quintic_planner.py`

## Phase 1 - Setup

- [X] T001 Create the Spec-Kit artifacts (spec, plan, research, data model, contract, checklist, quickstart) under `specs/011-quintic-spline-planner/`.
- [X] T002 Audit the D16 API (`UR5_JOINT_NAMES`, `UR5_JOINT_LIMITS`, `solve_dls_ik`, `geometric_jacobian`, `forward_kinematics`, `DLSConfig`), the D17 envelope (`WorkspaceEnvelope`, `is_target_reachable`, `ReachabilityReason`, `DEFAULT_TARGET_ROTATION_SO3`), the D18 predictor (`MovingFramePredictor`, `MovingTargetState`, `find_reachable_interception_window`), the URDF joint limits, and the 192-test pytest baseline before adding D19 code.

## Phase 2 - Foundational (blocking prerequisites)

- [X] T003 Implement the D19 constants in `simulation/quintic_planner.py`: schema version, belt contract re-exports, `UR5_JOINT_VELOCITY_LIMITS = (pi,) * 6`, `UR5_JOINT_ACCELERATION_LIMITS`, `DEFAULT_MAX_JERK_RAD_S3`, duration defaults, sample count, singular-value threshold, limit tolerance, and scaling safety (see `data-model.md` constants table).
- [X] T004 Implement input validation helpers (joint vectors, point triples, SO(3) matrices, limit tuples, bools, positive floats) that raise `ValueError` on malformed input.
- [X] T005 Implement `QuinticBoundaryConfig` with the `data-model.md` field constraints (6-element finite vectors, `duration_s > 0`, `max_duration_s >= duration_s`, ordered position limits, positive velocity/acceleration/jerk limits, start and target inside the position limits) and `to_dict()`.
- [X] T006 Implement the closed-form coefficient solver (`b3 = 10*Delta - 4U`, `b4 = -15*Delta + 7U`, `b5 = 6*Delta - 3U`) plus exact extrema helpers and the `QuinticInfeasibilityReason` enum.
- [X] T007 Implement `QuinticInfeasibilityReport` and `QuinticPlanInfeasibleError` (report attachment, message formatting, `to_dict()`).

## Phase 3 - User Story 1 (P1): Quintic trajectory with exact boundary conditions

**Goal**: `q(0) = q_start`, `qdot(0) = qddot(0) = 0`, `q(t*) = q_target`, `qddot(t*) = 0`, plus analytic derivatives.
**Independent Test**: Evaluate at both endpoints and compare analytic derivatives with central differences.

- [X] T008 [US1] Add the endpoint, constant-segment and finite-difference tests to `tests/test_d19_quintic_planner.py`.
- [X] T009 [US1] Implement `QuinticTrajectory` (coefficients, duration/scaling fields, peak fields, optional interception metadata, `position_at`/`velocity_at`/`acceleration_at`/`jerk_at`/`sample`/`to_dict`) and `solve_quintic_trajectory`.
- [X] T010 [US1] Verify the P1 tests: boundary values to `1e-9`, constant segment degeneracy, derivative agreement (`1e-4` velocity, `1e-3` acceleration/jerk).

## Phase 4 - User Story 2 (P2): Jacobian-mapped terminal velocity

**Goal**: `qdot(t*) = J_pinv(q(t*)) * [v_b, 0, 0, 0, 0, 0]^T` with `< 1e-4 m/s` / `< 1e-4 rad/s` residual.
**Independent Test**: Re-map the terminal joint velocity through `geometric_jacobian` at the nominal, low and high belt speeds.

- [X] T011 [US2] Add the Jacobian-mapping, damping-report and terminal-derivative tests to `tests/test_d19_quintic_planner.py`.
- [X] T012 [US2] Implement `jacobian_pseudoinverse` and `map_terminal_velocity` (Moore-Penrose default, damped fallback, reported damping) and wire the terminal velocity into `QuinticBoundaryConfig`.
- [X] T013 [US2] Verify the P2 tests for `v_b = 0.10 / 0.25 / 0.40 / 0.50` and for the explicit damped configuration.

## Phase 5 - User Story 3 (P3): Kinematic bounds and duration auto-scaling

**Goal**: Exact bound enforcement and structured rejection/scaling for short horizons.
**Independent Test**: Plan over short and generous horizons and inspect every peak and the report.

- [X] T014 [US3] Add the limit-enforcement, auto-scaling, infeasible-horizon, max-duration and invalid-input tests to `tests/test_d19_quintic_planner.py`.
- [X] T015 [US3] Implement exact peak validation, iterative auto-scaling, position-limit rejection and the structured report construction.
- [X] T016 [US3] Verify the P3 tests: every peak inside its limit, scaled duration feasible, `QuinticPlanInfeasibleError` with the documented report fields.

## Phase 6 - User Story 4 (P4): Interception planning and Reza viewer export

**Goal**: D17 gate + D16 refinement + D18 target + deterministic JSON viewer payload + `< 1.0 ms` planning.
**Independent Test**: Plan from a D18 window prediction, validate the export schema, repeat the plan, benchmark it.

- [X] T017 [US4] Add the `QuinticPlanner`, `TrajectorySample`, `sample_trajectory`, `export_trajectory_for_viewer`, `plan_quintic_interception`, determinism, JSON and latency tests to `tests/test_d19_quintic_planner.py`.
- [X] T018 [US4] Implement `QuinticPlanner.plan` (D17 gate, warm-started D16 refinement, D18/bare-position targets, belt-speed contract), `TrajectorySample`, `sample_trajectory`, `export_trajectory_for_viewer` and `plan_quintic_interception`; freeze `__all__`.
- [X] T019 [US4] Verify the P4 tests: D16/D17/D18 chain integration, export schema and JSON round-trip, field-identical repeats, p95 latency `< 1.0 ms`.

## Phase 7 - Polish and verification

- [X] T020 Create `simulation/reports/d19_quintic_planner_audit.md` with the model, boundary evidence, Jacobian-mapping evidence, bound/scaling evidence, viewer schema and latency.
- [X] T021 Run `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q tests\test_d19_quintic_planner.py` and confirm zero failures.
- [X] T022 Run the full `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q` suite and confirm the 192 existing tests plus the new D19 tests pass.
- [X] T023 Check the new module/tests for type errors, remove temporary files, update the spec status, and mark all D19 tasks complete.

## Dependencies

- Phase 2 (T003-T007) blocks every user story.
- US1 (T008-T010) is the MVP and blocks the US2/US3/US4 code paths.
- US2 (T011-T013) and US3 (T014-T016) can proceed in parallel after US1.
- US4 (T017-T019) depends on US1-US3; T020 depends on T019 and T022.
- T021-T023 are the final gate.

## Parallel Execution Examples

- After T010: author the Jacobian tests (T011) while the bound tests (T014) are written in a separate file section.
- T017 contract tests can be authored independently of T018 once the record fields are frozen.
- T020 report writing can start from T019 measurements while T022 runs the full regression suite.

## Implementation Strategy

1. Deliver US1 first (MVP): constants -> validation -> config -> coefficients -> trajectory.
2. Harden US2 (Jacobian mapping) and US3 (bounds/scaling) before declaring D19 complete.
3. Freeze the US4 API, then produce the audit report and full-suite evidence.
4. Do not touch D01-D18 modules, do not add databases, and do not implement D20.

