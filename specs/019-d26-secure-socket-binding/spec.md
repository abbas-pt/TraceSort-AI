# Feature Specification: Task D26 - Secure Socket Binding & IPC Hardening (Gate 6)

**Feature Branch**: `019-d26-secure-socket-binding`

**Created**: 2026-12-19

**Status**: Specification phase — D26 is a Track A day (Full Spec-Kit Lifecycle) per the roadmap section 0.1. The implementation already exists in `simulation/robot_daemon.py` and is verified by `tests/test_d26_security.py`; this Spec-Kit documents the requirement, design, and tasks to align the Week 6 artifact chain (`018`-`019`).

**Verification**: `pytest tests/test_d26_security.py -q` -> `8 passed` (`4` test functions, one parametrized over `5` unsafe hosts). Full suite `pytest -q` at documentation time -> `298 passed, 2 failed`, and neither failure belongs to D26: `tests/test_d25_gate5_pipeline.py::test_d25_reports_exist_with_gate5_evidence` still asserts the pre-addendum heading `## 3. Contracts & Artifacts Ready for Handoff to Reza` while `simulation/reports/week_05_summary.md` now carries that section as `## 4.` after the C1/C2 closure addendum (commit `31f7e9f`), and `tests/test_d18_moving_frame.py::test_d18_prediction_and_window_latency_budgets` is a load-sensitive latency budget (`0.507 ms < 0.5 ms`) that passes when run alone on an idle host. Both files are outside D26 scope and were not modified. Audit report: `simulation/reports/d26_security_binding.md`.

**Input**: User description: "Task D26 - Secure socket binding — all PyBullet/daemon sockets restricted to `127.0.0.1` loopback. Reject non-loopback hosts (`0.0.0.0`, external IPs, etc.) with `ValueError`. Reference `simulation/robot_daemon.py`, `tests/test_d26_security.py`, and `simulation/reports/d26_security_binding.md`. Do not modify any existing module beyond the D26 scope."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Loopback-only daemon binding (Priority: P1)

The `RobotDaemon` MUST bind its TCP listener exclusively to the IPv4 loopback address `127.0.0.1`. Any attempt to configure a different bind address — including `0.0.0.0`, `localhost`, external IPv4 addresses, or IPv6 loopback (`::1`) — MUST be rejected at configuration time with a clear `ValueError`.

**Why this priority**: Binding to `0.0.0.0` or an external interface would expose the PyBullet command channel to the local network, violating the roadmap's zero-budget, air-gapped security posture and the D26 Gate 6 acceptance criterion.

**Independent Test**: Instantiate `DaemonConfig(bind_host="127.0.0.1")` — succeeds. Instantiate with any other host string — raises `ValueError("bind_host must be exactly 127.0.0.1")`.

**Acceptance Scenarios**:

1. **Given** a default `DaemonConfig()`, **When** inspected, **Then** `bind_host == "127.0.0.1"`.
2. **Given** `DaemonConfig(bind_host="0.0.0.0")`, **When** constructed, **Then** `ValueError` is raised with the exact message `bind_host must be exactly 127.0.0.1`.
3. **Given** `DaemonConfig(bind_host="192.168.1.10")`, **When** constructed, **Then** `ValueError` is raised.
4. **Given** `DaemonConfig(bind_host="localhost")`, **When** constructed, **Then** `ValueError` is raised (hostname resolution is not permitted; only the literal loopback IP).
5. **Given** `DaemonConfig(bind_host="::1")`, **When** constructed, **Then** `ValueError` is raised (IPv6 loopback is not permitted; the daemon is IPv4-only).

---

### User Story 2 - IPC packet guards reject oversized, malformed and stale commands (Priority: P2)

Every packet that reaches the daemon is decoded and validated before it can change daemon state: the byte-length guard rejects anything above `max_packet_bytes` without parsing it (`PACKET_TOO_LARGE`), the schema guard rejects any `schema_version` other than `3.1` (`UNSUPPORTED_SCHEMA`), and the field guards reject malformed `PICK_AND_PLACE`/`EMPTY_BIN` payloads (missing keys, ambiguous action, non-finite numbers, a zero `grasp_normal`, a `grasp_score` outside `[0, 1]`, a `target_bin` outside `1..4`, a `capacity_count` other than `25`, a `ttg_ms` below `1 ms`). Commands stamped in the future (`trigger_timestamp_ms > now_ms + 1000`) are rejected as `FUTURE_COMMAND` and commands whose deadline has already passed are rejected as `DEADLINE_EXPIRED`. A rejection never mutates daemon state and always produces a correlated rejected receipt carrying `command_id` when the packet provided one.

