"""D10 Gate 2 smoke: localhost command through the live PyBullet owner loop."""

from __future__ import annotations

import json
import random
import socket
import threading
import time

import pybullet as bullet

from simulation.config import SimulationConfig
from simulation.robot_daemon import DaemonConfig, RobotDaemon
from simulation.world import create_workcell


def test_d10_localhost_command_steps_conveyor_ur5_and_probabilistic_gripper():
    config = SimulationConfig()
    workcell = create_workcell(config, gui=False, enable_pick=False)
    # Let the UR5 reach its documented home pose before the service starts, then
    # arrange the one synthetic item at the belt's reachable pickup station.
    try:
        for _ in range(5000):
            workcell.step()
        bullet.resetBasePositionAndOrientation(
            workcell.item_id,
            (0.35, -0.20, config.belt_thickness + config.item_half_extents[2] + 0.002),
            (0, 0, 0, 1),
            physicsClientId=workcell.client_id,
        )

        ticks = []
        item_x_history = []
        tick_condition = threading.Condition()
        original_workcell_step = workcell.step

        def observed_workcell_step():
            original_workcell_step()
            position, _ = bullet.getBasePositionAndOrientation(
                workcell.item_id, physicsClientId=workcell.client_id
            )
            with tick_condition:
                ticks.append(1)
                item_x_history.append(position[0])
                tick_condition.notify_all()

        workcell.step = observed_workcell_step
        assert workcell.gripper is not None
        workcell.gripper._rng = random.Random(1)
        seal_attempts = []
        attached_event = threading.Event()
        attached_step_event = threading.Event()
        command_started = threading.Event()
        arm_commanded = threading.Event()
        original_gripper_step = workcell.gripper.step
        original_start_pick = workcell.start_commanded_pick
        original_arm_command = workcell.arm.command_end_effector

        def observed_start_pick(position, target_bin):
            original_start_pick(position, target_bin)
            command_started.set()

        def observed_arm_command(target):
            original_arm_command(target)
            arm_commanded.set()

        def probabilistic_attach_item():
            # Use a marginal but acceptable surface to exercise D08's actual
            # probability gate and PyBullet constraint creation in the owner loop.
            attached = workcell.gripper.try_attach(
                workcell.item_id, C_flat=0.90, C_tilt_rad=0.10
            )
            workcell.attachment_id = workcell.gripper.constraint_id if attached else None
            seal_attempts.append(
                (attached, workcell.gripper.attachment.attachment_probability)
            )
            if attached:
                attached_event.set()
            return attached

        def observed_gripper_step(dt):
            if workcell.gripper.is_attached:
                attached_step_event.set()
            return original_gripper_step(dt)

        workcell._attach_item = probabilistic_attach_item
        workcell.gripper.step = observed_gripper_step
        workcell.start_commanded_pick = observed_start_pick
        workcell.arm.command_end_effector = observed_arm_command

        daemon = RobotDaemon(config=DaemonConfig(port=0), workcell=workcell).start()
        client = None
        try:
            # Wait for the conveyor physics to advance before sending the command.
            with tick_condition:
                assert tick_condition.wait_for(lambda: len(ticks) >= 60, timeout=3.0)
                belt_start_x = item_x_history[0]
                belt_advanced_x = item_x_history[59]
            assert belt_advanced_x > belt_start_x

            base_position = workcell.arm.base_position
            assert base_position is not None
            packet = {
                "schema_version": "3.1",
                "command_id": "d10-gate2-pick-001",
                "track_id": "d10-synthetic-item",
                "target_bin": 2,
                "grasp_position_mm": {
                    "x": (belt_advanced_x - base_position[0]) * 1000,
                    "y": (-0.20 - base_position[1]) * 1000,
                    "z": (config.belt_thickness + 0.08 - base_position[2]) * 1000,
                },
                "grasp_normal": {"nx": 0.0, "ny": 0.0, "nz": 1.0},
                "grasp_score": 0.90,
                "trigger_timestamp_ms": int(time.time() * 1000),
                "ttg_ms": 20_000,
            }
            client = socket.create_connection(daemon.address, timeout=2)
            client.settimeout(12)
            stream = client.makefile("rb")
            started = time.perf_counter()
            client.sendall(json.dumps(packet).encode("utf-8") + b"\n")
            accepted = json.loads(stream.readline())
            ack_ms = (time.perf_counter() - started) * 1000

            assert ack_ms <= 100
            assert accepted["schema_version"] == "3.1"
            assert accepted["command_id"] == packet["command_id"]
            assert accepted["status"] == "accepted"
            assert accepted["state"] == "EXECUTING_PICK"
            assert len(accepted["joint_state"]["joint_states"]) == 6
            assert workcell.arm.end_effector_link >= 0
            assert command_started.wait(timeout=2)
            assert workcell.command_target_bin == packet["target_bin"]

            # Observe the actual Workcell command state, UR5 motion, stochastic
            # seal decision, dynamic constraint, and attached-gripper physics tick.
            assert attached_event.wait(timeout=10)
            assert attached_step_event.wait(timeout=2)
            assert arm_commanded.is_set()
            assert seal_attempts and seal_attempts[0][0] is True
            assert 0 < seal_attempts[0][1] < 1

            # The reachable pickup and seal are exercised; stop before claiming
            # the later-week IK/workspace dependent bin-transfer result.
            daemon.emergency_stop()
            terminal = json.loads(stream.readline())
            assert terminal["schema_version"] == "3.1"
            assert terminal["command_id"] == packet["command_id"]
            assert terminal["status"] == "failed"
            assert terminal["state"] == "ESTOP"
            assert len(terminal["joint_state"]["joint_states"]) == 6
            assert all(
                {"name", "position_rad", "velocity_rad_s"} <= set(joint)
                for joint in terminal["joint_state"]["joint_states"]
            )
            assert len(ticks) >= 60
        finally:
            if client is not None:
                client.close()
            daemon.close()
    finally:
        workcell.close()
