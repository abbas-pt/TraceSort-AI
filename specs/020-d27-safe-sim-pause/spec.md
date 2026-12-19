# Feature Specification: Task D27 - Safe Sim Pause Hook (Clean State Suspend/Resume)

**Feature Branch**: `020-d27-safe-sim-pause`

**Created**: 2026-12-19

**Status**: Specification phase — D27 is a Track A day (Full Spec-Kit Lifecycle) per the roadmap section 0.1 (`D27 ... D27, D28, D29` are listed as full-lifecycle days). No D27 code exists yet: this Spec-Kit set (`spec.md`, `plan.md`, `research.md`, `data-model.md`, `quickstart.md`, `contracts/`, `checklists/`, `tasks.md`) is produced first and the implementation follows the task list.

**Verification**: Pending — not yet implemented. Planned verification: `pytest tests/test_d27_sim_pause.py -q` (D27 test module, new) plus the full `pytest -q` regression. Measured baseline at specification time: `300` tests collected, `298 passed, 2 failed`; the two failures are pre-existing and unrelated to D27 (`tests/test_d25_gate5_pipeline.py::test_d25_reports_exist_with_gate5_evidence` expects the pre-addendum `week_05_summary.md` heading numbering, and `tests/test_d18_moving_frame.py::test_d18_prediction_and_window_latency_budgets` is a load-sensitive `0.5 ms` window budget that passes when run alone on an idle host). Evidence artifact: `simulation/reports/d27_safe_pause_report.md` (new).

**Input**: User description: "Task D27 - Safe sim pause hook: clean `pause()` / `resume()` / `is_paused` suspend/resume without corrupting simulation state, keeping D09 IPC compatibility intact. Round-trip the roadmap line `D27 Safe sim pause hook — clean state suspend/resume + pytest [Share -> Reza]`. Reference `simulation/robot_daemon.py` (D09/D26 daemon), `simulation/world.py` (`Workcell.step()`), `simulation/closed_loop.py` and `tests/test_d09_daemon.py`. Do not modify `simulation/robot_daemon.py`, `tests/test_d26_security.py`, `simulation/reports/d26_security_binding.md`, `simulation/train_obb.py`, `d13_yolo11_obb_colab.ipynb` or `simulation/paths.py`. Do not implement D28 (memory profiling) or D29 (100-item burst)."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Pause and resume without corrupting simulation state (Priority: P1)

The simulation must be suspendable and resumable from any point of a run through a single local hook: `pause()`, `resume()` and the read-only `is_paused` flag. While paused, the workcell performs no physics step at all — `Workcell.step()` becomes a no-op, so PyBullet does not advance, no belt traction force is applied, the suction gripper's seal timer does not decay and the pick state machine (`pick_state`, `state_steps`, `commanded_pick`, `command_result`) does not move. `resume()` continues from exactly the same state, and the resumed run is step-for-step identical to an uninterrupted run of the same length, because a pause inserts zero physics steps. `pause()` and `resume()` are idempotent, safe to call from any thread, and `resume()` on a controller that is not paused returns `False` instead of raising.

**Why this priority**: This is the roadmap's literal D27 deliverable ("clean state suspend/resume"). A pause that half-steps physics, leaves a stale attachment constraint or advances the pick state machine is worse than no pause at all, because the arm would resume from a state that no longer matches the conveyor.

**Independent Test**: Wrap a deterministic stepping workcell in the pause proxy, run 20 steps, pause, call `step()` 30 more times, assert the step counter, physics time, pick state, `state_steps`, gripper attachment state and every recorded object position are unchanged, then resume, run 20 more steps and compare against an uninterrupted 40-step baseline (identical step-by-step trace).

**Acceptance Scenarios**:

1. **Given** a running simulation and `pause()`, **When** `is_paused` is read, **Then** it is `True` and every subsequent `step()` call returns without touching physics (zero `stepSimulation` calls, zero `state_steps` increments).
2. **Given** a paused simulation, **When** `step()` is called repeatedly, **Then** no workcell field (`pick_state`, `state_steps`, `commanded_pick`, `command_result`, `attachment_id`, `target_positions`) and no item pose changes.
3. **Given** a paused simulation with a record of item poses and joint positions at pause time, **When** `resume()` is called, **Then** the first post-resume `step()` starts from exactly that state and the resumed trace matches an uninterrupted run of the same length.
4. **Given** an already paused controller, **When** `pause()` is called again, **Then** it returns `False`, the pause window is not restarted and the elapsed pause time is not double-counted.
5. **Given** a running controller, **When** `resume()` is called, **Then** it returns `False` and nothing raises.

