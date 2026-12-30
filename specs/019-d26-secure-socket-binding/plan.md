# Implementation Plan: Task D26 - Secure Socket Binding & IPC Hardening (Gate 6)

**Branch**: `019-d26-secure-socket-binding` | **Date**: 2026-12-19 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `/specs/019-d26-secure-socket-binding/spec.md`

## Summary

Harden the existing D09 loopback daemon (`simulation/robot_daemon.py`) so the PyBullet command channel can never be exposed beyond the local machine. `DaemonConfig.bind_host` is fixed at the literal IPv4 loopback address `127.0.0.1` and validated in `__post_init__`, so `0.0.0.0`, `localhost`, any external IPv4 address and IPv6 `::1` raise `ValueError("bind_host must be exactly 127.0.0.1")` at configuration time, before a socket exists. `RobotDaemon.start()` creates a single `AF_INET`/`SOCK_STREAM` listener bound to that pair, with `SO_REUSEADDR` for fast restart, and keeps the D09 IPC contract unchanged: newline-delimited UTF-8 JSON, `schema_version == "3.1"`, the `PICK_AND_PLACE`/`EMPTY_BIN` packet shapes, the correlated receipt, the `max_packet_bytes` read guard (`PACKET_TOO_LARGE`), the schema/timestamp/field guards (`UNSUPPORTED_SCHEMA`, `FUTURE_COMMAND`, `DEADLINE_EXPIRED`, `INVALID_PACKET`), the bounded LRU duplicate-receipt cache (`DUPLICATE`), single-owner admission (`BUSY`/`ERROR`/`ESTOP`/`UNAVAILABLE`) and the `ESTOP` latch with authorized-only `reset()`. Verification lives in `tests/test_d26_security.py` (4 test functions / 8 parametrized cases) and the audit record in `simulation/reports/d26_security_binding.md`. No D01-D25 module behaviour, dependency, database or second picking arm is touched.

## Technical Context

**Language/Version**: Python 3.10.1 (`D:\TraceSort-Data\.venv`)

**Primary Dependencies**: Standard library only - `socket`, `threading`, `json`, `dataclasses`, `enum`, `math`, `time`, `uuid`, `collections`, `argparse`, `pathlib` - plus `pytest` for verification. PyBullet is imported lazily inside `RobotDaemon._begin_operation()` and the workcell, never on the packet-parsing path.

**Storage**: No database. Receipts live in a bounded in-memory `OrderedDict` LRU (`receipt_cache_entries`, default `256`). The only file artifact is the Markdown audit report `simulation/reports/d26_security_binding.md`.

**Testing**: `pytest` (`pytest.ini` sets `pythonpath = .`), run as `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q`.

**Target Platform**: Local Windows laptop, CPU only, offline, zero budget.

**Project Type**: Single Python simulation library (`simulation/`) with tests in `tests/`.

**Performance Goals**: Hold the D09 budgets - IPC round trip `< 2 ms` (`ipc_transport_budget_ms = 2`), owner loop cadence of the workcell `time_step` (`1/240 s`) with a `2 ms` idle sleep, listener `accept_timeout_ms = 100`, and the pick `ttg_ms` / `empty_bin_max_age_ms = 30000` deadline guards.

**Constraints**: D09 v3.1 wire contract unchanged; loopback only (`127.0.0.1`, IPv4); no new third-party dependency; no second picking arm; no SQLite; every invalid configuration raises `ValueError` with a specific message.

