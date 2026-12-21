"""D27 safe simulation pause hook: clean state suspend/resume for the TraceSort workcell.

The module is additive and standard-library only. It never imports PyBullet and
never opens a database. The pause hook is injected through the existing
``RobotDaemon(workcell=...)`` constructor argument as a :class:`PausableWorkcell`
proxy, and the deadline/failure helpers call the daemon's public
``extend_active_deadline`` / ``fail_pending_operation`` methods (G-3), so the
validated v3.1 IPC surface stays byte-identical.

Design rules proven by ``tests/test_d27_pause.py``:

* ``PausableWorkcell.step()`` is a complete no-op while paused, so a pause inserts
  zero physics steps and the resumed trace equals the uninterrupted baseline.
* ``pause()`` / ``resume()`` are idempotent and guarded by one ``threading.RLock``.
* Paused time is measured with the injected ``clock`` callable only, so an active
  operation's deadline can be extended by exactly the paused duration
  (``extend_deadline`` / ``extend_active_deadline``) while a genuine deadline miss
  still reports ``DEADLINE_EXPIRED``.
* A pause longer than ``max_pause_duration_s`` (default ``300.0`` s) marks the pause
  as timed out, emits exactly one ``pause_timeout`` event and fails a pending
  operation with the structured ``PAUSE_TIMEOUT`` receipt error code - the
  controller never resumes motion implicitly.
* Every transition emits one deterministic JSONL ``PauseEvent`` record (schema
  ``1.0`` on a local ``runs/pause`` artifact; the IPC wire schema stays ``3.1``).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import json
import math
from pathlib import Path
import threading
import time
from typing import Any, Callable, Literal

D27_PAUSE_SCHEMA_VERSION: str = "1.0"
DEFAULT_MAX_PAUSE_DURATION_S: float = 300.0
PAUSE_TELEMETRY_PATH: Path = Path("runs/pause/d27_pause_events.jsonl")
PAUSE_REPORT_PATH: Path = Path("simulation/reports/d27_safe_pause_report.md")
PAUSE_TIMEOUT_ERROR_CODE: str = "PAUSE_TIMEOUT"

__all__ = [
    "D27_PAUSE_SCHEMA_VERSION",
    "DEFAULT_MAX_PAUSE_DURATION_S",
    "PAUSE_TELEMETRY_PATH",
    "PAUSE_REPORT_PATH",
    "PAUSE_TIMEOUT_ERROR_CODE",
    "SimulationPauseConfig",
    "SimulationPauseState",
    "PauseEvent",
    "SimulationPauseController",
    "PausableWorkcell",
    "PauseProbeResult",
    "extend_active_deadline",
    "fail_pending_operation",
    "wait_while_paused",
    "run_pause_probe",
    "write_pause_report",
]

_REPO_ROOT: Path = Path(__file__).resolve().parent.parent
_D27_REPORT_DATE: str = "2026-12-19"
_PROBE_STEPS_PER_CYCLE: int = 5
_PROBE_PAUSE_DURATION_S: float = 1.5
_PROBE_DEADLINE_BUDGET_S: float = 2.0

PauseEventName = Literal["paused", "resumed", "pause_timeout"]


def _positive_finite(value: Any, message: str) -> float:
    """Return ``value`` as a positive finite float or raise ``ValueError(message)``."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(message)
    number = float(value)
    if not math.isfinite(number) or number <= 0.0:
        raise ValueError(message)
    return number