**Why this priority**: D26 is the Week 6 security day. A socket restricted to loopback still has to survive a malformed or hostile local client; an unbounded read or an unvalidated number would let a bug in Reza's IPC bridge wedge or corrupt the single-owner workcell.

**Independent Test**: Call `parse_command` with a payload one byte over `max_packet_bytes`, with a `schema_version` of `"3.0"`, with malformed JSON, and with an expired/future timestamp; assert the exact `CommandValidationError.code` and message fragment for each case.

**Acceptance Scenarios**:

1. **Given** a `DaemonConfig(max_packet_bytes=10)` and a 24-byte JSON payload, **When** `parse_command` is called, **Then** `CommandValidationError` is raised with `code == "PACKET_TOO_LARGE"` before the JSON is decoded.
2. **Given** a payload with `"schema_version": "3.0"`, **When** parsed, **Then** `CommandValidationError` is raised with `code == "UNSUPPORTED_SCHEMA"`.
3. **Given** a payload that is not UTF-8 or not JSON, **When** parsed, **Then** `CommandValidationError` is raised with the default `INVALID_PACKET` code.
4. **Given** an `EMPTY_BIN` packet that also carries `track_id` or `ttg_ms`, **When** parsed, **Then** it is rejected as an ambiguous `EMPTY_BIN` packet.
5. **Given** a `PICK_AND_PLACE` packet whose `trigger_timestamp_ms + ttg_ms` is already in the past, **When** parsed, **Then** `CommandValidationError` is raised with `code == "DEADLINE_EXPIRED"`.

---

### User Story 3 - Single-owner admission, duplicate suppression and safe fault latching (Priority: P3)

Only one operation may own the workcell at a time and only the daemon's owner thread may step PyBullet. A packet whose `command_id` was already used is rejected as `DUPLICATE` (bounded by the LRU receipt cache of `receipt_cache_entries`); a packet arriving while the daemon is not `IDLE` is rejected as `BUSY`, `ERROR` or `ESTOP` and is never queued; an `EMPTY_BIN` command with no configured handler is rejected as `UNAVAILABLE`. A running operation that exceeds its `ttg_ms` (pick) or `empty_bin_max_age_ms` (bin emptying) deadline terminates with a `DEADLINE_EXPIRED` receipt instead of hanging. `emergency_stop()` latches `ESTOP`, clears the queue and fails the active operation, and `reset()` requires explicit local authorization and is only legal from `ERROR` or `ESTOP`.

**Why this priority**: The loopback socket is still a concurrent surface (listener thread, per-client threads, owner thread). Without single-owner admission and latching, an unauthenticated local retry storm could interleave commands and corrupt the physics state that D26 is meant to protect.

**Independent Test**: Submit the same `command_id` twice, submit a second command during an active pick, and call `emergency_stop()` then `reset(authorized=False)` / `reset(authorized=True)`; assert the `DUPLICATE`/`BUSY`/`ESTOP` codes, the `PermissionError` and the `RuntimeError` paths.

**Acceptance Scenarios**:

1. **Given** a `command_id` that already produced a receipt, **When** a second packet reuses it, **Then** it is rejected with `error_code == "DUPLICATE"`.
2. **Given** an active pick, **When** another valid packet arrives, **Then** it is rejected with `error_code == "BUSY"` and the daemon state stays `EXECUTING_PICK`.
3. **Given** an `EMPTY_BIN` packet and a daemon without an `empty_bin_handler`, **When** received, **Then** it is rejected with `error_code == "UNAVAILABLE"`.
4. **Given** an accepted pick whose `ttg_ms` elapses without completion, **When** the owner thread observes the deadline, **Then** the operation completes with `status == "failed"`, `error_code == "DEADLINE_EXPIRED"` and the daemon enters `ERROR`.
5. **Given** a latched `ESTOP`, **When** `reset()` is called without `authorized=True`, **Then** `PermissionError` is raised; **When** called with `authorized=True`, **Then** the daemon returns to `IDLE`.