**Scale/Scope**: One hardened daemon module, one security test module, one audit report and this Spec-Kit folder. No new production module is introduced.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Gate | Status | Evidence |
|---|---|---|
| I. Zero-Budget Execution | PASS | Standard-library socket/threading hardening; no paid service, no new dependency. |
| II. PyBullet Owns All Physics | PASS | D26 only constrains where the command channel binds and what it accepts; physics stays in `Workcell.step()` on the owner thread. |
| III. Two-Arm Scope Only | PASS | Single primary UR5 picking arm; no new arm code or assets. |
| IV. Heavy Data on HDD | PASS | No datasets or checkpoints; the only artifact is a small Markdown audit report. |
| V. Pytest for Every Code Task | PASS | New `tests/test_d26_security.py` plus a full-suite regression run. |
| Single SQLite database | PASS | No storage layer touched; receipts are in-memory. |
| Day-level scope discipline | PASS | Scope limited to D26 (loopback binding and IPC hardening); D27-D29 untouched. |
| Automatic Weekly Summary Rule | PASS | Week 6 summary is a D30 (Gate 6) deliverable; D26 does not claim it. |
| Open Item honesty | PASS | `localhost` is interpreted as the literal IPv4 loopback; the interpretation is recorded in `spec.md` Assumptions and in the audit report. |
| v3.1 contract fidelity | PASS | Packet and receipt shapes, field names and existing error codes are unchanged; D26 only adds the bind guard. |

**Result**: No violations; Complexity Tracking records only the Spec-Kit artifact note.

## Project Structure

### Documentation (this feature)

```text
specs/019-d26-secure-socket-binding/
├── plan.md              # This file
├── research.md          # Phase 0 output: bind, IPC and audit decisions
├── data-model.md        # Phase 1 output: entities, validation and wire contracts
├── quickstart.md        # Phase 1 output: runnable validation guide
├── contracts/           # Phase 1 output: public API contract
│   └── d26_socket_binding_api.md
├── checklists/
│   └── requirements.md  # Phase 2 output: requirement quality checklist
└── tasks.md             # Phase 3 output
```

### Source Code (repository root)

```text
simulation/
├── robot_daemon.py            # D09 module, hardened within D26 scope (bind guard + IPC guards)
├── world.py                   # audited: opens no sockets
├── closed_loop.py             # audited: opens no sockets
└── reports/
    └── d26_security_binding.md    # D26 NEW security audit record

tests/
├── test_d09_daemon.py         # unchanged
├── test_d26_security.py       # D26 NEW security test module
└── ...                        # all other existing tests unchanged
```

**Structure Decision**: The repository is a single Python simulation project. D26 adds no production module: it hardens the existing D09 daemon in place, adds exactly one security test module under `tests/`, one Markdown audit report under `simulation/reports/` and this Spec-Kit folder, matching the D01-D25 convention. Because the change is a tightening of an existing validated configuration field, the D09 test module keeps passing unchanged.

## Phase 0 / Phase 1 Outputs

- `research.md` records the eight D26 decisions (literal IPv4 loopback vs `localhost`, IPv4-only listener, bind-before-listen with no wildcard fallback, size guard ordering, schema/timestamp/field guard precedence, bounded duplicate-receipt cache, single-owner admission and `ESTOP` latching, audit-and-report evidence) with rejected alternatives.
- `data-model.md` records every entity, field validation rule and the packet/receipt wire contracts.
- `contracts/d26_socket_binding_api.md` records the public call signatures, receipt shapes and error code contract.
- `quickstart.md` records the runnable validation commands and expected outcomes.

## Complexity Tracking

| Violation | Why Needed | Simpler Alternative Rejected Because |
|-----------|------------|-------------------------------------|
| Full Spec-Kit artifact set for a hardening day | The roadmap routes D26 through Track A (full lifecycle) and the Week 6 artifact chain (`018`-`020`) documents the Gate 6 security posture for Reza's audit. | Skipping the artifacts would break the Week 6 documentation chain and leave the loopback rule undocumented outside the report; only documentation is added, no scope or code beyond D26. |
| Interpreting the roadmap's `localhost` as the literal IPv4 `127.0.0.1` | Name resolution can be redirected and the D09 listener is `AF_INET` only, so `::1` could not be bound by the same socket. | Accepting `localhost`/`::1` would require a dual-stack listener and a DNS trust assumption, and rejecting them is the stricter reading of "restricted to localhost". |

**Post-design re-check**: PASS after Phase 1 design. The design adds no dependency, no physics, no second picking arm, no database and no D27+ scope; loopback-only binding, packet guards, admission control and audit evidence are all verifiable with `pytest`.
