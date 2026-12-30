# Implementation Plan: Virtual Robot Daemon (D09)

**Branch**: `002-virtual-robot-daemon` (current Git branch: `Abbas`) | **Date**: 2026-12-08 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/002-virtual-robot-daemon/spec.md`

## Summary

Add a standalone, local-only daemon that validates v3.1 `PICK_AND_PLACE` and `EMPTY_BIN` packets, serializes one active operation against the existing PyBullet workcell, tracks the five D09 daemon states, and returns prompt and terminal JSON receipts with the existing UR5 joint snapshot. A single control loop owns all `Workcell.step()`, UR5, gripper, snapshot, and PyBullet calls; socket intake validates packets and queues commands. Additive command-controlled Workcell entry points preserve the existing automatic demo API and behavior. The D35 physical bin-emptying arm remains behind an injected handler, while D36 WebSocket telemetry and Reza's backend/database remain outside D09.

## Technical Context

**Language/Version**: Python 3.10.1.

**Primary Dependencies**: Python standard library (`socket`, `threading`, `queue`, `json`, `enum`, `dataclasses`); installed PyBullet 3.2.7 and `pybullet_data`; pytest. No new runtime dependency.

**Storage**: In-memory state and bounded recent command/receipt cache only. No database or durable command history.

**Testing**: pytest in `D:\TraceSort-Data\.venv`. Preserve all 59 existing D01-D08 tests unchanged; add D09 tests in `tests/test_d09_daemon.py`.

**Target Platform**: Windows local laptop. The command listener binds exclusively to IPv4 `127.0.0.1`; default port `8765`, with configurable port and ephemeral port `0` for tests.

**Project Type**: Internal Python simulation service in the existing `simulation` package.

**Performance Goals**: Return command acceptance/rejection receipts within 100 ms of a complete request. Keep the command/receipt IPC transport below 2 ms in its defined local benchmark. Physical pick/empty duration is asynchronous and excluded from acceptance round-trip timing.

**Constraints**: $0 budget; all physics and workcell stepping remain in PyBullet. One simulation-owner loop may touch PyBullet. Keep the existing `Workcell` factory signature, dataclass field order and `simulation.run` behavior. Use `Workcell`-owned `SuctionGripper` constraints; do not duplicate gripper state. Do not implement D16 DLS, D35 secondary-arm physics, D36 WebSocket telemetry, Reza's backend/database, or a third arm.

**Scale/Scope**: One daemon process, one active command, one current synthetic workcell item for D09 pick tests, four bins, and the two v3.1 command types. `track_id` remains a protocol identity and maps to the current single synthetic item; multi-track scene association is future scope.

## Constitution Check

**Pre-design gate: PASS**

- **Zero budget**: Uses existing Python, PyBullet, and standard-library sockets only.
- **PyBullet owns physics**: The daemon control loop calls the existing `Workcell.step()`; no physics is moved to a socket worker or visualization layer.
- **Two-arm limit**: D09 consumes only the primary UR5 and defines a handler boundary for later D35 bin emptying. It creates no arm.
- **Storage separation**: Source and small JSON/docs/tests stay in the repo; venv and heavy artifacts stay on `D:\TraceSort-Data`.
- **pytest for every code task**: D09 tests are planned separately from the 59 existing tests.
- **Reza boundary/single database**: The v3.1 command/receipt contract is documented for the D09 sync point. Reza's FastAPI code and SQLite database are not modified; no database is added.
- **Transport separation**: Command/receipt IPC is loopback TCP; continuous 30 Hz WebSocket telemetry remains D36.
- **Scope discipline**: D09 does not implement D16 orientation-solving, D35 physical emptying, or D38 dashboard E-stop integration.

**Post-design gate: PASS**

The service has no paid dependency, persistent store, or second physics owner. A socket intake thread never calls PyBullet. Workcell and gripper ownership remain within the existing simulation package, and active operations are serialized. The default D35 handler may return `UNAVAILABLE`; the daemon must not claim successful emptying without explicit handler confirmation.

## Design Decisions

### 1. Separate Socket Intake from the PyBullet Owner Loop

The daemon has one serialized control loop that owns `Workcell.step()`, commanded workcell transitions, `UR5Arm.state_snapshot()`, gripper interactions through `Workcell`, and all PyBullet calls. The socket listener accepts one bounded JSON line per request and validates without touching PyBullet. For an accepted command, the daemon atomically reserves `EXECUTING_PICK` or `EMPTYING_BIN` under a state lock, queues it, and immediately publishes a receipt using the latest cached state/snapshot. The owner loop performs the workcell operation and publishes exactly one terminal receipt. Client handlers keep the request connection open for the terminal receipt. A disconnect does not cancel an accepted operation; its terminal receipt remains in the bounded in-memory dedup cache. Pick packets use their `ttg_ms` deadline; `EMPTY_BIN` uses a 30-second timestamp-age limit because the v3.1 contract has no `ttg_ms` field.

This avoids concurrent PyBullet calls and lets the service acknowledge before a physical cycle finishes. At most one motion operation is active; parallel client connections receive `BUSY` receipts while it runs.

### 2. Strict Loopback Socket and v3.1 Wire Contract

Use a standard-library TCP listener with the bind address fixed to `127.0.0.1`, default port `8765`, configurable port only, a 64 KiB request-line maximum, and newline-delimited JSON. The CLI defaults to headless operation; `--gui` is optional. `--port 0` is reserved for tests and the selected port is exposed by the daemon instance for its test client.

`PICK_AND_PLACE` is selected by the pick-specific schema fields; no undocumented `action` field is added. `EMPTY_BIN` requires `action: "EMPTY_BIN"`. Both command and receipt contracts are recorded in `contracts/`. JSON parsing, domain validation, freshness checks, busy/replay decisions, and receipt serialization occur before dispatch. A recent bounded ID cache prevents duplicate actuation. Receipts echo a valid `command_id`; malformed packets without one receive `command_id: null` and a generated `receipt_id`.

Acceptance response timing starts when a complete request line is received. The 100 ms budget includes validation, dispatch, and receipt write, but excludes subsequent simulation time. The `<2 ms` IPC metric is measured separately on a warmed loopback transport path and is not used as a substitute for end-to-end command acceptance timing.

### 3. Add Commanded Workcell Entry Points Without Replacing the Demo

The daemon creates one `Workcell` in command-controlled mode so it does not auto-start the existing demo pick cycle. Additive Workcell methods start a pick for the current synthetic item, accept the requested target bin and grasp point, advance its existing physics/gripper lifecycle through `step()`, and report success/failure back to the daemon. Existing `enable_pick=True` autonomous behavior, constructor field order, `create_workcell(config, gui=True, enable_pick=True)`, and `simulation.run` remain unchanged.

`PICK_AND_PLACE.grasp_position_mm` is converted to meters at the `{R1}` to PyBullet world boundary. `target_bin` selects the destination. The normal is validated and retained in the command context; the current `UR5Arm.command_end_effector` keeps its fixed-orientation behavior until the D16 full-orientation solver is implemented. `grasp_score` is not treated as D08 `C_flat`; D08's current synthetic item surface quality stays owned by its workcell/gripper path. The daemon consumes the existing `Workcell.gripper`; it never manipulates `constraint_id` directly.

The operation adapter observes the workcell result and deadline. A timeout, rejected grasp, slip recovery that cannot finish, or PyBullet exception produces a failed terminal receipt and moves the daemon to `ERROR`. This plan does not claim the current automatic demo's reach issue is resolved; hardware-independent state/receipt tests use controlled operation completion.

### 4. Use an Injectable Bin-Empty Handler Boundary

`RobotDaemon` accepts a bin-empty handler dependency. If available, a command enters `EMPTYING_BIN`; only its completion callback emits `completed` and returns to `IDLE`. If not available (the expected D09 deployment before D35), the command is rejected as `UNAVAILABLE` while remaining `IDLE`. Tests inject a fake handler to exercise successful, failed, delayed, and deadline paths. No secondary-arm asset, tipping physics, interference-zone logic, or counter reset is added.

### 5. Keep E-Stop Local to the D09 Daemon State

A local in-process safety signal atomically latches `ESTOP` under the state lock and signals the owner loop. The owner loop stops dispatching motion and stops calling `Workcell.step()` after its current tick until an authorized reset clears the active operation. The signal thread never calls PyBullet. No `ESTOP` packet is added to schema v3.1. D38 owns the UI/API integration and full velocity-zeroing hook; D09 only provides the state admission and local simulation-stop boundary requested by the D09 state list.

## Architecture and Data Flow

1. A client connects to `127.0.0.1:<port>` and sends one bounded v3.1 JSON command line.
2. The socket layer parses and validates version, type, IDs, target bin, score/vectors, timestamp/deadline, and packet size. It rejects malformed, expired, duplicate, busy, `ERROR`, or `ESTOP` commands without issuing motion.
3. For an idle daemon, state reservation and command enqueue occur atomically under one lock. The daemon reports an `accepted` receipt reflecting the active state and latest cached UR5 snapshot within 100 ms.
4. The owner loop applies the queued operation and steps the one workcell. `Workcell` coordinates the UR5 and its `SuctionGripper`; the gripper remains the only owner of PyBullet constraint create/remove calls.
5. Completion/failure emits one correlated terminal receipt with a fresh snapshot. Confirmed pick returns to `IDLE`; confirmed bin-empty returns to `IDLE`; operation failure/deadline enters `ERROR`; the local emergency signal enters latched `ESTOP`.
6. Shutdown stops listener/owner loop and calls `Workcell.close()` once, releasing any active gripper constraint before disconnecting.

## Project Structure

### Documentation (this feature)

```text
specs/002-virtual-robot-daemon/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   ├── command-v3.1.schema.json
│   └── receipt-v3.1.schema.json
└── tasks.md                         # generated by $speckit-tasks
```

### Source Code (repository root)

```text
simulation/
├── robot_daemon.py                  # standalone daemon, socket, states, receipts, CLI
├── world.py                         # additive command-controlled Workcell entry points
├── sim_arm.py                       # existing UR5 command and state snapshot API; preserve defaults
├── sim_gripper.py                   # existing constraint owner; consumed through Workcell
└── run.py                           # existing autonomous CLI, unchanged

