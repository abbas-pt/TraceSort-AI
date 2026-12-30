# Feature Specification: Virtual Robot Daemon

**Feature Branch**: `[002-virtual-robot-daemon]`

**Created**: 2026-12-08

**Status**: Draft

**Input**: User description: "D09 Virtual Robot Daemon: implement a standalone daemon managing the PyBullet workcell state machine (IDLE, EXECUTING_PICK, EMPTYING_BIN, ERROR, ESTOP); accept schema v3.1 JSON PICK_AND_PLACE and EMPTY_BIN command packets over a localhost socket/IPC interface; emit structured execution receipts and joint-state snapshots; bind strictly to 127.0.0.1; command round-trip latency <= 100 ms."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Submit a Robot Command Locally (Priority: P1)

As the local simulation controller, I need to submit a versioned pick or bin-emptying request to the virtual robot daemon so that the PyBullet workcell can execute a validated command through one predictable interface.

**Why this priority**: This is the D09 bridge between the existing simulation and Reza's command producer. No command can reach the simulated robot without it.

**Independent Test**: Start the daemon with a test workcell, send each valid v3.1 command over a loopback connection, and confirm a correlated acceptance receipt arrives while the daemon enters the matching active state.

**Acceptance Scenarios**:

1. **Given** an idle daemon and a valid `PICK_AND_PLACE` packet, **When** the packet is submitted, **Then** the daemon accepts it once, reports `EXECUTING_PICK`, and returns a receipt correlated by `command_id`.
2. **Given** an idle daemon and a valid `EMPTY_BIN` packet with an available handler, **When** the packet is submitted, **Then** the daemon dispatches it to the handler, reports `EMPTYING_BIN`, and returns a correlated receipt. If no handler is available yet, it returns an `UNAVAILABLE` rejection and remains in `IDLE`.
3. **Given** a command with an unsupported schema version or invalid required fields, **When** it is submitted, **Then** the daemon returns a structured rejection and leaves the workcell state unchanged.

---

### User Story 2 - Observe Execution and Robot State (Priority: P1)

As the command producer, I need an immediate receipt and a later execution result with a joint-state snapshot so that I can distinguish an accepted command from a completed or failed robot action.

**Why this priority**: Acceptance and completion are separate for physical simulation work, and the caller needs both outcomes without waiting for the complete pick cycle before receiving its first response.

**Independent Test**: Submit a command to a controlled workcell handler, verify the acceptance receipt arrives within the response budget, then complete or fail the handler and verify the terminal receipt carries the same command ID and a current joint-state snapshot.

**Acceptance Scenarios**:

1. **Given** a valid command, **When** the daemon accepts it, **Then** it emits an `accepted` receipt within 100 ms of receiving the complete request, with the resulting daemon state and a joint-state snapshot.
2. **Given** an accepted command, **When** its workcell operation completes or fails, **Then** the daemon emits a terminal `completed` or `failed` receipt with the same `command_id`, final state, and a fresh joint-state snapshot.
3. **Given** an operation still in progress, **When** the daemon returns its acceptance receipt, **Then** the receipt does not claim the physical operation has completed.

---

### User Story 3 - Keep the Workcell Safe and Single-Command (Priority: P1)

As the simulation operator, I need the daemon to serialize robot work and make faults and emergency stops visible so that overlapping or unsafe commands do not move the workcell unpredictably.

**Why this priority**: The daemon controls one shared physics world. It must not start conflicting work, conceal a fault, or continue accepting motion commands while stopped.

**Independent Test**: Exercise valid state transitions, submit a second command during execution, inject a handler fault, and raise the local emergency-stop signal; verify state, receipts, and command admission after each event.

**Acceptance Scenarios**:

1. **Given** the daemon is executing a pick or empty-bin operation, **When** another motion command arrives, **Then** it is rejected as busy without replacing the active command.
2. **Given** a workcell operation fails, **When** the failure is observed, **Then** the daemon enters `ERROR`, emits a failed receipt, and rejects new motion commands until a local reset succeeds.
3. **Given** a local emergency-stop signal, **When** the daemon receives it, **Then** it enters latched `ESTOP`, rejects motion commands, and remains stopped until a local reset is authorized.

