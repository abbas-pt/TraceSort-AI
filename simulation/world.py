"""Build and step the initial conveyor sorting workcell in PyBullet."""

from __future__ import annotations

from dataclasses import dataclass
import math
from pathlib import Path

import pybullet as bullet
import pybullet_data

from .config import SimulationConfig
from .sim_arm import UR5Arm, load_ur5
from .sim_gripper import SuctionGripper


@dataclass
class Workcell:
    client_id: int
    belt_id: int
    item_id: int
    bin_ids: list[int]
    arm: UR5Arm
    config: SimulationConfig
    enable_pick: bool = True
    pick_state: str = "waiting_for_item"
    target_positions: tuple[float, float, float] | None = None
    attachment_id: int | None = None
    state_steps: int = 0
    gripper: SuctionGripper | None = None

    def __post_init__(self) -> None:
        # Keep old positional Workcell construction valid while centralizing
        # constraint ownership in the gripper.
        if self.gripper is None:
            self.gripper = SuctionGripper(
                self.client_id, self.arm.body_id, self.arm.end_effector_link
            )

    def _command_end_effector(self, target: tuple[float, float, float]) -> None:
        self.arm.command_end_effector(target)

    def _end_effector_position(self) -> tuple[float, float, float]:
        return self.arm.end_effector_position()

    def _attach_item(self) -> bool:
        assert self.gripper is not None
        attached = self.gripper.try_attach(self.item_id, C_flat=1.0, C_tilt_rad=0.0)
        self.attachment_id = self.gripper.constraint_id if attached else None
        return attached

    def _advance_pick_cycle(self) -> None:
        self.state_steps += 1
        item_position, _ = bullet.getBasePositionAndOrientation(
            self.item_id, physicsClientId=self.client_id
        )
        if self.pick_state == "waiting_for_item":
            if item_position[0] >= -0.25:
                bullet.resetBaseVelocity(
                    self.item_id,
                    (0, 0, 0),
                    (0, 0, 0),
                    physicsClientId=self.client_id,
                )
                self.target_positions = (-0.25, 0.0, 0.34)
                self.pick_state = "approach"
                self.state_steps = 0
                print("Pick cycle: item reached the pickup station")
            return

        if self.pick_state == "approach":
            assert self.target_positions is not None
            target = self.target_positions
            self._command_end_effector(target)
            if math.dist(self._end_effector_position(), target) < 0.035:
                self.target_positions = (-0.25, 0.0, 0.185)
                self.pick_state = "descend"
                self.state_steps = 0
            return

        if self.pick_state == "descend":
            assert self.target_positions is not None
            target = self.target_positions
            self._command_end_effector(target)
            if math.dist(self._end_effector_position(), target) < 0.025:
                if self._attach_item():
                    self.target_positions = (-0.25, 0.0, 0.55)
                    self.pick_state = "lift"
                    print("Pick cycle: dynamic suction constraint engaged")
                else:
                    self.target_positions = None
                    self.pick_state = "return_home"
                    print("Pick cycle: seal rejected; returning arm home")
                self.state_steps = 0
            return

        if self.pick_state == "lift":
            assert self.target_positions is not None
            target = self.target_positions
            self._command_end_effector(target)
            if math.dist(self._end_effector_position(), target) < 0.04:
                self.target_positions = (1.105, -0.3675, 0.55)
                self.pick_state = "transfer"
                self.state_steps = 0
            return

        if self.pick_state == "transfer":
            assert self.target_positions is not None
            target = self.target_positions
            self._command_end_effector(target)
            if math.dist(self._end_effector_position(), target) < 0.05:
                assert self.gripper is not None
                self.gripper.release()
                self.attachment_id = None
                self.pick_state = "settle_in_bin"
                self.state_steps = 0
                print("Pick cycle: item released into sorting bin 1")
            return

        if self.pick_state == "settle_in_bin":
            if self.state_steps >= int(0.5 / self.config.time_step):
                self.pick_state = "return_home"
                self.state_steps = 0
            return

        if self.pick_state == "return_home":
            self.arm.command_joint_positions(self.arm.home_positions)
            position_error = [
                abs(current - target)
                for current, target in zip(
                    self.arm.current_joint_positions(), self.arm.home_positions
                )
            ]
            if max(position_error) < 0.05:
                self.pick_state = "complete"
                print("Pick cycle: arm returned to home position")

    def step(self) -> None:
        """Advance physics and carry an item while it contacts the moving belt."""
        if not self.enable_pick or self.pick_state == "waiting_for_item":
            contacts = bullet.getContactPoints(
                bodyA=self.belt_id,
                bodyB=self.item_id,
                physicsClientId=self.client_id,
            )
            if contacts:
                velocity, _ = bullet.getBaseVelocity(
                    self.item_id, physicsClientId=self.client_id
                )
                normal_force = sum(contact[9] for contact in contacts)
                speed_error = self.config.belt_speed - velocity[0]
                force_x = self.config.item_mass * 12.0 * speed_error
                friction = (
                    self.config.belt_static_friction
                    if abs(speed_error) < 0.01
                    else self.config.belt_kinetic_friction
                )
                traction_limit = friction * normal_force
                force_x = max(-traction_limit, min(traction_limit, force_x))
                bullet.applyExternalForce(
                    self.item_id,
                    -1,
                    (force_x, 0, 0),
                    bullet.getBasePositionAndOrientation(
                        self.item_id, physicsClientId=self.client_id
                    )[0],
                    bullet.WORLD_FRAME,
                    physicsClientId=self.client_id,
                )
        bullet.stepSimulation(physicsClientId=self.client_id)
        assert self.gripper is not None
        if self.gripper.step(self.config.time_step):
            self.attachment_id = None
            self.pick_state = "return_home"
            self.target_positions = None
            self.state_steps = 0
            print("Pick cycle: seal slipped; returning arm home")
        if self.enable_pick:
            self._advance_pick_cycle()

    def close(self) -> None:
        if self.gripper is not None:
            self.gripper.release()
        self.attachment_id = None
        if bullet.isConnected(self.client_id):
            bullet.disconnect(physicsClientId=self.client_id)


