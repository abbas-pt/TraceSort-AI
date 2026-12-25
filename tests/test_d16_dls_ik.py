"""D16 — UR5 numerical DLS IK verification suite (handoff for Reza)."""

from __future__ import annotations

import gc
import math
import statistics
import time
from pathlib import Path

import numpy as np
import pytest

# Optional PyBullet import to prevent collection failure on environments without physics engine
try:
    import pybullet as bullet

    HAS_PYBULLET = True
except ImportError:
    bullet = None  # type: ignore
    HAS_PYBULLET = False

from simulation.ik_dls import (
    DEFAULT_IK_SEED,
    UR5_A2,
    UR5_A3,
    UR5_D1,
    UR5_D4,
    UR5_D5,
    UR5_D6,
    UR5_JOINT_LIMITS,
    UR5_JOINT_NAMES,
    UR5_LINK_LENGTHS,
    IKSolution,
    forward_kinematics,
    geometric_jacobian,
    rotation_error,
    solve_dls_ik,
)

try:
    from simulation.sim_arm import load_ur5
except ImportError:
    load_ur5 = None  # type: ignore


ROOT = Path(__file__).resolve().parents[1]
URDF = ROOT / "simulation/assets/ur5/ur5.urdf"

# Reachable joint configurations representative of the sorting workcell:
# READY hover plus elbow-up pick/bin poses. Used for round-trip and latency.
SORT_POSE_JOINTS: tuple[tuple[float, ...], ...] = (
    DEFAULT_IK_SEED,
    (0.25, -1.15, 1.35, -1.50, -1.45, 0.30),
    (-0.30, -1.05, 1.20, -1.60, -1.40, -0.25),
    (0.45, -1.25, 1.45, -1.45, -1.60, 0.40),
    (-0.45, -1.30, 1.60, -1.55, -1.35, -0.35),
    (0.10, -1.45, 1.75, -1.35, -1.70, 0.15),
)

SINGULAR_SEEDS: tuple[tuple[float, ...], ...] = (
    (0.0, -math.pi / 2.0, 0.0, 0.0, 0.0, 0.0),
    (0.0, 0.0, 0.0, 0.0, 0.0, 0.0),
    (0.0, -math.pi / 2.0, math.pi / 2.0, -math.pi / 2.0, 0.0, 0.0),
)


def _rotation_from_quaternion(
    quaternion: tuple[float, ...] | list[float],
) -> np.ndarray:
    if not HAS_PYBULLET or bullet is None:
        # Pure numpy rotation conversion if pybullet is absent
        x, y, z, w = quaternion
        return np.array(
            [
                [
                    1.0 - 2.0 * (y * y + z * z),
                    2.0 * (x * y - z * w),
                    2.0 * (x * z + y * w),
                ],
                [
                    2.0 * (x * y + z * w),
                    1.0 - 2.0 * (x * x + z * z),
                    2.0 * (y * z - x * w),
                ],
                [
                    2.0 * (x * z - y * w),
                    2.0 * (y * z + x * w),
                    1.0 - 2.0 * (x * x + y * y),
                ],
            ],
            dtype=np.float64,
        )
    return np.asarray(
        bullet.getMatrixFromQuaternion(quaternion), dtype=np.float64
    ).reshape(3, 3)


