---
description: "Implementation tasks for the D08 suction gripper model"
---

# Tasks: Suction Gripper Model (D08)

**Input**: Design documents from `/specs/001-suction-gripper-model/`

**Prerequisites**: `plan.md`, `spec.md`, `research.md`, and `data-model.md`. No external `contracts/` directory applies; the gripper API is internal to the simulation package.

**Tests**: Explicitly requested. Add tests before the corresponding implementation and run them using the constitution-compliant HDD environment.

**Organization**: Tasks are grouped by the three prioritized user stories in `spec.md`.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Use only when a task can run in parallel on different files without dependency conflicts.
- **[Story]**: Required for user-story tasks; maps to `US1`, `US2`, or `US3` in `spec.md`.
- Every task includes the affected file or environment path.

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Establish a test environment that follows the project storage rules.

- [X] T001 Provision or verify Python 3.10, PyBullet 3.2.7, and pytest in `D:\TraceSort-Data\.venv`; keep the virtual environment on the HDD and do not use `C:\Users\hp\Desktop\TraceSortAI\tracesortai` for D08 validation.

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Add the shared PyBullet test fixture and the D08 configuration/state types used by all stories.

**⚠️ CRITICAL**: Complete this phase before starting any user-story implementation.

- [X] T002 Add a PyBullet DIRECT client fixture and initial configuration/quality validation tests in `tests/test_d08_gripper.py`; ensure clients disconnect during fixture cleanup.
- [X] T003 Implement validated gripper configuration, quality input, and attachment-state types in `simulation/sim_gripper.py`, with a seedable random source. Follow the field definitions and constraints in `specs/001-suction-gripper-model/data-model.md`: `GripperConfig.min_flatness`, `GripperConfig.max_tilt_rad`, `GripperConfig.slip_hazard_per_s`; `SurfaceQualityInput.C_flat`, `SurfaceQualityInput.C_tilt_rad`; `AttachmentState.object_id`, `AttachmentState.constraint_id`, `AttachmentState.C_flat`, `AttachmentState.C_tilt_rad`, `AttachmentState.attachment_probability`, and `AttachmentState.state`.

**Checkpoint**: The test fixture runs in PyBullet DIRECT and all shared D08 values have validated, documented representations.

---

## Phase 3: User Story 1 - Hold a Suitable Item (Priority: P1) 🎯 MVP

**Goal**: Attach a suitable object to the UR5 tool through a dynamic PyBullet constraint while preserving its grasp-time relative transform.

**Independent Test**: In PyBullet DIRECT, attach an object with flat, low-tilt quality, move the tool, and verify that the object follows through the constraint without a pose reset; confirm `create_workcell` still accepts its existing arguments.

### Tests for User Story 1

> Write these tests first and confirm they fail before implementing the behavior.

- [X] T004 [US1] Add PyBullet physics and workcell compatibility tests in `tests/test_d08_gripper.py` for successful attachment on a flat, low-tilt surface, preserved relative pose while the tool moves, a real constraint ID, and the unchanged `create_workcell(config, gui=True, enable_pick=True)` call.

### Implementation for User Story 1

- [X] T005 [US1] Implement `SuctionGripper.try_attach` in `simulation/sim_gripper.py` using `createConstraint` with a fixed joint and frames derived from the current tool-link and object poses; record the resulting object/constraint state per `specs/001-suction-gripper-model/data-model.md` (`AttachmentState.object_id`, `AttachmentState.constraint_id`).
- [X] T006 [US1] Integrate gripper construction and the existing descend-to-lift attach transition in `simulation/world.py`; remove the held-object `resetBasePositionAndOrientation` path and preserve the existing `Workcell` field ordering, `create_workcell` signature, and `simulation.run` entry points.

**Checkpoint**: A flat, low-tilt object follows the UR5 through a PyBullet constraint, and existing GUI/headless workcell construction remains compatible.

---

## Phase 4: User Story 2 - Reject or Lose a Poor-Quality Seal (Priority: P2)

**Goal**: Make attachment reliability decrease with roughness/tilt and simulate reproducible slip for marginal surfaces.

**Independent Test**: Verify hard-bound rejection for both low `C_flat` and excessive `C_tilt`, deterministic outcomes with a seeded RNG, higher failure/slip likelihood for degraded surfaces, and no fluid/pressure/leak parameters in the gripper configuration.

### Tests for User Story 2

> Write these tests first and confirm they fail before implementing the behavior.

- [X] T007 [US2] Add tests in `tests/test_d08_gripper.py` for `C_flat` and `C_tilt_rad` hard-bound denial (including refusing the workcell lift transition), monotonic attachment reliability, seeded probabilistic slip/detachment with constraint removal, and absence of fluid-dynamics, pressure-drop, or air-leakage parameters in the gripper module/configuration.

### Implementation for User Story 2