def _create_box(
    client_id: int,
    half_extents: tuple[float, float, float],
    position: tuple[float, float, float],
    color: tuple[float, float, float, float],
    mass: float = 0.0,
) -> int:
    collision = bullet.createCollisionShape(
        bullet.GEOM_BOX, halfExtents=half_extents, physicsClientId=client_id
    )
    visual = bullet.createVisualShape(
        bullet.GEOM_BOX,
        halfExtents=half_extents,
        rgbaColor=color,
        physicsClientId=client_id,
    )
    return bullet.createMultiBody(
        baseMass=mass,
        baseCollisionShapeIndex=collision,
        baseVisualShapeIndex=visual,
        basePosition=position,
        physicsClientId=client_id,
    )


def _create_bins(client_id: int, config: SimulationConfig) -> list[int]:
    """Create four open-top sorting bins beside the belt discharge end."""
    ids: list[int] = []
    wall = 0.015
    floor_z = config.belt_thickness
    center_x = config.belt_length / 2 + config.bin_depth / 2 + 0.08
    palette = (
        (0.12, 0.55, 0.82, 1.0),
        (0.91, 0.58, 0.12, 1.0),
        (0.24, 0.66, 0.35, 1.0),
        (0.68, 0.35, 0.72, 1.0),
    )
    for index in range(config.bin_count):
        center_y = (index - (config.bin_count - 1) / 2) * (config.bin_width + 0.025)
        color = palette[index % len(palette)]
        ids.append(
            _create_box(
                client_id,
                (config.bin_depth / 2, config.bin_width / 2, wall / 2),
                (center_x, center_y, floor_z + wall / 2),
                color,
            )
        )
        wall_specs = (
            ((config.bin_depth / 2, wall / 2, config.bin_wall_height / 2),
             (center_x, center_y - config.bin_width / 2, floor_z + config.bin_wall_height / 2)),
            ((config.bin_depth / 2, wall / 2, config.bin_wall_height / 2),
             (center_x, center_y + config.bin_width / 2, floor_z + config.bin_wall_height / 2)),
            ((wall / 2, config.bin_width / 2, config.bin_wall_height / 2),
             (center_x - config.bin_depth / 2, center_y, floor_z + config.bin_wall_height / 2)),
            ((wall / 2, config.bin_width / 2, config.bin_wall_height / 2),
             (center_x + config.bin_depth / 2, center_y, floor_z + config.bin_wall_height / 2)),
        )
        for extents, position in wall_specs:
            ids.append(_create_box(client_id, extents, position, color))
    return ids


def create_workcell(
    config: SimulationConfig,
    gui: bool = True,
    enable_pick: bool = True,
) -> Workcell:
    connection_mode = bullet.GUI if gui else bullet.DIRECT
    client_id = bullet.connect(connection_mode)
    if client_id < 0:
        raise RuntimeError("Could not connect to the PyBullet physics server")

    bullet.setAdditionalSearchPath(pybullet_data.getDataPath(), physicsClientId=client_id)
    bullet.setGravity(0, 0, config.gravity, physicsClientId=client_id)
    bullet.setTimeStep(config.time_step, physicsClientId=client_id)
    bullet.setPhysicsEngineParameter(
        fixedTimeStep=config.time_step,
        numSolverIterations=100,
        physicsClientId=client_id,
    )
    bullet.loadURDF("plane.urdf", physicsClientId=client_id)

    conveyor_urdf = Path(__file__).parent / "assets" / "conveyor.urdf"
    belt_id = bullet.loadURDF(
        str(conveyor_urdf),
        useFixedBase=True,
        physicsClientId=client_id,
    )
    bullet.changeDynamics(
        belt_id,
        -1,
        lateralFriction=0,
        physicsClientId=client_id,
    )

    item_id = _create_box(
        client_id,
        config.item_half_extents,
        (config.item_start_x, 0, config.belt_thickness + config.item_half_extents[2] + 0.002),
        (0.1, 0.6, 0.9, 1.0),
        mass=config.item_mass,
    )
    bullet.changeDynamics(
        item_id,
        -1,
        lateralFriction=0,
        physicsClientId=client_id,
    )

    bin_ids = _create_bins(client_id, config)
    arm = load_ur5(
        client_id,
        (0.48, -(config.belt_width / 2 + 0.12), config.belt_thickness),
    )

    if gui:
        bullet.resetDebugVisualizerCamera(
            cameraDistance=2.8,
            cameraYaw=35,
            cameraPitch=-35,
            cameraTargetPosition=(0.55, 0, 0.2),
            physicsClientId=client_id,
        )

    return Workcell(
        client_id,
        belt_id,
        item_id,
        bin_ids,
        arm,
        config,
        enable_pick,
        gripper=SuctionGripper(client_id, arm.body_id, arm.end_effector_link),
    )

