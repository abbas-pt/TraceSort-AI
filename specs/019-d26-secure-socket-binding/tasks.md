# Tasks: Task D26 - Secure Socket Binding & IPC Hardening (Gate 6)

**Input**: Design documents from `/specs/019-d26-secure-socket-binding/`

**Prerequisites**: `plan.md`, `spec.md`, `research.md`, `data-model.md`, `contracts/d26_socket_binding_api.md`, `quickstart.md`

**Tests**: REQUIRED. The roadmap mandates `pytest` for D26; the security test module is written alongside the hardening.

**Organization**: Tasks are grouped by user story (US1-US4) so the loopback bind, the IPC packet guards, the single-owner admission and the audit evidence are independently verifiable.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files or independent test regions)
- **[Story]**: US1, US2, US3, US4
- Exact file paths are included in every task.

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Confirm the D26 scope and the audited socket surface without touching D01-D25 behaviour.

- [X] T001 Audit `simulation/` for every socket, bind, listen or RPC call and confirm `simulation/robot_daemon.py` is the only listener (`simulation/world.py` and `simulation/closed_loop.py` open none).
- [X] T002 [P] Create `tests/test_d26_security.py` importing `DaemonConfig`, `RobotDaemon`, `parse_command` and `CommandValidationError` from `simulation.robot_daemon`.
- [X] T003 [P] Confirm no new third-party dependency, no PyBullet import on the parsing path, no SQLite database and no second picking arm.

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: The validated configuration field that every story depends on.

**CRITICAL**: US1-US4 depend on this phase.

- [X] T004 Pin `DaemonConfig.bind_host` to the literal default `"127.0.0.1"` in `simulation/robot_daemon.py`.
- [X] T005 Add the `__post_init__` bind guard raising `ValueError("bind_host must be exactly 127.0.0.1")` for any other value, ahead of the `port` and positive-integer checks.
- [X] T006 Keep the `port` (`0..65535`, `bool` rejected) and positive-integer validation for `max_packet_bytes`, `accept_timeout_ms`, `ipc_transport_budget_ms`, `receipt_cache_entries` and `empty_bin_max_age_ms`.

**Checkpoint**: No socket can be created from an unvalidated or non-loopback configuration.

---

## Phase 3: User Story 1 - Loopback-only daemon binding (Priority: P1) MVP

**Goal**: The listener binds `127.0.0.1` only and the bind host rule is proven by tests.

**Independent Test**: `DaemonConfig()` yields `127.0.0.1`; the five unsafe hosts raise the exact `ValueError`; a started daemon accepts a real TCP connection on its bound address.

### Tests for User Story 1

- [X] T007 [P] [US1] Add `test_daemon_config_bind_host_exclusively_loopback` in `tests/test_d26_security.py`.
- [X] T008 [P] [US1] Add `test_daemon_config_rejects_non_loopback_hosts` parametrized over `0.0.0.0`, `localhost`, `192.168.1.1`, `10.0.0.1` and `::1`, matching `bind_host must be exactly 127.0.0.1`.
- [X] T009 [P] [US1] Add `test_robot_daemon_binds_exclusively_to_loopback` starting a daemon on `port=0` and connecting with `socket.create_connection`.

### Implementation for User Story 1

- [X] T010 [US1] Create the single `socket(AF_INET, SOCK_STREAM)` listener in `RobotDaemon.start()`, set `SO_REUSEADDR`, bind `(config.bind_host, config.port)`, `listen(16)` and apply the `accept_timeout_ms` timeout.
- [X] T011 [US1] Expose `RobotDaemon.address` returning the bound `(host, port)` and raising `RuntimeError("daemon is not started")` before `start()`.

**Checkpoint**: The daemon can only ever listen on IPv4 loopback.

---

## Phase 4: User Story 2 - IPC packet guards (Priority: P2)

**Goal**: Oversized, malformed and stale packets are rejected before they can mutate daemon state.

**Independent Test**: `parse_command` with an over-size payload, a wrong `schema_version`, malformed JSON and an expired timestamp returns the documented error codes and messages.

### Tests for User Story 2

- [X] T012 [P] [US2] Add `test_d26_size_and_deadline_guards_intact` asserting `PACKET_TOO_LARGE` for a payload above `max_packet_bytes=10` in `tests/test_d26_security.py`.
- [X] T013 [P] [US2] Keep the existing D09 packet-guard coverage in `tests/test_d09_daemon.py` green (no modification to that module).

### Implementation for User Story 2

