# Tasks: Task D18 - Moving-Frame Kinematics (Dynamic Target Tracking `X_B(t)`)

**Feature**: `specs/010-moving-frame-kinematics`
**Input**: [spec.md](./spec.md), [plan.md](./plan.md), [research.md](./research.md), [data-model.md](./data-model.md), [contracts/moving_frame_api.md](./contracts/moving_frame_api.md)
**Tests**: Explicitly requested (TDD) - `tests/test_d18_moving_frame.py`

## Phase 1 - Setup

- [X] T001 Create the Spec-Kit artifacts (spec, plan, research, data model, contract, checklist, quickstart) under `specs/010-moving-frame-kinematics/`.
- [X] T002 Audit the D17 envelope API (`WorkspaceEnvelope`, `WORKCELL_OBSTACLES`, `is_target_reachable`, `ReachabilityReason`), the belt geometry (`world.py`, `config.py`, `conveyor.urdf`), and the 162-test pytest baseline before adding D18 code.

## Phase 2 - Foundational (blocking prerequisites)

- [X] T003 Implement the D18 constants in `simulation/moving_frame.py`: belt-speed contract (`NOMINAL_BELT_SPEED_MPS`, `MIN_BELT_SPEED_MPS`, `MAX_BELT_SPEED_MPS`, `BELT_VELOCITY_TOLERANCE_FRACTION`), transport axis, belt entry/discharge bounds, latency/horizon defaults, tracking tolerance, window inset.
- [X] T004 Implement input validation helpers (finite scalars, point triples, SO(3) matrices/quaternions) with `ValueError` on every malformed input.
- [X] T005 Implement `BeltVelocitySample` and `BeltVelocityProfile` with `CONSTANT`/`SAMPLED`/`SINUSOIDAL` kinds, exact displacement integration, monotone time inversion, and the deterministic seeded `jittered(...)` generator.
- [X] T006 Implement `MovingTargetState` (world/`{R1}` pose, `v_EE` twist, displacement, on-belt flag, `to_dict()`).

## Phase 3 - User Story 1 (P1): Exact `X_B(t)` prediction

**Goal**: `X_B(t) = X_0 + v_b (t − t_0)` exactly, in world and `{R1}`, with the full 6-DoF pose and twist.
**Independent test**: Predict the nominal/low/high speeds over several horizons and compare with the closed form.

- [X] T007 [US1] Add the constant-speed and frame-mapping tests to `tests/test_d18_moving_frame.py`.
- [X] T008 [US1] Implement `MovingFramePredictor` (capture pose/time, profile, envelope, defaults) and `predict()`/`predict_target_pose()`.
- [X] T009 [US1] Verify the P1 tests: `1e-12 m` agreement, unchanged `y`/`z` and SO(3), `v_EE` twist, base-frame mapping, repeated and consecutive predictions.

## Phase 4 - User Story 2 (P2): Bounded jitter tracking

**Goal**: Exact integration of sampled/sinusoidal jitter and a nominal-vs-compensated error report against the `±2%` contract.
**Independent test**: Compare integrated displacement with an independent numerical reference and compare nominal vs compensated errors.

- [X] T010 [US2] Add sinusoidal/sampled/jitter-report tests to `tests/test_d18_moving_frame.py`.
- [X] T011 [US2] Implement `evaluate_jitter_tracking_error` and `JitterTrackingReport` (nominal vs compensated errors, speed statistics, tolerance flags, improvement ratio).
- [X] T012 [US2] Verify the P2 tests: ±2% bounds, `1e-9 m` agreement with the reference integral, compensated error inside `5 mm`, out-of-contract jitter flagged.

## Phase 5 - User Story 3 (P3): Reachable interception window

**Goal**: Exact feasible `x` interval from the D17 envelope, clamped by `x <= 0.90 m`, converted to times with reason codes.
**Independent test**: Compare window boundaries with dense D17 sampling and check every diagnostic sample agrees with `is_target_reachable`.

- [X] T013 [US3] Add envelope-entry, discharge-clamp, off-belt-lane, too-early, already-discharged, IK-verified, and D17-agreement tests to `tests/test_d18_moving_frame.py`.
- [X] T014 [US3] Implement `InterceptionWindow`, `InterceptionWindowSample`, `InterceptionWindowReason`, `WindowBoundary`, the `x`-interval solver, time inversion, and `find_reachable_interception_window`.
- [X] T015 [US3] Verify the P3 tests: entry/exit times within `1e-6 s` of the analytic values, all diagnostic samples matching D17, reason codes for each failure mode.

## Phase 6 - User Story 4 (P4): Handoff contract, determinism, latency

**Goal**: Stable documented API, deterministic records, `< 0.5 ms` predictions and window queries.
**Independent test**: Contract `__all__` test, determinism/JSON tests, and latency benchmarks.

- [X] T016 [P] [US4] Add contract, determinism, JSON round-trip, invalid-input, and latency tests to `tests/test_d18_moving_frame.py`.
- [X] T017 [US4] Freeze `__all__`, add `to_dict()` to every record, and prove repeated queries are field-identical.
- [X] T018 [US4] Tune the hot path (closed-form constant inversion, precomputed cumulative displacement, single interval solve) until both `0.5 ms` budgets pass.

## Phase 7 - Polish and verification

- [X] T019 Create `simulation/reports/d18_moving_frame_audit.md` with the model, reason codes, measured windows, jitter evidence, and latency.
- [X] T020 Run `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q tests\test_d18_moving_frame.py` and confirm zero failures.
- [X] T021 Run the full `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q` suite and confirm the 162 existing tests plus the new D18 tests pass.
- [X] T022 Check the new module/tests for type errors, remove temporary files, and mark all D18 tasks complete.

## Dependencies

- Phase 2 (T003-T006) blocks every user story.
- US1 (T007-T009) is the MVP and blocks the US2/US3/US4 code paths.
- US2 (T010-T012) and US3 (T013-T015) can proceed in parallel after US1.
- US4 (T016-T018) can proceed after US1; T019 depends on T015 and T018.
- T020-T022 are the final gate.

## Parallel Execution Examples

- After T009: author the jitter tests (T010) while the window tests (T013) are written in a separate file section.
- T016 contract tests can be authored independently of T018 once the API is stable.
- T019 report writing can start from T018 measurements while T021 runs the full regression suite.

## Implementation Strategy

1. Deliver US1 first (MVP): constants -> validation -> profile -> state -> prediction.
2. Harden US2 (jitter integration + report) and US3 (window + D17 agreement) before declaring D18 complete.
3. Freeze the US4 contract, then produce the audit report and full-suite evidence.
4. Do not touch D01-D17 modules, do not add databases, and do not implement D19/D20.

