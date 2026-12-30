"""D27 safe sim pause hook tests.

Covers state preservation, step-for-step equality after resume, idempotent and
thread-safe pause/resume, D09 IPC compatibility over a real loopback daemon,
pause-aware deadline extension, the bounded-pause ``PAUSE_TIMEOUT`` cap and the
deterministic JSONL telemetry / Markdown report evidence.

No PyBullet GUI, no database and no real sleeps: timing is driven by an injected
monotonic clock.
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import socket
import threading
import time
from types import SimpleNamespace
from typing import Any

import pytest

from simulation.robot_daemon import DaemonConfig, RobotDaemon, RobotDaemonState
from simulation.sim_pause import (
    D27_PAUSE_SCHEMA_VERSION,
    DEFAULT_MAX_PAUSE_DURATION_S,
    PAUSE_REPORT_PATH,
    PAUSE_TELEMETRY_PATH,
    PAUSE_TIMEOUT_ERROR_CODE,
    PausableWorkcell,
    PauseEvent,
    PauseProbeResult,
    SimulationPauseConfig,
    SimulationPauseController,
    SimulationPauseState,
    extend_active_deadline,
    fail_pending_operation,
    run_pause_probe,
    wait_while_paused,
    write_pause_report,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
D09_ACCEPTED_RECEIPT_KEYS = {
    "schema_version",
    "receipt_id",
    "command_id",
    "command_type",
    "status",
    "state",
    "observed_at_ms",
    "joint_state",
}
PAUSE_EVENT_KEYS = [
    "schema_version",
    "event",
    "reason",
    "sequence",
    "at_s",
    "paused_duration_s",
    "timed_out",
]


class FakeClock:
    """Deterministic monotonic clock injected through ``SimulationPauseConfig``."""

    def __init__(self, start: float = 100.0) -> None:
        self.now = float(start)

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> float:
        self.now += seconds
        return self.now


class FakeArm:
    """Minimal D09 arm stand-in: counts the state snapshots the owner loop reads."""

    def __init__(self) -> None:
        self.snapshot_calls = 0

    def state_snapshot(self) -> dict[str, Any]:
        self.snapshot_calls += 1
        return {
            "joint_states": [0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
            "end_effector_link": "tool0",
            "end_effector_position_m": [0.0, 0.0, 0.0],
        }


class SteppingProbe:
    """Deterministic stepping workcell stand-in with a pick state machine."""

    def __init__(self, time_step: float = 0.002) -> None:
        self.arm = FakeArm()
        self.config = SimpleNamespace(time_step=time_step)
        self.client_id = 0
        self.steps = 0
        self.state_steps = 0
        self.pick_state = "IDLE"
        self.commanded_pick = False
        self.command_result: bool | None = None
        self.attachment_id: int | None = None
        self.target_positions = [0.0, 0.0, 0.0]
        self.trace: list[dict[str, Any]] = []
        self.started_picks: list[tuple[tuple[float, ...], int]] = []
        self.closed = False

    def start_commanded_pick(self, target: Any, target_bin: int) -> None:
        self.started_picks.append((tuple(float(value) for value in target), int(target_bin)))
        self.commanded_pick = True
        self.command_result = None

    def step(self) -> None:
        self.steps += 1
        self.state_steps += 1
        position = round(0.01 * self.steps, 6)
        self.target_positions = [position, 0.0, 0.0]
        if self.commanded_pick:
            if self.pick_state == "IDLE":
                self.pick_state = "APPROACH"
            elif self.pick_state == "APPROACH" and self.state_steps % 4 == 0:
                self.pick_state = "DESCEND"
            elif self.pick_state == "DESCEND" and self.steps % 6 == 0:
                self.pick_state = "ATTACHED"
                self.attachment_id = 1
        self.trace.append(
            {
                "step": self.steps,
                "pick_state": self.pick_state,
                "attachment_id": self.attachment_id,
                "position": position,
            }
        )

    def snapshot(self) -> dict[str, Any]:
        return {
            "steps": self.steps,
            "state_steps": self.state_steps,
            "pick_state": self.pick_state,
            "commanded_pick": self.commanded_pick,
            "command_result": self.command_result,
            "attachment_id": self.attachment_id,
            "target_positions": list(self.target_positions),
        }

    def close(self) -> None:
        self.closed = True


class FakeActiveOperation:
    """Stand-in for the D09 daemon's ``_active`` record (deadline carrier only)."""

    def __init__(self, deadline_monotonic: float) -> None:
        self.deadline_monotonic = deadline_monotonic


class FakeDeadlineDaemon:
    """Stand-in exposing the D09 daemon's public D27 helper methods (G-3).

    The internal ``_lock`` / ``_active`` fields mirror the real daemon so the
    existing assertions can still inspect the deadline carrier, but
    ``simulation/sim_pause.py`` now reaches this double only through
    ``extend_active_deadline()`` / ``fail_pending_operation()``.
    """

    def __init__(self, deadline_monotonic: float | None = None) -> None:
        self._lock = threading.RLock()
        self._active = (
            FakeActiveOperation(deadline_monotonic) if deadline_monotonic is not None else None
        )

    def extend_active_deadline(self, delta_s: float) -> bool:
        with self._lock:
            if self._active is None:
                return False
            self._active.deadline_monotonic += float(delta_s)
            return True

    def fail_pending_operation(
        self, reason: str | None = None, *, error_code: str = PAUSE_TIMEOUT_ERROR_CODE
    ) -> bool:
        with self._lock:
            if self._active is None:
                return False
            self._active = None
            return True


