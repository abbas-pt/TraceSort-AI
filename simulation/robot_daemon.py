"""Standalone localhost daemon for serialized PyBullet robot commands."""

from __future__ import annotations

import argparse
import json
import math
import socket
import threading
import time
import uuid
from collections import OrderedDict, deque
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Literal


@dataclass(frozen=True)
class DaemonConfig:
    """Validated local service settings; the IPv4 bind address is fixed."""

    bind_host: str = "127.0.0.1"
    port: int = 8765
    max_packet_bytes: int = 65536
    accept_timeout_ms: int = 100
    ipc_transport_budget_ms: int = 2
    receipt_cache_entries: int = 256
    empty_bin_max_age_ms: int = 30000

    def __post_init__(self) -> None:
        if self.bind_host != "127.0.0.1":
            raise ValueError("bind_host must be exactly 127.0.0.1")
        if (
            isinstance(self.port, bool)
            or not isinstance(self.port, int)
            or not 0 <= self.port <= 65535
        ):
            raise ValueError("port must be an integer between 0 and 65535")
        for name in (
            "max_packet_bytes",
            "accept_timeout_ms",
            "ipc_transport_budget_ms",
            "receipt_cache_entries",
            "empty_bin_max_age_ms",
        ):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise ValueError(f"{name} must be a positive integer")


class RobotDaemonState(str, Enum):
    IDLE = "IDLE"
    EXECUTING_PICK = "EXECUTING_PICK"
    EMPTYING_BIN = "EMPTYING_BIN"
    ERROR = "ERROR"
    ESTOP = "ESTOP"


@dataclass(frozen=True)
class PickAndPlaceCommand:
    schema_version: str
    command_id: str
    track_id: str | int
    target_bin: int
    grasp_position_mm: dict[str, float]
    grasp_normal: dict[str, float]
    grasp_score: float
    trigger_timestamp_ms: int
    ttg_ms: int
    command_type: Literal["PICK_AND_PLACE"] = "PICK_AND_PLACE"


@dataclass(frozen=True)
class EmptyBinCommand:
    schema_version: str
    command_id: str
    action: Literal["EMPTY_BIN"]
    target_bin: int
    capacity_count: int
    trigger_timestamp_ms: int
    command_type: Literal["EMPTY_BIN"] = "EMPTY_BIN"


RobotCommand = PickAndPlaceCommand | EmptyBinCommand