tests/
├── test_d01_config.py               # existing
├── test_d02_calibration.py          # existing
├── test_d03_taxonomy.py             # existing
├── test_d04_contracts.py            # existing
├── test_d06_ur5.py                  # existing
├── test_d07_conveyor.py             # existing
├── test_d08_gripper.py              # existing; must remain unchanged
└── test_d09_daemon.py               # new D09 unit, socket, state and integration tests
```

**Structure Decision**: Keep the service inside the current `simulation` package; it is an in-process PyBullet owner with a local command socket, not a new backend project. Add only one new D09 test module. Do not edit Reza's API/database code or D36 telemetry code.

## Validation Design

- Test all 59 existing D01-D08 tests remain unchanged and passing in `D:\TraceSort-Data\.venv`.
- Add command contract tests in `tests/test_d09_daemon.py` for both v3.1 packet forms, unsupported versions, malformed/oversized frames, field bounds, deadline expiry, duplicate IDs, and preserved `track_id` scalar values.
- Start the real socket service on `127.0.0.1` with an ephemeral test port. Assert the bound address, local request/receipt flow, no configurable bind host, acceptance `<=100 ms`, and the defined warmed transport benchmark `<2 ms`.
- Use a controlled fake operation handler to prove acceptance and terminal receipts, correlation, state transitions, busy serialization, error/reset behavior, and delayed completion independently of UR5 reachability.
- In a DIRECT workcell test, verify the daemon-owned workcell uses its existing UR5 and D08 gripper, only one command-controlled operation runs, snapshots contain all six current joints, and shutdown closes the workcell/release path.
- Inject a fake bin-empty handler for successful and failed completion; assert the default unavailable path never reports success or resets a counter.
- Exercise local E-stop during active work; assert the owner loop stops advancing the world, rejects new motion, and resumes only after local reset.
- Run the daemon CLI headless and with `--gui`; leave `simulation.run` invocation unchanged.

## Risks and Mitigations

| Risk | Mitigation |
|---|---|
| Concurrent network handlers call PyBullet | Keep all PyBullet access and snapshots on the single owner loop; network threads only validate/queue and use cached snapshots. |
| Acceptance or transport latency is measured together with physical execution | Emit an acceptance receipt before motion work; separately measure transport and full acceptance budgets. |
| Existing Workcell auto-pick starts without a command | Create daemon workcells in command-controlled mode and retain the old autonomous path for existing entry points. |
| Current arm does not reach the automatic demo target in headless smoke | Use fake handler for deterministic socket/state tests; surface the existing reach gap as a workcell issue rather than claiming successful physical pick. |
| D35 emptying mechanism is not available yet | Reject as `UNAVAILABLE` until a handler is supplied; test the accepted lifecycle with an injected fake. |
| Retry after lost receipt repeats physical motion | Cache recent command IDs and their latest receipt in bounded in-memory storage. |
| E-stop lands during a long workcell operation | Queue the signal to the owner loop, latch `ESTOP`, and stop further world stepping before processing another motion command. |
| Grasp coordinate frame is not explicit in the v3.4 field table | Use the documented DLS base frame `{R1}` as D09's assumption, retain raw fields in command context, and keep conversion at one boundary. |

## Complexity Tracking

No constitution violations require justification. The listener/owner-loop split exists only to serialize access to the shared PyBullet world while meeting command-response timing; a second simulation service or persistence layer is unnecessary.