def pick_packet(command_id: str = "pause-pick-1", *, ttg_ms: int = 10000) -> dict[str, Any]:
    """A valid D09 v3.1 ``PICK_AND_PLACE`` packet with a fresh trigger timestamp."""
    return {
        "schema_version": "3.1",
        "command_id": command_id,
        "track_id": 7,
        "target_bin": 2,
        "grasp_position_mm": {"x": 100.0, "y": 20.0, "z": 40.0},
        "grasp_normal": {"nx": 0.0, "ny": 0.0, "nz": 1.0},
        "grasp_score": 0.9,
        "trigger_timestamp_ms": int(time.time() * 1000),
        "ttg_ms": ttg_ms,
    }


def send_packet(sock: socket.socket, packet: dict[str, Any]) -> None:
    sock.sendall(json.dumps(packet).encode("utf-8") + b"\n")


@pytest.fixture
def fake_clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def pause_controller(fake_clock: FakeClock) -> SimulationPauseController:
    return SimulationPauseController(SimulationPauseConfig(clock=fake_clock))


# --------------------------------------------------------------------------
# US1 - Pause and resume without corrupting simulation state
# --------------------------------------------------------------------------


def test_pause_skips_workcell_steps_and_preserves_state(
    pause_controller: SimulationPauseController, fake_clock: FakeClock
) -> None:
    probe = SteppingProbe()
    proxy = PausableWorkcell(probe, pause_controller)
    proxy.start_commanded_pick((0.10, 0.20, 0.30), 2)
    proxy.commanded_pick = True
    for _ in range(20):
        proxy.step()
    assert probe.steps == 20
    before = probe.snapshot()
    trace_before = list(probe.trace)

    assert pause_controller.pause(reason="operator_hold") is True
    assert proxy.is_paused is True
    for _ in range(30):
        proxy.step()
    fake_clock.advance(12.5)

    assert probe.snapshot() == before
    assert probe.steps == 20
    assert probe.pick_state == before["pick_state"]
    assert probe.state_steps == 20
    assert probe.commanded_pick is True
    assert probe.command_result == before["command_result"]
    assert probe.attachment_id == before["attachment_id"]
    assert probe.target_positions == before["target_positions"]
    assert probe.trace == trace_before
    assert proxy.skipped_steps == 30
    assert pause_controller.skipped_steps == 30
    assert pause_controller.pause_count == 1
    assert pause_controller.current_pause_s == pytest.approx(12.5)
    assert pause_controller.is_paused is True


@pytest.mark.parametrize(
    ("windows", "paused_steps", "executed_per_segment"),
    [(1, 1, 8), (3, 10, 6), (5, 0, 4)],
)
def test_resumed_trace_matches_uninterrupted_baseline(
    windows: int, paused_steps: int, executed_per_segment: int
) -> None:
    clock = FakeClock()
    controller = SimulationPauseController(SimulationPauseConfig(clock=clock))
    probe = SteppingProbe()
    probe.start_commanded_pick((0.05, 0.0, 0.02), 4)
    proxy = PausableWorkcell(probe, controller)

    baseline_probe = SteppingProbe()
    baseline_probe.start_commanded_pick((0.05, 0.0, 0.02), 4)
    baseline_proxy = PausableWorkcell(
        baseline_probe, SimulationPauseController(SimulationPauseConfig(clock=FakeClock()))
    )

    for index in range(windows):
        for _ in range(executed_per_segment):
            proxy.step()
            baseline_proxy.step()
        assert controller.pause(reason=f"window_{index}") is True
        for _ in range(paused_steps):
            proxy.step()
        clock.advance(1.5)
        assert controller.resume() is True
    for _ in range(executed_per_segment):
        proxy.step()
        baseline_proxy.step()

    assert probe.trace == baseline_probe.trace
    assert probe.steps == baseline_probe.steps
    assert probe.snapshot() == baseline_probe.snapshot()
    assert controller.pause_count == windows
    assert controller.skipped_steps == windows * paused_steps
    assert controller.paused_duration_s == pytest.approx(windows * 1.5)


def test_pause_and_resume_are_idempotent_and_thread_safe() -> None:
    clock = FakeClock()
    controller = SimulationPauseController(SimulationPauseConfig(clock=clock))
    assert controller.resume() is False
    assert controller.pause(reason="operator") is True
    clock.advance(2.0)
    assert controller.pause(reason="second_call") is False
    assert controller.pause_count == 1
    assert controller.current_pause_s == pytest.approx(2.0)
    assert controller.resume() is True
    assert controller.resume() is False
    assert controller.paused_duration_s == pytest.approx(2.0)
    assert controller.toggle() is True
    assert controller.is_paused is True
    assert controller.toggle() is False
    assert controller.is_paused is False
    assert controller.pause_count == 2

    concurrent = SimulationPauseController(SimulationPauseConfig(clock=FakeClock()))
    probe = SteppingProbe()
    proxy = PausableWorkcell(probe, concurrent)
    pause_results: list[bool] = []
    guard = threading.Lock()

    def toggle_loop() -> None:
        for _ in range(60):
            paused = concurrent.toggle()
            with guard:
                pause_results.append(paused)

    def step_loop() -> None:
        for _ in range(200):
            proxy.step()

    threads = [threading.Thread(target=toggle_loop) for _ in range(4)]
    threads += [threading.Thread(target=step_loop) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5.0)
        assert not thread.is_alive()

    assert probe.steps + concurrent.skipped_steps == 400
    assert concurrent.pause_count == pause_results.count(True)
    assert concurrent.snapshot()["pause_count"] == concurrent.pause_count