---

### User Story 4 - Auditable D26 evidence: security tests, audit report and no regressions (Priority: P4)

The D26 hardening is only accepted with evidence: `tests/test_d26_security.py` proves the loopback-only bind (the accepted host, the five rejected hosts and a live TCP connection on the bound address) and proves that the D26 size and deadline guards are intact, while `simulation/reports/d26_security_binding.md` records the executive summary, the audited modules (`simulation/robot_daemon.py`, plus the audited no-socket modules `simulation/closed_loop.py` and `simulation/world.py`), the enforced loopback guards including preserved D09 IPC compatibility, and the pytest results. No `D01-D25` test may regress.

**Why this priority**: D26 is `[Sync <-> Reza's D26 security audit]`: Reza's security audit needs a written record of what was enforced and what was audited, not only a passing test file.

**Independent Test**: Run `pytest tests/test_d26_security.py -q` and `pytest -q`, then read `simulation/reports/d26_security_binding.md`; assert the four sections are present and the recorded counts match the executed runs.

**Acceptance Scenarios**:

1. **Given** the repository, **When** `pytest tests/test_d26_security.py -q` runs, **Then** all D26 cases pass (8 parametrized cases from 4 test functions).
2. **Given** the repository, **When** `pytest -q` runs, **Then** `tests/test_d26_security.py` and the `D01-D25` tests around the daemon stay green (measured: `298 passed, 2 failed`, where the two failures - the `week_05_summary.md` heading assertion in `tests/test_d25_gate5_pipeline.py` and the load-sensitive `test_d18_prediction_and_window_latency_budgets` budget - are pre-existing and outside D26 scope, not regressions caused by D26).
3. **Given** `simulation/reports/d26_security_binding.md`, **When** read, **Then** it lists the enforced loopback check, the preserved D09 newline-delimited JSON protocol with its size and deadline guards, the audited modules and the pytest evidence.

---

### Edge Cases

- `bind_host` given as `127.0.0.2` or `127.1`: rejected, because only the literal string `127.0.0.1` is accepted; the daemon never resolves hostnames.
- `port=0`: allowed and used by the tests to obtain an ephemeral loopback port; a negative port, a port above `65535` or a `bool` is rejected with `ValueError`.
- A non-integer or non-positive `max_packet_bytes`, `accept_timeout_ms`, `ipc_transport_budget_ms`, `receipt_cache_entries` or `empty_bin_max_age_ms`: rejected with `ValueError("<name> must be a positive integer")`.
- A payload whose length equals `max_packet_bytes` exactly: accepted (the guard is strictly greater-than); one byte more is `PACKET_TOO_LARGE`.
- A client that sends several newline-delimited frames or never sends `\n`: only the bytes up to the first `\n` are parsed, and an oversized stream is rejected with a `PACKET_TOO_LARGE` receipt and the connection closed.
- `ttg_ms` sent as a float: accepted and rounded to the nearest millisecond; a value that rounds below `1 ms` is rejected.
- A client that disconnects before the terminal receipt: the send `OSError` is swallowed and the daemon still resolves the operation, so the state cannot stick in `EXECUTING_PICK`.
- An `ESTOP` latched while a pick is in flight: the active operation fails with `ESTOP`, the queued commands are dropped and the daemon refuses further commands until an authorized `reset()`.
- The workcell (`simulation/world.py`) and the closed-loop orchestrator (`simulation/closed_loop.py`) open no sockets, so the loopback rule covers every listener in the simulation package.
- `daemon.close()` while a client is connected: the listener is closed, the accept and owner threads join within 2 s and the daemon-owned workcell is disconnected.