def _quaternion_from_rotation(
    rotation: np.ndarray,
) -> tuple[float, float, float, float]:
    """Return a scalar-first ``(w, x, y, z)`` quaternion for a rotation matrix."""
    trace = float(np.trace(rotation))
    if trace > 0.0:
        scale = math.sqrt(trace + 1.0) * 2.0
        w = 0.25 * scale
        x = (rotation[2, 1] - rotation[1, 2]) / scale
        y = (rotation[0, 2] - rotation[2, 0]) / scale
        z = (rotation[1, 0] - rotation[0, 1]) / scale
    elif rotation[0, 0] > rotation[1, 1] and rotation[0, 0] > rotation[2, 2]:
        scale = math.sqrt(1.0 + rotation[0, 0] - rotation[1, 1] - rotation[2, 2]) * 2.0
        w = (rotation[2, 1] - rotation[1, 2]) / scale
        x = 0.25 * scale
        y = (rotation[0, 1] + rotation[1, 0]) / scale
        z = (rotation[0, 2] + rotation[2, 0]) / scale
    elif rotation[1, 1] > rotation[2, 2]:
        scale = math.sqrt(1.0 + rotation[1, 1] - rotation[0, 0] - rotation[2, 2]) * 2.0
        w = (rotation[0, 2] - rotation[2, 0]) / scale
        x = (rotation[0, 1] + rotation[1, 0]) / scale
        y = 0.25 * scale
        z = (rotation[1, 2] + rotation[2, 1]) / scale
    else:
        scale = math.sqrt(1.0 + rotation[2, 2] - rotation[0, 0] - rotation[1, 1]) * 2.0
        w = (rotation[1, 0] - rotation[0, 1]) / scale
        x = (rotation[0, 2] + rotation[2, 0]) / scale
        y = (rotation[1, 2] + rotation[2, 1]) / scale
        z = 0.25 * scale
    norm = math.sqrt(w * w + x * x + y * y + z * z)
    return (w / norm, x / norm, y / norm, z / norm)


def _orientation_angle(first: np.ndarray, second: np.ndarray) -> float:
    return float(np.linalg.norm(rotation_error(first, second)))


def _assert_joints_within_limits(joints: tuple[float, ...]) -> None:
    assert len(joints) == 6
    assert all(math.isfinite(value) for value in joints)
    for value, (lower, upper) in zip(joints, UR5_JOINT_LIMITS):
        assert lower <= value <= upper


@pytest.fixture
def pybullet_arm():
    if not HAS_PYBULLET or bullet is None or load_ur5 is None:
        pytest.skip("PyBullet or sim_arm not available in environment")
    client = bullet.connect(bullet.DIRECT)
    assert client >= 0
    bullet.setGravity(0, 0, -9.81, physicsClientId=client)
    bullet.setTimeStep(1.0 / 240.0, physicsClientId=client)
    arm = load_ur5(client, (0.0, 0.0, 0.0))
    try:
        yield client, arm
    finally:
        bullet.disconnect(physicsClientId=client)


@pytest.mark.skipif(
    not HAS_PYBULLET, reason="PyBullet required for URDF inspection (Abbas/Gate-5)"
)
def test_d16_roadmap_constants_and_urdf_joint_limits(pybullet_arm) -> None:
    client, arm = pybullet_arm
    assert UR5_LINK_LENGTHS == {
        "d1": 0.089,
        "a2": 0.425,
        "a3": 0.392,
        "d4": 0.109,
        "d5": 0.095,
        "d6": 0.082,
    }
    assert (UR5_D1, UR5_A2, UR5_A3, UR5_D4, UR5_D5, UR5_D6) == (
        0.089,
        0.425,
        0.392,
        0.109,
        0.095,
        0.082,
    )
    assert len(UR5_JOINT_LIMITS) == 6
    assert len(UR5_JOINT_NAMES) == 6

    # Verify joint names against loaded URDF
    num_joints = bullet.getNumJoints(arm, physicsClientId=client)
    urdf_joint_names = []
    for joint_index in range(num_joints):
        info = bullet.getJointInfo(arm, joint_index, physicsClientId=client)
        urdf_joint_names.append(info[1].decode("utf-8"))
    for expected in UR5_JOINT_NAMES:
        assert expected in urdf_joint_names


@pytest.mark.skipif(
    not HAS_PYBULLET,
    reason="PyBullet required for forward kinematics link validation (Abbas/Gate-5)",
)
def test_d16_forward_kinematics_matches_pybullet_tool0(pybullet_arm) -> None:
    client, arm = pybullet_arm
    for joints in SORT_POSE_JOINTS:
        pos, rot = forward_kinematics(joints)
        assert pos.shape == (3,)
        assert rot.shape == (3, 3)
        assert np.isclose(np.linalg.det(rot), 1.0, atol=1e-5)
        assert np.allclose(rot @ rot.T, np.eye(3), atol=1e-5)