def test_pausable_workcell_forwards_attributes_and_resumes_before_close(
    pause_controller: SimulationPauseController,
) -> None:
    probe = SteppingProbe()
    proxy = PausableWorkcell(probe, pause_controller)
    assert proxy.controller is pause_controller
    assert proxy.arm is probe.arm
    assert proxy.config is probe.config
    assert proxy.client_id == probe.client_id

    proxy.start_commanded_pick((0.20, 0.10, 0.05), 3)
    assert proxy.commanded_pick is True
    assert probe.started_picks == [((0.20, 0.10, 0.05), 3)]
    proxy.command_result = True
    assert proxy.command_result is True
    assert probe.command_result is True

    assert pause_controller.pause(reason="before_close") is True
    assert proxy.is_paused is True
    proxy.close()
    assert pause_controller.is_paused is False
    assert pause_controller.state is SimulationPauseState.RUNNING
    assert probe.closed is True

    configured = PausableWorkcell(SteppingProbe(), config=SimulationPauseConfig(clock=FakeClock()))
    assert isinstance(configured.controller, SimulationPauseController)
    assert configured.is_paused is False
    assert configured.skipped_steps == 0


# --------------------------------------------------------------------------
# US2 - The pause hook keeps the D09 IPC contract intact
# --------------------------------------------------------------------------


def test_paused_daemon_accepts_v31_command_and_completes_after_resume() -> None:
    controller = SimulationPauseController(SimulationPauseConfig(clock=FakeClock()))
    probe = SteppingProbe()
    proxy = PausableWorkcell(probe, controller)
    assert controller.pause(reason="operator") is True
    entered = threading.Event()
    handled: list[str] = []

    def pick_handler(command: Any, workcell: Any) -> bool:
        handled.append(command.command_id)
        entered.set()
        controller.wait_if_paused(timeout=5.0)
        return True

    daemon = RobotDaemon(config=DaemonConfig(port=0), workcell=proxy, pick_handler=pick_handler).start()
    try:
        with socket.create_connection(daemon.address, timeout=1) as client:
            client.settimeout(5)
            stream = client.makefile("rb")
            send_packet(client, pick_packet("pause-pick-1"))

            accepted = json.loads(stream.readline())
            assert set(accepted) == D09_ACCEPTED_RECEIPT_KEYS
            assert accepted["schema_version"] == "3.1"
            assert accepted["status"] == "accepted"
            assert accepted["state"] == "EXECUTING_PICK"
            assert accepted["command_type"] == "PICK_AND_PLACE"
            assert accepted["command_id"] == "pause-pick-1"

            assert entered.wait(2.0)
            assert handled == ["pause-pick-1"]
            assert probe.steps == 0
            assert controller.is_paused is True

            assert controller.resume() is True
            terminal = json.loads(stream.readline())
        assert set(terminal) == D09_ACCEPTED_RECEIPT_KEYS
        assert terminal["schema_version"] == "3.1"
        assert terminal["status"] == "completed"
        assert terminal["state"] == "IDLE"
        assert terminal["command_id"] == "pause-pick-1"
        assert probe.steps >= 1
    finally:
        controller.resume()
        daemon.close()


def test_paused_daemon_rejects_second_inflight_command_with_busy() -> None:
    controller = SimulationPauseController(SimulationPauseConfig(clock=FakeClock()))
    probe = SteppingProbe()
    proxy = PausableWorkcell(probe, controller)
    assert controller.pause(reason="operator") is True
    entered = threading.Event()

    def pick_handler(command: Any, workcell: Any) -> bool:
        entered.set()
        controller.wait_if_paused(timeout=5.0)
        return True

    daemon = RobotDaemon(config=DaemonConfig(port=0), workcell=proxy, pick_handler=pick_handler).start()
    first_client: socket.socket | None = None
    try:
        first_client = socket.create_connection(daemon.address, timeout=1)
        first_client.settimeout(5)
        first_stream = first_client.makefile("rb")
        send_packet(first_client, pick_packet("pause-busy-1"))
        accepted = json.loads(first_stream.readline())
        assert accepted["status"] == "accepted"
        assert set(accepted) == D09_ACCEPTED_RECEIPT_KEYS
        assert entered.wait(2.0)

        with socket.create_connection(daemon.address, timeout=1) as second_client:
            second_client.settimeout(2)
            send_packet(second_client, pick_packet("pause-busy-2"))
            rejected = json.loads(second_client.makefile("rb").readline())
        assert rejected["status"] == "rejected"
        assert rejected["error_code"] == "BUSY"
        assert rejected["command_id"] == "pause-busy-2"
        assert rejected["state"] == "EXECUTING_PICK"
        assert rejected["schema_version"] == "3.1"
        assert probe.steps == 0

        assert controller.resume() is True
        terminal = json.loads(first_stream.readline())
        assert terminal["status"] == "completed"
        assert terminal["schema_version"] == "3.1"
    finally:
        controller.resume()
        if first_client is not None:
            first_client.close()
        daemon.close()


def test_pause_does_not_block_owner_or_listener_threads() -> None:
    controller = SimulationPauseController(SimulationPauseConfig(clock=FakeClock()))
    probe = SteppingProbe(time_step=0.001)
    proxy = PausableWorkcell(probe, controller)
    assert controller.pause(reason="operator") is True

    daemon = RobotDaemon(
        config=DaemonConfig(port=0), workcell=proxy, pick_handler=lambda command, workcell: True
    ).start()
    try:
        before_calls = probe.arm.snapshot_calls
        deadline = time.monotonic() + 2.0
        while probe.arm.snapshot_calls < before_calls + 5 and time.monotonic() < deadline:
            time.sleep(0.005)
        assert probe.arm.snapshot_calls >= before_calls + 5
        assert probe.steps == 0

        with socket.create_connection(daemon.address, timeout=1) as client:
            client.settimeout(1)
            client.sendall(b"{bad json\n")
            started = time.perf_counter()
            receipt = json.loads(client.makefile("rb").readline())
            elapsed_ms = (time.perf_counter() - started) * 1000.0
        assert receipt["status"] == "rejected"
        assert receipt["error_code"] == "INVALID_PACKET"
        assert receipt["schema_version"] == "3.1"
        assert elapsed_ms < 500.0
        assert probe.steps == 0
        assert controller.is_paused is True
        assert daemon.state == RobotDaemonState.IDLE
    finally:
        controller.resume()
        daemon.close()