---

### User Story 2 - The pause hook keeps the D09 IPC contract intact (Priority: P2)

The pause hook must not change the D09 IPC surface in any way. The loopback daemon keeps its `127.0.0.1` listener, its newline-delimited JSON v3.1 protocol, its `PICK_AND_PLACE`/`EMPTY_BIN` packet shapes, its receipt keys and its existing error codes (`INVALID_PACKET`, `PACKET_TOO_LARGE`, `UNSUPPORTED_SCHEMA`, `FUTURE_COMMAND`, `DEADLINE_EXPIRED`, `DUPLICATE`, `BUSY`, `ERROR`, `ESTOP`, `UNAVAILABLE`). Because the pause suspends *stepping* rather than blocking the daemon's owner thread, a paused daemon still accepts connections, still validates packets and still answers receipts at the normal latency; a command that arrives while the daemon is idle and paused is accepted and executed as soon as `resume()` is called, and a command that arrives during an in-flight pick is still rejected with `BUSY`.

**Why this priority**: D27 is `[Share -> Reza]`: Reza's IPC bridge and the D38 E-stop UI talk to the same daemon. A pause that blocks the owner thread, adds a new command type or renames a receipt field would break the already-validated D09/D26 contract that Gate 6 signs off.

**Independent Test**: Start a real `RobotDaemon` on `port=0` whose workcell is the pause proxy, pause it, send a valid v3.1 `PICK_AND_PLACE` packet over a loopback socket, assert the `accepted` receipt has exactly the D09 keys and `schema_version == "3.1"`, resume, and assert the terminal receipt arrives on the same connection; separately assert a second packet sent during an in-flight pick is rejected with `BUSY`.

**Acceptance Scenarios**:

1. **Given** a paused daemon, **When** a valid v3.1 `PICK_AND_PLACE` packet is sent, **Then** the client receives the unchanged D09 `accepted` receipt and the operation starts only after `resume()`.
2. **Given** a paused daemon with an admitted operation, **When** a second packet arrives, **Then** it is rejected with `error_code == "BUSY"` exactly as in D09.
3. **Given** a paused daemon, **When** the listener and owner threads are inspected, **Then** neither thread is blocked by the pause: the accept loop still accepts and the owner loop still polls its queue and writes receipts.
4. **Given** the pause hook is installed, **When** the daemon's packet and receipt payloads are compared with D09, **Then** no key is added, renamed or removed and no existing error code changes meaning.

---

### User Story 3 - Pause-aware deadlines and a bounded safety cap (Priority: P3)

A pause suspends wall-clock consumption of the command budget: time spent paused must not make an admitted command expire. The hook exposes the exact accumulated paused duration so an active operation's deadline is extended by that duration on resume, which keeps a paused pick alive while still expiring a command that genuinely misses its deadline right after the resume. A pause is also bounded: if it exceeds the configured safety cap (`max_pause_duration_s`, default 300 s), the hook marks the pause as timed out, records it in telemetry and fails a pending operation with the structured receipt error code `PAUSE_TIMEOUT` rather than resuming motion unattended.

**Why this priority**: D09 and D26 enforce `ttg_ms` deadlines in wall-clock time. Without pause awareness, a ten-second pause silently converts every in-flight command into a `DEADLINE_EXPIRED` failure, and an unbounded pause would leave the cell suspended forever with no auditable record.

**Independent Test**: With an injected monotonic clock, admit an operation with a 2000 ms budget, pause for 1500 ms of simulated wall time, resume, and assert the deadline moved by exactly 1500 ms and the operation still completes; then let a pause exceed the safety cap and assert `timed_out is True`, a `pause_timeout` telemetry event and a `PAUSE_TIMEOUT` terminal receipt, with `is_paused` still `True` (no implicit auto-resume).

**Acceptance Scenarios**:

