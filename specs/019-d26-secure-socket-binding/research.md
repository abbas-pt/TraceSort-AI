# Research: Task D26 - Secure Socket Binding & IPC Hardening (Gate 6)

**Feature**: `019-d26-secure-socket-binding` | **Date**: 2026-12-19 | **Plan**: [plan.md](./plan.md)

## Decision 1 - Literal `127.0.0.1` instead of the hostname `localhost`

**Choice**: Pin `DaemonConfig.bind_host` to the literal IPv4 loopback string `"127.0.0.1"` and reject every other value (`0.0.0.0`, `localhost`, external IPv4 such as `192.168.1.1`/`10.0.0.1`, IPv6 `::1`) in `__post_init__` with `ValueError("bind_host must be exactly 127.0.0.1")`.

**Why**: The roadmap says "all PyBullet sockets restricted to `localhost`". A hostname is resolved through the OS resolver, which reads a writable `hosts` file and can return `::1` or an unrelated address; the D09 listener is `AF_INET` (IPv4) only. Comparing the literal string is a total, side-effect-free check that cannot be influenced by resolver state, and it fails closed at configuration time - before any socket exists.

**Rejected**: Resolving the host with `socket.gethostbyname` and checking `ipaddress.ip_address(...).is_loopback` (resolver round-trip, accepts `127.0.0.2` and could be poisoned), accepting `localhost`/`::1` (requires a dual-stack `AF_INET6` listener), and validating only at `bind()` time (the failure would surface after threads and a workcell are already created).

## Decision 2 - IPv4-only listener created in `start()`, no wildcard fallback

**Choice**: `RobotDaemon.start()` creates exactly one `socket(AF_INET, SOCK_STREAM)` listener, sets `SO_REUSEADDR`, binds `(self.config.bind_host, self.config.port)` and calls `listen(16)` with a `0.1 s` accept timeout. No other socket is created in the daemon or in the simulation package.

**Why**: One listener, bound once, is the smallest auditable surface. `SO_REUSEADDR` keeps the D09 restart behaviour (and the test suite) reliable on Windows, and the accept timeout lets the accept loop observe the stop event without busy-spinning.

**Rejected**: Listening on `""`/`0.0.0.0` and filtering peers after `accept()` (the port is still exposed and reachable), a Unix domain socket (not portable to the Windows target), and UDP discovery (no D09 need, and any broadcast socket would violate the loopback rule).

## Decision 3 - Audit the whole package for sockets, not only the daemon

**Choice**: Audit `simulation/world.py` and `simulation/closed_loop.py` (and the rest of `simulation/`) for socket, RPC or bind calls and record the result in `simulation/reports/d26_security_binding.md`. Both open no network sockets; PyBullet runs in-process (`DIRECT` or GUI physics server), so the daemon is the only listener.

**Why**: "All PyBullet sockets restricted to `localhost`" is a property of the whole package, not of one class. An audit line in the report is what Reza's security audit can actually check.

**Rejected**: Only testing `DaemonConfig` (would miss a future socket added elsewhere) and adding a runtime firewall/monkey-patch (inline blocking would hide the problem instead of documenting it).

## Decision 4 - Keep the size guard ahead of every decoder

**Choice**: `parse_command` checks `len(payload) > config.max_packet_bytes` on the raw bytes (and on the UTF-8 encoding of a `str`) before `json.loads`, raising `CommandValidationError("packet exceeds maximum size", code="PACKET_TOO_LARGE")`. The socket reader reads at most `max_packet_bytes + 1` bytes, splits on the first `\n`, and returns a `rejected` receipt with `error_code == "PACKET_TOO_LARGE"` when the accumulated stream exceeds the limit.

**Why**: Decoding an unbounded payload is the classic local denial-of-service vector, and the D09 read loop must not be able to buffer without bound. Checking the raw length first means the guard costs one `len()` call and no allocation.

**Rejected**: Relying on the socket `recv` size alone (a client can stream many chunks), truncating the payload and parsing what fits (silently accepts a corrupted command), and JSON-parsing then measuring (the expensive step happens first).

## Decision 5 - Guard precedence: schema, identity, shape, values, time

**Choice**: Fixed evaluation order in `parse_command`: (1) size; (2) UTF-8/JSON decode (`INVALID_PACKET`); (3) object check; (4) `schema_version == "3.1"` (`UNSUPPORTED_SCHEMA`); (5) `command_id` present and non-blank; (6) action dispatch and ambiguity check (`EMPTY_BIN` carrying pick fields, or an unknown action, is rejected); (7) required-field presence; (8) per-field value validation (`target_bin` in `1..4`, `capacity_count == 25`, finite numbers, non-zero `grasp_normal`, `grasp_score` in `[0, 1]`, `ttg_ms >= 1 ms`); (9) time guards (`FUTURE_COMMAND` then `DEADLINE_EXPIRED`).

