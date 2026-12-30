"""D09 virtual robot daemon contract and PyBullet integration tests."""

from __future__ import annotations

import math
import json
import socket
import time
import threading

import pybullet as bullet
import pytest

from simulation.robot_daemon import (
    CommandValidationError,
    DaemonConfig,
    EmptyBinCommand,
    PickAndPlaceCommand,
    RobotDaemon,
    RobotDaemonState,
    parse_command,
)
from simulation.contracts import (
    GraspNormal as ContractGraspNormal,
    PickAndPlaceCommand as ContractPickAndPlaceCommand,
    Point3 as ContractPoint3,
)
from simulation.config import SimulationConfig
from simulation.world import create_workcell


NOW_MS = 1_700_000_000_000


def valid_pick_packet():
    return {
        "schema_version": "3.1",
        "command_id": "pick-1",
        "track_id": 7,
        "target_bin": 2,
        "grasp_position_mm": {"x": 100.0, "y": 20.0, "z": 40.0},
        "grasp_normal": {"nx": 0.0, "ny": 0.0, "nz": 1.0},
        "grasp_score": 0.9,
        "trigger_timestamp_ms": NOW_MS,
        "ttg_ms": 1000,
    }


def valid_empty_packet():
    return {
        "schema_version": "3.1",
        "command_id": "empty-1",
        "action": "EMPTY_BIN",
        "target_bin": 2,
        "capacity_count": 25,
        "trigger_timestamp_ms": NOW_MS,
    }


@pytest.fixture
def physics_client():
    client_id = bullet.connect(bullet.DIRECT)
    assert client_id >= 0
    bullet.setGravity(0, 0, -9.81, physicsClientId=client_id)
    bullet.setTimeStep(1 / 240, physicsClientId=client_id)
    try:
        yield client_id
    finally:
        if bullet.isConnected(client_id):
            bullet.disconnect(physicsClientId=client_id)


def test_daemon_config_uses_loopback_and_bounded_defaults():
    config = DaemonConfig()
    assert config.bind_host == "127.0.0.1"
    assert config.port == 8765
    assert config.max_packet_bytes == 65536
    assert config.accept_timeout_ms == 100
    assert config.ipc_transport_budget_ms == 2
    assert config.receipt_cache_entries == 256
    assert config.empty_bin_max_age_ms == 30000


@pytest.mark.parametrize(
    "kwargs",
    [
        {"bind_host": "0.0.0.0"},
        {"bind_host": "localhost"},
        {"port": -1},
        {"port": 65536},
        {"max_packet_bytes": 0},
        {"accept_timeout_ms": 0},
        {"receipt_cache_entries": 0},
        {"empty_bin_max_age_ms": 0},
    ],
)
def test_daemon_config_rejects_unsafe_or_invalid_values(kwargs):
    with pytest.raises(ValueError):
        DaemonConfig(**kwargs)


def test_daemon_state_has_exact_d09_states():
    assert {state.value for state in RobotDaemonState} == {
        "IDLE",
        "EXECUTING_PICK",
        "EMPTYING_BIN",
        "ERROR",
        "ESTOP",
    }


def test_v31_parser_accepts_both_command_shapes():
    pick = parse_command(valid_pick_packet(), now_ms=NOW_MS)
    empty = parse_command(valid_empty_packet(), now_ms=NOW_MS)
    assert isinstance(pick, PickAndPlaceCommand)
    assert pick.track_id == 7
    assert pick.target_bin == 2
    assert isinstance(empty, EmptyBinCommand)
    assert empty.action == "EMPTY_BIN"