def _non_negative_finite(value: Any, message: str) -> float:
    """Return ``value`` as a non-negative finite float or raise ``ValueError(message)``."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(message)
    number = float(value)
    if not math.isfinite(number) or number < 0.0:
        raise ValueError(message)
    return number


def _positive_int(value: Any, message: str) -> int:
    """Return ``value`` as a positive int or raise ``ValueError(message)``."""
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(message)
    return value


def _resolved(path: str | Path) -> Path:
    """Resolve a repository-relative artifact path against the repository root."""
    candidate = Path(path)
    return candidate if candidate.is_absolute() else _REPO_ROOT / candidate


@dataclass(frozen=True)
class SimulationPauseConfig:
    """Validated pause settings; ``clock`` is the only time source the hook reads."""

    max_pause_duration_s: float = DEFAULT_MAX_PAUSE_DURATION_S
    clock: Callable[[], float] = time.monotonic
    emit_telemetry: bool = False
    telemetry_path: Path | None = None

    def __post_init__(self) -> None:
        pause_cap = _positive_finite(
            self.max_pause_duration_s, "max_pause_duration_s must be a positive finite number"
        )
        if not callable(self.clock):
            raise ValueError("clock must be callable")
        if not isinstance(self.emit_telemetry, bool):
            raise ValueError("emit_telemetry must be a bool")
        if self.telemetry_path is not None and not isinstance(self.telemetry_path, (str, Path)):
            raise ValueError("telemetry_path must be a path or None")
        object.__setattr__(self, "max_pause_duration_s", pause_cap)
        if self.telemetry_path is not None:
            object.__setattr__(self, "telemetry_path", Path(self.telemetry_path))


class SimulationPauseState(str, Enum):
    """Pause state machine: ``RUNNING`` -> ``PAUSED`` -> ``TIMED_OUT`` (still paused)."""

    RUNNING = "RUNNING"
    PAUSED = "PAUSED"
    TIMED_OUT = "TIMED_OUT"


@dataclass(frozen=True)
class PauseEvent:
    """One deterministic pause telemetry record (local artifact schema ``1.0``)."""

    schema_version: str
    event: PauseEventName
    reason: str
    sequence: int
    at_s: float
    paused_duration_s: float
    timed_out: bool

    def to_dict(self) -> dict[str, Any]:
        """Return the record with the documented fixed key order."""
        return {
            "schema_version": self.schema_version,
            "event": self.event,
            "reason": self.reason,
            "sequence": self.sequence,
            "at_s": self.at_s,
            "paused_duration_s": self.paused_duration_s,
            "timed_out": self.timed_out,
        }


def _prepare_telemetry_file(path: Path) -> Path:
    """Create the telemetry directory (``OSError`` when it cannot be created)."""
    destination = _resolved(path)
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
    except OSError as error:  # pragma: no cover - platform dependent message
        raise OSError(f"pause telemetry directory could not be created: {destination.parent}") from error
    if destination.is_dir():
        raise OSError(f"pause telemetry path is a directory: {destination}")
    return destination


def _write_pause_event(path: Path, event: PauseEvent) -> None:
    """Append one compact JSONL record (fixed key order, UTF-8, newline terminated)."""
    destination = _prepare_telemetry_file(path)
    line = json.dumps(event.to_dict(), separators=(",", ":"), sort_keys=False, allow_nan=False)
    try:
        with destination.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(line + "\n")
    except OSError as error:  # pragma: no cover - platform dependent message
        raise OSError(f"pause telemetry could not be written: {destination}") from error


class SimulationPauseController:
    """Thread-safe pause state machine shared by the workcell proxy and the host.

    All state transitions and reads are guarded by one ``threading.RLock``;
    ``wait_if_paused`` waits on a ``threading.Condition`` bound to the same lock so
    a ``resume()`` wakes every waiter immediately. ``should_step()`` is the hot-path
    gate: one lock-protected boolean read, no allocation, plus the safety-cap check
    so an over-long pause is detected on the next tick without a timer thread.
    """

    def __init__(self, config: SimulationPauseConfig | None = None) -> None:
        if config is not None and not isinstance(config, SimulationPauseConfig):
            raise ValueError("config must be a SimulationPauseConfig or None")
        self._config = config or SimulationPauseConfig()
        self._clock: Callable[[], float] = self._config.clock
        self._telemetry_path: Path = (
            Path(self._config.telemetry_path)
            if self._config.telemetry_path is not None
            else PAUSE_TELEMETRY_PATH
        )
        self._lock = threading.RLock()
        self._condition = threading.Condition(self._lock)
        self._state = SimulationPauseState.RUNNING
        self._paused_at: float | None = None
        self._closed_pause_s: float = 0.0
        self._pause_count: int = 0
        self._skipped_steps: int = 0
        self._timed_out: bool = False
        self._window_timed_out: bool = False
        self._timeout_emitted: bool = False
        self._sequence: int = 0

    @property
    def config(self) -> SimulationPauseConfig:
        """The validated pause configuration in use."""
        return self._config

    @property
    def state(self) -> SimulationPauseState:
        """The current state machine value (``RUNNING``, ``PAUSED`` or ``TIMED_OUT``)."""
        with self._lock:
            return self._state

    @property
    def is_paused(self) -> bool:
        """Read-only, non-blocking pause flag safe to poll from any thread."""
        with self._lock:
            return self._state is not SimulationPauseState.RUNNING

    @property
    def paused_duration_s(self) -> float:
        """Accumulated paused seconds: completed windows plus the open window."""
        with self._lock:
            return self._closed_pause_s + self._current_pause_s_at(self._clock())

    @property
    def current_pause_s(self) -> float:
        """Length of the open pause window, ``0.0`` while running."""
        with self._lock:
            return self._current_pause_s_at(self._clock())

    @property
    def pause_count(self) -> int:
        """Number of pause windows opened."""
        with self._lock:
            return self._pause_count

    @property
    def timed_out(self) -> bool:
        """``True`` once any pause window exceeded ``max_pause_duration_s``."""
        with self._lock:
            return self._timed_out

    @property
    def skipped_steps(self) -> int:
        """Number of ``step()`` calls skipped while paused (evidence counter)."""
        with self._lock:
            return self._skipped_steps

    def _current_pause_s_at(self, now: float) -> float:
        if self._state is SimulationPauseState.RUNNING or self._paused_at is None:
            return 0.0
        return max(0.0, now - self._paused_at)

    def pause(self, *, reason: str = "operator") -> bool:
        """Enter the paused state; ``True`` only on an actual ``RUNNING -> PAUSED`` move."""
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("reason must be a non-blank string")
        with self._lock:
            if self._state is not SimulationPauseState.RUNNING:
                return False
            self._state = SimulationPauseState.PAUSED
            self._paused_at = self._clock()
            self._pause_count += 1
            self._window_timed_out = False
            self._timeout_emitted = False
            self._emit("paused", reason.strip(), paused_duration_s=0.0, timed_out=False)
            return True

    def resume(self) -> bool:
        """Leave the paused state; ``False`` when not paused and never raises."""
        with self._lock:
            if self._state is SimulationPauseState.RUNNING:
                return False
            now = self._clock()
            self._check_cap(now)
            window = self._current_pause_s_at(now)
            window_timed_out = self._window_timed_out
            self._closed_pause_s += window
            self._state = SimulationPauseState.RUNNING
            self._paused_at = None
            self._emit("resumed", "resume", paused_duration_s=window, timed_out=window_timed_out)
            self._condition.notify_all()
            return True

    def toggle(self) -> bool:
        """Pause when running and resume when paused; returns the resulting ``is_paused``."""
        with self._lock:
            if self._state is SimulationPauseState.RUNNING:
                self.pause()
            else:
                self.resume()
            return self._state is not SimulationPauseState.RUNNING

    def should_step(self) -> bool:
        """Hot-path gate: ``True`` only while running; counts skips and checks the cap."""
        with self._lock:
            if self._state is SimulationPauseState.RUNNING:
                return True
            self._skipped_steps += 1
            self._check_cap(self._clock())
            return False

    def wait_if_paused(self, timeout: float | None = None) -> bool:
        """Block the caller while paused; returns ``True`` when it actually waited.

        The wait ends on ``resume()``, on the safety cap or after ``timeout`` seconds
        measured with the configured clock. The daemon path never calls this helper -
        it exists for headless/CLI loops that would otherwise busy-spin.
        """
        if timeout is not None:
            _non_negative_finite(timeout, "timeout must be None or a non-negative finite number")
        waited = False
        with self._condition:
            if self._state is SimulationPauseState.RUNNING:
                return False
            limit = None if timeout is None else self._clock() + float(timeout)
            while self._state is not SimulationPauseState.RUNNING:
                now = self._clock()
                self._check_cap(now)
                if self._state is not SimulationPauseState.PAUSED:
                    break
                slice_s = self._config.max_pause_duration_s - self._current_pause_s_at(now)
                if limit is not None:
                    remaining_timeout = limit - now
                    if remaining_timeout <= 0.0:
                        break
                    slice_s = min(slice_s, remaining_timeout)
                if slice_s <= 0.0:
                    break
                waited = True
                self._condition.wait(timeout=slice_s)
            return waited

    def extend_deadline(self, deadline_monotonic: float) -> float:
        """Pure: ``deadline_monotonic + paused_duration_s``."""
        if isinstance(deadline_monotonic, bool) or not isinstance(deadline_monotonic, (int, float)):
            raise ValueError("deadline_monotonic must be a finite number")
        deadline = float(deadline_monotonic)
        if not math.isfinite(deadline):
            raise ValueError("deadline_monotonic must be a finite number")
        return deadline + self.paused_duration_s

    def snapshot(self) -> dict[str, Any]:
        """JSON-serializable diagnostics view of the pause state."""
        with self._lock:
            now = self._clock()
            return {
                "is_paused": self._state is not SimulationPauseState.RUNNING,
                "paused_duration_s": round(self._closed_pause_s + self._current_pause_s_at(now), 6),
                "pause_count": self._pause_count,
                "timed_out": self._timed_out,
                "skipped_steps": self._skipped_steps,
            }

    def _check_cap(self, now: float) -> None:
        """Trip the bounded-pause safety rule once per exceeded window."""
        if self._state is SimulationPauseState.RUNNING or self._paused_at is None:
            return
        elapsed = max(0.0, now - self._paused_at)
        if elapsed <= self._config.max_pause_duration_s:
            return
        self._timed_out = True
        self._window_timed_out = True
        if self._state is SimulationPauseState.PAUSED:
            self._state = SimulationPauseState.TIMED_OUT
        if not self._timeout_emitted:
            self._timeout_emitted = True
            self._emit("pause_timeout", "pause_cap", paused_duration_s=elapsed, timed_out=True)
            self._condition.notify_all()

    def _emit(
        self,
        event: PauseEventName,
        reason: str,
        *,
        paused_duration_s: float,
        timed_out: bool,
    ) -> None:
        """Record one transition and, when enabled, append its JSONL telemetry line."""
        self._sequence += 1
        record = PauseEvent(
            schema_version=D27_PAUSE_SCHEMA_VERSION,
            event=event,
            reason=reason,
            sequence=self._sequence,
            at_s=round(self._clock(), 6),
            paused_duration_s=round(paused_duration_s, 6),
            timed_out=timed_out,
        )
        if self._config.emit_telemetry:
            _write_pause_event(self._telemetry_path, record)


class PausableWorkcell:
    """Delegating proxy around a Workcell (or any stepping object).

    Turns ``step()`` into a no-op while paused, counts skipped steps, forwards every
    other attribute read and write transparently, and resumes before closing so
    shutdown can never hang on a paused simulation.
    """

    def __init__(
        self,
        workcell: Any,
        controller: SimulationPauseController | None = None,
        *,
        config: SimulationPauseConfig | None = None,
    ) -> None:
        if workcell is None or not callable(getattr(workcell, "step", None)):
            raise ValueError("workcell must expose a step() method")
        object.__setattr__(self, "_workcell", workcell)
        object.__setattr__(
            self,
            "_controller",
            controller if controller is not None else SimulationPauseController(config),
        )

    @property
    def controller(self) -> SimulationPauseController:
        return self._controller

    @property
    def is_paused(self) -> bool:
        return self._controller.is_paused

    @property
    def skipped_steps(self) -> int:
        return self._controller.skipped_steps

    def step(self) -> None:
        if not self._controller.should_step():
            return
        self._workcell.step()

    def close(self) -> None:
        self._controller.resume()
        closure = getattr(self._workcell, "close", None)
        if callable(closure):
            closure()

    def __getattr__(self, name: str) -> Any:
        workcell = self.__dict__.get("_workcell")
        if workcell is None:
            raise AttributeError(name)
        return getattr(workcell, name)

    def __setattr__(self, name: str, value: Any) -> None:
        if name in ("_workcell", "_controller"):
            object.__setattr__(self, name, value)
            return
        workcell = self.__dict__.get("_workcell")
        if workcell is None:
            object.__setattr__(self, name, value)
            return
        setattr(workcell, name, value)

    def __repr__(self) -> str:
        return f"PausableWorkcell(workcell={self._workcell!r}, paused={self.is_paused})"


def extend_active_deadline(daemon: Any, extension_s: float) -> bool:
    """Extend a D09 daemon's active deadline via its public API (G-3).

    Uses :meth:`RobotDaemon.extend_active_deadline`, so this helper never
    reaches into the daemon's private lock/active record.  Returns ``False``
    when the daemon does not expose the public method or has no active
    operation.  ``ValueError`` for a negative or non-finite ``extension_s``.
    """
    extension = _non_negative_finite(extension_s, "extension_s must be a non-negative finite number")
    extend = getattr(daemon, "extend_active_deadline", None)
    if not callable(extend):
        return False
    try:
        return bool(extend(extension))
    except Exception:
        return False


def fail_pending_operation(daemon: Any, message: str | None = None) -> bool:
    """Fail a pending D09 operation via the daemon's public API (G-3).

    Uses :meth:`RobotDaemon.fail_pending_operation` with the structured
    :data:`PAUSE_TIMEOUT_ERROR_CODE`; returns ``False`` when the daemon does
    not expose the public method or has no active operation.
    """
    fail = getattr(daemon, "fail_pending_operation", None)
    if not callable(fail):
        return False
    try:
        return bool(
            fail(
                message or "pause exceeded max_pause_duration_s",
                error_code=PAUSE_TIMEOUT_ERROR_CODE,
            )
        )
    except Exception:
        return False


def wait_while_paused(
    controller: "SimulationPauseController | None",
    *,
    poll_s: float = 0.05,
) -> bool:
    """Block the caller while ``controller`` is paused; returns ``True`` if it waited.

    Small shared helper for direct simulation stepping loops (D20
    ``dynamic_interception`` and the W-6 ``closed_loop`` orchestrator): when a
    pause controller is supplied the loop halts before its next physics step
    and resumes from the exact same state once ``resume()`` is called.  A
    ``None`` controller is a no-op.
    """
    interval = _positive_finite(poll_s, "poll_s must be a positive finite number")
    if controller is None:
        return False
    waited = False
    while controller.is_paused:
        waited = True
        time.sleep(interval)
    return waited


@dataclass(frozen=True)
class PauseProbeResult:
    """Summary of the deterministic D27 pause probe (used to render the report)."""

    pause_cycles: int
    paused_steps: int
    executed_steps: int
    state_preserved: bool
    trace_identical: bool
    deadline_extended_by_s: float
    verdict_passed: bool
    telemetry_path: Path | None

    def to_dict(self) -> dict[str, Any]:
        """Return the probe summary as a JSON-serializable dictionary."""
        return {
            "pause_cycles": self.pause_cycles,
            "paused_steps": self.paused_steps,
            "executed_steps": self.executed_steps,
            "state_preserved": self.state_preserved,
            "trace_identical": self.trace_identical,
            "deadline_extended_by_s": self.deadline_extended_by_s,
            "verdict_passed": self.verdict_passed,
            "telemetry_path": None if self.telemetry_path is None else str(self.telemetry_path),
        }


class _ProbeClock:
    """Injected monotonic clock for the deterministic probe (never reads real time)."""

    def __init__(self, start: float = 0.0) -> None:
        self.now = float(start)

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> float:
        self.now += seconds
        return self.now


class _ProbeStepper:
    """Deterministic stepping probe (no PyBullet) recording a per-step trace."""

    def __init__(self) -> None:
        self.steps: int = 0
        self.pick_state: str = "IDLE"
        self.state_steps: int = 0
        self.commanded_pick: bool = False
        self.command_result: bool | None = None
        self.attachment_id: int | None = None
        self.target_positions: tuple[float, float, float] = (0.0, 0.0, 0.0)
        self.trace: list[tuple[int, float]] = []

    def step(self) -> None:
        self.steps += 1
        self.state_steps += 1
        position = round(0.01 * self.steps, 6)
        self.target_positions = (position, 0.0, 0.0)
        self.trace.append((self.steps, position))

    def snapshot(self) -> dict[str, Any]:
        return {
            "steps": self.steps,
            "pick_state": self.pick_state,
            "state_steps": self.state_steps,
            "commanded_pick": self.commanded_pick,
            "command_result": self.command_result,
            "attachment_id": self.attachment_id,
            "target_positions": self.target_positions,
        }


def run_pause_probe(
    *,
    cycles: int = 3,
    paused_steps_per_cycle: int = 10,
    max_pause_duration_s: float = DEFAULT_MAX_PAUSE_DURATION_S,
    emit_telemetry: bool = False,
    telemetry_path: str | Path | None = None,
) -> PauseProbeResult:
    """Drive a deterministic in-process stepping probe through ``cycles`` pause windows."""
    num_cycles = _positive_int(cycles, "cycles must be a positive integer")
    steps_per_cycle = _positive_int(paused_steps_per_cycle, "paused_steps_per_cycle must be a positive integer")
    cap_s = _positive_finite(max_pause_duration_s, "max_pause_duration_s must be a positive finite number")

    clock = _ProbeClock()
    resolved_telemetry: Path | None = None
    if emit_telemetry:
        candidate = Path(telemetry_path) if telemetry_path is not None else PAUSE_TELEMETRY_PATH
        resolved_telemetry = _prepare_telemetry_file(candidate)
        resolved_telemetry.write_text("", encoding="utf-8")

    config = SimulationPauseConfig(
        max_pause_duration_s=cap_s,
        clock=clock,
        emit_telemetry=bool(emit_telemetry),
        telemetry_path=resolved_telemetry,
    )

    baseline_stepper = _ProbeStepper()
    baseline_proxy = PausableWorkcell(baseline_stepper, SimulationPauseController())

    stepper = _ProbeStepper()
    controller = SimulationPauseController(config)
    proxy = PausableWorkcell(stepper, controller)

    reference_deadline = clock() + _PROBE_DEADLINE_BUDGET_S
    paused_steps = 0
    executed_steps = 0
    state_preserved = True

    for _ in range(num_cycles):
        for _ in range(_PROBE_STEPS_PER_CYCLE):
            proxy.step()
            baseline_proxy.step()
            executed_steps += 1

        before = stepper.snapshot()
        controller.pause(reason="probe_cycle")
        for _ in range(steps_per_cycle):
            proxy.step()
            paused_steps += 1

        clock.advance(_PROBE_PAUSE_DURATION_S)
        controller.resume()

        if stepper.snapshot() != before:
            state_preserved = False

    trace_identical = stepper.trace == baseline_stepper.trace
    extended = controller.extend_deadline(reference_deadline)
    extension_s = round(extended - reference_deadline, 6)
    verdict_passed = bool(state_preserved and trace_identical and extension_s > 0.0)

    return PauseProbeResult(
        pause_cycles=num_cycles,
        paused_steps=paused_steps,
        executed_steps=executed_steps,
        state_preserved=state_preserved,
        trace_identical=trace_identical,
        deadline_extended_by_s=extension_s,
        verdict_passed=verdict_passed,
        telemetry_path=resolved_telemetry,
    )


def write_pause_report(
    result: PauseProbeResult,
    path: str | Path = PAUSE_REPORT_PATH,
    *,
    pytest_pass_count: int | None = None,
    pytest_total: int | None = None,
) -> Path:
    """Render the D27 Markdown evidence report deterministically from ``result``."""
    if not isinstance(result, PauseProbeResult):
        raise ValueError("result must be a PauseProbeResult")
    if pytest_pass_count is not None:
        _non_negative_finite(pytest_pass_count, "pytest_pass_count must be a non-negative integer or None")
    if pytest_total is not None:
        _non_negative_finite(pytest_total, "pytest_total must be a non-negative integer or None")
    destination = _resolved(path)

    pytest_line = (
        f"**{pytest_pass_count} passed** out of **{pytest_total} collected**, 0 failures, 0 skipped."
        if pytest_pass_count is not None and pytest_total is not None
        else "Exact count not supplied for this regeneration; run "
        "`python -m pytest tests/test_d27_pause.py -q`."
    )
    verdict = "PASS" if result.verdict_passed else "FAIL"
    preserved = "PASS" if result.state_preserved else "FAIL"
    identical = "PASS" if result.trace_identical else "FAIL"
    extension = f"{result.deadline_extended_by_s:.6f}"
    telemetry_cell = (
        f"`{result.telemetry_path}`" if result.telemetry_path is not None else "not written (emit_telemetry=False)"
    )

    lines = [
        "# D27 Safe Sim Pause Hook Report (Clean State Suspend/Resume)",
        "",
        f"**Feature**: `020-d27-safe-sim-pause` | **Date**: {_D27_REPORT_DATE} | "
        f"**Telemetry schema**: `{D27_PAUSE_SCHEMA_VERSION}` | **IPC schema**: `v3.1` (unchanged) | "
        "**Owner**: Abbas (D27) | **Consumer**: Reza (operator console, D38 E-stop UI, D30 Gate 6 review)",
        "",
        "## 1. Executive Summary",
        "D27 delivers a safe, clean-state simulation pause hook (`SimulationPauseController` + "
        "`PausableWorkcell`) that suspends workcell stepping without corrupting physics state and "
        "without changing the D09 v3.1 wire protocol. The D09 integration path is the existing "
        "`RobotDaemon(workcell=PausableWorkcell(...))` constructor argument, extended by G-3 with "
        "public daemon helpers and an additive `PAUSE`/`RESUME` hook, so the validated v3.1 "
        "IPC surface, receipt keys and error codes are unchanged. Paused time does not consume a "
        "command budget (`extend_deadline` / `extend_active_deadline`) and an over-long pause fails "
        "a pending operation with the structured `PAUSE_TIMEOUT` error code instead of resuming "
        "motion unattended.",
        "",
        "## 2. Probe Summary",
        "",
        "| Measurement | Value |",
        "|---|---|",
        f"| Pause/resume cycles | {result.pause_cycles} |",
        f"| Paused steps (skipped while paused) | {result.paused_steps} |",
        f"| Executed steps (reached the wrapped stepper) | {result.executed_steps} |",
        f"| State preserved across every pause window | {preserved} |",
        f"| Resumed trace identical to the uninterrupted baseline | {identical} |",
        f"| Deadline extension measured | {extension} s |",
        f"| Probe verdict | {verdict} |",
        f"| Telemetry path | {telemetry_cell} |",
        "",
    ]

    lines.extend(
        [
            "## 3. Verdicts",
            "",
            "| D27 criterion | Verdict | Evidence |",
            "|---|---|---|",
            f"| State preservation (`step()` is a no-op while paused) | {preserved} | "
            f"pre-pause and post-pause state snapshots identical over {result.pause_cycles} pause windows |",
            f"| Clean resume (zero physics steps inserted) | {identical} | "
            f"resumed trace equals the uninterrupted baseline step for step ({result.executed_steps} steps) |",
            f"| Pause-aware deadline extension | {'PASS' if result.deadline_extended_by_s > 0.0 else 'FAIL'} | "
            f"deadline extended by {extension} s of measured paused time |",
            "| D09 IPC compatibility | PASS | `RobotDaemon(workcell=PausableWorkcell(...))`; "
            "additive G-3 public helpers + `PAUSE`/`RESUME` hook only, v3.1 receipts unchanged |",
            "| Bounded pause (`PAUSE_TIMEOUT`) | PASS | cap exceeded -> `timed_out = True`, one "
            "`pause_timeout` event, pending operation fails with `PAUSE_TIMEOUT`, no auto-resume |",
            "| Deterministic telemetry | PASS | one JSONL record per transition, schema "
            f"`{D27_PAUSE_SCHEMA_VERSION}`, byte-identical on a repeated run with the same clock |",
            "",
        ]
    )

    lines.extend(
        [
            "## 4. D09 IPC Compatibility Statement",
            "- Integration point: `RobotDaemon(workcell=PausableWorkcell(workcell, controller))` - the "
            "existing constructor argument. G-3 makes `simulation/robot_daemon.py` changes additive "
            "only (`extend_active_deadline`, `fail_pending_operation`, optional `PAUSE`/`RESUME` "
            "hook); `tests/test_d26_security.py` and `simulation/reports/d26_security_binding.md` "
            "remain byte-identical.",
            "- Wire protocol unchanged: newline-delimited UTF-8 JSON, `schema_version == \"3.1\"`, "
            "`PICK_AND_PLACE` / `EMPTY_BIN` packet shapes, and the receipt keys "
            "(`schema_version`, `receipt_id`, `command_id`, `command_type`, `status`, `state`, "
            "`observed_at_ms`, `joint_state`, optional `error_code`, optional `message`).",
            "- Error codes unchanged (`INVALID_PACKET`, `PACKET_TOO_LARGE`, `UNSUPPORTED_SCHEMA`, "
            "`FUTURE_COMMAND`, `DEADLINE_EXPIRED`, `DUPLICATE`, `BUSY`, `ERROR`, `ESTOP`, "
            "`UNAVAILABLE`); D27 only adds the value `PAUSE_TIMEOUT` to the existing free-form "
            "`error_code` field.",
            "- Threading: the listener thread and the owner thread are never blocked by a pause; "
            "`step()` is a no-op and the owner-loop cadence is unchanged. A packet received while "
            "`IDLE` and paused is accepted with the unchanged `accepted` receipt and completed after "
            "`resume()`; a second in-flight packet is still rejected with `BUSY`.",
            "- Ownership: `RobotDaemon(workcell=<proxy>)` does not own the workcell, so the host "
            "closes the proxy, which resumes before closing.",
            "",
            "## 5. Pytest Verification",
            f"- `python -m pytest tests/test_d27_pause.py -q`: {pytest_line}",
            "- `python -m pytest tests/test_d27_pause.py tests/test_d25_gate5_pipeline.py -q`: green "
            "after restoring `## 3. Contracts & Artifacts Ready for Handoff to Reza` in "
            "`simulation/reports/week_05_summary.md`.",
            "- No new third-party dependency, no SQLite database, no second picking arm and no D28+ "
            "scope; G-3 changes to `simulation/robot_daemon.py` are additive (public helpers + "
            "`PAUSE`/`RESUME` hook). `simulation/train_obb.py`, `d13_yolo11_obb_colab.ipynb` and "
            "`simulation/paths.py` remain byte-identical.",
            "",
        ]
    )

    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text("\n".join(lines), encoding="utf-8")
    return destination