# --------------------------------------------------------------------------
# US3 - Pause-aware deadlines and a bounded safety cap
# --------------------------------------------------------------------------


def test_pause_extends_active_deadline_by_exact_paused_duration() -> None:
    clock = FakeClock(start=1000.0)
    controller = SimulationPauseController(SimulationPauseConfig(clock=clock))
    original_deadline = clock() + 1.0
    daemon = FakeDeadlineDaemon(deadline_monotonic=original_deadline)

    assert controller.pause(reason="operator") is True
    clock.advance(1.5)
    assert controller.current_pause_s == pytest.approx(1.5)
    assert controller.resume() is True
    assert controller.paused_duration_s == pytest.approx(1.5)

    assert controller.extend_deadline(1000.0) == pytest.approx(1001.5)
    assert extend_active_deadline(daemon, controller.paused_duration_s) is True
    assert daemon._active is not None
    assert daemon._active.deadline_monotonic == pytest.approx(original_deadline + 1.5)
    assert clock() > original_deadline
    assert clock() < daemon._active.deadline_monotonic

    assert extend_active_deadline(FakeDeadlineDaemon(), 1.0) is False
    assert extend_active_deadline(object(), 1.0) is False
    with pytest.raises(ValueError, match="extension_s must be a non-negative finite number"):
        extend_active_deadline(daemon, -0.1)
    with pytest.raises(ValueError, match="extension_s must be a non-negative finite number"):
        extend_active_deadline(daemon, float("nan"))


def test_genuine_deadline_miss_still_reports_deadline_expired_after_resume() -> None:
    controller = SimulationPauseController(SimulationPauseConfig(clock=FakeClock()))
    probe = SteppingProbe()
    proxy = PausableWorkcell(probe, controller)
    entered = threading.Event()

    def pick_handler(command: Any, workcell: Any) -> bool | None:
        entered.set()
        return None

    daemon = RobotDaemon(config=DaemonConfig(port=0), workcell=proxy, pick_handler=pick_handler).start()
    try:
        with socket.create_connection(daemon.address, timeout=1) as client:
            client.settimeout(5)
            stream = client.makefile("rb")
            send_packet(client, pick_packet("pause-deadline", ttg_ms=200))
            accepted = json.loads(stream.readline())
            assert accepted["status"] == "accepted"
            assert accepted["schema_version"] == "3.1"
            assert entered.wait(2.0)

            assert controller.pause(reason="zero_window") is True
            assert controller.resume() is True
            assert controller.paused_duration_s == pytest.approx(0.0)
            assert extend_active_deadline(daemon, controller.paused_duration_s) is True

            terminal = json.loads(stream.readline())
        assert terminal["status"] == "failed"
        assert terminal["error_code"] == "DEADLINE_EXPIRED"
        assert terminal["state"] == "ERROR"
        assert terminal["schema_version"] == "3.1"
        assert daemon.state == RobotDaemonState.ERROR
        daemon.reset(authorized=True)
        assert daemon.state == RobotDaemonState.IDLE
        assert probe.commanded_pick is False
    finally:
        controller.resume()
        daemon.close()


def test_pause_cap_sets_timed_out_and_fails_pending_operation_with_pause_timeout(tmp_path: Path) -> None:
    telemetry = tmp_path / "pause_cap_events.jsonl"
    clock = FakeClock()
    controller = SimulationPauseController(
        SimulationPauseConfig(
            max_pause_duration_s=2.0, clock=clock, emit_telemetry=True, telemetry_path=telemetry
        )
    )
    probe = SteppingProbe()
    proxy = PausableWorkcell(probe, controller)
    entered = threading.Event()

    def pick_handler(command: Any, workcell: Any) -> bool | None:
        entered.set()
        return None

    assert controller.pause(reason="operator_break") is True
    daemon = RobotDaemon(config=DaemonConfig(port=0), workcell=proxy, pick_handler=pick_handler).start()
    try:
        with socket.create_connection(daemon.address, timeout=1) as client:
            client.settimeout(5)
            stream = client.makefile("rb")
            send_packet(client, pick_packet("pause-cap", ttg_ms=60000))
            accepted = json.loads(stream.readline())
            assert accepted["status"] == "accepted"
            assert entered.wait(2.0)
            assert probe.steps == 0

            clock.advance(2.5)
            deadline = time.monotonic() + 2.0
            while not controller.timed_out and time.monotonic() < deadline:
                time.sleep(0.005)
            assert controller.timed_out is True
            assert controller.state is SimulationPauseState.TIMED_OUT
            assert controller.is_paused is True

            assert fail_pending_operation(daemon) is True
            terminal = json.loads(stream.readline())
        assert terminal["status"] == "failed"
        assert terminal["error_code"] == PAUSE_TIMEOUT_ERROR_CODE == "PAUSE_TIMEOUT"
        assert terminal["state"] == "ERROR"
        assert terminal["schema_version"] == "3.1"

        for _ in range(10):
            proxy.step()
        events = [json.loads(line) for line in telemetry.read_text(encoding="utf-8").splitlines()]
        assert [event["event"] for event in events] == ["paused", "pause_timeout"]
        assert events[1]["reason"] == "pause_cap"
        assert events[1]["timed_out"] is True
        assert events[1]["paused_duration_s"] == pytest.approx(2.5)
        assert controller.is_paused is True
        assert controller.snapshot()["timed_out"] is True

        assert controller.resume() is True
        assert controller.state is SimulationPauseState.RUNNING
        resumed = json.loads(telemetry.read_text(encoding="utf-8").splitlines()[-1])
        assert resumed["event"] == "resumed"
        assert resumed["timed_out"] is True
        assert resumed["paused_duration_s"] == pytest.approx(2.5)
    finally:
        controller.resume()
        daemon.close()


