# Data Model: Task D27 - Safe Sim Pause Hook (Clean State Suspend/Resume)

**Feature**: `020-d27-safe-sim-pause` | **Date**: 2026-12-19 | **Plan**: [plan.md](./plan.md)

## Entity: `SimulationPauseConfig` (frozen dataclass)

| Field | Type | Default | Validation (all raise `ValueError`) |
|---|---|---|---|
| `max_pause_duration_s` | `float` | `300.0` | finite and `> 0`; message `max_pause_duration_s must be a positive finite number` |
| `clock` | `Callable[[], float]` | `time.monotonic` | must be callable; message `clock must be callable` |
| `emit_telemetry` | `bool` | `False` | must be a `bool`; message `emit_telemetry must be a bool` |
| `telemetry_path` | `Path \| None` | `None` | `None` or `str`/`Path`; message `telemetry_path must be a path or None` |

**Invariants**: the clock is the only time source the controller may read; a `bool` is rejected wherever a number is expected.

## Entity: `SimulationPauseState` (internal state machine)

| State | Meaning | Legal transitions |
|---|---|---|
| `RUNNING` | `is_paused is False`; `step()` delegates to the workcell | `pause()` -> `PAUSED` |
| `PAUSED` | `is_paused is True`; `step()` is a no-op; the pause window is open | `resume()` -> `RUNNING`; cap exceeded -> `TIMED_OUT` (stays paused) |
| `TIMED_OUT` | paused and the cap was exceeded; still `is_paused is True` | `resume()` -> `RUNNING` |

`is_paused` is `True` in both `PAUSED` and `TIMED_OUT`. No implicit transition leaves `TIMED_OUT`.

## Entity: `SimulationPauseController`

| Member | Type | Contract |
|---|---|---|
| `pause(*, reason="operator") -> bool` | transition | returns `True` only on `RUNNING` -> `PAUSED`; blank `reason` raises `ValueError`; idempotent |
| `resume() -> bool` | transition | returns `True` only on a paused -> running transition, `False` otherwise; never raises |
| `toggle() -> bool` | transition | pauses if running, resumes if paused; returns the new `is_paused` |
| `is_paused` | `bool` property | read-only, non-blocking, thread-safe |
| `paused_duration_s` | `float` property | accumulated paused seconds (completed windows + the open window) |
| `current_pause_s` | `float` property | length of the open pause window, `0.0` when running |
| `pause_count` | `int` property | number of pause windows opened |
| `timed_out` | `bool` property | `True` when the open/completed window exceeded `max_pause_duration_s` |
| `skipped_steps` | `int` property | number of `step()` calls skipped while paused (kept for evidence) |
| `wait_if_paused(timeout=None) -> bool` | blocking helper | blocks the calling thread while paused; returns `True` if it blocked; returns on resume, on the cap or on `timeout` |
| `extend_deadline(deadline_monotonic) -> float` | pure | returns `deadline_monotonic + paused_duration_s` |
| `snapshot() -> dict[str, Any]` | diagnostics | JSON-serializable view (`is_paused`, `paused_duration_s`, `pause_count`, `timed_out`, `skipped_steps`) |

**Thread-safety**: all state transitions and reads are guarded by one `threading.RLock`; `wait_if_paused` waits on a `threading.Condition` bound to the same lock so a resume wakes it immediately.

## Entity: `PauseEvent` (frozen dataclass, telemetry record)

| Field | Type | Notes |
|---|---|---|
| `schema_version` | `str` | `"1.0"` (`D27_PAUSE_SCHEMA_VERSION`); a local telemetry record, not the v3.1 IPC schema |
| `event` | `Literal["paused","resumed","pause_timeout"]` | one record per transition |
| `reason` | `str` | the operator-supplied reason for `paused`; `"resume"` for `resumed`; `"pause_cap"` for `pause_timeout` |
| `sequence` | `int` | monotonically increasing per controller, starting at `1` |
| `at_s` | `float` | `config.clock()` at emission (rounded to 6 decimals) |
| `paused_duration_s` | `float` | length of the window this event closes (`0.0` while opening a pause) |
| `timed_out` | `bool` | `True` only on `pause_timeout` and on a `resumed` record that closes a timed-out window |

`to_dict()` returns the record with a fixed key order; JSONL is written with `json.dumps(..., separators=(",", ":"), sort_keys=False)` plus `"\n"`, so repeated runs with the same clock are byte-identical.

## Entity: `PausableWorkcell`

| Member | Behaviour |
|---|---|
| `__init__(workcell, controller=None, *, config=None)` | wraps `workcell`; raises `ValueError` when `workcell` is `None` or has no `step()` |
| `step()` | no-op while paused (increments the skipped-step counter); otherwise `workcell.step()` |
| `close()` | resumes first, then delegates `workcell.close()` (shutdown can never hang on a pause) |
| `controller` | the `SimulationPauseController` in use (created from `config` when not supplied) |
| `is_paused` | delegates to the controller |
| `skipped_steps` | number of skipped `step()` calls |
| `__getattr__(name)` | forwards every other attribute (`arm`, `config`, `client_id`, `start_commanded_pick`, `commanded_pick`, `command_result`, `gripper`, ...) to the wrapped workcell |

**Invariants**: the proxy never mutates the wrapped workcell while paused; attribute forwarding is read-through, so the D09 daemon sees the identical object graph it saw before.

## Entity: `PauseProbeResult` (frozen dataclass)

| Field | Type | Notes |
|---|---|---|
| `pause_cycles` | `int` | pause/resume cycles executed by the probe |
| `paused_steps` | `int` | `step()` calls issued while paused |
| `executed_steps` | `int` | `step()` calls that reached the wrapped stepper |
| `state_preserved` | `bool` | paused state snapshot equals the pre-pause snapshot |
| `trace_identical` | `bool` | the resumed step trace equals the uninterrupted baseline trace |
| `deadline_extended_by_s` | `float` | measured pause duration the deadline was extended by |
| `verdict_passed` | `bool` | `state_preserved and trace_identical and deadline_extended_by_s > 0` |
| `telemetry_path` | `Path \| None` | path the JSONL events were written to, when telemetry is enabled |

## Event / telemetry contract

- **Per transition**: exactly one `PauseEvent` record - `paused` on an actual transition, `resumed` on an actual transition, and exactly one `pause_timeout` when the cap is exceeded (never one per `step()`).
- **Per controller**: `sequence` is strictly increasing from `1`; `paused_duration_s` is the exact accumulated paused time measured with `config.clock()`.
- **Per file**: one compact JSON object per line, UTF-8, no timestamps beyond `at_s`; a directory that cannot be created raises `OSError`.

## Validation matrix (negative cases)

| Input | Expected behaviour |
|---|---|
| `SimulationPauseConfig(max_pause_duration_s=0)` / `-1.0` / `nan` / `inf` | `ValueError("max_pause_duration_s must be a positive finite number")` |
| `SimulationPauseConfig(clock="not-callable")` | `ValueError("clock must be callable")` |
| `SimulationPauseConfig(emit_telemetry="yes")` | `ValueError("emit_telemetry must be a bool")` |
| `SimulationPauseConfig(telemetry_path=42)` | `ValueError("telemetry_path must be a path or None")` |
| `controller.pause(reason="   ")` | `ValueError("reason must be a non-blank string")` |
| `PausableWorkcell(None)` / `PausableWorkcell(object())` | `ValueError("workcell must expose a step() method")` |
| telemetry directory cannot be created | `OSError` (never silently skipped) |
| `resume()` while running | returns `False`, no exception |
| `pause()` while paused | returns `False`; the open window is not restarted and `pause_count` is unchanged |
