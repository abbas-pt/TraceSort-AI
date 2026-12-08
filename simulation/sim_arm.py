"""UR5 loading, joint metadata, and command interface for PyBullet."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pybullet as bullet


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
    home_positions: tuple[float, ...] = (0, -1.57, 1.57, -1.57, -1.57, 0)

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
                maxVelocity=min(joint.max_velocity, 2.0),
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
        positions = self.current_joint_positions()
        lower_limits = [joint.lower_limit for joint in self.joints]
        upper_limits = [joint.upper_limit for joint in self.joints]
        solution = bullet.calculateInverseKinematics(
            self.body_id,
            self.end_effector_link,
            target,
            bullet.getQuaternionFromEuler((3.141592653589793, 0, 0)),
            lowerLimits=lower_limits,
            upperLimits=upper_limits,
            jointRanges=[upper - lower for lower, upper in zip(lower_limits, upper_limits)],
            restPoses=positions,
            maxNumIterations=100,
            residualThreshold=0.002,
            physicsClientId=self.client_id,
        )
        self.command_joint_positions(tuple(solution[: len(self.joints)]))


def load_ur5(
    client_id: int,
    base_position: tuple[float, float, float],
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

    arm = UR5Arm(client_id, body_id, joints, end_effector)
    arm.command_joint_positions(arm.home_positions)
    return arm
