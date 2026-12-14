# Tasks: Task D16 - UR5 Numerical DLS IK Solver

**Feature**: `specs/008-ur5-numerical-dls-ik`
**Input**: [spec.md](./spec.md), [plan.md](./plan.md), [research.md](./research.md), [data-model.md](./data-model.md), [contracts/dls_ik_api.md](./contracts/dls_ik_api.md)
**Tests**: Explicitly requested (TDD) - `tests/test_d16_dls_ik.py`

## Phase 1 - Setup

- [x] T001 Create the Spec-Kit artifacts (spec, plan, research, data model, contract, checklist, quickstart) under `specs/008-ur5-numerical-dls-ik/`.
- [x] T002 Audit the existing D01-D15 modules, URDF joint limits, and current pytest baseline before adding D16 code.

## Phase 2 - Foundational (blocking prerequisites)

- [x] T003 Implement UR5 kinematic constants and joint limits in `simulation/ik_dls.py`: `UR5_LINK_LENGTHS`, `UR5_JOINT_NAMES`, `UR5_JOINT_LOWER_LIMITS`, `UR5_JOINT_UPPER_LIMITS`, `UR5_JOINT_LIMITS`, `DEFAULT_IK_SEED`, per [data-model.md](./data-model.md) `UR5_LINK_LENGTHS`, `UR5_JOINT_LIMITS`, and `DLSConfig` validation rules.
- [x] T004 Implement `forward_kinematics` and SO(3) helpers (`rotation_matrix_from_quaternion`, `rpy_to_rotation`, `rotation_error`) in `simulation/ik_dls.py`, honoring [data-model.md](./data-model.md) input-pose validation rules.
- [x] T005 Implement `geometric_jacobian` and `pose_error` in `simulation/ik_dls.py` with `[linear; angular]` row order and base-frame vectors.

## Phase 3 - User Story 1 (P1): Full 6-DoF DLS solve

**Goal**: Solve reachable position + SO(3) targets to `< 1 mm` / `< 1e-2 rad`.
**Independent test**: FK-generated pose from a known `q_goal` is recovered by `solve_dls_ik` with warm start.

- [x] T006 [US1] Add FK-vs-URDF and 6-DoF round-trip tests to `tests/test_d16_dls_ik.py`.
- [x] T007 [US1] Implement `IKSolution` and `DLSConfig` dataclasses with the field constraints in [data-model.md](./data-model.md) `IKSolution` and `DLSConfig`.
- [x] T008 [US1] Implement `solve_dls_ik` with the damped step `dq = J^T(JJ^T + lambda^2 I)^-1 e`, warm start `q_init`, and tolerance-based convergence in `simulation/ik_dls.py`.
- [x] T009 [US1] Verify the P1 tests pass, including invalid-pose `ValueError` handling.

## Phase 4 - User Story 2 (P2): Limits and singularity robustness

**Goal**: Always return finite, joint-limit-compliant configurations, including near-singular and unreachable targets.
**Independent test**: Random and pathological seeds return inside-limit finite joints and bounded steps.

- [x] T010 [US2] Add joint-limit, wrist-singularity, stretched-arm, step-bound, and unreachable-target tests to `tests/test_d16_dls_ik.py`.
- [x] T011 [US2] Implement adaptive/configurable damping, per-iteration step capping, joint clamping, and clean `success=False` best-effort termination in `simulation/ik_dls.py`.
- [x] T012 [US2] Verify the P2 tests pass and that no non-finite value can escape the solver.

## Phase 5 - User Story 3 (P3): `<= 1.0 ms` latency

**Goal**: Mean and p95 single-query latency at or below `1.0 ms`.
**Independent test**: Repeated single-query benchmark reports mean/p95 `<= 1.0 ms`.

- [x] T013 [US3] Add warm-started and cold-started latency benchmark tests to `tests/test_d16_dls_ik.py`.
- [x] T014 [US3] Optimize the FK/Jacobian/solve hot path (scalar unrolled FK, unrolled Cholesky, scalar validation, early exit) and tune default iteration/damping values in `simulation/ik_dls.py`.
- [x] T015 [US3] Verify mean and p95 latency `<= 1.0 ms` and record measured values for the audit report.

## Phase 6 - User Story 4 (P4): Reza handoff contract

**Goal**: Stable documented public API for Reza's D16 IK pytest suite.
**Independent test**: Contract test imports only documented names and validates result fields.

- [x] T016 [P] [US4] Add public-API contract tests (documented exports, quaternion/matrix equivalence, result fields, aliases, input validation) to `tests/test_d16_dls_ik.py`.
- [x] T017 [US4] Finalize exports, type annotations, and docstrings in `simulation/ik_dls.py` so they match [contracts/dls_ik_api.md](./contracts/dls_ik_api.md).
- [x] T018 [US4] Verify the P4 contract tests pass with no PyBullet dependency.

## Phase 7 - Polish and verification

- [x] T019 Create `simulation/reports/d16_dls_ik_audit.md` with kinematic constants, FK/IK accuracy results, measured latency, and handoff notes for Reza.
- [x] T020 Run `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q tests\test_d16_dls_ik.py` and confirm zero failures.
- [x] T021 Run the full `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q` suite and confirm all D01-D15 plus D16 tests pass with zero failures.
- [x] T022 Check the new module/tests for Pylance/type errors, remove temporary files, and mark all D16 tasks complete.

## Dependencies

- Phase 2 (T003-T005) blocks every user story.
- US1 (T006-T009) is the MVP and blocks US2/US3/US4 code paths.
- US2 (T010-T012) and US3 (T013-T015) can proceed in parallel after US1.
- US4 (T016-T018) can proceed after US1; T019 depends on T015.
- T020-T022 are the final gate.

## Parallel Execution Examples

- After T008: run T010 (tests) while T013 (latency tests) is authored in a separate file section.
- T016 contract tests can be authored independently of T014 optimization once the API is stable.
- T019 report writing can start from T015 measurements while T021 runs the full regression suite.

## Implementation Strategy

1. Deliver US1 first (MVP): constants -> FK -> Jacobian -> DLS round-trip.
2. Harden US2 (limits/singularities) and US3 (latency) before declaring D16 complete.
3. Freeze the US4 contract, then produce the audit report and full-suite evidence.
4. Do not touch D01-D15 modules, do not add databases, and do not implement D17-D20.
