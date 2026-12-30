import math
from pathlib import Path
import xml.etree.ElementTree as ET

import pybullet as bullet
import pytest

from simulation.sim_arm import load_ur5


ROOT = Path(__file__).resolve().parents[1]
URDF = ROOT / "simulation/assets/ur5/ur5.urdf"


@pytest.fixture
def loaded_arm():
    client = bullet.connect(bullet.DIRECT)
    assert client >= 0
    bullet.setGravity(0, 0, -9.81, physicsClientId=client)
    bullet.setTimeStep(1 / 240, physicsClientId=client)
    arm = load_ur5(client, (0.0, 0.0, 0.0))
    try:
        yield client, arm
    finally:
        bullet.disconnect(physicsClientId=client)


def test_ur5_loads_six_expected_revolute_joints_and_tool0(loaded_arm) -> None:
    client, arm = loaded_arm
    assert len(arm.joints) == 6
    assert arm.current_joint_positions() == pytest.approx(arm.home_positions)
    assert [joint.name for joint in arm.joints] == [
        "shoulder_pan_joint",
        "shoulder_lift_joint",
        "elbow_joint",
        "wrist_1_joint",
        "wrist_2_joint",
        "wrist_3_joint",
    ]
    assert bullet.getJointInfo(arm.body_id, arm.end_effector_link, physicsClientId=client)[12] == b"tool0"
    for joint_name in ("elbow_joint", "wrist_1_joint", "wrist_2_joint", "wrist_3_joint"):
        link_index = next(joint.index for joint in arm.joints if joint.name == joint_name)
        lower_z = bullet.getAABB(arm.body_id, link_index, physicsClientId=client)[0][2]
        assert lower_z > 0.0, f"{joint_name} starts beneath the ground plane"
    root = ET.parse(URDF).getroot()
    urdf_joints = {joint.attrib["name"]: joint for joint in root.findall("joint")}
    for joint in arm.joints:
        info = bullet.getJointInfo(arm.body_id, joint.index, physicsClientId=client)
        assert info[2] == bullet.JOINT_REVOLUTE
        local_axis = tuple(
            float(value)
            for value in urdf_joints[joint.name].find("axis").attrib["xyz"].split()
        )
        assert local_axis == pytest.approx((0.0, 0.0, 1.0))
        assert joint.lower_limit < joint.upper_limit
        assert joint.max_velocity > 0
        assert joint.max_effort > 0


def test_ur5_core_dimensions_collision_and_moving_link_inertias(loaded_arm) -> None:
    client, arm = loaded_arm
    root = ET.parse(URDF).getroot()
    links = {link.attrib["name"]: link for link in root.findall("link")}
    for link_name, link in links.items():
        if link_name == "world":
            continue
        inertial = link.find("inertial")
        assert inertial is not None, f"missing inertial for {link_name}"
        mass = float(inertial.find("mass").attrib["value"])
        if link_name in {"base_link", "ft_frame", "base", "flange", "tool0"}:
            assert mass == 0.0
        else:
            assert mass > 0.0

    joints = {joint.attrib["name"]: joint for joint in root.findall("joint")}
    expected_xyz = {
        "shoulder_pan_joint": (0.0, 0.0, 0.089159),
        "elbow_joint": (-0.425, 0.0, 0.0),
        "wrist_1_joint": (-0.39225, 0.0, 0.10915),
        "wrist_2_joint": (0.0, -0.09465, 0.0),
        "wrist_3_joint": (0.0, 0.0823, 0.0),
    }
    for joint_name, expected in expected_xyz.items():
        xyz = tuple(float(value) for value in joints[joint_name].find("origin").attrib["xyz"].split())
        assert xyz == pytest.approx(expected, abs=5e-5)

    for joint in arm.joints:
        dynamics = bullet.getDynamicsInfo(
            arm.body_id, joint.index, physicsClientId=client
        )
        assert dynamics[0] > 0
        collision = bullet.getCollisionShapeData(
            arm.body_id, joint.index, physicsClientId=client
        )
        assert collision


def test_ur5_source_and_conversion_provenance_are_logged() -> None:
    source_log = (ROOT / "simulation/assets/ur5_source.txt").read_text(encoding="utf-8")
    assert "Universal_Robots_ROS2_Description" in source_log
    assert "0eb1a861f7772fceb38510d90fa2f98ec668070c" in source_log
    assert "urdf/ur.urdf.xacro" in source_log
    assert "zero-mass, zero-inertia" in source_log


def test_ur5_joint_position_command_moves_and_respects_limits(loaded_arm, monkeypatch) -> None:
    client, arm = loaded_arm
    for _ in range(1200):
        bullet.stepSimulation(physicsClientId=client)
    initial = arm.current_joint_positions()
    target = (initial[0] + 0.15, *initial[1:])
    arm.command_joint_positions(target)
    for _ in range(1200):
        bullet.stepSimulation(physicsClientId=client)
    assert math.isclose(
        arm.current_joint_positions()[0], target[0], abs_tol=0.05
    )

    with pytest.raises(ValueError, match="expected 6"):
        arm.command_joint_positions((0.0, 0.0))
    with pytest.raises(ValueError, match="outside its URDF limits"):
        arm.command_joint_positions((arm.joints[0].upper_limit + 1, *initial[1:]))

    original_ik = bullet.calculateInverseKinematics
    ik_call = {}

    def capture_ik(*args, **kwargs):
        ik_call["args"] = args
        ik_call["kwargs"] = kwargs
        return original_ik(*args, **kwargs)

    monkeypatch.setattr(bullet, "calculateInverseKinematics", capture_ik)
    expected_rest_poses = list(arm.current_joint_positions())
    arm.command_end_effector((0.2, 0.1, -0.5))
    assert ik_call["args"][2][2] > arm.minimum_target_z
    assert ik_call["kwargs"]["lowerLimits"] == [joint.lower_limit for joint in arm.joints]
    assert ik_call["kwargs"]["upperLimits"] == [joint.upper_limit for joint in arm.joints]
    assert ik_call["kwargs"]["jointRanges"] == [
        joint.upper_limit - joint.lower_limit for joint in arm.joints
    ]
    assert ik_call["kwargs"]["restPoses"] == expected_rest_poses
    assert ik_call["kwargs"]["restPoses"][1] < 0
    assert ik_call["kwargs"]["restPoses"][2] > 0