def test_pause_configuration_and_reason_validation(tmp_path: Path) -> None:
    default = SimulationPauseConfig()
    assert default.max_pause_duration_s == DEFAULT_MAX_PAUSE_DURATION_S == 300.0
    assert default.emit_telemetry is False
    assert default.telemetry_path is None
    assert callable(default.clock)
    assert PAUSE_TELEMETRY_PATH == Path("runs/pause/d27_pause_events.jsonl")
    assert DEFAULT_MAX_PAUSE_DURATION_S == 300.0

    for value in (0, -1.0, float("nan"), float("inf"), True):
        with pytest.raises(ValueError, match="max_pause_duration_s must be a positive finite number"):
            SimulationPauseConfig(max_pause_duration_s=value)
    with pytest.raises(ValueError, match="clock must be callable"):
        SimulationPauseConfig(clock="not-callable")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="emit_telemetry must be a bool"):
        SimulationPauseConfig(emit_telemetry="yes")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="telemetry_path must be a path or None"):
        SimulationPauseConfig(telemetry_path=42)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="config must be a SimulationPauseConfig or None"):
        SimulationPauseController("not-a-config")  # type: ignore[arg-type]

    controller = SimulationPauseController(SimulationPauseConfig(clock=FakeClock()))
    for reason in ("", "   ", "\t", None):
        with pytest.raises(ValueError, match="reason must be a non-blank string"):
            controller.pause(reason=reason)  # type: ignore[arg-type]
    assert controller.is_paused is False

    for timeout in (-0.1, float("nan"), float("inf"), "1"):
        with pytest.raises(ValueError, match="timeout must be None or a non-negative finite number"):
            controller.wait_if_paused(timeout=timeout)  # type: ignore[arg-type]

    with pytest.raises(ValueError, match="workcell must expose a step"):
        PausableWorkcell(None)
    with pytest.raises(ValueError, match="workcell must expose a step"):
        PausableWorkcell(object())
    with pytest.raises(ValueError, match="cycles must be a positive integer"):
        run_pause_probe(cycles=0)
    with pytest.raises(ValueError, match="paused_steps_per_cycle must be a positive integer"):
        run_pause_probe(paused_steps_per_cycle=-1)
    with pytest.raises(ValueError, match="result must be a PauseProbeResult"):
        write_pause_report("not-a-result")  # type: ignore[arg-type]

    blocked = tmp_path / "blocked"
    blocked.write_text("not a directory", encoding="utf-8")
    broken = SimulationPauseController(
        SimulationPauseConfig(emit_telemetry=True, telemetry_path=blocked / "d27_events.jsonl")
    )
    with pytest.raises(OSError):
        broken.pause(reason="operator")


def test_wait_if_paused_blocks_until_resume_and_bounds_the_wait() -> None:
    clock = FakeClock()
    controller = SimulationPauseController(SimulationPauseConfig(clock=clock))
    assert controller.wait_if_paused() is False

    assert controller.pause(reason="operator") is True
    results: list[bool] = []

    def waiter() -> None:
        results.append(controller.wait_if_paused(timeout=5.0))

    thread = threading.Thread(target=waiter)
    thread.start()
    time.sleep(0.05)
    assert thread.is_alive()
    assert controller.resume() is True
    thread.join(timeout=2.0)
    assert not thread.is_alive()
    assert results == [True]

    assert controller.pause(reason="operator") is True

    def timeout_waiter() -> None:
        results.append(controller.wait_if_paused(timeout=0.02))

    def advance_clock() -> None:
        time.sleep(0.01)
        clock.advance(0.5)

    started = time.perf_counter()
    thread = threading.Thread(target=timeout_waiter)
    advancer = threading.Thread(target=advance_clock)
    thread.start()
    advancer.start()
    thread.join(timeout=2.0)
    advancer.join(timeout=2.0)
    assert not thread.is_alive()
    assert results[-1] is True
    assert time.perf_counter() - started < 1.0
    assert controller.is_paused is True
    assert controller.state is SimulationPauseState.PAUSED


# --------------------------------------------------------------------------
# US4 - Auditable pause evidence: telemetry, report and pytest coverage
# --------------------------------------------------------------------------


def test_pause_telemetry_jsonl_is_deterministic_and_schema_v1(tmp_path: Path) -> None:
    def run(path: Path) -> bytes:
        clock = FakeClock(start=50.0)
        controller = SimulationPauseController(
            SimulationPauseConfig(
                max_pause_duration_s=5.0, clock=clock, emit_telemetry=True, telemetry_path=path
            )
        )
        assert controller.pause(reason="operator") is True
        clock.advance(1.25)
        assert controller.pause(reason="repeat_call") is False
        clock.advance(0.75)
        assert controller.resume() is True
        assert controller.pause(reason="second_hold") is True
        clock.advance(7.0)
        assert controller.resume() is True
        return path.read_bytes()

    first = run(tmp_path / "first.jsonl")
    second = run(tmp_path / "second.jsonl")
    assert first == second

    records = [json.loads(line) for line in first.decode("utf-8").splitlines()]
    assert [record["event"] for record in records] == [
        "paused",
        "resumed",
        "paused",
        "pause_timeout",
        "resumed",
    ]
    assert [record["sequence"] for record in records] == [1, 2, 3, 4, 5]
    for record in records:
        assert list(record) == PAUSE_EVENT_KEYS
        assert record["schema_version"] == D27_PAUSE_SCHEMA_VERSION == "1.0"
    assert records[0] == {
        "schema_version": "1.0",
        "event": "paused",
        "reason": "operator",
        "sequence": 1,
        "at_s": 50.0,
        "paused_duration_s": 0.0,
        "timed_out": False,
    }
    assert records[1]["reason"] == "resume"
    assert records[1]["at_s"] == 52.0
    assert records[1]["paused_duration_s"] == 2.0
    assert records[1]["timed_out"] is False
    assert records[2]["reason"] == "second_hold"
    assert records[3]["at_s"] == 59.0
    assert records[3]["reason"] == "pause_cap"
    assert records[3]["timed_out"] is True
    assert records[3]["paused_duration_s"] == 7.0
    assert records[4]["at_s"] == 59.0
    assert records[4]["timed_out"] is True
    assert records[4]["paused_duration_s"] == 7.0

    event = PauseEvent(
        schema_version=D27_PAUSE_SCHEMA_VERSION,
        event="paused",
        reason="operator",
        sequence=1,
        at_s=1.0,
        paused_duration_s=0.0,
        timed_out=False,
    )
    assert list(event.to_dict()) == PAUSE_EVENT_KEYS
    assert json.loads(json.dumps(event.to_dict())) == event.to_dict()

    quiet = tmp_path / "quiet.jsonl"
    quiet_controller = SimulationPauseController(
        SimulationPauseConfig(clock=FakeClock(), telemetry_path=quiet)
    )
    assert quiet_controller.pause(reason="operator") is True
    assert quiet_controller.resume() is True
    assert not quiet.exists()


