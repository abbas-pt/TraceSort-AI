"""UR5 loading, joint metadata, and command interface for PyBullet."""

from __future__ import annotations

from dataclasses import dataclass
import math
from pathlib import Path

import pybullet as bullet


UR5_HOME_POSITIONS = (0.0, -1.57, 1.57, -1.57, -1.57, 0.0)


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
                # The UR5 URDF declares 3.14 rad/s limits; leave headroom while
                # allowing the pick waypoints to complete promptly.
                maxVelocity=min(joint.max_velocity, 2.5),
                positionGain=0.1,
                physicsClientId=self.client_id,
            )

    def current_joint_positions(self) -> tuple[float, ...]:
        return tuple(
            bullet.getJointState(self.body_id, joint.index, physicsClientId=self.client_id)[0]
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

    def command_end_effector(self, target: tuple[float, float, float]) -> None:
        safe_z = target[2]
        if safe_z <= self.minimum_target_z:
            safe_z = math.nextafter(self.minimum_target_z, math.inf)
        safe_target = (target[0], target[1], safe_z)
        lower_limits = [joint.lower_limit for joint in self.joints]
        upper_limits = [joint.upper_limit for joint in self.joints]
        joint_ranges = [
            upper - lower for lower, upper in zip(lower_limits, upper_limits)
        ]
        solution = bullet.calculateInverseKinematics(
            self.body_id,
            self.end_effector_link,
            safe_target,
            bullet.getQuaternionFromEuler((3.141592653589793, 0, 0)),
            lowerLimits=lower_limits,
            upperLimits=upper_limits,
            jointRanges=joint_ranges,
            # Seed from the live elbow-up pose so successive IK targets remain
            # on the same branch instead of snapping toward a folded solution.
            restPoses=list(self.current_joint_positions()),
            maxNumIterations=100,
            residualThreshold=0.002,
            physicsClientId=self.client_id,
        )
        bounded_solution = tuple(
            max(joint.lower_limit, min(joint.upper_limit, float(position)))
            for joint, position in zip(self.joints, solution)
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
        flags=bullet.URDF_USE_SELF_COLLISION,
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
            if bullet.getJointInfo(body_id, index, physicsClientId=client_id)[12] == b"tool0"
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