def test_contract_payload_round_trips_through_daemon_parser():
    contract_command = ContractPickAndPlaceCommand(
        command_id="pick-round-trip",
        track_id=7,
        target_bin=2,
        operational_stream="Rigid Plastic",
        grasp_position_mm=ContractPoint3(100.0, 20.0, 40.0),
        grasp_normal=ContractGraspNormal(0.0, 0.0, 1.0),
        obb_theta_rad=0.4,
        grasp_score=0.9,
        contact_coverage=0.8,
        surface_flatness=0.85,
        edge_distance_mm=12.0,
        depth_confidence=0.95,
        trigger_timestamp_ms=NOW_MS,
        ttg_ms=380.0,
        confidence=0.9,
    )
    payload = contract_command.to_payload()

    parsed = parse_command(payload, now_ms=NOW_MS)
    assert isinstance(parsed, PickAndPlaceCommand)
    assert parsed.command_id == contract_command.command_id
    assert parsed.track_id == contract_command.track_id
    assert parsed.target_bin == contract_command.target_bin
    assert parsed.ttg_ms == 380

    without_action = dict(payload)
    without_action.pop("action")
    parsed_without_action = parse_command(without_action, now_ms=NOW_MS)
    assert isinstance(parsed_without_action, PickAndPlaceCommand)
    assert parsed_without_action.command_id == contract_command.command_id

    rounded = dict(payload, ttg_ms=123.6)
    parsed_rounded = parse_command(rounded, now_ms=NOW_MS)
    assert isinstance(parsed_rounded, PickAndPlaceCommand)
    assert parsed_rounded.ttg_ms == 124


@pytest.mark.parametrize(
    "mutate",
    [
        lambda p: p.update(schema_version="3.0"),
        lambda p: p.pop("track_id"),
        lambda p: p.update(target_bin=0),
        lambda p: p["grasp_position_mm"].update(x=math.nan),
        lambda p: p.update(grasp_score=1.1),
        lambda p: p["grasp_normal"].update(nx=0.0, ny=0.0, nz=0.0),
        lambda p: p.update(ttg_ms=0),
        lambda p: p.update(trigger_timestamp_ms=NOW_MS - 2000),
        lambda p: p.update(action="UNKNOWN"),
    ],
)
def test_v31_parser_rejects_invalid_pick_packets(mutate):
    packet = valid_pick_packet()
    mutate(packet)
    with pytest.raises(CommandValidationError):
        parse_command(packet, now_ms=NOW_MS)


@pytest.mark.parametrize(
    "mutate",
    [
        lambda p: p.update(action="EMPTY"),
        lambda p: p.update(capacity_count=24),
        lambda p: p.update(target_bin=5),
        lambda p: p.update(trigger_timestamp_ms=NOW_MS - 31_000),
    ],
)
def test_v31_parser_rejects_invalid_empty_bin_packets(mutate):
    packet = valid_empty_packet()
    mutate(packet)
    with pytest.raises(CommandValidationError):
        parse_command(packet, now_ms=NOW_MS)


def test_v31_parser_rejects_malformed_or_oversized_json():
    with pytest.raises(CommandValidationError):
        parse_command(b"{bad json", now_ms=NOW_MS)
    with pytest.raises(CommandValidationError):
        parse_command(b" " * (DaemonConfig().max_packet_bytes + 1), now_ms=NOW_MS)


def _exchange(daemon, packet):
    with socket.create_connection(daemon.address, timeout=1) as client:
        client.settimeout(1)
        client.sendall(json.dumps(packet).encode("utf-8") + b"\n")
        stream = client.makefile("rb")
        first = json.loads(stream.readline())
        second = json.loads(stream.readline()) if first["status"] == "accepted" else None
        return first, second


def test_daemon_binds_ipv4_loopback_and_accepts_within_100ms():
    daemon = RobotDaemon(config=DaemonConfig(port=0), pick_handler=lambda _cmd, _workcell: True)
    daemon.start()
    try:
        assert daemon.address[0] == "127.0.0.1"
        packet = valid_pick_packet()
        packet["trigger_timestamp_ms"] = int(time.time() * 1000)
        with socket.create_connection(daemon.address, timeout=1) as client:
            client.settimeout(2)
            stream = client.makefile("rb")
            client.sendall(json.dumps(packet).encode("utf-8") + b"\n")
            started = time.perf_counter()
            accepted = json.loads(stream.readline())
            acknowledgement_ms = (time.perf_counter() - started) * 1000
            terminal = json.loads(stream.readline())
        assert acknowledgement_ms <= 100
        assert accepted["status"] == "accepted"
        assert accepted["state"] == "EXECUTING_PICK"
        assert accepted["command_id"] == packet["command_id"]
        assert terminal["status"] == "completed"
    finally:
        daemon.close()


