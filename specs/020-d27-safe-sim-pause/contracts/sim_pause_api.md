# Contract: `simulation/sim_pause.py` Public API (D27)

**Feature**: `020-d27-safe-sim-pause` | **Telemetry schema**: `1.0` | **IPC schema**: `v3.1` (unchanged) | **Owner**: Abbas (D27) | **Consumer**: Reza (operator console, D38 E-stop UI, D30 Gate 6 review)

## Constants

| Name | Value | Meaning |
|---|---|---|
| `D27_PAUSE_SCHEMA_VERSION` | `"1.0"` | pause telemetry record schema (local artifact; the IPC wire schema stays `"3.1"`) |
| `DEFAULT_MAX_PAUSE_DURATION_S` | `300.0` | documented initial safety cap for one pause window |
| `PAUSE_TELEMETRY_PATH` | `runs/pause/d27_pause_events.jsonl` | git-ignored default telemetry path |
| `PAUSE_REPORT_PATH` | `simulation/reports/d27_safe_pause_report.md` | D27 evidence report |
| `PAUSE_TIMEOUT_ERROR_CODE` | `"PAUSE_TIMEOUT"` | structured receipt `error_code` for a pending operation failed by the cap |

## Types

```python
@dataclass(frozen=True) class SimulationPauseConfig: ...    # max_pause_duration_s, clock, emit_telemetry, telemetry_path
class SimulationPauseState(str, Enum): RUNNING | PAUSED | TIMED_OUT
@dataclass(frozen=True) class PauseEvent: ...               # .to_dict()
class SimulationPauseController: ...                        # state machine
class PausableWorkcell: ...                                 # delegating proxy around a Workcell
@dataclass(frozen=True) class PauseProbeResult: ...         # .to_dict()
```

## `class SimulationPauseController`

```python
def __init__(self, config: SimulationPauseConfig | None = None) -> None
def pause(self, *, reason: str = "operator") -> bool
def resume(self) -> bool
def toggle(self) -> bool
@property
def is_paused(self) -> bool
@property
def paused_duration_s(self) -> float
@property
def current_pause_s(self) -> float
@property
def pause_count(self) -> int
@property
def timed_out(self) -> bool
@property
def skipped_steps(self) -> int
def should_step(self) -> bool
def wait_if_paused(self, timeout: float | None = None) -> bool
def extend_deadline(self, deadline_monotonic: float) -> float
def snapshot(self) -> dict[str, Any]
```

- `pause(reason=...)` returns `True` only when the state actually moved `RUNNING -> PAUSED`; a repeated call returns `False` without restarting the window. A blank `reason` raises `ValueError("reason must be a non-blank string")`.
- `resume()` returns `True` only on a paused -> running transition and never raises.
- `toggle()` pauses when running and resumes when paused; it returns the resulting `is_paused`.
- `should_step()` is the hot-path gate used by the proxy (`True` when not paused). It also advances the safety-cap check, so a long pause is detected on the next tick without a timer thread.
- `wait_if_paused(timeout=None)` blocks the calling thread until `resume()` or the cap; `timeout` bounds the wait in seconds. It returns `True` when it actually waited.
- `extend_deadline(deadline_monotonic)` returns `deadline_monotonic + paused_duration_s` and is pure.

## `class PausableWorkcell`

```python
def __init__(self, workcell: Any, controller: SimulationPauseController | None = None,
             *, config: SimulationPauseConfig | None = None) -> None
@property
def controller(self) -> SimulationPauseController
@property
def is_paused(self) -> bool
@property
def skipped_steps(self) -> int
def step(self) -> None            # no-op while paused
def close(self) -> None           # resumes first, then closes the wrapped workcell
def __getattr__(self, name: str) -> Any
```

Raises `ValueError("workcell must expose a step() method")` when `workcell` is `None` or has no callable `step`.

## Module functions

### `extend_active_deadline(daemon, extension_s: float) -> bool`

