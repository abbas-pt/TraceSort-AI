# Tasks: Task D17 - Workspace Envelope (`R = 0.85 m` Reachability Filter)

**Feature**: `specs/009-workspace-envelope-r085`
**Input**: [spec.md](./spec.md), [plan.md](./plan.md), [research.md](./research.md), [data-model.md](./data-model.md), [contracts/workspace_reachability_api.md](./contracts/workspace_reachability_api.md)
**Tests**: Explicitly requested (TDD) - `tests/test_d17_workspace.py`

## Phase 1 - Setup

- [x] T001 Create the Spec-Kit artifacts (spec, plan, research, data model, contract, checklist, quickstart) under `specs/009-workspace-envelope-r085/`.
- [x] T002 Audit the existing D01-D16 modules, workcell geometry (`world.py`, `config.py`, `conveyor.urdf`), and the 153-test pytest baseline before adding D17 code.

## Phase 2 - Foundational (blocking prerequisites)

- [x] T003 Implement the envelope constants in `simulation/workspace.py`: `OPERATIONAL_REACH_RADIUS_M`, `RAW_LINK_REACH_SUM_M`, `INNER_DEAD_ZONE_RADIUS_M`, `UR5_BASE_WORLD_POSITION_M`, belt/bin/gantry geometry, `MIN_TARGET_HEIGHT_M`, `DEFAULT_TARGET_ROTATION_SO3`, per [data-model.md](./data-model.md) constants table.
- [x] T004 Implement `ReachabilityReason` (string enum) and `BoxObstacle` with inclusive, clearance-inflated AABB containment and validation per [data-model.md](./data-model.md).
- [x] T005 Build `WORKCELL_OBSTACLES` (conveyor belt solid, sorting-bin floors/walls, gantry posts/head, residue discharge keep-out), `REACHABILITY_DLS_CONFIG`, and `REACHABILITY_IK_SEED`.
- [x] T006 Implement `WorkspaceEnvelope` (frame conversions, `radial_distance_m`, `static_rejection`) with the fixed stage order from [plan.md](./plan.md).

## Phase 3 - User Story 1 (P1): `R = 0.85 m` envelope + inner dead zone

**Goal**: Accept `r <= 0.85 m`, reject `r > 0.85 m` and `r < 0.12 m` with reason codes.
**Independent test**: Boundary/inside/outside probes report the documented verdicts and `radial_distance_m`.

- [x] T007 [US1] Add exact-boundary, just-inside, just-outside, and dead-zone tests to `tests/test_d17_workspace.py`.
- [x] T008 [US1] Implement `ReachabilityResult` with the required `reachable` / `reason_code` / `radial_distance_m` / `ik_verified` fields plus IK metadata and `to_dict()`.
- [x] T009 [US1] Implement `is_target_reachable` end-to-end (validation -> obstacles -> radial envelope -> dead zone -> belt clearance -> IK) and verify the P1 tests pass.

## Phase 4 - User Story 2 (P2): Workcell obstacle and belt-plane clearance

**Goal**: Reject floor, belt solid, belt-plane clearance, gantry, bin wall/floor, and `Bin 0` keep-out with explicit codes.
**Independent test**: One probe per obstacle volume returns its documented reason code.

- [x] T010 [US2] Add obstacle, belt-plane, gantry, bin-wall, and residue-keep-out tests to `tests/test_d17_workspace.py`.
- [x] T011 [US2] Implement the obstacle stage and the `belt_thickness + 0.02 m` clearance stage in `simulation/workspace.py`.
- [x] T012 [US2] Verify the P2 tests pass and that no accepted operational target overlaps a keep-out volume.

## Phase 5 - User Story 3 (P3): Operational targets and IK feasibility

**Goal**: All four bin centres and the active pick region are reachable; infeasible in-envelope targets are rejected.
**Independent test**: Bin centres and pick-grid samples return `REACHABLE` with `ik_verified=True`; `(1.05, -0.37, 0.95)` returns `IK_NOT_CONVERGED`.

- [x] T013 [US3] Add bin-centre, pick-region, and IK-infeasible tests plus the PyBullet `tool0` FK cross-check to `tests/test_d17_workspace.py`.
- [x] T014 [US3] Implement the joint-limit + DLS IK stage (`solve_dls_ik`, `UR5_JOINT_LIMITS`, `REACHABILITY_IK_SEED`) and the `sorting_bin_center_world`, `sorting_bin_centers_world`, `residue_bin_center_world`, `belt_pick_zone_targets` helpers.
- [x] T015 [US3] Verify the P3 tests pass, including FK residuals `< 1 mm` / `< 1e-2 rad`, `ik_iterations <= 20`, and in-limit joints.

## Phase 6 - User Story 4 (P4): Reza handoff contract, determinism, latency

**Goal**: Stable documented API, deterministic batch filtering, `< 1 ms` geometry / `< 2 ms` full-IK clean-slice latency.
**Independent test**: Contract test imports only documented names; batch filter preserves order and repeats identically; benchmarks meet the latency budgets.

- [x] T016 [P] [US4] Add `__all__`/contract, determinism, ordering, invalid-input, and latency tests to `tests/test_d17_workspace.py`.
- [x] T017 [US4] Implement `TargetCandidate` and `filter_reachable_targets` with ordering-preserving, short-circuiting batch semantics (candidates, pairs, or bare positions).
- [x] T018 [US4] Tune the hot path (scalar validation, cached `DLSConfig`, tuned probe seed, obstacle short-circuit) until both latency budgets pass.

## Phase 7 - Polish and verification

- [x] T019 Create `simulation/reports/d17_workspace_audit.md` with the constant table, reason codes, reachability matrix, IK evidence, and measured latency.
- [x] T020 Run `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q tests\test_d17_workspace.py` and confirm zero failures (9 passed).
- [x] T021 Run the full `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q` suite: 162 passed (153 existing + 9 D17), zero failures.
- [x] T022 Check the new module/tests for type errors, remove temporary files, and mark all D17 tasks complete.

## Dependencies

- Phase 2 (T003-T006) blocks every user story.
- US1 (T007-T009) is the MVP and blocks the US2/US3/US4 code paths.
- US2 (T010-T012) and US3 (T013-T015) can proceed in parallel after US1.
- US4 (T016-T018) can proceed after US1; T019 depends on T015 and T018.
- T020-T022 are the final gate.

## Parallel Execution Examples

- After T009: author T010 (obstacle tests) while T013 (bin/pick tests) is written in a separate file section.
- T016 contract tests can be authored independently of T018 once the API is stable.
- T019 report writing can start from T018 measurements while T021 runs the full regression suite.

## Implementation Strategy

1. Deliver US1 first (MVP): constants -> reasons -> result record -> radial/dead-zone verdict.
2. Harden US2 (obstacles/clearance) and US3 (operational targets + IK gate) before declaring D17 complete.
3. Freeze the US4 contract, then produce the audit report and full-suite evidence.
4. Do not touch D01-D16 modules, do not add databases, and do not implement D18-D20.