def test_run_pause_probe_reports_state_preservation_and_deadline_extension(tmp_path: Path) -> None:
    telemetry = tmp_path / "probe_events.jsonl"
    result = run_pause_probe(cycles=3, paused_steps_per_cycle=10, emit_telemetry=True, telemetry_path=telemetry)
    assert isinstance(result, PauseProbeResult)
    assert result.pause_cycles == 3
    assert result.paused_steps == 30
    assert result.executed_steps == 15
    assert result.state_preserved is True
    assert result.trace_identical is True
    assert result.deadline_extended_by_s == pytest.approx(4.5)
    assert result.verdict_passed is True
    assert result.telemetry_path == telemetry

    payload = result.to_dict()
    assert payload["pause_cycles"] == 3
    assert payload["paused_steps"] == 30
    assert payload["executed_steps"] == 15
    assert payload["telemetry_path"] == str(telemetry)
    assert json.loads(json.dumps(payload)) == payload

    records = [json.loads(line) for line in telemetry.read_text(encoding="utf-8").splitlines()]
    assert [record["event"] for record in records] == ["paused", "resumed"] * 3
    assert [record["sequence"] for record in records] == [1, 2, 3, 4, 5, 6]
    assert [record["reason"] for record in records] == ["probe_cycle", "resume"] * 3

    repeat = run_pause_probe(cycles=3, paused_steps_per_cycle=10, emit_telemetry=True, telemetry_path=telemetry)
    assert repeat.to_dict() == result.to_dict()
    assert telemetry.read_text(encoding="utf-8").splitlines()[0] == (
        '{"schema_version":"1.0","event":"paused","reason":"probe_cycle","sequence":1,'
        '"at_s":0.0,"paused_duration_s":0.0,"timed_out":false}'
    )

    small = run_pause_probe(cycles=1, paused_steps_per_cycle=4)
    assert small.pause_cycles == 1
    assert small.paused_steps == 4
    assert small.executed_steps == 5
    assert small.deadline_extended_by_s == pytest.approx(1.5)
    assert small.verdict_passed is True
    assert small.telemetry_path is None


def test_pause_report_exists_with_evidence(tmp_path: Path) -> None:
    report_path = REPO_ROOT / PAUSE_REPORT_PATH
    assert report_path.exists(), f"missing D27 evidence report: {report_path}"
    text = report_path.read_text(encoding="utf-8")
    for heading in (
        "# D27 Safe Sim Pause Hook Report (Clean State Suspend/Resume)",
        "## 1. Executive Summary",
        "## 2. Probe Summary",
        "## 3. Verdicts",
        "## 4. D09 IPC Compatibility Statement",
        "## 5. Pytest Verification",
    ):
        assert heading in text

    result = run_pause_probe(cycles=3, paused_steps_per_cycle=10)
    assert f"| Pause/resume cycles | {result.pause_cycles} |" in text
    assert f"| Paused steps (skipped while paused) | {result.paused_steps} |" in text
    assert f"| Executed steps (reached the wrapped stepper) | {result.executed_steps} |" in text
    assert f"| Deadline extension measured | {result.deadline_extended_by_s:.6f} s |" in text
    assert "| State preserved across every pause window | PASS |" in text
    assert "| Resumed trace identical to the uninterrupted baseline | PASS |" in text
    assert "| Probe verdict | PASS |" in text
    assert '`schema_version == "3.1"`' in text
    assert "PAUSE_TIMEOUT" in text
    assert "tests/test_d27_pause.py" in text
    assert re.search(r"\*\*\d+ passed\*\* out of \*\*\d+ collected\*\*", text)

    first = write_pause_report(result, tmp_path / "a.md", pytest_pass_count=17, pytest_total=17)
    second = write_pause_report(result, tmp_path / "b.md", pytest_pass_count=17, pytest_total=17)
    assert first.read_text(encoding="utf-8") == second.read_text(encoding="utf-8")
    rendered = first.read_text(encoding="utf-8")
    assert "| Probe verdict | PASS |" in rendered
    assert "**17 passed** out of **17 collected**" in rendered
    unspecified = write_pause_report(result, tmp_path / "c.md").read_text(encoding="utf-8")
    assert "Exact count not supplied for this regeneration" in unspecified


# --------------------------------------------------------------------------
# G-3 - Clean D27 integration (public daemon helpers + pause_controller hooks)
# --------------------------------------------------------------------------