def test_daemon_returns_structured_rejection_without_command_id():
    daemon = RobotDaemon(config=DaemonConfig(port=0))
    daemon.start()
    try:
        with socket.create_connection(daemon.address, timeout=1) as client:
            client.settimeout(1)
            client.sendall(b"{bad json\n")
            receipt = json.loads(client.makefile("rb").readline())
        assert receipt["status"] == "rejected"
        assert receipt["command_id"] is None
        assert receipt["receipt_id"]
        assert receipt["state"] == "IDLE"
        assert receipt["command_type"] is None
        assert "joint_states" in receipt["joint_state"]
    finally:
        daemon.close()


def test_daemon_rejects_replayed_command_id_without_second_dispatch():
    dispatched = []
    daemon = RobotDaemon(config=DaemonConfig(port=0), pick_handler=lambda cmd, _wc: dispatched.append(cmd.command_id) or True)
    daemon.start()
    try:
        packet = valid_pick_packet()
        packet["trigger_timestamp_ms"] = int(time.time() * 1000)
        first, terminal = _exchange(daemon, packet)
        assert first is not None
        assert terminal is not None
        assert first["status"] == "accepted" and terminal["status"] == "completed"
        retry = dict(packet, trigger_timestamp_ms=int(time.time() * 1000))
        rejected, _ = _exchange(daemon, retry)
        assert rejected["status"] == "rejected"
        assert rejected["error_code"] == "DUPLICATE"
        assert rejected["command_id"] == packet["command_id"]
        assert dispatched == [packet["command_id"]]
    finally:
        daemon.close()