**Why**: Cheap structural checks come before per-field work, and identity (`command_id`) is extracted as early as possible so every later rejection can still be correlated in the receipt. Time guards run last because they depend on a valid `trigger_timestamp_ms` and `ttg_ms`.

**Rejected**: Validating values first (a mismatched schema would be reported with confusing field errors) and rejecting time-stamps before identity (loses the receipt correlation).

## Decision 6 - Bounded duplicate-receipt cache instead of unbounded history

**Choice**: Keep a `collections.OrderedDict` LRU of at most `receipt_cache_entries` (default `256`) receipts keyed by `command_id`; a reused id is rejected with `error_code == "DUPLICATE"` and the cache is trimmed from the front after every insert.

**Why**: Replay protection is required for a restarted client that resends the same `PICK_AND_PLACE`, and an unbounded dict is a memory leak (D28 measures memory). Bounding it at `256` gives idempotency across a realistic retry window at a fixed cost of a few hundred small dicts.

**Rejected**: Unbounded history (unbounded growth), no cache at all (a retried command would run the pick twice), and a SQLite table (forbidden - single database owned by Reza's backend).

## Decision 7 - Single-owner admission, deadline enforcement and `ESTOP` latching

**Choice**: The daemon admits a command only from `IDLE` (`BUSY`/`ERROR`/`ESTOP` otherwise, `UNAVAILABLE` when an `EMPTY_BIN` has no handler), reserves the state atomically with validation under `self._lock`, and dispatches the accepted command to the owner thread after the `accepted` receipt has been written (preserving wire order). Only the owner thread calls `Workcell.step()`. An operation that passes its `deadline_monotonic` completes with `status == "failed"`, `error_code == "DEADLINE_EXPIRED"` and state `ERROR`. `emergency_stop()` latches `ESTOP`, clears the queue and fails the active operation with `ESTOP`; `reset()` requires `authorized=True` (`PermissionError` otherwise) and is legal only from `ERROR`/`ESTOP` (`RuntimeError` otherwise).

**Why**: The socket is a concurrent surface - listener thread, one thread per client, one owner thread - so state transitions must be atomic with validation, and only one thread may touch PyBullet. Latching `ESTOP` without an implicit auto-reset mirrors the safety expectation of a physical e-stop, and the authorization flag keeps a local client from clearing it blindly.

**Rejected**: Starting the operation before the receipt is written (races the client's response ordering), allowing `reset()` from `IDLE` (would mask a stuck state), and re-enabling the daemon automatically after an `ESTOP` (unsafe without operator confirmation).

## Decision 8 - Evidence in code, report and Spec-Kit

**Choice**: `tests/test_d26_security.py` covers exactly four behaviours - the accepted bind host, the five rejected hosts (parametrized), a live daemon accepting a real TCP connection on its bound address, and the intact size/deadline guards (`PACKET_TOO_LARGE`) - and `simulation/reports/d26_security_binding.md` records the executive summary, the audited modules, the enforced loopback guards (including preserved D09 IPC compatibility) and the pytest results. This Spec-Kit folder (`spec.md`, `plan.md`, `research.md`, `data-model.md`, `quickstart.md`, `contracts/`, `checklists/`, `tasks.md`) documents the requirement, design and tasks.

**Why**: D26 is `[Sync <-> Reza's D26 security audit]` and a Track A day: the audit needs a written statement of what is enforced, what was audited and what was verified, and the Week 6 chain needs a Spec-Kit record consistent with `013`-`018`.

**Rejected**: An inline comment in the module only (not reviewable by Reza's audit), duplicating the whole D09 test module (the D09 behaviour is already covered by `tests/test_d09_daemon.py`; D26 only needs the security delta), and claiming the Bandit/Ruff clean-up here (that is the D30 Gate 6 review).

## Open Items

- The literal-loopback interpretation of the roadmap's `localhost` is a documented D26 decision, not a roadmap change; if Reza's audit requires the hostname to be accepted, a dual-stack listener would be a separate, later change.
- D27 (safe sim pause hook), D28 (sim memory profiling) and D29 (100-item ingestion burst) are deliberately not covered by this research or the plan.
- The Week 6 summary (`simulation/reports/week_06_summary.md`) is generated at D30, not at D26.
