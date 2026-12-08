# D09 Virtual Robot Daemon Research

## Scope and Inputs

This design follows `spec.md`, the sole-authoritative `tracesort_ai_abbas_coding_agent_roadmap_v3_4.md`, and `.specify/memory/constitution.md`. Repository inspection covered `simulation/world.py`, `simulation/sim_arm.py`, `simulation/sim_gripper.py`, `simulation/run.py`, and the D08 tests. The required D09 integrations use the existing PyBullet runtime and Python standard library; no paid service or new runtime dependency is needed.

## Decisions

### 1. One Simulation Owner, Separate Socket Intake

**Decision**: The daemon owns one `Workcell` and one serialized control loop. A local socket listener parses and validates requests, then atomically reserves the daemon state under a lock and hands accepted commands to the control loop through a thread-safe queue. Only the control loop may call `Workcell.step()`, `UR5Arm`, `SuctionGripper`, or PyBullet APIs. The daemon must not create a second PyBullet client for commands or run concurrent simulation ticks.

**Rationale**: `Workcell.step()` advances conveyor forces, PyBullet physics, gripper slip, and the existing pick-cycle state. `Workcell.close()` releases the constraint and disconnects that client. `UR5Arm.state_snapshot()` queries PyBullet, and `SuctionGripper` owns constraint lifecycle. A single owner avoids concurrent access to this shared physics state. Reserving the daemon state under a lock before enqueueing ensures the immediate acceptance receipt already says `EXECUTING_PICK` or `EMPTYING_BIN`, without requiring the socket thread to touch PyBullet.

**Alternatives considered**:
- Let each socket client call the arm/gripper and step physics: rejected because commands can interleave PyBullet state changes.
- Run another simulation instance per request: rejected because it would not control the existing workcell and would duplicate physics state.

### 2. Use a Loopback-Only JSON Socket with Prompt and Terminal Receipts

**Decision**: Use a local IPv4 TCP socket bound to exactly `127.0.0.1`, with a configurable port (default `8765`; port `0` is allowed for isolated tests). Use bounded newline-delimited JSON packets, capped at 64 KiB per line. Keep a command connection open for a prompt acceptance/rejection receipt and, for accepted work, one correlated terminal receipt. The acceptance response target is `<=100 ms`; measure transport-only IPC separately against the roadmap's `<2 ms` budget.

**Rationale**: The schema is JSON, the requested client is a local FastAPI service, and a line-delimited request/receipt protocol is easy to inspect and test without adding dependencies. Separating acceptance from terminal completion keeps a multi-second physical pick from blocking the command round trip. A strict constant IPv4 bind address prevents host configuration from widening exposure.

**Alternatives considered**:
- Bind to a hostname such as `localhost`: rejected because resolution can select IPv6 or another address instead of the mandated `127.0.0.1`.
- Wait for physical completion before replying: rejected because the pick cycle is longer than the command response budget.
- Add WebSocket telemetry: rejected because D36 owns the separate 30 Hz telemetry stream.

### 3. Keep the v3.1 Packet Contract and Make Commands Idempotent

**Decision**: Validate the exact required `PICK_AND_PLACE` and `EMPTY_BIN` fields from the roadmap. Do not require an `action` field on pick packets because v3.4 does not list it; identify pick packets by their pick-specific required fields. Require `action: "EMPTY_BIN"` for bin evacuation. Preserve the scalar `track_id` value, validate finite coordinates/normals/scores and deadline fields, and keep a bounded in-memory command-ID/receipt cache so a retry cannot execute twice.

**Rationale**: Reza owns the producer and the v3.4 contract is the synchronization source. Adding an undocumented pick field or coercing track IDs risks a contract mismatch. Deduplication is needed because a client may retry after losing a receipt while the original operation is still running.

**Alternatives considered**:
- Invent a new required packet discriminator for `PICK_AND_PLACE`: rejected because it is not in the authoritative required-field list.
- Store command history in a new database: rejected by the constitution's single-database boundary and unnecessary for a local process.

### 4. Map Daemon State to Workcell Operation Without Replacing D08 Ownership