class CommandValidationError(ValueError):
    """Rejected command packet with safe correlation details for a receipt."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "INVALID_PACKET",
        command_id: str | None = None,
    ):
        super().__init__(message)
        self.code = code
        self.command_id = command_id


def _integer(value: Any, name: str, *, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise CommandValidationError(f"{name} must be an integer >= {minimum}")
    return value


def _number(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise CommandValidationError(f"{name} must be a finite number")
    value = float(value)
    if not math.isfinite(value):
        raise CommandValidationError(f"{name} must be a finite number")
    return value


def _ttg_ms(value: Any) -> int:
    """Accept integer or rounded time-to-go milliseconds from JSON clients."""
    rounded = int(round(_number(value, "ttg_ms")))
    if rounded < 1:
        raise CommandValidationError("ttg_ms must be at least 1 ms")
    return rounded


def _command_id(packet: dict[str, Any]) -> str | None:
    value = packet.get("command_id")
    return value if isinstance(value, str) and value.strip() else None


def parse_command(
    payload: bytes | bytearray | str | dict[str, Any],
    *,
    now_ms: int | None = None,
    config: DaemonConfig | None = None,
) -> RobotCommand:
    """Decode and validate one roadmap v3.1 command packet."""
    config = config or DaemonConfig()
    packet_id: str | None = None
    if isinstance(payload, (bytes, bytearray)):
        if len(payload) > config.max_packet_bytes:
            raise CommandValidationError(
                "packet exceeds maximum size", code="PACKET_TOO_LARGE"
            )
        try:
            packet = json.loads(payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise CommandValidationError("packet is not valid UTF-8 JSON") from error
    elif isinstance(payload, str):
        encoded = payload.encode("utf-8")
        if len(encoded) > config.max_packet_bytes:
            raise CommandValidationError(
                "packet exceeds maximum size", code="PACKET_TOO_LARGE"
            )
        try:
            packet = json.loads(payload)
        except json.JSONDecodeError as error:
            raise CommandValidationError("packet is not valid JSON") from error
    else:
        packet = payload
    if not isinstance(packet, dict):
        raise CommandValidationError("command packet must be a JSON object")
    packet_id = _command_id(packet)
    if packet.get("schema_version") != "3.1":
        raise CommandValidationError(
            "unsupported schema_version",
            code="UNSUPPORTED_SCHEMA",
            command_id=packet_id,
        )
    if packet_id is None:
        raise CommandValidationError("command_id must be a non-empty string")
    now_ms = int(time.time() * 1000) if now_ms is None else _integer(now_ms, "now_ms")
    action = packet.get("action")

    if action == "EMPTY_BIN":
        if any(
            key in packet
            for key in (
                "track_id",
                "grasp_position_mm",
                "grasp_normal",
                "grasp_score",
                "ttg_ms",
            )
        ):
            raise CommandValidationError(
                "ambiguous EMPTY_BIN packet", command_id=packet_id
            )
        required = ("target_bin", "capacity_count", "trigger_timestamp_ms")
        _require(packet, required, packet_id)
        target_bin = _target_bin(packet["target_bin"], packet_id)
        capacity = _integer(packet["capacity_count"], "capacity_count", minimum=0)
        if capacity != 25:
            raise CommandValidationError(
                "capacity_count must equal 25", command_id=packet_id
            )
        timestamp = _integer(packet["trigger_timestamp_ms"], "trigger_timestamp_ms")
        if timestamp > now_ms + 1000:
            raise CommandValidationError(
                "trigger timestamp is in the future",
                code="FUTURE_COMMAND",
                command_id=packet_id,
            )
        if now_ms - timestamp > config.empty_bin_max_age_ms:
            raise CommandValidationError(
                "empty-bin command has expired",
                code="DEADLINE_EXPIRED",
                command_id=packet_id,
            )
        return EmptyBinCommand(
            "3.1", packet_id, "EMPTY_BIN", target_bin, capacity, timestamp
        )

    if action is not None and action != "PICK_AND_PLACE":
        raise CommandValidationError(
            "unsupported or ambiguous action", command_id=packet_id
        )
    required = (
        "track_id",
        "target_bin",
        "grasp_position_mm",
        "grasp_normal",
        "grasp_score",
        "trigger_timestamp_ms",
        "ttg_ms",
    )
    _require(packet, required, packet_id)
    track_id = packet["track_id"]
    if isinstance(track_id, bool) or not (
        (isinstance(track_id, int) and track_id >= 0)
        or (isinstance(track_id, str) and bool(track_id.strip()))
    ):
        raise CommandValidationError(
            "track_id must be a non-negative integer or non-empty string",
            command_id=packet_id,
        )
    target_bin = _target_bin(packet["target_bin"], packet_id)
    position = _vector(
        packet["grasp_position_mm"], ("x", "y", "z"), "grasp_position_mm", packet_id
    )
    normal = _vector(
        packet["grasp_normal"], ("nx", "ny", "nz"), "grasp_normal", packet_id
    )
    if math.sqrt(sum(value * value for value in normal.values())) <= 1e-12:
        raise CommandValidationError(
            "grasp_normal must be non-zero", command_id=packet_id
        )
    score = _number(packet["grasp_score"], "grasp_score")
    if not 0 <= score <= 1:
        raise CommandValidationError(
            "grasp_score must be in [0, 1]", command_id=packet_id
        )
    timestamp = _integer(packet["trigger_timestamp_ms"], "trigger_timestamp_ms")
    ttg = _ttg_ms(packet["ttg_ms"])
    if timestamp > now_ms + 1000:
        raise CommandValidationError(
            "trigger timestamp is in the future",
            code="FUTURE_COMMAND",
            command_id=packet_id,
        )
    if now_ms > timestamp + ttg:
        raise CommandValidationError(
            "pick command has expired", code="DEADLINE_EXPIRED", command_id=packet_id
        )
    return PickAndPlaceCommand(
        "3.1", packet_id, track_id, target_bin, position, normal, score, timestamp, ttg
    )


def _require(
    packet: dict[str, Any], keys: tuple[str, ...], command_id: str | None
) -> None:
    missing = [key for key in keys if key not in packet]
    if missing:
        raise CommandValidationError(
            f"missing required fields: {', '.join(missing)}", command_id=command_id
        )


def _target_bin(value: Any, command_id: str | None) -> int:
    try:
        result = _integer(value, "target_bin", minimum=1)
    except CommandValidationError as error:
        raise CommandValidationError(str(error), command_id=command_id) from error
    if result > 4:
        raise CommandValidationError(
            "target_bin must be in 1..4", command_id=command_id
        )
    return result


def _vector(
    value: Any,
    keys: tuple[str, str, str],
    name: str,
    command_id: str | None,
) -> dict[str, float]:
    if not isinstance(value, dict) or set(value) != set(keys):
        raise CommandValidationError(
            f"{name} must contain exactly {', '.join(keys)}", command_id=command_id
        )
    return {key: _number(value[key], f"{name}.{key}") for key in keys}


@dataclass(frozen=True)
class CommandReceipt:
    command_id: str | None
    command_type: str | None
    status: Literal["accepted", "rejected", "completed", "failed"]
    state: RobotDaemonState
    observed_at_ms: int
    joint_state: dict[str, Any]
    receipt_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    error_code: str | None = None
    message: str | None = None

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "schema_version": "3.1",
            "receipt_id": self.receipt_id,
            "command_id": self.command_id,
            "command_type": self.command_type,
            "status": self.status,
            "state": self.state.value,
            "observed_at_ms": self.observed_at_ms,
            "joint_state": self.joint_state,
        }
        if self.error_code is not None:
            result["error_code"] = self.error_code
        if self.message is not None:
            result["message"] = self.message
        return result


@dataclass
class ActiveOperation:
    command: RobotCommand
    accepted_at_ms: int
    deadline_monotonic: float
    status: Literal["accepted", "completed", "failed"] = "accepted"
    workcell_reference: Any = None

    @property
    def command_id(self) -> str:
        return self.command.command_id

    @property
    def command_type(self) -> str:
        return self.command.command_type


class RobotDaemon:
    """Loopback command service; one owner thread controls the PyBullet workcell."""

    def __init__(
        self,
        config: DaemonConfig | None = None,
        workcell: Any = None,
        pick_handler: Any = None,
        empty_bin_handler: Any = None,
        gui: bool = False,
    ):
        self.config = config or DaemonConfig()
        self.workcell = workcell
        self._owns_workcell = workcell is None
        self.pick_handler = pick_handler
        self.empty_bin_handler = empty_bin_handler
        self.gui = gui
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._queue: deque[tuple[RobotCommand, socket.socket]] = deque()
        self._active: ActiveOperation | None = None
        self._active_client: socket.socket | None = None
        self._active_done = threading.Event()
        self._state = RobotDaemonState.IDLE
        self._cache: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._server: socket.socket | None = None
        self._accept_thread: threading.Thread | None = None
        self._owner_thread: threading.Thread | None = None
        self._snapshot: dict[str, Any] = {
            "joint_states": [],
            "end_effector_link": "tool0",
            "end_effector_position_m": [0, 0, 0],
        }
        self._started = False
        self._last_error: str | None = None

    @property
    def state(self) -> RobotDaemonState:
        with self._lock:
            return self._state

    @property
    def address(self) -> tuple[str, int]:
        if self._server is None:
            raise RuntimeError("daemon is not started")
        host, port = self._server.getsockname()[:2]
        return host, port

    def start(self) -> "RobotDaemon":
        if self._started:
            return self
        if self.workcell is None:
            from .config import SimulationConfig
            from .world import create_workcell

            self.workcell = create_workcell(
                SimulationConfig(), gui=self.gui, enable_pick=False
            )
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind((self.config.bind_host, self.config.port))
        listener.listen(16)
        listener.settimeout(0.1)
        self._server = listener
        self._stop.clear()
        self._owner_thread = threading.Thread(
            target=self._owner_loop, name="tracesort-sim-owner", daemon=True
        )
        self._accept_thread = threading.Thread(
            target=self._accept_loop, name="tracesort-daemon-listener", daemon=True
        )
        self._owner_thread.start()
        self._accept_thread.start()
        self._started = True
        return self

    def _accept_loop(self) -> None:
        assert self._server is not None
        while not self._stop.is_set():
            try:
                client, _ = self._server.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(
                target=self._serve_client, args=(client,), daemon=True
            ).start()

    def _send(self, client: socket.socket, payload: dict[str, Any]) -> None:
        client.sendall(
            json.dumps(payload, separators=(",", ":"), allow_nan=False).encode("utf-8")
            + b"\n"
        )

    def _receipt(
        self,
        command_id: str | None,
        command_type: str | None,
        status: Literal["accepted", "rejected", "completed", "failed"],
        state: RobotDaemonState | None = None,
        error_code: str | None = None,
        message: str | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            snapshot = json.loads(json.dumps(self._snapshot))
            current_state = self._state if state is None else state
        return CommandReceipt(
            command_id,
            command_type,
            status,
            current_state,
            int(time.time() * 1000),
            snapshot,
            error_code=error_code,
            message=message,
        ).to_dict()

    def _serve_client(self, client: socket.socket) -> None:
        with client:
            try:
                client.settimeout(self.config.accept_timeout_ms / 1000)
                data = bytearray()
                while len(data) <= self.config.max_packet_bytes:
                    chunk = client.recv(
                        min(4096, self.config.max_packet_bytes + 1 - len(data))
                    )
                    if not chunk:
                        break
                    data.extend(chunk)
                    if b"\n" in data:
                        data = data.split(b"\n", 1)[0]
                        break
                if len(data) > self.config.max_packet_bytes:
                    receipt = self._receipt(
                        None,
                        None,
                        "rejected",
                        error_code="PACKET_TOO_LARGE",
                        message="packet exceeds maximum size",
                    )
                    self._send(client, receipt)
                    return
                try:
                    command = parse_command(bytes(data), config=self.config)
                except CommandValidationError as error:
                    receipt = self._receipt(
                        error.command_id,
                        None,
                        "rejected",
                        error_code=error.code,
                        message=str(error),
                    )
                    self._send(client, receipt)
                    return
                command_id = command.command_id
                command_type = command.command_type
                with self._lock:
                    cached = self._cache.get(command_id)
                    if cached is not None:
                        self._send(
                            client,
                            self._receipt(
                                command_id,
                                command_type,
                                "rejected",
                                error_code="DUPLICATE",
                                message="command_id was already used",
                            ),
                        )
                        return
                    if self._state != RobotDaemonState.IDLE:
                        code = (
                            "ESTOP"
                            if self._state == RobotDaemonState.ESTOP
                            else "ERROR"
                            if self._state == RobotDaemonState.ERROR
                            else "BUSY"
                        )
                        self._send(
                            client,
                            self._receipt(
                                command_id,
                                command_type,
                                "rejected",
                                error_code=code,
                                message=f"daemon state is {self._state.value}",
                            ),
                        )
                        return
                    if (
                        isinstance(command, EmptyBinCommand)
                        and self.empty_bin_handler is None
                    ):
                        self._send(
                            client,
                            self._receipt(
                                command_id,
                                command_type,
                                "rejected",
                                error_code="UNAVAILABLE",
                                message="bin emptying handler is unavailable",
                            ),
                        )
                        self._remember(command_id, {"status": "rejected"})
                        return
                    self._state = (
                        RobotDaemonState.EXECUTING_PICK
                        if isinstance(command, PickAndPlaceCommand)
                        else RobotDaemonState.EMPTYING_BIN
                    )
                    deadline = time.monotonic() + (
                        command.ttg_ms / 1000
                        if isinstance(command, PickAndPlaceCommand)
                        else self.config.empty_bin_max_age_ms / 1000
                    )
                    self._active = ActiveOperation(
                        command,
                        int(time.time() * 1000),
                        deadline,
                        workcell_reference=self.workcell,
                    )
                    self._active_client = client
                    self._active_done.clear()
                    accepted = self._receipt(
                        command_id, command_type, "accepted", state=self._state
                    )
                    self._remember(command_id, accepted)
                try:
                    self._send(client, accepted)
                finally:
                    # State reservation is atomic with validation. Dispatch only
                    # after acceptance has been written, preserving wire order.
                    with self._lock:
                        if (
                            self._active is not None
                            and self._active.command.command_id == command_id
                        ):
                            self._queue.append((command, client))
                while not self._active_done.wait(0.05) and not self._stop.is_set():
                    with self._lock:
                        active = self._active
                    if (
                        active is not None
                        and time.monotonic() > active.deadline_monotonic
                    ):
                        self.complete_active(
                            False, "DEADLINE_EXPIRED", "operation exceeded its deadline"
                        )
            except (OSError, socket.timeout, CommandValidationError):
                return

    def _remember(self, command_id: str, receipt: dict[str, Any]) -> None:
        self._cache[command_id] = receipt
        self._cache.move_to_end(command_id)
        while len(self._cache) > self.config.receipt_cache_entries:
            self._cache.popitem(last=False)

    def _owner_loop(self) -> None:
        if self.workcell is not None:
            self._snapshot = self.workcell.arm.state_snapshot()
        while not self._stop.is_set():
            command: RobotCommand | None = None
            with self._lock:
                if self._queue:
                    command, _client = self._queue.popleft()
                stopped = self._state == RobotDaemonState.ESTOP
            if stopped:
                time.sleep(0.002)
                continue
            try:
                handler_result: bool | None = None
                if command is not None:
                    with self._lock:
                        may_start = (
                            self._state
                            not in (RobotDaemonState.ESTOP, RobotDaemonState.ERROR)
                            and self._active is not None
                        )
                    if may_start:
                        handler_result = self._begin_operation(command)

                # Poll the command queue above before every world tick. This owner
                # loop is the only runtime caller of Workcell.step()/PyBullet.
                with self._lock:
                    state = self._state
                    active = self._active
                if self.workcell is not None and state not in (
                    RobotDaemonState.ESTOP,
                    RobotDaemonState.ERROR,
                ):
                    if (
                        active is not None
                        and time.monotonic() > active.deadline_monotonic
                    ):
                        self.complete_active(
                            False, "DEADLINE_EXPIRED", "operation exceeded its deadline"
                        )
                    else:
                        self.workcell.step()
                        self._snapshot = self.workcell.arm.state_snapshot()
                        if handler_result is not None:
                            self.complete_active(
                                bool(handler_result),
                                None if handler_result else "HANDLER_FAILED",
                            )
                        else:
                            with self._lock:
                                active = self._active
                            if (
                                active
                                and isinstance(active.command, PickAndPlaceCommand)
                                and self.pick_handler is None
                            ):
                                result = getattr(self.workcell, "command_result", None)
                                if result is not None:
                                    self.complete_active(
                                        result, None if result else "PICK_FAILED"
                                    )
                    time.sleep(
                        getattr(
                            getattr(self.workcell, "config", None), "time_step", 1 / 240
                        )
                    )
                else:
                    time.sleep(0.002)
            except Exception as error:
                self._last_error = str(error)
                self.complete_active(False, "SIMULATION_ERROR", str(error))

    def _begin_operation(self, command: RobotCommand) -> bool | None:
        if isinstance(command, EmptyBinCommand):
            handler = self.empty_bin_handler
            return handler(command, self.workcell) if handler else False
        if self.pick_handler is not None:
            return self.pick_handler(command, self.workcell)
        import pybullet as bullet

        base_pos, base_orn = bullet.getBasePositionAndOrientation(
            self.workcell.arm.body_id, physicsClientId=self.workcell.client_id
        )
        position = tuple(
            v / 1000
            for v in (
                command.grasp_position_mm["x"],
                command.grasp_position_mm["y"],
                command.grasp_position_mm["z"],
            )
        )
        world_position, _ = bullet.multiplyTransforms(
            base_pos, base_orn, position, (0, 0, 0, 1)
        )
        self.workcell.start_commanded_pick(tuple(world_position), command.target_bin)
        return None

    def complete_active(
        self, success: bool, error_code: str | None = None, message: str | None = None
    ) -> None:
        with self._lock:
            active = self._active
            if active is None:
                return
            if time.monotonic() > active.deadline_monotonic:
                success, error_code, message = (
                    False,
                    "DEADLINE_EXPIRED",
                    "operation exceeded its deadline",
                )
            self._state = RobotDaemonState.IDLE if success else RobotDaemonState.ERROR
            active.status = "completed" if success else "failed"
            self._active = None
            terminal = self._receipt(
                active.command.command_id,
                active.command.command_type,
                active.status,
                state=self._state,
                error_code=error_code,
                message=message,
            )
            client = self._active_client
            self._active_client = None
            self._remember(active.command.command_id, terminal)
        if client is not None:
            try:
                self._send(client, terminal)
            except OSError:
                pass
        self._active_done.set()

    def emergency_stop(self) -> None:
        with self._lock:
            active = self._active
            self._state = RobotDaemonState.ESTOP
            self._active = None
            client = self._active_client
            self._active_client = None
            self._queue.clear()
            terminal = None
            if active is not None:
                active.status = "failed"
                terminal = self._receipt(
                    active.command.command_id,
                    active.command.command_type,
                    "failed",
                    state=RobotDaemonState.ESTOP,
                    error_code="ESTOP",
                    message="local emergency stop latched",
                )
                self._remember(active.command.command_id, terminal)
        if client is not None and terminal is not None:
            try:
                self._send(client, terminal)
            except OSError:
                pass
        self._active_done.set()

    def reset(self, *, authorized: bool = False) -> None:
        if not authorized:
            raise PermissionError("authorized local reset is required")
        with self._lock:
            if self._state not in (RobotDaemonState.ERROR, RobotDaemonState.ESTOP):
                raise RuntimeError("reset is allowed only from ERROR or ESTOP")
            self._state = RobotDaemonState.IDLE
            self._active = None
            self._last_error = None
            if self.workcell is not None:
                self.workcell.commanded_pick = False
                self.workcell.command_result = None

    def close(self) -> None:
        if not self._started:
            return
        self._stop.set()
        if self._server is not None:
            self._server.close()
        for thread in (self._accept_thread, self._owner_thread):
            if thread is not None and thread is not threading.current_thread():
                thread.join(timeout=2)
        if self._owns_workcell and self.workcell is not None:
            self.workcell.close()
        self._started = False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="TraceSort D09 local PyBullet robot daemon"
    )
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--gui", action="store_true")
    parser.add_argument(
        "--seconds",
        type=float,
        default=None,
        help="optional bounded runtime for smoke checks",
    )
    args = parser.parse_args(argv)
    daemon = RobotDaemon(DaemonConfig(port=args.port), gui=args.gui).start()
    try:
        if args.seconds is None:
            while True:
                time.sleep(0.1)
        else:
            time.sleep(max(0.0, args.seconds))
    except KeyboardInterrupt:
        pass
    finally:
        daemon.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
