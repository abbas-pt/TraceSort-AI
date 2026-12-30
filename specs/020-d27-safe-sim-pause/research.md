# Research: Task D27 - Safe Sim Pause Hook (Clean State Suspend/Resume)

**Feature**: `020-d27-safe-sim-pause` | **Date**: 2026-12-19 | **Plan**: [plan.md](./plan.md)

## Decision 1 - Gate `step()` instead of blocking the owner thread

**Choice**: The pause is a boolean gate on the workcell's `step()`: while paused, `PausableWorkcell.step()` returns immediately and the caller's loop keeps its normal cadence (the D09 owner thread still polls its queue, still reads `arm.state_snapshot()`, still writes receipts, and still sleeps the workcell `time_step`). `wait_if_paused(timeout=None)` exists for headless/CLI loops that would otherwise busy-spin, but the daemon path never blocks.

**Why**: D09's `_owner_loop` polls the command queue, checks operation deadlines, writes receipts and calls `workcell.step()` in one loop. Blocking inside `step()` would stall the accept/receipt path, starve the queue and make `BUSY`/`ESTOP` responses late - exactly the D09 IPC behaviour D27 must preserve. A no-op gate leaves the loop shape untouched.

**Rejected**: Blocking on a `threading.Event` inside `step()` (starves IPC and the deadline check), stopping the owner thread (then receipts and `emergency_stop()` stop working), and tearing the PyBullet world down and rebuilding it on resume (destroys the state we are required to preserve).

## Decision 2 - Delegate through a workcell proxy, never edit the daemon

**Choice**: `PausableWorkcell` is a delegating proxy (`__getattr__` forwarding) around the real `Workcell`. It is injected through the existing `RobotDaemon(workcell=...)` constructor argument, so `simulation/robot_daemon.py` stays byte-identical and the daemon's `self.workcell.step()`, `self.workcell.arm`, `self.workcell.config.time_step`, `self.workcell.client_id`, `self.workcell.start_commanded_pick(...)`, `self.workcell.commanded_pick`, `self.workcell.command_result` and `self.workcell.close()` all resolve exactly as before.

**Why**: D26 is `[Sync <-> Reza's D26 security audit]` and the daemon's loopback bind and v3.1 receipt contract are already signed off; a hook that requires daemon edits would put that sign-off back in review. Constructor injection is a documented public extension point of D09.

**Rejected**: Adding a `paused` flag to `RobotDaemon` (modifies a protected file and the audited daemon), monkey-patching `Workcell.step` at runtime (invisible to readers and fragile), and subclassing `Workcell` (couples the pause to the dataclass `__post_init__` IK solve and PyBullet construction).

## Decision 3 - Zero physics steps, not "snapshot the world and restore it"

**Choice**: A pause inserts no physics steps at all. PyBullet simply is not stepped while paused, so the world stays in its current state by construction. The spec requires that a paused run's step trace is identical, step for step, to an uninterrupted run of the same length: pause length and pause count are irrelevant to the physics.

**Why**: "Clean state suspend/resume" is satisfied trivially and provably if no state is mutated and no time is integrated; any snapshot/restore scheme risks losing contact manifolds, constraint ids or solver warm-start data and would be a second physics path (violating "physics lives 100% in PyBullet").

**Rejected**: Saving/restoring `bullet.saveState`/`restoreState` snapshots around the pause (unnecessary round-trip, and it restores solver state rather than leaving it untouched), and applying a zero belt velocity while continuing to step (still integrates gravity and contact dynamics, so items would settle and gripper timers would still decay).

## Decision 4 - Injectable monotonic clock

**Choice**: `SimulationPauseConfig.clock` defaults to `time.monotonic` and is the only time source the controller may use; tests inject a fake clock and advance it explicitly, so pause durations, the safety cap and telemetry timestamps are exact and the suite never sleeps.

**Why**: The pause-length measurement is the basis for the deadline extension and for the safety cap. Real sleeps would make the tests slow and flaky, and reading `time.monotonic` directly would make the injected clock a lie. This follows the D16/D21/D23 warmed-measurement practice of controlling the measurement environment rather than tolerating jitter.

**Rejected**: `time.time()` (wall clock can jump on NTP/DST changes, which would break deadline extension arithmetic), real sleeps in the tests (`time.sleep` flakiness on Windows), and injecting a duration instead of a clock (the controller could then never detect the safety cap).

## Decision 5 - Pause-aware deadline extension on resume