**Decision**: `RobotDaemon` owns the public daemon states and active command record. It delegates commanded work to additive workcell operations while preserving `create_workcell(config, gui=True, enable_pick=True)`, current positional `Workcell` construction, and the existing automatic demo path used by `simulation.run`. The daemon uses the existing `UR5Arm` snapshot/command interfaces and the `Workcell`-owned `SuctionGripper`; it does not directly create, move, or remove constraints. `PICK_AND_PLACE` is associated with the current single synthetic workcell item in D09. Convert the packet's millimetre position at the world/robot-frame boundary; treat the normal as validated input passed through the operation context. Full normal-to-orientation DLS remains the later D16 deliverable.

**Rationale**: The current workcell has one synthetic item and its automatic pick cycle hardcodes the pickup station and bin 1. D09 needs a command-controlled entry point to use the requested target bin without breaking the demo's existing path. The current `UR5Arm` exposes a position command and a JSON-serializable state snapshot; `SuctionGripper` already owns attachment and release.

**Alternatives considered**:
- Replace the existing `Workcell` pick loop or change its factory signature: rejected because D01-D08 compatibility requires the current entry points and 59 tests.
- Duplicate gripper state in the daemon: rejected because D08 is the owner of attachment state and constraint IDs.
- Implement 6-DoF DLS normal alignment in D09: rejected because roadmap D16 owns that solver.

### 5. Use an Explicit Bin-Emptying Handler Boundary

**Decision**: Define an in-process handler contract for `EMPTY_BIN`. The daemon performs the `EMPTYING_BIN` lifecycle and emits success only when the handler confirms completion. Until D35 supplies the physical secondary-arm implementation, the default handler returns an explicit unavailable/failure outcome; tests inject a deterministic fake handler. Do not implement the D35 arm or reset the bin counter in D09.

**Rationale**: The roadmap assigns the 6-DoF bin-tilting mechanism and post-confirmation counter reset to D35. D09 still needs to validate and dispatch the existing JSON command without claiming a physical operation that is not available.

**Alternatives considered**:
- Simulate bin dumping with a new arm in D09: rejected by the roadmap and the two-arm limit.
- Report success when the request is merely accepted: rejected because receipt state must distinguish acceptance from confirmed completion.

### 6. Limit E-Stop Work to the D09 Daemon State Boundary

**Decision**: A local in-process safety signal transitions the daemon to latched `ESTOP`; the owner loop stops dispatching motion and further workcell steps while latched. A local authorized reset can return it to `IDLE` only after active work is cleared. Dashboard/UI integration and the broader D38 velocity-zeroing interlock remain out of scope.

**Rationale**: D09's requested state list includes `ESTOP`, while the roadmap assigns the dashboard E-stop and velocity-zeroing hook to D38. The daemon can enforce command admission and stop advancing the current simulation without adding D38's UI/API work.

**Alternatives considered**:
- Add an `ESTOP` packet to schema v3.1: rejected because the roadmap defines only the two D09 command packets.
- Implement the D38 UI/API and full interlock now: rejected as advancing beyond the requested day.

## Resolved Assumptions and Remaining Limits

- `trigger_timestamp_ms` is Unix epoch milliseconds and `ttg_ms` is the relative time-to-go deadline. The command is rejected if already expired; an accepted operation that exceeds its deadline ends with a failed receipt and `ERROR` state.
- The schema does not specify a `track_id` JSON type or a coordinate frame in the field table. Preserve supported scalar IDs (non-empty string or non-negative integer) without coercion; assume `grasp_position_mm` and `grasp_normal` are expressed in robot base frame `{R1}`, consistent with the roadmap's grasp-orientation rule.
- `grasp_score` is validated and retained as command metadata; it is not silently treated as D08 `C_flat` because the roadmap defines these as distinct values.
- Existing headless smoke evidence showed the automatic demo can remain in `approach` because of a reach/IK gap. Daemon command-state and receipt tests should use controlled workcell handlers for deterministic timing. A successful end-to-end physical pick remains a separate workcell reach issue and is not claimed by D09 planning.
- D09 uses receipt snapshots from `UR5Arm.state_snapshot()`; it adds no continuous 30 Hz stream.