Best-effort pause-aware deadline extension for a D09 `RobotDaemon`: performs one lock-guarded update of the daemon's active operation deadline (`active.deadline_monotonic += extension_s`) and returns `True` when an active operation was extended, `False` when the daemon had no active operation. `ValueError` for a negative or non-finite `extension_s`. It never modifies daemon logic and works whether or not the daemon currently owns an operation.

### `run_pause_probe(*, cycles=3, paused_steps_per_cycle=10, max_pause_duration_s=DEFAULT_MAX_PAUSE_DURATION_S, emit_telemetry=False, telemetry_path=None) -> PauseProbeResult`

Drives a deterministic in-process stepping probe (no PyBullet, no sleeps, injected clock) through `cycles` pause/resume cycles, compares the resumed trace with an uninterrupted baseline and reports the state-preservation and deadline-extension verdicts. Raises `ValueError` for non-positive `cycles` or `paused_steps_per_cycle`.

### `write_pause_report(result, path=PAUSE_REPORT_PATH, *, pytest_pass_count=None, pytest_total=None) -> Path`

Renders the Markdown evidence report deterministically from `result`, creates parent directories, and returns the written path.

## D09 IPC integration contract

| Aspect | D27 guarantee |
|---|---|
| Integration point | `RobotDaemon(workcell=PausableWorkcell(workcell, controller))` - the existing constructor argument; `simulation/robot_daemon.py` is unmodified |
| Wire protocol | unchanged: newline-delimited UTF-8 JSON, `schema_version == "3.1"` |
| Packet shapes | unchanged: `PICK_AND_PLACE`, `EMPTY_BIN` |
| Receipt keys | unchanged: `schema_version`, `receipt_id`, `command_id`, `command_type`, `status`, `state`, `observed_at_ms`, `joint_state`, optional `error_code`, `message` |
| Error codes | unchanged: `INVALID_PACKET`, `PACKET_TOO_LARGE`, `UNSUPPORTED_SCHEMA`, `FUTURE_COMMAND`, `DEADLINE_EXPIRED`, `DUPLICATE`, `BUSY`, `ERROR`, `ESTOP`, `UNAVAILABLE`; D27 only adds the value `PAUSE_TIMEOUT` to the existing free-form `error_code` field |
| Threading | the listener thread and the owner thread are never blocked by a pause; `step()` is a no-op and the loop cadence is unchanged |
| Admission while paused | a valid packet received while `IDLE` and paused is accepted with the unchanged `accepted` receipt and executed after `resume()`; a packet during an in-flight operation is still rejected with `BUSY` |
| Ownership | `RobotDaemon(workcell=<proxy>)` does not own the workcell, so the host closes the proxy (which resumes first) |

## Error contract

| Condition | Behaviour |
|---|---|
| `max_pause_duration_s` not finite / `<= 0` | `ValueError("max_pause_duration_s must be a positive finite number")` |
| `clock` not callable | `ValueError("clock must be callable")` |
| `emit_telemetry` not a `bool` | `ValueError("emit_telemetry must be a bool")` |
| `telemetry_path` not a path or `None` | `ValueError("telemetry_path must be a path or None")` |
| `pause(reason=...)` with a blank reason | `ValueError("reason must be a non-blank string")` |
| `wait_if_paused(timeout=...)` with a negative/non-finite/non-numeric timeout | `ValueError("timeout must be None or a non-negative finite number")` |
| `PausableWorkcell` around `None` or a stepless object | `ValueError("workcell must expose a step() method")` |
| telemetry directory cannot be created | `OSError` |
| pause exceeds `max_pause_duration_s` | `timed_out = True`, one `pause_timeout` event, pending operation fails with `error_code == "PAUSE_TIMEOUT"`, state stays paused |

## Guarantees

- Zero physics steps are inserted by a pause; the resumed trace equals the uninterrupted baseline step for step.
- No `D01-D26` module is modified; `simulation/robot_daemon.py`, `tests/test_d26_security.py`, `simulation/reports/d26_security_binding.md`, `simulation/train_obb.py`, `d13_yolo11_obb_colab.ipynb` and `simulation/paths.py` remain byte-identical.
- No new dependency, no database and no second picking arm.