---

### Edge Cases

- A JSON packet is malformed, empty, oversized, incomplete, or disconnected before its line terminator.
- A packet has an unsupported `schema_version`, missing fields, extra/ambiguous command discriminator, invalid target bin, non-finite coordinate, zero-length grasp normal, out-of-range score, or expired deadline.
- A command repeats a `command_id`, or a second command arrives while the first command is active.
- A workcell handler raises an exception, stalls beyond the command deadline, or disconnects while a command is active.
- A client attempts to connect through a non-loopback interface or to an IPv6/hostname binding rather than `127.0.0.1`.
- The daemon is in `ERROR` or `ESTOP` when a motion command arrives, or a reset is requested before the cause has been cleared.
- The D35 bin-emptying actuator is not yet available; the daemon must not report an empty-bin action as physically completed without confirmation from its handler.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The daemon MUST run as a standalone local simulation service and manage the workcell through the states `IDLE`, `EXECUTING_PICK`, `EMPTYING_BIN`, `ERROR`, and `ESTOP`.
- **FR-002**: The command interface MUST accept schema version `3.1` JSON packets for the roadmap's `PICK_AND_PLACE` and `EMPTY_BIN` contracts. A pick packet MUST contain `schema_version`, `command_id`, `track_id`, `target_bin`, `grasp_position_mm` (`x`, `y`, `z`), `grasp_normal` (`nx`, `ny`, `nz`), `grasp_score`, `trigger_timestamp_ms`, and `ttg_ms`. An empty-bin packet MUST contain `schema_version`, `command_id`, `action: "EMPTY_BIN"`, `target_bin`, `capacity_count: 25`, and `trigger_timestamp_ms`.
- **FR-003**: The daemon MUST validate packet version, command identity, field types, finite numeric values, target-bin range `1..4`, grasp-score range `[0,1]`, a non-zero finite surface normal, and command freshness before dispatch. It MUST reject invalid packets without changing the active workcell operation.
- **FR-004**: The daemon MUST bind its command socket only to IPv4 address `127.0.0.1`. It MUST NOT bind to `0.0.0.0`, a hostname, an external interface, or an IPv6 wildcard.
- **FR-005**: The request/receipt exchange MUST use bounded, unambiguous JSON message framing and correlate every receipt with the request's `command_id` when that ID is valid. If a malformed packet has no valid command ID, its rejection receipt MUST include `command_id: null` and a generated `receipt_id`. The daemon MUST return an `accepted` or `rejected` receipt promptly, then emit a separate terminal receipt when an accepted workcell operation completes or fails.
- **FR-006**: Each receipt MUST include the schema version, `command_id`, receipt status, current daemon state, and a joint-state snapshot. The snapshot MUST identify each observed joint and include its position and velocity; it MUST also include the current tool/end-effector position when available.
- **FR-007**: A valid pick command received in `IDLE` MUST enter `EXECUTING_PICK`; a valid empty-bin command received in `IDLE` with an available handler MUST enter `EMPTYING_BIN`. If no empty-bin handler is available, the daemon MUST reject the command as `UNAVAILABLE` and remain in `IDLE`. Confirmed completion returns the daemon to `IDLE`; an operation fault enters `ERROR`. The daemon MUST NOT claim a bin is empty until the bin-emptying handler confirms completion.
- **FR-008**: The daemon MUST allow at most one motion operation at a time. Motion commands received outside `IDLE` MUST receive a `busy`, `error`, or `estop` rejection as applicable and MUST NOT replace the active operation.
- **FR-009**: A fault MUST produce an `ERROR` state and a terminal failed receipt. Motion commands remain blocked until the cause is cleared and an authorized local reset returns the daemon to `IDLE`.
- **FR-010**: A local emergency-stop signal MUST transition the daemon to latched `ESTOP`, prevent further motion commands, and require an authorized local reset. D09 defines the daemon state and local control boundary; the dashboard/UI E-stop integration remains D38.
- **FR-011**: Duplicate `command_id` values MUST NOT cause an operation to execute twice; the daemon MUST return the prior receipt or a structured duplicate-command rejection.
- **FR-012**: The daemon MUST keep D09 JSON commands/receipts separate from the D36 30 Hz WebSocket joint-telemetry stream. D09 snapshots are returned with command receipts; D09 MUST NOT add a continuous WebSocket stream.
- **FR-013**: D09 MUST remain within Abbas's simulation scope: PyBullet remains the physics owner, the existing primary UR5 remains the picking arm, the D35 secondary bin-emptying mechanism is consumed through a handler boundary rather than implemented early, and no Reza-owned backend/database or additional database is added.
- **FR-014**: The implementation MUST include pytest coverage for command parsing/validation, both command paths, state transitions, receipts and joint snapshots, loopback-only binding, duplicate/busy/fault/E-stop behavior, and latency budgets.