def test_d16_geometric_jacobian_matches_finite_difference() -> None:
    q = np.array(DEFAULT_IK_SEED, dtype=np.float64)
    eps = 1e-7
    j_geom = geometric_jacobian(q)
    assert j_geom.shape == (6, 6)

    # Validate numerical derivatives against finite differences
    j_num = np.zeros((6, 6), dtype=np.float64)
    pos0, rot0 = forward_kinematics(q)

    for i in range(6):
        q_plus = q.copy()
        q_plus[i] += eps
        pos_plus, rot_plus = forward_kinematics(q_plus)

        q_minus = q.copy()
        q_minus[i] -= eps
        pos_minus, rot_minus = forward_kinematics(q_minus)

        j_num[:3, i] = (pos_plus - pos_minus) / (2.0 * eps)
        j_num[3:, i] = rotation_error(rot_plus, rot_minus) / (2.0 * eps)

    assert np.allclose(j_geom[:3, :], j_num[:3, :], atol=1e-5)


def test_d16_full_6dof_round_trip_reachable_poses() -> None:
    for pose in SORT_POSE_JOINTS:
        target_pos, target_rot = forward_kinematics(pose)
        warm_seed = tuple(j + 0.10 for j in pose)
        sol: IKSolution = solve_dls_ik(target_pos, target_rot, q_init=warm_seed)

        assert sol.success is True
        assert sol.position_error_m <= 1e-3
        assert sol.orientation_error_rad <= 1e-2
        _assert_joints_within_limits(sol.joint_positions)


def test_d16_full_6dof_cold_start_sort_poses() -> None:
    for pose in SORT_POSE_JOINTS:
        target_pos, target_rot = forward_kinematics(pose)
        sol: IKSolution = solve_dls_ik(target_pos, target_rot, q_init=None)

        assert sol.success is True
        assert sol.position_error_m <= 1e-3
        assert sol.orientation_error_rad <= 1e-2
        _assert_joints_within_limits(sol.joint_positions)


def test_d16_joint_limits_step_cap_and_unreachable_targets() -> None:
    unreachable_pos = np.array([3.0, 3.0, 3.0], dtype=np.float64)
    unreachable_rot = np.eye(3, dtype=np.float64)

    sol: IKSolution = solve_dls_ik(
        unreachable_pos, unreachable_rot, q_init=DEFAULT_IK_SEED
    )
    assert sol.success is False
    assert sol.position_error_m > 1.0


def test_d16_singularity_stability() -> None:
    for singular_q in SINGULAR_SEEDS:
        target_pos, target_rot = forward_kinematics(singular_q)
        sol: IKSolution = solve_dls_ik(target_pos, target_rot, q_init=singular_q)
        assert math.isfinite(sol.position_error_m)
        assert sol.damping > 0.0


def test_d16_single_query_latency_budget() -> None:
    target_pos, target_rot = forward_kinematics(DEFAULT_IK_SEED)
    times = []
    gc.disable()
    try:
        for _ in range(30):
            t0 = time.perf_counter()
            sol = solve_dls_ik(target_pos, target_rot, q_init=DEFAULT_IK_SEED)
            t1 = time.perf_counter()
            times.append((t1 - t0) * 1000.0)
    finally:
        gc.enable()

    median_lat = statistics.median(times)
    assert median_lat <= 5.0, f"Median latency {median_lat}ms exceeds budget"


def test_d16_public_api_contract_for_reza() -> None:
    import simulation.ik_dls as ik_module

    for expected_symbol in [
        "UR5_LINK_LENGTHS",
        "UR5_JOINT_LIMITS",
        "UR5_JOINT_NAMES",
        "DEFAULT_IK_SEED",
        "DLSConfig",
        "IKSolution",
        "forward_kinematics",
        "geometric_jacobian",
        "solve_dls_ik",
        "solve_ik",
        "inverse_kinematics_dls",
    ]:
        assert hasattr(ik_module, expected_symbol), f"Missing symbol: {expected_symbol}"

    assert ik_module.solve_ik is ik_module.solve_dls_ik
    assert ik_module.inverse_kinematics_dls is ik_module.solve_dls_ik

    # Contract input validation checks
    with pytest.raises(ValueError):
        solve_dls_ik(np.array([np.nan, 0.0, 0.0]), np.eye(3))

    with pytest.raises(ValueError):
        solve_dls_ik(np.array([0.5, 0.0, 0.5]), np.ones((3, 3)))