def test_sim_pause_uses_daemon_public_helpers_and_no_private_state() -> None:
    """G-3: sim_pause reaches the daemon only through public helper methods."""
    import inspect

    from simulation import sim_pause

    for func in (sim_pause.extend_active_deadline, sim_pause.fail_pending_operation):
        source = inspect.getsource(func)
        assert "._lock" not in source
        assert "._active" not in source
        assert '"_lock"' not in source
        assert '"_active"' not in source
        assert "complete_active" not in source

    class PublicApiDaemon:
        """Minimal daemon exposing only the public D27 helpers (no privates)."""

        def __init__(self, deadline_monotonic: float | None = None) -> None:
            self.deadline_monotonic = deadline_monotonic
            self.failed: list[tuple[str | None, str]] = []

        def extend_active_deadline(self, delta_s: float) -> bool:
            if self.deadline_monotonic is None:
                return False
            self.deadline_monotonic += float(delta_s)
            return True

        def fail_pending_operation(
            self, reason: str | None = None, *, error_code: str = PAUSE_TIMEOUT_ERROR_CODE
        ) -> bool:
            if self.deadline_monotonic is None:
                return False
            self.failed.append((reason, error_code))
            self.deadline_monotonic = None
            return True

    daemon = PublicApiDaemon(deadline_monotonic=10.0)
    assert not hasattr(daemon, "_lock")
    assert not hasattr(daemon, "_active")
    assert extend_active_deadline(daemon, 2.5) is True
    assert daemon.deadline_monotonic == pytest.approx(12.5)
    assert fail_pending_operation(daemon, "pause exceeded max_pause_duration_s") is True
    assert daemon.failed == [("pause exceeded max_pause_duration_s", PAUSE_TIMEOUT_ERROR_CODE)]
    assert fail_pending_operation(daemon, "already idle") is False
    assert extend_active_deadline(daemon, 1.0) is False


def test_robot_daemon_public_helpers_validate_and_report_idle() -> None:
    """G-3: RobotDaemon public helpers behave cleanly when idle and validate input."""
    daemon = RobotDaemon(config=DaemonConfig(port=0), workcell=SteppingProbe())
    assert daemon.extend_active_deadline(1.0) is False
    assert daemon.fail_pending_operation("nothing pending") is False
    for bad in (-0.1, float("nan"), float("inf"), True, "1"):
        with pytest.raises(ValueError, match="delta_s must be a non-negative finite number"):
            daemon.extend_active_deadline(bad)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="reason must be a string or None"):
        daemon.fail_pending_operation(42)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="error_code must be a non-empty string or None"):
        daemon.fail_pending_operation("bad code", error_code="")


def test_wait_while_paused_noop_and_poll_validation() -> None:
    """The shared stepping helper is a no-op without a controller and validates poll_s."""
    assert wait_while_paused(None) is False
    controller = SimulationPauseController(SimulationPauseConfig(clock=FakeClock()))
    assert wait_while_paused(controller) is False
    for bad in (0.0, -0.1, float("nan"), float("inf"), True):
        with pytest.raises(ValueError, match="poll_s must be a positive finite number"):
            wait_while_paused(controller, poll_s=bad)  # type: ignore[arg-type]


def test_optional_pause_controller_halts_closed_loop_stepping_until_resume() -> None:
    """G-3: the W-6 orchestrator halts direct stepping while its pause_controller is paused."""
    from simulation.closed_loop import ClosedLoopOrchestrator

    controller = SimulationPauseController(SimulationPauseConfig(clock=FakeClock()))
    orchestrator = ClosedLoopOrchestrator(mock=True, pause_controller=controller)
    assert orchestrator.pause_controller is controller
    with pytest.raises(ValueError, match="pause_controller must expose"):
        ClosedLoopOrchestrator(mock=True, pause_controller=object())  # type: ignore[arg-type]

    probe = SteppingProbe()
    assert controller.pause(reason="operator") is True
    errors: list[BaseException] = []

    def step_loop() -> None:
        try:
            for _ in range(5):
                orchestrator._step_workcell(probe)  # type: ignore[arg-type]
        except BaseException as error:  # pragma: no cover - defensive
            errors.append(error)

    thread = threading.Thread(target=step_loop)
    thread.start()
    try:
        time.sleep(0.15)
        assert thread.is_alive(), "stepping should block while paused"
        assert probe.steps == 0
        assert controller.is_paused is True
    finally:
        controller.resume()
        thread.join(timeout=3.0)
    assert not thread.is_alive()
    assert errors == []
    assert probe.steps == 5


def test_optional_pause_controller_validation_on_dynamic_interception() -> None:
    """G-3: the D20 controller accepts an optional pause_controller and rejects invalid ones."""
    from simulation.dynamic_interception import (
        DynamicInterceptionController,
        InterceptionConfig,
    )

    controller = SimulationPauseController(SimulationPauseConfig(clock=FakeClock()))
    config = InterceptionConfig(telemetry_path=None, settle_s=0.0)
    valid = DynamicInterceptionController(config=config, pause_controller=controller)
    assert valid.pause_controller is controller
    default = DynamicInterceptionController(config=config)
    assert default.pause_controller is None
    with pytest.raises(ValueError, match="pause_controller must expose"):
        DynamicInterceptionController(config=config, pause_controller=object())  # type: ignore[arg-type]