- [X] T008 [US2] Implement hard-bound checks, the configurable attachment probability, and timestep-normalized slip hazard in `simulation/sim_gripper.py`, using `GripperConfig.min_flatness`, `GripperConfig.max_tilt_rad`, `GripperConfig.slip_hazard_per_s`, `SurfaceQualityInput.C_flat`, `SurfaceQualityInput.C_tilt_rad`, and `AttachmentState.attachment_probability` as defined in `specs/001-suction-gripper-model/data-model.md`; keep RNG injection deterministic for tests.
- [X] T009 [US2] Integrate attach denial and slip results into `simulation/world.py` so a failed/slipped grasp is not reported as a successful bin drop and the arm enters the planned safe return path; use `AttachmentState.state` from `specs/001-suction-gripper-model/data-model.md` as the state source.

**Checkpoint**: Poorer surfaces have lower attach reliability or higher slip frequency; hard-bound inputs are denied, and no fluid or vacuum parameters are introduced.

---

## Phase 5: User Story 3 - Release an Object Cleanly (Priority: P3)

**Goal**: Remove the active constraint on explicit release, transfer completion, slip, or workcell cleanup so the object resumes free PyBullet motion.

**Independent Test**: Attach a flat, low-tilt object, release it, and verify the constraint is removed, the object moves freely, repeated release is safe, and closing a workcell leaves no active constraint.

### Tests for User Story 3

> Write these tests first and confirm they fail before implementing the behavior.

- [X] T010 [US3] Add PyBullet tests in `tests/test_d08_gripper.py` for flat-surface attach/release, constraint removal, post-release free motion, idempotent repeated release, and cleanup through `Workcell.close()`.

### Implementation for User Story 3

- [X] T011 [US3] Implement idempotent `SuctionGripper.release` in `simulation/sim_gripper.py` and call it at transfer completion and before client disconnect in `simulation/world.py`; clear `AttachmentState.constraint_id` and `AttachmentState.state` per `specs/001-suction-gripper-model/data-model.md`.

**Checkpoint**: Normal release and cleanup remove the constraint exactly once and return the object to unconstrained simulation.

---

## Phase 6: Polish & Cross-Cutting Concerns

**Purpose**: Validate regression compatibility and prepare the D08 handoff.

- [X] T012 Run all 39 D01-D07 tests plus `tests/test_d08_gripper.py` with `D:\TraceSort-Data\.venv\Scripts\python.exe`, run both headless and GUI entry-point smoke checks from `specs/001-suction-gripper-model/quickstart.md`, and record D08 behavior, test results, and uncalibrated defaults in `simulation/reports/d08_suction_gripper.md` for the roadmap's Reza handoff.

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: Prepare/verify the constitution-compliant HDD test environment.
- **Foundational (Phase 2)**: Depends on T001; T002 defines the failing tests before T003 implements their shared types.
- **User Stories (Phases 3-5)**: Depend on Phase 2. Story-specific tests precede implementation.
- **Polish (Phase 6)**: Depends on all three user stories and records evidence after the full validation run.

### User Story Dependencies

- **User Story 1 (P1)**: Starts after Phase 2; establishes the successful dynamic-attachment API and workcell integration.
- **User Story 2 (P2)**: Starts after US1 because the quality gate and slip behavior extend the established attachment lifecycle.
- **User Story 3 (P3)**: Starts after US1 and follows US2 in this execution plan because the same gripper/workcell modules and test file are shared. Release behavior remains independently testable once attachment exists.

### Within Each User Story

- Write each story's tests first and confirm they fail before its implementation tasks.
- Keep `simulation/sim_gripper.py` as the single owner of constraint ID and seal outcome; `simulation/world.py` owns pick-cycle transitions.
- Run the story's focused tests before moving to the next story.

### Parallel Opportunities

There are no safe parallel implementation tasks in this feature: every story extends `tests/test_d08_gripper.py`, and the story implementations share `simulation/sim_gripper.py` and `simulation/world.py`. Keep the listed test-first sequence to avoid concurrent edits to the same files. A separate reviewer may inspect `simulation/sim_arm.py` compatibility while implementation proceeds, but should not edit it.

**US1 example**: No parallel task pair. T004 must be written first; T005 implements the constraint API and T006 depends on that API for workcell wiring.

**US2 example**: No parallel task pair. T007 tests the gate before T008 implements it; T009 then integrates its failure result into `simulation/world.py`.

**US3 example**: No parallel task pair. T010 tests removal/free motion before T011 wires the release path into the gripper and workcell.

---

## Implementation Strategy

### MVP First (User Story 1 Only)

1. Complete Phase 1 and Phase 2.
2. Complete Phase 3: prove a good-quality object attaches dynamically and follows the tool.
3. Validate the focused US1 tests and all 39 existing D01-D07 tests.
4. Stop at the MVP checkpoint before adding probabilistic degradation or release edge cases.

### Incremental Delivery

1. Add US1 dynamic attachment and workcell integration.
2. Add US2 hard-bound rejection, probabilistic quality gate, and slip behavior.
3. Add US3 release, free-motion, and cleanup behavior.
4. Run regression and both CLI-mode smoke checks; record the D08 handoff report.

---

## Notes

- Every task follows `- [ ] T### [P?] [US?] Description with file path`; story labels appear only in user-story phases.
- `[P]` is omitted because the required shared test file and implementation modules create file/dependency conflicts.
- Numeric quality defaults remain configurable and simulation-only; do not present them as physical calibration.
- D08 must not introduce fluid dynamics, pressure-drop, leakage, or vacuum parameters; physical vacuum validation remains D47.