1. **Given** an active operation and a pause of `P` seconds, **When** `resume()` returns, **Then** the operation deadline is extended by exactly `P` and the operation does not fail with `DEADLINE_EXPIRED` because of the pause.
2. **Given** a pause shorter than the cap, **When** the pause ends, **Then** `timed_out` is `False` and the reported paused duration equals the elapsed paused time.
3. **Given** a pause longer than `max_pause_duration_s`, **When** the cap is exceeded, **Then** `timed_out` becomes `True`, a `pause_timeout` event is emitted and a pending operation fails with `error_code == "PAUSE_TIMEOUT"`.
4. **Given** a resumed controller, **When** an operation deadline has genuinely passed during running time, **Then** it still fails with `DEADLINE_EXPIRED` — pause awareness must never mask a real deadline miss.

---

### User Story 4 - Auditable pause evidence: telemetry, report and pytest coverage (Priority: P4)

Every pause, resume and pause timeout emits a deterministic, JSON-serializable pause event record (event type, reason, sequence count, pause duration and timeout flag) to an optional JSONL telemetry path, so a run's suspend/resume history can be replayed and reasoned about. The D27 test module proves the state-integrity, IPC-compatibility and deadline behaviour without needing a PyBullet GUI or a real sleep (an injected monotonic clock drives the timing), and `simulation/reports/d27_safe_pause_report.md` records the executed probe results, the D09 compatibility statement and the pytest counts for `[Share -> Reza]`.

**Why this priority**: without a written record, "the sim can pause" is a claim rather than evidence, and Reza's operator console and the D30 Gate 6 review need a deterministic trace of suspend/resume cycles.

**Independent Test**: run the probe with a fixed clock, assert the JSONL file has one record per pause/resume/timeout event with the documented keys and identical content on a repeated run, and assert the Markdown report exists and states the probe numbers and the pytest counts.

**Acceptance Scenarios**:

1. **Given** telemetry is enabled and a pause/resume cycle runs, **When** the run finishes, **Then** the JSONL file contains exactly one `paused` record and one `resumed` record for that cycle, each JSON-serializable and byte-identical on a repeated run with the same clock.
2. **Given** the probe result, **When** `simulation/reports/d27_safe_pause_report.md` is written, **Then** it states the pause cycles, the skipped step count, the state-preservation verdict, the deadline-extension verdict, the D09 IPC compatibility verdict and the pytest pass/total counts.
3. **Given** the D27 test module, **When** `pytest tests/test_d27_sim_pause.py -q` runs, **Then** every D27 case passes and the full `pytest -q` suite adds no new failure to the measured baseline (`298 passed, 2 failed` on `300` collected tests at specification time).

---

### Edge Cases

- `pause()` called before the first `step()`: allowed; the simulation starts paused and the first `step()` after `resume()` is step `1` of the uninterrupted baseline.
- `pause()` called from a different thread than the stepping thread: allowed; the flag is read under a lock so a `step()` either happens fully or not at all (never half).
- `resume()` immediately after `pause()` (no `step()` in between): the pause window is recorded with `paused_duration_s >= 0` and zero skipped steps.
- `pause()` with a blank or whitespace-only `reason`: rejected with `ValueError` (the reason is recorded in telemetry and must be attributable).
- `max_pause_duration_s` not finite, zero or negative, or a non-callable `clock`: `ValueError` from the validated pause configuration.
- A pause that exceeds the cap: `timed_out` becomes `True`, the `pause_timeout` event is emitted once (not once per `step()`), and the pending operation fails with `PAUSE_TIMEOUT`; the controller stays paused until an explicit `resume()`.
- `close()` called while paused: the proxy resumes first and then closes, so shutdown can never hang on a paused simulation.
- A daemon closed while a client is waiting on a paused operation: the daemon's existing close path ends the connection (D09/D26 behaviour, unchanged) and the proxy's `close()` still resumes first.
- The wrapped workcell is `None` or has no `step()`: `ValueError` at proxy construction rather than an `AttributeError` at the first tick.
- Telemetry path cannot be created: `OSError`, never silently skipped (same rule as D25).
- Deadlines injected with a fake clock in tests: the controller must read only the configured `clock` callable, never `time.monotonic` directly, so the timing is deterministic.