def test_pybullet_backed_resume_equals_baseline_body_state() -> None:
    """PyBullet-backed (DIRECT) resume-equals-baseline check for the integrated pause hook."""
    bullet = pytest.importorskip("pybullet")

    from simulation.dynamic_interception import (
        DynamicInterceptionController,
        InterceptionConfig,
    )

    config = InterceptionConfig(telemetry_path=None, settle_s=0.0)
    total_steps = 90
    pause_after = 30

    def run_trial(
        pause_controller: SimulationPauseController | None,
        *,
        pause_at: int | None = None,
    ) -> tuple[tuple[float, ...], tuple[float, ...]]:
        client_id = bullet.connect(bullet.DIRECT)
        try:
            bullet.setGravity(0.0, 0.0, -9.81, physicsClientId=client_id)
            bullet.setTimeStep(1.0 / 240.0, physicsClientId=client_id)
            shape = bullet.createCollisionShape(
                bullet.GEOM_BOX,
                halfExtents=[0.05, 0.05, 0.05],
                physicsClientId=client_id,
            )
            box = bullet.createMultiBody(
                baseMass=1.0,
                baseCollisionShapeIndex=shape,
                basePosition=[0.0, 0.0, 0.5],
                physicsClientId=client_id,
            )
            stepper = DynamicInterceptionController(
                config=config, pause_controller=pause_controller
            )
            if pause_controller is None or pause_at is None:
                for _ in range(total_steps):
                    stepper._step_simulation(client_id)
            else:
                for _ in range(pause_at):
                    stepper._step_simulation(client_id)
                frozen_pose = bullet.getBasePositionAndOrientation(
                    box, physicsClientId=client_id
                )
                assert pause_controller.pause(reason="body_state_probe") is True
                runner_errors: list[BaseException] = []

                def remaining_steps() -> None:
                    try:
                        for _ in range(total_steps - pause_at):
                            stepper._step_simulation(client_id)
                    except BaseException as error:  # pragma: no cover - defensive
                        runner_errors.append(error)

                runner = threading.Thread(target=remaining_steps)
                runner.start()
                try:
                    time.sleep(0.15)
                    assert runner.is_alive(), "stepping must halt while paused"
                    assert (
                        bullet.getBasePositionAndOrientation(box, physicsClientId=client_id)
                        == frozen_pose
                    )
                    assert pause_controller.is_paused is True
                finally:
                    assert pause_controller.resume() is True
                    runner.join(timeout=5.0)
                assert not runner.is_alive()
                assert runner_errors == []
            position, orientation = bullet.getBasePositionAndOrientation(
                box, physicsClientId=client_id
            )
            return tuple(position), tuple(orientation)
        finally:
            if bullet.isConnected(client_id):
                bullet.disconnect(physicsClientId=client_id)

    baseline = run_trial(None)
    clock = FakeClock()
    controller = SimulationPauseController(SimulationPauseConfig(clock=clock))
    paused = run_trial(controller, pause_at=pause_after)
    assert paused[0] == pytest.approx(baseline[0], abs=1e-9)
    assert paused[1] == pytest.approx(baseline[1], abs=1e-9)
    assert controller.is_paused is False


def test_daemon_pause_resume_ipc_hook_is_additive_and_keeps_v31_receipts() -> None:
    """G-3: the additive PAUSE/RESUME hook keeps the D09 v3.1 receipt contract intact."""
    controller = SimulationPauseController(SimulationPauseConfig(clock=FakeClock()))
    calls: list[str] = []

    def pause_handler(command: Any, workcell: Any) -> bool:
        calls.append(command.command_type)
        return controller.pause(reason=getattr(command, "reason", None) or "ipc")

    def resume_handler(command: Any, workcell: Any) -> bool:
        calls.append(command.command_type)
        return controller.resume()

    daemon = RobotDaemon(
        config=DaemonConfig(port=0),
        workcell=SteppingProbe(),
        pause_handler=pause_handler,
        resume_handler=resume_handler,
    ).start()

    def exchange(address: tuple[str, int], packet: dict[str, Any]) -> dict[str, Any]:
        with socket.create_connection(address, timeout=1) as client:
            client.settimeout(5)
            send_packet(client, packet)
            return json.loads(client.makefile("rb").readline())

    try:
        paused = exchange(
            daemon.address,
            {
                "schema_version": "3.1",
                "command_id": "pause-ipc-1",
                "action": "PAUSE",
                "reason": "operator",
            },
        )
        assert set(paused) == D09_ACCEPTED_RECEIPT_KEYS
        assert paused["schema_version"] == "3.1"
        assert paused["command_type"] == "PAUSE"
        assert paused["status"] == "completed"
        assert paused["state"] == "IDLE"
        assert controller.is_paused is True
        assert daemon.state == RobotDaemonState.IDLE

        resumed = exchange(
            daemon.address,
            {"schema_version": "3.1", "command_id": "resume-ipc-1", "action": "RESUME"},
        )
        assert set(resumed) == D09_ACCEPTED_RECEIPT_KEYS
        assert resumed["command_type"] == "RESUME"
        assert resumed["status"] == "completed"
        assert controller.is_paused is False
        assert calls == ["PAUSE", "RESUME"]

        duplicate = exchange(
            daemon.address,
            {"schema_version": "3.1", "command_id": "resume-ipc-1", "action": "RESUME"},
        )
        assert duplicate["status"] == "rejected"
        assert duplicate["error_code"] == "DUPLICATE"
        assert duplicate["schema_version"] == "3.1"
        assert D09_ACCEPTED_RECEIPT_KEYS <= set(duplicate)
        assert set(duplicate) - D09_ACCEPTED_RECEIPT_KEYS <= {"error_code", "message"}
    finally:
        controller.resume()
        daemon.close()

    bare = RobotDaemon(config=DaemonConfig(port=0), workcell=SteppingProbe()).start()
    try:
        receipt = exchange(
            bare.address,
            {"schema_version": "3.1", "command_id": "pause-ipc-2", "action": "PAUSE"},
        )
        assert receipt["status"] == "rejected"
        assert receipt["error_code"] == "UNAVAILABLE"
        assert receipt["schema_version"] == "3.1"
        assert D09_ACCEPTED_RECEIPT_KEYS <= set(receipt)
        assert set(receipt) - D09_ACCEPTED_RECEIPT_KEYS <= {"error_code", "message"}
    finally:
        bare.close()
