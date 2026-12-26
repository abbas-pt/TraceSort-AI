"""UR5 loading, joint metadata, and command interface for PyBullet."""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

import pybullet as bullet

UR5_HOME_POSITIONS = (0.0, -1.57, 1.57, -1.57, -1.57, 0.0)

# Downward-pointing wrist orientation (tool Z axis toward the belt), used for
# every Cartesian waypoint so transfer/approach keep a top-down grasp.
UR5_TOOL_DOWN_EULER = (math.pi, 0.0, 0.0)

# Elbow-UP IK seed: biasing the numerical solver toward this posture prevents it
# from selecting an elbow-down branch that dips the forearm into the bins.
UR5_ELBOW_UP_SEED = (0.0, -1.45, 1.45, -1.57, -1.57, 0.0)
UR5_JOINT_DAMPING = 0.05


@dataclass(frozen=True)
class JointSpec:
    index: int
    name: str
    child_link: str
    lower_limit: float
    upper_limit: float
    max_velocity: float
    max_effort: float


@dataclass
class UR5Arm:
    client_id: int
    body_id: int
    joints: tuple[JointSpec, ...]
    end_effector_link: int
    home_positions: tuple[float, ...] = UR5_HOME_POSITIONS
    base_position: tuple[float, float, float] = (0.0, 0.0, 0.0)
    minimum_target_z: float = 0.12

    @property
    def joint_indices(self) -> list[int]:
        return [joint.index for joint in self.joints]

    def command_joint_positions(self, positions: tuple[float, ...]) -> None:
        if len(positions) != len(self.joints):
            raise ValueError(f"expected {len(self.joints)} joint targets")
        for joint, target in zip(self.joints, positions):
            if not joint.lower_limit <= target <= joint.upper_limit:
                raise ValueError(f"target for {joint.name} is outside its URDF limits")
            bullet.setJointMotorControl2(
                self.body_id,
                joint.index,
                bullet.POSITION_CONTROL,
                targetPosition=target,
                force=joint.max_effort,
                # The UR5 URDF declares 3.14 rad/s joint limits; scale up while
                # keeping headroom so pick waypoints complete within ~2 s.
                maxVelocity=min(joint.max_velocity * 1.6, 6.0),
                positionGain=0.1,
                physicsClientId=self.client_id,
            )

    def current_joint_positions(self) -> tuple[float, ...]:
        return tuple(
            bullet.getJointState(
                self.body_id, joint.index, physicsClientId=self.client_id
            )[0]
            for joint in self.joints
        )

    def state_snapshot(self) -> dict[str, object]:
        """Return a JSON-serializable joint state for the platform service."""
        return {
            "joint_states": [
                {
                    "name": joint.name,
                    "position_rad": state[0],
                    "velocity_rad_s": state[1],
                }
                for joint in self.joints
                for state in [
                    bullet.getJointState(
                        self.body_id, joint.index, physicsClientId=self.client_id
                    )
                ]
            ],
            "end_effector_link": "tool0",
            "end_effector_position_m": list(self.end_effector_position()),
        }

    def end_effector_position(self) -> tuple[float, float, float]:
        state = bullet.getLinkState(
            self.body_id,
            self.end_effector_link,
            computeForwardKinematics=True,
            physicsClientId=self.client_id,
        )
        return state[4]

    def command_end_effector(
        self, target: tuple[float, float, float], *, elbow_up: bool = False
    ) -> None:
        safe_z = target[2]
        if safe_z <= self.minimum_target_z:
            safe_z = math.nextafter(self.minimum_target_z, math.inf)
        safe_target = (target[0], target[1], safe_z)
        lower_limits = [joint.lower_limit for joint in self.joints]
        upper_limits = [joint.upper_limit for joint in self.joints]
        rest_poses = list(self.current_joint_positions())
        if elbow_up:
            # Overhead "crane" posture: upper arm angled upward (never drooping
            # horizontally/downward) and the elbow joint held high.
            lower_limits[1], upper_limits[1] = -2.15, -0.75  # shoulder_lift
            lower_limits[2], upper_limits[2] = 0.65, 2.35  # elbow
            rest_poses = list(UR5_ELBOW_UP_SEED)
        joint_ranges = [
            upper - lower for lower, upper in zip(lower_limits, upper_limits)
        ]
        ik_kwargs = dict(
            lowerLimits=lower_limits,
            upperLimits=upper_limits,
            jointRanges=joint_ranges,
            restPoses=rest_poses,
            maxNumIterations=100,
            residualThreshold=0.002,
            physicsClientId=self.client_id,
        )
        if elbow_up:
            # Soft overhead bias: elbow-up seed + mild damping only. No hard joint
            # clamping and no kinematic joint teleporting, so the motor-driven
            # trajectory stays smooth and never snaps through wrist singularities.
            ik_kwargs["restPoses"] = list(UR5_ELBOW_UP_SEED)
            ik_kwargs["jointDamping"] = [UR5_JOINT_DAMPING] * len(self.joints)
        solution = bullet.calculateInverseKinematics(
            self.body_id,
            self.end_effector_link,
            safe_target,
            bullet.getQuaternionFromEuler(UR5_TOOL_DOWN_EULER),
            **ik_kwargs,
        )
        bounded_solution = tuple(
            max(lower, min(upper, float(position)))
            for lower, upper, position in zip(lower_limits, upper_limits, solution)
        )
        self.command_joint_positions(bounded_solution)


def load_ur5(
    client_id: int,
    base_position: tuple[float, float, float],
    *,
    minimum_target_z: float = 0.12,
) -> UR5Arm:
    urdf_path = Path(__file__).parent / "assets" / "ur5" / "ur5.urdf"
    body_id = bullet.loadURDF(
        str(urdf_path),
        basePosition=base_position,
        useFixedBase=True,
        physicsClientId=client_id,
    )
    movable_types = (bullet.JOINT_REVOLUTE, bullet.JOINT_PRISMATIC)
    joints = tuple(
        JointSpec(
            index=index,
            name=info[1].decode("utf-8"),
            child_link=info[12].decode("utf-8"),
            lower_limit=info[8],
            upper_limit=info[9],
            max_velocity=info[11],
            max_effort=info[10],
        )
        for index in range(bullet.getNumJoints(body_id, physicsClientId=client_id))
        if (info := bullet.getJointInfo(body_id, index, physicsClientId=client_id))[2]
        in movable_types
    )
    if len(joints) != 6:
        raise RuntimeError(f"UR5 model must have 6 movable joints, found {len(joints)}")
    end_effector = next(
        (
            index
            for index in range(bullet.getNumJoints(body_id, physicsClientId=client_id))
            if bullet.getJointInfo(body_id, index, physicsClientId=client_id)[12]
            == b"tool0"
        ),
        None,
    )
    if end_effector is None:
        raise RuntimeError("UR5 model does not contain the expected tool0 link")

    arm = UR5Arm(
        client_id,
        body_id,
        joints,
        end_effector,
        base_position=base_position,
        minimum_target_z=minimum_target_z,
    )
    for joint, target in zip(arm.joints, arm.home_positions):
        bullet.resetJointState(
            arm.body_id,
            joint.index,
            targetValue=target,
            targetVelocity=0.0,
            physicsClientId=client_id,
        )
    arm.command_joint_positions(arm.home_positions)
    return arm