---

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: `simulation/robot_daemon.py` MUST define `DaemonConfig.bind_host` with the literal default `"127.0.0.1"` and MUST validate it in `__post_init__`, raising `ValueError("bind_host must be exactly 127.0.0.1")` for every other value - including `0.0.0.0`, the hostname `localhost`, external IPv4 addresses and IPv6 loopback `::1`.
- **FR-002**: The daemon MUST create its listener as `socket.AF_INET`/`SOCK_STREAM` and bind it to `(config.bind_host, config.port)` only; no wildcard bind, no hostname resolution and no IPv6 socket may exist anywhere in the simulation package (audited: `simulation/world.py` and `simulation/closed_loop.py` open no sockets or RPC listeners).
- **FR-003**: `DaemonConfig` MUST validate `port` as an integer in `0..65535` (`0` = ephemeral port for tests, `bool` rejected) and MUST validate `max_packet_bytes`, `accept_timeout_ms`, `ipc_transport_budget_ms`, `receipt_cache_entries` and `empty_bin_max_age_ms` as positive integers, raising `ValueError` with the field name in the message.
- **FR-004**: The D09 IPC contract MUST remain intact: newline-delimited UTF-8 JSON over the loopback socket, `schema_version == "3.1"`, the `PICK_AND_PLACE` and `EMPTY_BIN` packet shapes with their existing field names, and the local receipt shape (`schema_version`, `receipt_id`, `command_id`, `command_type`, `status`, `state`, `observed_at_ms`, `joint_state`, optional `error_code` and `message`).
- **FR-005**: `parse_command` MUST reject any payload larger than `config.max_packet_bytes` with `CommandValidationError(code="PACKET_TOO_LARGE")` without decoding it, and the socket reader MUST return a `rejected` receipt with `error_code == "PACKET_TOO_LARGE"` for an oversized stream.
- **FR-006**: `parse_command` MUST reject: non-UTF-8 or non-JSON payloads (`INVALID_PACKET`), non-object packets, a `schema_version` other than `"3.1"` (`UNSUPPORTED_SCHEMA`), a missing or blank `command_id`, unsupported or ambiguous actions (`EMPTY_BIN` carrying pick fields, or an unknown action), missing required fields, non-finite numbers, a `grasp_normal` with zero norm, a `grasp_score` outside `[0, 1]`, a `target_bin` outside `1..4`, a `capacity_count` other than `25` and a `ttg_ms` below `1 ms`.
- **FR-007**: `parse_command` MUST reject a `trigger_timestamp_ms` more than `1000 ms` in the future with `code="FUTURE_COMMAND"` and MUST reject already-expired commands with `code="DEADLINE_EXPIRED"` (a pick when `now_ms > trigger_timestamp_ms + ttg_ms`, an empty-bin command when `now_ms - trigger_timestamp_ms > empty_bin_max_age_ms`).
- **FR-008**: The daemon MUST reject a reused `command_id` with `error_code="DUPLICATE"`, remembering receipts in a bounded LRU cache of `receipt_cache_entries`, and MUST reject any command received while the state is not `IDLE` with `BUSY`, `ERROR` or `ESTOP` respectively - such commands are never queued and never mutate the active operation.
- **FR-009**: The daemon MUST allow at most one active operation, MUST run `Workcell.step()` on the owner thread only, and MUST terminate an operation that exceeds its deadline (`ttg_ms` for picks, `empty_bin_max_age_ms` for bin emptying) with a `status == "failed"`, `error_code == "DEADLINE_EXPIRED"` terminal receipt and state `ERROR`.
- **FR-010**: `RobotDaemon.emergency_stop()` MUST latch `ESTOP`, clear the command queue and fail the active operation with `error_code == "ESTOP"`; `RobotDaemon.reset()` MUST raise `PermissionError` unless `authorized=True` and MUST raise `RuntimeError` unless the state is `ERROR` or `ESTOP`.
- **FR-011**: `tests/test_d26_security.py` MUST verify the loopback-only bind (default host accepted, five unsafe hosts rejected with the exact message, a started daemon accepting a real TCP connection on its bound address) and MUST verify that the D26 size guard is intact (`PACKET_TOO_LARGE`).
- **FR-012**: `simulation/reports/d26_security_binding.md` MUST record the executive summary, the audited modules, the enforced loopback guards with the preserved D09 IPC compatibility, and the executed pytest verification results.
- **FR-013**: D26 MUST NOT modify D01-D25 behaviour, MUST NOT add a second picking arm, a SQLite database or a new third-party dependency, and MUST NOT implement D27 or later work while leaving every `D01-D25` test passing.

### Key Entities *(include if feature involves data)*

