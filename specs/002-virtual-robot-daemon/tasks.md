---
description: "Implementation tasks for the D09 Virtual Robot Daemon"
---

# Tasks: Virtual Robot Daemon (D09)

**Input**: Design documents from `specs/002-virtual-robot-daemon/`

**Prerequisites**: `plan.md`, `spec.md`, `research.md`, `data-model.md`, `contracts/`, and `quickstart.md`.

**Tests**: Explicitly requested. Add tests before the matching implementation. Keep the existing 59 tests unchanged and validate them with the D-drive virtual environment.

**Organization**: Tasks are grouped by the three prioritized user stories in `spec.md`.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Use only when tasks can run in parallel on different files without dependency conflicts.
- **[Story]**: Required for tasks in a user-story phase; maps to `US1`, `US2`, or `US3`.
- Every task names its affected file or environment path.

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Confirm the constitution-compliant local runtime before implementation.

- [X] T001 Verify Python 3.10.1, PyBullet 3.2.7, and pytest in `D:\TraceSort-Data\.venv`; use that environment for D09 validation and do not modify or replace the 59 existing test files.

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Establish isolated PyBullet fixtures and shared daemon value types before user-story work.

**⚠️ CRITICAL**: Complete this phase before implementing any user story.

- [X] T002 Add a DIRECT PyBullet fixture with guaranteed disconnect and initial configuration/state tests in `tests/test_d09_daemon.py`; use a free ephemeral loopback port in socket fixtures and prove test clients clean up after failures.
- [X] T003 Implement validated daemon configuration, the five-state enum, and shared command/receipt structures in `simulation/robot_daemon.py`; cite `data-model.md` definitions `Daemon Configuration.bind_host`, `Daemon Configuration.port`, `Daemon Configuration.max_packet_bytes`, `Daemon Configuration.accept_timeout_ms`, `Daemon Configuration.ipc_transport_budget_ms`, `Daemon Configuration.receipt_cache_entries`, `Daemon Configuration.empty_bin_max_age_ms`, and `Daemon State` values.

**Checkpoint**: D09 tests can create and close isolated clients, and shared configuration/state values validate against the data model.

---

## Phase 3: User Story 1 - Submit a Robot Command Locally (Priority: P1)

**Goal**: Receive schema v3.1 pick and empty-bin packets locally, validate them, and return correlated acceptance or rejection receipts.

**Independent Test**: Start the socket service on an ephemeral port; submit valid and invalid packets and verify the receipt, state reservation, and strict `127.0.0.1` binding. Verify a valid command's acceptance receipt is returned within 100 ms.

### Tests for User Story 1

> Write these tests first and confirm they fail before implementing the behavior.

- [X] T004 [US1] Add contract tests in `tests/test_d09_daemon.py` for valid `PICK_AND_PLACE` and `EMPTY_BIN` packets, unsupported versions, missing/invalid values, expired deadlines, and malformed or oversized JSON frames; reference the canonical fields in `contracts/command-v3.1.schema.json`.
- [X] T005 [US1] Add socket tests in `tests/test_d09_daemon.py` for bind address exactly `127.0.0.1`, acceptance/rejection receipt correlation, malformed packets without `command_id`, duplicate requests, and `<=100 ms` command round trip; measure the `<2 ms` transport budget separately as specified in `quickstart.md`.

### Implementation for User Story 1

- [X] T006 [US1] Implement bounded v3.1 command parsing and validation in `simulation/robot_daemon.py`; cite `data-model.md` fields `PICK_AND_PLACE.schema_version`, `PICK_AND_PLACE.command_id`, `PICK_AND_PLACE.track_id`, `PICK_AND_PLACE.target_bin`, `PICK_AND_PLACE.grasp_position_mm.x`, `PICK_AND_PLACE.grasp_position_mm.y`, `PICK_AND_PLACE.grasp_position_mm.z`, `PICK_AND_PLACE.grasp_normal.nx`, `PICK_AND_PLACE.grasp_normal.ny`, `PICK_AND_PLACE.grasp_normal.nz`, `PICK_AND_PLACE.grasp_score`, `PICK_AND_PLACE.trigger_timestamp_ms`, `PICK_AND_PLACE.ttg_ms`, `EMPTY_BIN.schema_version`, `EMPTY_BIN.command_id`, `EMPTY_BIN.action`, `EMPTY_BIN.target_bin`, `EMPTY_BIN.capacity_count`, and `EMPTY_BIN.trigger_timestamp_ms`.
- [X] T007 [US1] Implement the newline-delimited JSON TCP listener in `simulation/robot_daemon.py`, bind only to `127.0.0.1`, atomically reserve a valid command's active state under a lock, reject invalid/busy/replayed commands, and return bounded acceptance/rejection receipts; cite `data-model.md` fields `Execution Receipt.receipt_id`, `Execution Receipt.command_id`, `Execution Receipt.command_type`, `Execution Receipt.status`, `Execution Receipt.state`, `Execution Receipt.observed_at_ms`, `Execution Receipt.joint_state.joint_states[].name`, `Execution Receipt.joint_state.joint_states[].position_rad`, `Execution Receipt.joint_state.joint_states[].velocity_rad_s`, `Execution Receipt.joint_state.end_effector_link`, `Execution Receipt.joint_state.end_effector_position_m`, `Execution Receipt.error_code`, and `Execution Receipt.message`.

**Checkpoint**: Both v3.1 command shapes are validated, the service is loopback-only, and idle-command responses satisfy the acceptance latency criterion.

---

## Phase 4: User Story 2 - Observe Execution and Robot State (Priority: P1)

**Goal**: Execute one accepted pick through the existing workcell and return a terminal receipt with a fresh UR5 snapshot.