**Choice**: The controller accumulates `paused_duration_s` (the sum of all completed pause windows plus the current one while paused) and exposes `extend_deadline(deadline_monotonic) -> deadline_monotonic + paused_duration_s`. On resume the host extends a live operation's deadline by exactly that duration; the module also exposes `extend_active_deadline(daemon, extension_s)` for the D09 case, which performs one lock-guarded read/modify of the daemon's existing active-operation record and changes no daemon logic. A genuine overdue deadline after a resume is still reported as `DEADLINE_EXPIRED`.

**Why**: D09/D26 measure the command budget with `time.monotonic() > active.deadline_monotonic`. A pause longer than the residual `ttg_ms` would otherwise convert every in-flight pick into a `DEADLINE_EXPIRED` failure - the opposite of a "safe" pause. Extending by exactly the paused duration keeps the budget semantics honest: the budget measures *running* time, not wall time spent suspended.

**Rejected**: Letting deadlines expire during a pause (a safe pause must not fail commands), suspending the deadline check inside the daemon (requires editing the protected daemon module), and dropping the deadline entirely after a pause (would let the arm chase an item that has already left the interception window).

## Decision 6 - Bounded pause with a structured `PAUSE_TIMEOUT`

**Choice**: `SimulationPauseConfig.max_pause_duration_s` (default `300.0`) caps a pause. When the cap is exceeded the controller sets `timed_out = True`, emits exactly one `pause_timeout` event and fails a pending operation with `error_code == "PAUSE_TIMEOUT"` (the existing free-form receipt field, so the v3.1 wire schema is untouched). The controller does **not** auto-resume: it stays paused until an explicit `resume()`.

**Why**: An unbounded pause leaves the cell suspended with no audit trail, and an implicit auto-resume would restart motion without an operator - which contradicts the safety posture of the Week 6/Week 8 (D38) e-stop work. Failing the pending operation with a structured code gives Reza's console a precise reason instead of a silent stall.

**Rejected**: Blocking forever (no audit, no bound), auto-resuming on timeout (unattended motion), and raising an exception from `pause()`/`step()` (would kill the daemon's owner thread and the IPC path).

## Decision 7 - Deterministic event telemetry on an opt-in path

**Choice**: Each state transition emits one `PauseEvent` (`schema_version` `"1.0"`, `event` in `paused`/`resumed`/`pause_timeout`, `reason`, `sequence`, `at_s`, `paused_duration_s`, `timed_out`). Telemetry is opt-in (`emit_telemetry`, `telemetry_path` defaulting to `runs/pause/d27_pause_events.jsonl`), written as compact JSONL with a fixed key order, so two runs with the same injected clock produce byte-identical files. A missing directory raises `OSError` rather than being skipped.

**Why**: `[Share -> Reza]` needs a replayable suspend/resume history for the operator console and the D30 Gate 6 review, and determinism is the project-wide evidence rule (D25 JSONL, D24 schedule frames). Keeping it opt-in means the default daemon path pays nothing.

**Rejected**: Logging through `print` (not machine-readable), embedding pause records in the v3.1 receipt stream (would change the validated D09 IPC payloads), and making telemetry mandatory (would add I/O to the `< 2 ms` IPC path).

## Decision 8 - Prove D09 compatibility against a real daemon

**Choice**: The D27 test module starts a real `RobotDaemon(DaemonConfig(port=0), workcell=PausableWorkcell(fake_workcell, controller), pick_handler=...)` on an ephemeral loopback port, pauses it, sends a valid v3.1 `PICK_AND_PLACE` packet over a real socket, asserts the unchanged receipt keys and `schema_version == "3.1"`, asserts the follow-up packet is rejected with `BUSY`, resumes, and asserts the terminal receipt arrives. The other tests use an in-process fake workcell for speed and determinism.

**Why**: "D09 IPC compatibility intact" is a claim about the wire, so it must be tested over the wire; a unit test that mocks the socket would not catch a blocked owner thread or a missing receipt.

**Rejected**: Testing only `PausableWorkcell.step()` (says nothing about IPC), and using the full PyBullet workcell in every test (slow, GUI-dependent, and irrelevant to the pause semantics being verified).

## Open Items

- `max_pause_duration_s = 300.0` and the `runs/pause/` telemetry location are documented initial defaults; no empirical tuning is claimed for D27.
- A remote pause command (over the D09 socket) is deliberately out of scope: it would change the signed-off v3.1 wire contract and belongs to the D38 e-stop/operator-console task if it is ever required.
- D28 (sim memory profiling) and D29 (100-item ingestion burst) are not covered by this research or the plan; the Week 6 summary stays a D30 deliverable.