- [X] T014 [US2] Keep the raw-size guard ahead of `json.loads` in `parse_command` (`PACKET_TOO_LARGE`) and the bounded socket read (`max_packet_bytes + 1`, first `\n`) with an oversized-stream `PACKET_TOO_LARGE` receipt.
- [X] T015 [US2] Keep the decode/schema/identity/shape/value/time guard order (`INVALID_PACKET`, `UNSUPPORTED_SCHEMA`, missing or blank `command_id`, ambiguous action, missing fields, finite-number/vector/bin/capacity/ttg checks, `FUTURE_COMMAND`, `DEADLINE_EXPIRED`).

**Checkpoint**: No packet can reach the workcell without passing every guard.

---

## Phase 5: User Story 3 - Single-owner admission and fault latching (Priority: P3)

**Goal**: One active operation at a time, replay suppression, deadline enforcement and a latched `ESTOP` with authorized-only reset.

**Independent Test**: `tests/test_d09_daemon.py` proves `DUPLICATE`, `BUSY`, `UNAVAILABLE`, `DEADLINE_EXPIRED`, `ESTOP` and the `reset()` `PermissionError`/`RuntimeError` paths; D26 keeps them intact.

### Tests for User Story 3

- [X] T016 [P] [US3] Confirm the D09 admission/duplicate/deadline/`ESTOP` tests in `tests/test_d09_daemon.py` still pass unchanged.
- [X] T017 [P] [US3] Confirm the D26 test module does not duplicate D09 coverage and adds no D27+ behaviour.

### Implementation for User Story 3

- [X] T018 [US3] Keep atomic state reservation with validation under `_lock`, the `accepted`-before-dispatch wire ordering and the bounded `OrderedDict` LRU receipt cache (`receipt_cache_entries`, `DUPLICATE`).
- [X] T019 [US3] Keep the single owner thread as the only `Workcell.step()` caller with per-operation `deadline_monotonic` enforcement (`DEADLINE_EXPIRED`, state `ERROR`).
- [X] T020 [US3] Keep `emergency_stop()` latching `ESTOP`, clearing the queue and failing the active operation, and `reset()` requiring `authorized=True` from `ERROR`/`ESTOP` only.

**Checkpoint**: Admission control, deadlines and the e-stop latch are preserved under the hardened bind.

---

## Phase 6: User Story 4 - D26 audit evidence (Priority: P4)

**Goal**: The security posture and its verification are written down for Reza's audit.

- [X] T021 [US4] Write `simulation/reports/d26_security_binding.md` with the executive summary, the audited modules, the enforced loopback guards (including the preserved D09 IPC compatibility) and the pytest results.
- [X] T022 [US4] Record the `localhost` -> literal `127.0.0.1` interpretation in the audit report and in `spec.md` Assumptions.
- [X] T023 [US4] Produce the Spec-Kit set for `019-d26-secure-socket-binding` (`spec.md`, `plan.md`, `research.md`, `data-model.md`, `quickstart.md`, `contracts/d26_socket_binding_api.md`, `checklists/requirements.md`, `tasks.md`).

**Checkpoint**: The D26 evidence chain is complete and auditable.

---

## Phase 7: Polish & Cross-Cutting Concerns

- [X] T024 [P] Run `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest tests/test_d26_security.py -q` and record the exact D26 pass count (`8 passed`).
- [X] T025 Run `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q` and record the measured state: `298 passed, 2 failed`; neither failure is a D26 regression (`tests/test_d25_gate5_pipeline.py::test_d25_reports_exist_with_gate5_evidence` expects the pre-addendum `week_05_summary.md` heading numbering, and `tests/test_d18_moving_frame.py::test_d18_prediction_and_window_latency_budgets` is a load-sensitive `0.5 ms` window budget that passes when run alone on an idle host).
- [X] T026 [P] Audit scope: no `D01-D25` behaviour change, no SQLite database, no second picking arm, no new dependency, no D27+ code and no Pylance/type diagnostics in the touched module or test.

---

## Dependencies & Execution Order

- **Setup (Phase 1)**: starts immediately.
- **Foundational (Phase 2)**: blocks every user story.
- **US1 (Phase 3)**: MVP; blocks the live-connection evidence.
- **US2 (Phase 4)**: depends on the validated configuration (Phase 2).
- **US3 (Phase 5)**: depends on the listener and the guards.
- **US4 (Phase 6)**: depends on the US1-US3 evidence.
- **Polish (Phase 7)**: depends on all stories.

## Notes

- [P] tasks touch different files or independent test regions.
- All `D01-D25` modules stay behaviour-identical; D26 only tightens the bind configuration and documents the guards.
- No existing test may be modified; `tests/test_d26_security.py` is additive.
- D27 (safe sim pause hook) is not started by this task set.