**Independent Test**: Use a controlled workcell operation to prove that acceptance is prompt, terminal completion/failure is separately reported with the same command ID, and snapshots contain the UR5 joints and tool position.

### Tests for User Story 2

> Write these tests first and confirm they fail before implementing the behavior.

- [X] T008 [US2] Add controlled-handler and PyBullet DIRECT integration tests in `tests/test_d09_daemon.py` for accepted-to-terminal pick receipts, command-to-Workcell handoff, target-bin propagation, six-joint `UR5Arm.state_snapshot()` content, D08 gripper ownership, and cleanup through `Workcell.close()`.

### Implementation for User Story 2

- [X] T009 [US2] Add command-controlled pick entry points to `simulation/world.py` and connect them to the single-owner service loop in `simulation/robot_daemon.py`; preserve the existing autonomous `Workcell` defaults and factory signature, use the current single synthetic item, use `UR5Arm` commands/snapshots, route attachment and release through `Workcell.gripper`, and emit one terminal receipt per accepted operation. Cite `data-model.md` fields `Active Operation.command_id`, `Active Operation.command_type`, `Active Operation.accepted_at_ms`, `Active Operation.deadline_monotonic`, `Active Operation.workcell_reference`, and `Active Operation.status`.

**Checkpoint**: A controlled pick operation reaches a terminal result, snapshots reflect the existing UR5, and the existing autonomous demo entry point remains compatible.

---

## Phase 5: User Story 3 - Keep the Workcell Safe and Single-Command (Priority: P1)

**Goal**: Serialize commands and report busy, unavailable, fault, reset, and emergency-stop outcomes without false completion.

**Independent Test**: Inject a delayed/failing pick handler and successful/unavailable bin handlers; exercise busy, `ERROR`, reset, duplicate, and local `ESTOP` transitions and verify no second operation starts.

### Tests for User Story 3

> Write these tests first and confirm they fail before implementing the behavior.

- [X] T010 [US3] Add state-machine tests in `tests/test_d09_daemon.py` for concurrent-command rejection, duplicate IDs, deadline failure, successful and unavailable `EMPTY_BIN`, handler failure/reset, immediate local `ESTOP`, blocked motion while stopped, and authorized reset to `IDLE`.

### Implementation for User Story 3

- [X] T011 [US3] Implement terminal-operation handling, the injectable bin-empty handler boundary, `ERROR`/`ESTOP` latching and authorized local reset in `simulation/robot_daemon.py`; ensure only the simulation-owner loop calls `Workcell.step()` and PyBullet, an unavailable D35 handler never reports success, and E-stop halts subsequent workcell steps. Cite `data-model.md` `Daemon State` transition table, `Execution Receipt.state`, and `Active Operation.status`.

**Checkpoint**: All five states and guard paths behave deterministically, and D35 physical bin emptying remains outside D09.

---

## Phase 6: Polish & Cross-Cutting Validation

**Purpose**: Preserve regression compatibility, service lifecycle, and runnable D09 documentation.

- [X] T012 Run `tests/test_d09_daemon.py` and all 59 existing tests with `D:\TraceSort-Data\.venv\Scripts\python.exe`; run headless and GUI daemon startup/shutdown smoke checks, verify latency results, and update `specs/002-virtual-robot-daemon/quickstart.md` with observed command and receipt behavior. Do not edit the existing 59 test files.

---

## Dependencies and Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: No dependencies.
- **Foundational (Phase 2)**: Depends on T001; complete before all user stories.
- **User Story 1 (Phase 3)**: Depends on foundational test fixture and types; tests precede validation and socket implementation.
- **User Story 2 (Phase 4)**: Depends on US1 acceptance/dispatch; tests precede Workcell integration.
- **User Story 3 (Phase 5)**: Depends on the command/state lifecycle from US1 and operation lifecycle from US2; tests precede guard implementation.
- **Polish (Phase 6)**: Depends on all stories.

### User Story Dependencies

- **US1 (P1)**: Starts after Phase 2; standalone packet/transport validation is the MVP.
- **US2 (P1)**: Starts after US1 because it executes accepted commands and sends terminal receipts.
- **US3 (P1)**: Starts after US1 and US2 because busy/fault/E-stop guards operate on active commands.

### Parallel Opportunities

There are no safe parallel task pairs. All D09 tests share `tests/test_d09_daemon.py`; service tasks share `simulation/robot_daemon.py`; Workcell integration is serialized behind the service contract. Complete each phase in order.

### Parallel Examples

- **US1**: None; T004 and T006 extend the same test file, and T005/T007 share the daemon module.
- **US2**: None; T008 and T009 are test-first and integration-dependent.
- **US3**: None; T010 and T011 share the state lifecycle and must be sequential.

## Implementation Strategy

### MVP First (US1)

1. Complete setup and foundational types.
2. Implement packet validation, loopback binding, and prompt correlated receipts.
3. Validate US1 independently, including the 100 ms acceptance target and separate IPC transport benchmark.
4. Keep all 59 existing D01-D08 tests unchanged.

### Incremental Delivery

1. Deliver the local v3.1 command/receipt service (US1).
2. Add command-controlled Workcell execution and joint snapshots (US2).
3. Add serialized safety states, unavailable/confirmed bin-handler flow, fault recovery, and E-stop (US3).
4. Run the complete existing plus D09 suite and both daemon startup modes.

## Notes

- Every task follows `- [ ] T### [P?] [US?] Description with file path`.
- `[P]` is omitted because all D09 work shares the same test or service files and execution order.
- Constrained fields must use the cited `data-model.md` definitions as canonical source; task-specific requirements must not duplicate or contradict them.
- The asynchronous acceptance receipt is timed separately from physical workcell completion.