def test_warmed_loopback_transport_round_trip_is_measured_separately():
    """Measure TCP framing/transport alone, without workcell operation time."""
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    server = socket.create_connection(listener.getsockname())
    peer, _ = listener.accept()
    try:
        samples = []
        for _ in range(20):
            started = time.perf_counter_ns()
            server.sendall(b"{}\n")
            assert peer.recv(3) == b"{}\n"
            peer.sendall(b"{}\n")
            assert server.recv(3) == b"{}\n"
            samples.append((time.perf_counter_ns() - started) / 1_000_000)
        assert sorted(samples)[len(samples) // 2] < 2.0
    finally:
        server.close()
        peer.close()
        listener.close()


def test_real_direct_workcell_handoff_snapshot_and_gripper_cleanup():
    workcell = create_workcell(SimulationConfig(), gui=False, enable_pick=False)
    workcell_id = workcell.client_id
    seen = []
    sequence = []
    original_step = workcell.step
    def observed_step():
        sequence.append("physics")
        original_step()
    workcell.step = observed_step
    daemon = RobotDaemon(
        config=DaemonConfig(port=0), workcell=workcell,
        pick_handler=lambda cmd, wc: (sequence.append("command"), seen.append((cmd.target_bin, wc)), True)[-1],
    ).start()
    try:
        packet = valid_pick_packet()
        packet["target_bin"] = 4
        packet["trigger_timestamp_ms"] = int(time.time() * 1000)
        accepted, terminal = _exchange(daemon, packet)
        assert accepted is not None
        assert terminal is not None
        assert accepted["status"] == "accepted"
        assert terminal["status"] == "completed"
        assert len(terminal["joint_state"]["joint_states"]) == 6
        assert seen == [(4, workcell)]
        command_index = sequence.index("command")
        assert sequence.index("physics", command_index) > command_index
        assert workcell.gripper is not None
        assert workcell.gripper.parent_body_id == workcell.arm.body_id
        assert workcell.gripper.parent_link_index == workcell.arm.end_effector_link
    finally:
        daemon.close()
        workcell.close()
    assert not bullet.isConnected(workcell_id)


def _send_first_receipt(daemon, packet):
    client = socket.create_connection(daemon.address, timeout=1)
    client.settimeout(1)
    client.sendall(json.dumps(packet).encode("utf-8") + b"\n")
    return client, client.makefile("rb")


def test_busy_command_is_rejected_and_empty_bin_handler_confirms_completion():
    entered = threading.Event()
    daemon = RobotDaemon(config=DaemonConfig(port=0), pick_handler=lambda _cmd, _wc: entered.set() or None,
                         empty_bin_handler=lambda _cmd, _wc: True)
    daemon.start()
    first_client: socket.socket | None = None
    try:
        pick = valid_pick_packet()
        pick["trigger_timestamp_ms"] = int(time.time() * 1000)
        first_client, first_stream = _send_first_receipt(daemon, pick)
        accepted = json.loads(first_stream.readline())
        assert accepted["status"] == "accepted"
        assert entered.wait(1)
        busy = valid_empty_packet()
        busy["trigger_timestamp_ms"] = int(time.time() * 1000)
        rejected, _ = _exchange(daemon, busy)
        assert rejected["status"] == "rejected" and rejected["error_code"] == "BUSY"
        daemon.complete_active(True)
        terminal = json.loads(first_stream.readline())
        assert terminal["status"] == "completed"
        empty = dict(valid_empty_packet(), command_id="empty-success", trigger_timestamp_ms=int(time.time() * 1000))
        accepted_empty, terminal_empty = _exchange(daemon, empty)
        assert accepted_empty is not None
        assert terminal_empty is not None
        assert accepted_empty["state"] == "EMPTYING_BIN"
        assert terminal_empty["status"] == "completed"
    finally:
        if first_client is not None:
            first_client.close()
        daemon.close()


def test_unavailable_failed_deadline_reset_and_estop_transitions():
    delayed = threading.Event()
    daemon = RobotDaemon(config=DaemonConfig(port=0), pick_handler=lambda _cmd, _wc: delayed.set() or None)
    daemon.start()
    workcell = daemon.workcell
    original_step = workcell.step
    physics_ticks = []
    def counted_step():
        physics_ticks.append(1)
        original_step()
    workcell.step = counted_step
    try:
        empty = dict(valid_empty_packet(), command_id="empty-unavailable", trigger_timestamp_ms=int(time.time() * 1000))
        unavailable, _ = _exchange(daemon, empty)
        assert unavailable["error_code"] == "UNAVAILABLE"
        assert daemon.state == RobotDaemonState.IDLE

        packet = valid_pick_packet()
        packet.update(command_id="deadline-pick", trigger_timestamp_ms=int(time.time() * 1000), ttg_ms=120)
        client, stream = _send_first_receipt(daemon, packet)
        try:
            assert json.loads(stream.readline())["status"] == "accepted"
            assert delayed.wait(1)
            terminal = json.loads(stream.readline())
            assert terminal["status"] == "failed"
            assert terminal["error_code"] == "DEADLINE_EXPIRED"
            assert daemon.state == RobotDaemonState.ERROR
        finally:
            client.close()
        with pytest.raises(PermissionError):
            daemon.reset()
        daemon.reset(authorized=True)
        assert daemon.state == RobotDaemonState.IDLE

        daemon.pick_handler = lambda _cmd, _wc: False
        packet["command_id"] = "handler-failure"
        packet["trigger_timestamp_ms"] = int(time.time() * 1000)
        client, stream = _send_first_receipt(daemon, packet)
        try:
            assert json.loads(stream.readline())["status"] == "accepted"
            failed = json.loads(stream.readline())
            assert failed["status"] == "failed"
            assert failed["error_code"] == "HANDLER_FAILED"
            assert daemon.state == RobotDaemonState.ERROR
        finally:
            client.close()
        daemon.reset(authorized=True)

        packet["command_id"] = "estop-pick"
        packet["trigger_timestamp_ms"] = int(time.time() * 1000)
        delayed.clear()
        daemon.pick_handler = lambda _cmd, _wc: delayed.set() or None
        client, stream = _send_first_receipt(daemon, packet)
        try:
            assert json.loads(stream.readline())["status"] == "accepted"
            assert delayed.wait(1)
            daemon.emergency_stop()
            terminal = json.loads(stream.readline())
            assert terminal["state"] == "ESTOP"
            assert terminal["status"] == "failed"
            time.sleep(0.025)  # let any in-flight physics tick return
            ticks_at_stop = len(physics_ticks)
            time.sleep(0.05)
            assert len(physics_ticks) == ticks_at_stop
            with socket.create_connection(daemon.address, timeout=1) as stopped_client:
                stopped_client.settimeout(1)
                packet["command_id"] = "stopped-reject"
                packet["trigger_timestamp_ms"] = int(time.time() * 1000)
                stopped_client.sendall(json.dumps(packet).encode() + b"\n")
                stopped = json.loads(stopped_client.makefile("rb").readline())
            assert stopped["error_code"] == "ESTOP"
            daemon.reset(authorized=True)
            assert daemon.state == RobotDaemonState.IDLE
        finally:
            client.close()
    finally:
        daemon.close()