---

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The implementation MUST provide `simulation/sim_pause.py` with the public API documented in `contracts/sim_pause_api.md`: `SimulationPauseConfig`, `PauseEvent`, `SimulationPauseController` (`pause()`, `resume()`, `toggle()`, `is_paused`, `paused_duration_s`, `pause_count`, `timed_out`, `wait_if_paused()`, `extend_deadline()`), `PausableWorkcell`, `run_pause_probe()` and `write_pause_report()`.
- **FR-002**: While paused, `PausableWorkcell.step()` MUST be a complete no-op: no `Workcell.step()`, no `stepSimulation`, no belt traction, no gripper seal-timer decay and no pick state machine advancement, so every workcell field and every body pose is identical before and after the pause window.
- **FR-003**: `resume()` MUST continue from the identical state, and a paused-and-resumed run MUST be step-for-step identical to an uninterrupted run of the same length (a pause inserts zero physics steps).
- **FR-004**: `pause()` and `resume()` MUST be idempotent and thread-safe (mutex-protected state, no torn reads); `pause()` returns `True` only on an actual transition to paused, `resume()` returns `False` when not paused and never raises.
- **FR-005**: `is_paused` MUST be a read-only boolean property that any thread (including Reza's UI thread) can poll without blocking.
- **FR-006**: The pause hook MUST NOT modify `simulation/robot_daemon.py` or any other D09/D26 module: the D09 integration path is the existing `RobotDaemon(workcell=...)` constructor argument, receiving a `PausableWorkcell` instead of a raw `Workcell`.
- **FR-007**: The pause hook MUST preserve the D09 IPC contract exactly - the loopback listener, newline-delimited JSON, `schema_version == "3.1"`, the `PICK_AND_PLACE`/`EMPTY_BIN` packet shapes, the receipt keys and every existing error code - and MUST keep the daemon's listener and owner threads responsive while paused (the pause suspends stepping, never blocks the owner thread).
- **FR-008**: A `PICK_AND_PLACE`/`EMPTY_BIN` packet received while the daemon is idle and paused MUST still be validated and accepted with the unchanged D09 receipt and MUST execute only after `resume()`; a packet received during an in-flight operation MUST still be rejected with `BUSY`.
- **FR-009**: `paused_duration_s` MUST report the exact accumulated paused time measured with the configured `clock` callable, and `extend_deadline(deadline_monotonic)` MUST return `deadline_monotonic + paused_duration_s`, so an active operation's deadline is extended by exactly the paused duration and a pause never causes a spurious `DEADLINE_EXPIRED`.
- **FR-010**: A real deadline miss MUST still be reported as `DEADLINE_EXPIRED` after a resume; pause awareness MUST NOT mask or extend a genuine expiry.
- **FR-011**: `SimulationPauseConfig` MUST validate `max_pause_duration_s` (finite, `> 0`, default `300.0`), the `clock` callable, the telemetry path type and the `emit_telemetry` flag, raising `ValueError` with the field name in the message.
- **FR-012**: If a pause exceeds `max_pause_duration_s`, the controller MUST set `timed_out = True`, emit exactly one `pause_timeout` telemetry event and fail a pending operation with the structured receipt error code `PAUSE_TIMEOUT`; it MUST NOT resume motion implicitly (the controller stays paused until an explicit `resume()`).
- **FR-013**: Pause, resume and timeout events MUST be emit-able as deterministic JSONL records (one per event, documented keys, schema `1.0`) to a caller-supplied or default path (`runs/pause/d27_pause_events.jsonl`), byte-identical across repeated runs with the same clock.
- **FR-014**: `PausableWorkcell` MUST forward every attribute of the wrapped workcell (`arm`, `config`, `client_id`, `start_commanded_pick`, `commanded_pick`, `command_result`, `close()`, ...) unchanged, MUST count skipped steps, and MUST resume before closing.
- **FR-015**: `tests/test_d27_sim_pause.py` MUST verify state preservation, step-for-step equality after resume, idempotent/thread-safe pause and resume, D09 IPC compatibility over a real loopback daemon, pause-aware deadline extension, the `PAUSE_TIMEOUT` cap and deterministic telemetry.
- **FR-016**: The implementation MUST provide `simulation/reports/d27_safe_pause_report.md` from `run_pause_probe(...)` with the pause cycles, skipped steps, state-preservation verdict, deadline-extension verdict, D09 IPC compatibility verdict and pytest counts.
- **FR-017**: D27 MUST NOT modify `simulation/robot_daemon.py`, `tests/test_d26_security.py`, `simulation/reports/d26_security_binding.md`, `simulation/train_obb.py`, `d13_yolo11_obb_colab.ipynb` or `simulation/paths.py`, MUST NOT add a new dependency, a second picking arm, a SQLite database or any D28+ scope.

### Key Entities *(include if feature involves data)*

- **SimulationPauseConfig**: validated pause settings - `max_pause_duration_s`, `clock` callable, `emit_telemetry`, `telemetry_path`.
- **SimulationPauseController**: the thread-safe pause state machine - `is_paused`, `paused_duration_s`, `pause_count`, `timed_out`, and the `pause()` / `resume()` / `toggle()` / `wait_if_paused()` / `extend_deadline()` operations.
- **PauseEvent**: one telemetry record - `schema_version` (`"1.0"`), `event` (`paused`, `resumed`, `pause_timeout`), `reason`, `sequence`, `at_s`, `paused_duration_s`, `timed_out`.
- **PausableWorkcell**: the delegating proxy that turns `step()` into a no-op while paused, forwards everything else, counts skipped steps and resumes before `close()`.
- **PauseProbeResult**: the deterministic probe summary - pause cycles, paused/skipped step counts, state-preservation verdict, deadline-extension verdict and telemetry path, used to write the report.

---

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: While paused, a 30-step loop produces zero physics steps, zero `state_steps` increments and a byte-identical workcell/body state snapshot before and after the pause window.
- **SC-002**: A run with `K` pause windows produces a step trace identical, step for step, to an uninterrupted run of the same step count (`K` free, pause length free).
- **SC-003**: `pause()`/`resume()` are idempotent (`pause()` returns `True` once per window, `resume()` returns `False` when not paused) and remain consistent under concurrent calls from multiple threads.
- **SC-004**: A real D09 that uses the pause proxy answers a valid v3.1 `PICK_AND_PLACE` packet while paused with the unchanged `accepted` receipt, keeps rejecting a second in-flight packet with `BUSY`, and completes the accepted command after `resume()` — no packet or receipt key changes, `schema_version == "3.1"` throughout.
- **SC-005**: A pause of `P` seconds extends an active operation's deadline by exactly `P` (measured with the injected clock) and a genuine expiry after a resume is still reported as `DEADLINE_EXPIRED`.
- **SC-006**: A pause exceeding `max_pause_duration_s` sets `timed_out`, emits exactly one `pause_timeout` event and fails a pending operation with the `PAUSE_TIMEOUT` error code, without implicitly resuming.
- **SC-007**: Pause telemetry JSONL is byte-identical across repeated runs with the same clock, and `simulation/reports/d27_safe_pause_report.md` exists with the probe numbers, the verdicts and the pytest counts.
- **SC-008**: `pytest tests/test_d27_sim_pause.py -q` passes, the full `pytest -q` suite adds no new failure (baseline `298 passed, 2 failed` on `300` collected tests at specification time), and the protected files (`simulation/robot_daemon.py`, `tests/test_d26_security.py`, `simulation/reports/d26_security_binding.md`, `simulation/train_obb.py`, `d13_yolo11_obb_colab.ipynb`, `simulation/paths.py`) stay unmodified.

## Assumptions

- The simulation is single-owner: `Workcell.step()` is called only by the daemon owner thread (D09) or by the headless loop; the pause hook is therefore a gate on `step()` rather than a thread scheduler, and it never tries to interrupt a step that is already running.
- PyBullet's own stepping is atomic per `stepSimulation` call, so a pause that is observed between two `step()` calls always lands on a clean step boundary; no partial-step state exists to repair.
- Pause is a local, operator-initiated suspension (Reza's operator console, the CLI, or a future D38 E-stop UI). D27 deliberately adds no new IPC command, because adding a `PAUSE` packet would change the validated D09/D26 v3.1 wire contract; if a remote pause command is ever required it is a separate, additive contract change owned by the D38 E-stop task.
- `max_pause_duration_s = 300.0` is a documented initial safety default (like the D22/D24 defaults), chosen as a plausible operator-attention bound; it is configurable and does not need empirical tuning for D27.
- Pause-aware deadline extension is applied by the host that owns the deadline (the daemon host applies it on resume through the documented helper). The extension is exact because the controller measures the paused window with the configured monotonic clock.
- All work runs on the local Windows laptop, CPU only, offline, zero budget, with the existing standard library, NumPy and PyBullet stack and no new dependency.
- D28 (sim memory profiling) and D29 (100-item ingestion burst) remain out of scope; the Week 6 summary stays a D30 deliverable.