- **DaemonConfig**: Immutable, validated local service settings - `bind_host` (fixed to `"127.0.0.1"`), `port`, `max_packet_bytes`, `accept_timeout_ms`, `ipc_transport_budget_ms`, `receipt_cache_entries` and `empty_bin_max_age_ms`.
- **PickAndPlaceCommand** / **EmptyBinCommand**: The two validated v3.1 robot commands; both carry `schema_version`, `command_id`, `target_bin`, `trigger_timestamp_ms` and `command_type`, and the pick command additionally carries `track_id`, `grasp_position_mm`, `grasp_normal`, `grasp_score` and `ttg_ms`.
- **CommandValidationError**: `ValueError` subclass carrying the machine-readable `code` (`INVALID_PACKET`, `PACKET_TOO_LARGE`, `UNSUPPORTED_SCHEMA`, `FUTURE_COMMAND`, `DEADLINE_EXPIRED`) and the optional `command_id` used to correlate the rejected receipt.
- **CommandReceipt**: Wire record with `schema_version`, `receipt_id`, `command_id`, `command_type`, `status` (`accepted`, `rejected`, `completed`, `failed`), `state`, `observed_at_ms`, `joint_state` and optional `error_code`/`message`.
- **ActiveOperation**: The single admitted command with its acceptance timestamp, deadline (`ttg_ms` or `empty_bin_max_age_ms`) and workcell reference owned by the owner thread.
- **RobotDaemonState**: `IDLE`, `EXECUTING_PICK`, `EMPTYING_BIN`, `ERROR`, `ESTOP`.
- **RobotDaemon**: Loopback listener plus single-owner workcell driver exposing `start()`, `address`, `state`, `complete_active()`, `emergency_stop()`, `reset()` and `close()`.

---

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: `DaemonConfig()` defaults to `bind_host == "127.0.0.1"`, and each of `0.0.0.0`, `localhost`, `192.168.1.1`, `10.0.0.1` and `::1` raises `ValueError` with the message `bind_host must be exactly 127.0.0.1`.
- **SC-002**: A started `RobotDaemon` reports a loopback listening address and accepts a real TCP connection on it (proved by `test_robot_daemon_binds_exclusively_to_loopback`).
- **SC-003**: An oversized packet is rejected as `PACKET_TOO_LARGE` before any parsing, and the D09 size and deadline guards remain intact.
- **SC-004**: `pytest tests/test_d26_security.py -q` passes all 8 parametrized cases (4 test functions) with zero failures.
- **SC-005**: The full project suite `pytest -q` shows no D26 regression: measured `298 passed, 2 failed` at documentation time, with the two failures pre-existing and outside D26 scope (the `week_05_summary.md` heading assertion in `tests/test_d25_gate5_pipeline.py`, and the load-sensitive `test_d18_prediction_and_window_latency_budgets` budget that passes when run alone on an idle host), and every `tests/test_d09_daemon.py` and `tests/test_d26_security.py` case green.
- **SC-006**: `simulation/reports/d26_security_binding.md` exists and records the executive summary, the audited modules, the enforced loopback guards with the preserved D09 IPC compatibility, and the pytest evidence.
- **SC-007**: No new third-party dependency, no SQLite database, no second picking arm and no new Pylance/type diagnostics in the touched module or test.

## Assumptions

- The roadmap states D26 as "all PyBullet sockets restricted to `localhost`"; this project reads that as the literal IPv4 loopback address `127.0.0.1` and rejects the hostname `localhost` as well, because name resolution could be redirected (hosts file) and the D09 daemon listener is `AF_INET` only, so `::1` would not be a valid bind target.
- The D09 daemon and its v3.1 IPC wire contract are the only socket surface in the simulation package; `simulation/world.py` and `simulation/closed_loop.py` were audited and confirmed to open no sockets or RPC listeners, and PyBullet is used in-process (`DIRECT`/GUI physics server), not over a network.
- D26 is hardening of the existing local daemon, not a new service: no authentication layer, TLS, or JWT handling is added here (the `.env` JWT belongs to Reza's FastAPI backend, Gate 5/6 boundary).
- Loopback-only binding is verified on the local Windows laptop with the repository's pytest; the live-connection test uses an ephemeral port (`port=0`) so it never collides with a running daemon.
- The Bandit/Ruff cleanliness criterion of the Week 6 Gate is a D30 gate item and is not claimed by D26.
- D27 (safe sim pause hook), D28 (memory profiling) and D29 (100-item ingestion burst) remain out of scope for D26.