### Key Entities

- **Command Packet**: A versioned pick or empty-bin request with a unique ID, operation data, target bin, and trigger/deadline timing.
- **Daemon State**: The current lifecycle state that gates which workcell operation can run and whether new motion commands may be accepted.
- **Execution Receipt**: A command-correlated acceptance/rejection or terminal outcome, including the daemon state and a joint-state snapshot.
- **Joint-State Snapshot**: A point-in-time record of observed joint names, positions, velocities, and tool position, attached to a receipt.
- **Workcell Operation**: One serialized pick or bin-emptying activity whose completion or failure drives the daemon state transition.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: For valid commands received while the daemon is idle, the caller receives an acceptance receipt within 100 ms of the complete request arriving at the local service; physical task completion time is reported separately.
- **SC-002**: The local IPC command/receipt transport round trip is below 2 ms in the defined local benchmark, consistent with the D09 roadmap interface budget.
- **SC-003**: Every accepted operation produces exactly one terminal outcome correlated to its original command ID, and every receipt includes the current state and a joint snapshot.
- **SC-004**: Invalid, duplicate, concurrent, fault-blocked, or E-stop-blocked commands never start a second workcell operation.
- **SC-005**: The daemon accepts connections only through `127.0.0.1`; a non-loopback binding is never opened.
- **SC-006**: The daemon represents every specified state transition correctly and never reports a bin-emptying operation as complete before handler confirmation.
- **SC-007**: D09 adds no third arm, extra database, Reza-owned backend change, or continuous WebSocket telemetry channel.

## Assumptions

- `trigger_timestamp_ms` is Unix epoch time in milliseconds and `ttg_ms` is the remaining command deadline in milliseconds; expired commands are rejected before dispatch.
- The pick command is identified by its pick-specific required fields; no `action` field is added to `PICK_AND_PLACE`, because the v3.4 required-field list does not specify one. `EMPTY_BIN` uses the explicit `action: "EMPTY_BIN"` discriminator from the roadmap.
- Each local request represents one complete bounded JSON command. The precise framing mechanism is selected during planning while preserving the v3.1 packet contract. The immediate acceptance receipt measures command round-trip latency; simulation may continue asynchronously and return a terminal receipt later.
- The D09 joint snapshot uses the existing primary UR5 joint observation. Continuous 30 Hz telemetry remains a separate D36 deliverable.
- D09 accepts and dispatches the `EMPTY_BIN` contract through a handler boundary. The physical secondary-arm emptying action and post-confirmation bin-counter reset remain D35 work; absent handler confirmation, the daemon reports failure/unavailable rather than success.
- The daemon is used by local services on one machine. FastAPI, its SQLite database, authentication, and Reza-owned code remain outside this task.
- The user-specified D09 loopback socket and round-trip requirements are part of the external service contract; implementation choices beyond those constraints will be made during planning.
