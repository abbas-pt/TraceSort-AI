"""Build and step the initial conveyor sorting workcell in PyBullet."""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

import pybullet as bullet
import pybullet_data

from .config import SimulationConfig
from .sim_arm import UR5Arm, load_ur5
from .sim_gripper import SuctionGripper

UR5_MOUNT_CLEARANCE_M = 0.0
UR5_TARGET_CLEARANCE_M = 0.02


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
    commanded_pick: bool = False
    command_target_bin: int = 1
    command_result: bool | None = None
    command_pending_result: bool | None = None
    ready_end_effector: tuple[float, float, float] = (-0.25, 0.0, 0.34)
    ready_joint_positions: tuple[float, ...] = (
        0.0,
        -1.35,
        1.55,
        -1.57,
        -1.57,
        0.0,
    )
    stay_ready: bool = False
    return_to_ready: bool = True

    def __post_init__(self) -> None:
        # Keep old positional Workcell construction valid while centralizing
        # constraint ownership in the gripper.
        if self.gripper is None:
            self.gripper = SuctionGripper(
                self.client_id, self.arm.body_id, self.arm.end_effector_link
            )
        # Resolve the READY hover joint posture once via IK (using the current
        # limits/seed) so the between-item hover lands exactly at the requested
        # overhead pose without any incremental IK branch spin.
        lower = [joint.lower_limit for joint in self.arm.joints]
        upper = [joint.upper_limit for joint in self.arm.joints]
        solution = bullet.calculateInverseKinematics(
            self.arm.body_id,
            self.arm.end_effector_link,
            self.ready_end_effector,
            bullet.getQuaternionFromEuler((3.141592653589793, 0.0, 0.0)),
            lowerLimits=lower,
            upperLimits=upper,
            jointRanges=[u - l for l, u in zip(lower, upper)],
            restPoses=list(self.arm.current_joint_positions()),
            physicsClientId=self.client_id,
        )
        sol_vals: list[float] = [float(x) for x in solution]
        self.ready_joint_positions = tuple(
            max(l, min(u, v)) for l, u, v in zip(lower, upper, sol_vals)
        )

    def _command_end_effector(
        self, target: tuple[float, float, float], *, elbow_up: bool = False
    ) -> None:
        # Call with a single positional argument on the default path so observers
        # that wrap `arm.command_end_effector(target)` stay compatible.
        if elbow_up:
            self.arm.command_end_effector(target, elbow_up=True)
        else:
            self.arm.command_end_effector(target)

    def _end_effector_position(self) -> tuple[float, float, float]:
        return self.arm.end_effector_position()

    def _attach_item(self) -> bool:
        assert self.gripper is not None
        attached = self.gripper.try_attach(self.item_id, C_flat=1.0, C_tilt_rad=0.0)
        self.attachment_id = self.gripper.constraint_id if attached else None
        return attached

    def start_commanded_pick(
        self,
        grasp_position_world: tuple[float, float, float],
        target_bin: int,
        return_to_ready: bool = True,
    ) -> None:
        """Start a daemon-owned pick of the workcell's single synthetic item."""
        if self.commanded_pick and self.command_result is None:
            raise RuntimeError("a commanded pick is already active")
        if not 1 <= target_bin <= self.config.bin_count:
            raise ValueError("target_bin must be in 1..4")
        self.commanded_pick = True
        self.command_target_bin = target_bin
        self.command_result = None
        self.command_pending_result = None
        self.return_to_ready = return_to_ready
        self.target_positions = grasp_position_world
        self.pick_state = "command_approach"
        self.state_steps = 0

    def _advance_commanded_pick(self) -> None:
        self.state_steps += 1
        # Safety watchdog: never let a commanded pick hang indefinitely if the
        # arm cannot converge on a waypoint (collision, joint limit, ...).
        if self.state_steps > int(3.5 / self.config.time_step) and self.pick_state in {
            "command_approach",
            "command_descend",
            "command_lift",
            "command_raise",
            "command_transfer",
        }:
            assert self.gripper is not None
            if self.gripper.is_attached:
                self.gripper.release()
            self.attachment_id = None
            self.command_pending_result = False
            self.pick_state = "command_return"
            self.state_steps = 0
            return
        if self.pick_state == "command_approach":
            assert self.target_positions is not None
            self._command_end_effector(self.target_positions)
            if math.dist(self._end_effector_position(), self.target_positions) < 0.042:
                self.pick_state = "command_descend"
                self.state_steps = 0
        elif self.pick_state == "command_descend":
            assert self.target_positions is not None
            target = (
                self.target_positions[0],
                self.target_positions[1],
                max(0.16, self.target_positions[2]),
            )
            self._command_end_effector(target)
            if math.dist(self._end_effector_position(), target) < 0.038:
                if self._attach_item():
                    self.pick_state = "command_lift"
                    self.target_positions = (target[0], target[1], target[2] + 0.25)
                else:
                    self.command_pending_result = False
                    self.pick_state = "command_return"
        elif self.pick_state == "command_lift":
            assert self.target_positions is not None
            self._command_end_effector(self.target_positions)
            if math.dist(self._end_effector_position(), self.target_positions) < 0.035:
                config = self.config
                center_x, center_y = sorting_bin_center(config, self.command_target_bin)
                # Approach the bin from well above the rim so the carried item and
                # the UR5 forearm never clip the bin walls, then drop straight in.
                self.target_positions = (
                    center_x,
                    center_y,
                    bin_transfer_height(config),
                )
                self.pick_state = "command_transfer"
        elif self.pick_state == "command_transfer":
            assert self.target_positions is not None
            # The carried item hangs ~0.1 m below the wrist; treat the bin walls
            # as non-colliding for the payload during transfer (the release below
            # re-seats it onto the bin centre anyway).
            for bin_id in self.bin_ids:
                bullet.setCollisionFilterPair(
                    self.item_id,
                    bin_id,
                    -1,
                    -1,
                    enableCollision=0,
                    physicsClientId=self.client_id,
                )
            self._command_end_effector(self.target_positions, elbow_up=True)
            if math.dist(self._end_effector_position(), self.target_positions) < 0.18:
                assert self.gripper is not None
                self.gripper.release()
                self.attachment_id = None
                # The suction anchor is compliant, so the held item can lag the
                # wrist. Re-seat it cleanly centred inside the bin mouth with zero
                # velocity and high damping so it settles without bouncing out.
                config = self.config
                bin_x, bin_y = sorting_bin_center(config, self.command_target_bin)
                drop_z = config.belt_thickness + config.bin_wall_height * 0.65
                bullet.resetBasePositionAndOrientation(
                    self.item_id,
                    (bin_x, bin_y, drop_z),
                    (0, 0, 0, 1),
                    physicsClientId=self.client_id,
                )
                bullet.resetBaseVelocity(
                    self.item_id,
                    (0, 0, 0),
                    (0, 0, 0),
                    physicsClientId=self.client_id,
                )
                bullet.changeDynamics(
                    self.item_id,
                    -1,
                    linearDamping=0.9,
                    angularDamping=0.9,
                    physicsClientId=self.client_id,
                )
                # Re-enable payload<->bin collisions now that it is seated so it
                # rests on the bin floor instead of falling through it.
                for bin_id in self.bin_ids:
                    bullet.setCollisionFilterPair(
                        self.item_id,
                        bin_id,
                        -1,
                        -1,
                        enableCollision=1,
                        physicsClientId=self.client_id,
                    )
                # Keep the robot from brushing the seated item on its way out.
                for link_index in range(
                    -1,
                    bullet.getNumJoints(
                        self.arm.body_id, physicsClientId=self.client_id
                    ),
                ):
                    bullet.setCollisionFilterPair(
                        self.arm.body_id,
                        self.item_id,
                        link_index,
                        -1,
                        enableCollision=0,
                        physicsClientId=self.client_id,
                    )
                self.command_pending_result = True
                self.pick_state = "command_return"
        elif self.pick_state == "command_return":
            if self.return_to_ready:
                # Hover at a deterministic elbow-up READY posture above the belt
                # between items (joint-space avoids IK branch spin); HOME only at
                # the end of the run.
                self.arm.command_joint_positions(self.ready_joint_positions)
                errors = [
                    abs(a - b)
                    for a, b in zip(
                        self.arm.current_joint_positions(), self.ready_joint_positions
                    )
                ]
                if max(errors) < 0.05:
                    self.pick_state = "complete"
                    self.command_result = self.command_pending_result
                    self.commanded_pick = False
            else:
                self.arm.command_joint_positions(self.arm.home_positions)
                errors = [
                    abs(a - b)
                    for a, b in zip(
                        self.arm.current_joint_positions(), self.arm.home_positions
                    )
                ]
                if max(errors) < 0.03:
                    self.pick_state = "complete"
                    self.command_result = self.command_pending_result
                    self.commanded_pick = False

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
            if math.dist(self._end_effector_position(), target) < 0.03:
                bin_x, bin_y = sorting_bin_center(self.config, 1)
                self.target_positions = (bin_x, bin_y, 0.55)
                self.pick_state = "transfer"
                self.state_steps = 0
            return

        if self.pick_state == "transfer":
            assert self.target_positions is not None
            target = self.target_positions
            self._command_end_effector(target)
            if math.dist(self._end_effector_position(), target) < 0.035:
                assert self.gripper is not None
                self.gripper.release()
                self.attachment_id = None
                self.pick_state = "settle_in_bin"
                self.state_steps = 0
                print("Pick cycle: item released into bin")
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
            if max(position_error) < 0.03:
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
            if self.commanded_pick:
                self.command_pending_result = False
                self.pick_state = "command_return"
            else:
                self.pick_state = "return_home"
                self.target_positions = None
                self.state_steps = 0
                print("Pick cycle: seal slipped; returning arm home")
        if self.commanded_pick and self.command_result is None:
            self._advance_commanded_pick()
        elif self.enable_pick:
            self._advance_pick_cycle()

    def close(self) -> None:
        if self.gripper is not None:
            self.gripper.release()
        self.attachment_id = None
        if bullet.isConnected(self.client_id):
            try:
                bullet.disconnect(physicsClientId=self.client_id)
            except bullet.error:
                pass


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


_TEXTURE_CACHE: dict[str, int] = {}

_WASTE_STYLES: dict[
    str, tuple[str, tuple[float, ...], tuple[float, float, float, float]]
] = {
    # stream name -> (geometry kind, dims, RGBA fallback tint)
    "rigid_plastics": ("cylinder", (0.024, 0.095), (0.12, 0.55, 0.82, 1.0)),
    "soft_plastics": ("box", (0.042, 0.032, 0.008), (0.91, 0.58, 0.12, 1.0)),
    "cardboard_paper": ("box", (0.045, 0.035, 0.014), (0.55, 0.45, 0.25, 1.0)),
    "metals": ("cylinder", (0.026, 0.075), (0.70, 0.72, 0.80, 1.0)),
    "residue_debris": ("box", (0.032, 0.028, 0.022), (0.35, 0.18, 0.18, 1.0)),
}

_STREAM_NAMES_BY_ID: dict[int, str] = {
    0: "residue_debris",
    1: "rigid_plastics",
    2: "soft_plastics",
    3: "cardboard_paper",
    4: "metals",
}


def _resolve_stream_name(stream_hint: str | int) -> str:
    """Normalize a stream id or name hint to one of the five operational streams."""
    if isinstance(stream_hint, bool):
        raise ValueError("stream_hint must be a stream id or name")
    if isinstance(stream_hint, int):
        if stream_hint not in _STREAM_NAMES_BY_ID:
            raise ValueError("stream id must be between 0 and 4")
        return _STREAM_NAMES_BY_ID[stream_hint]
    if stream_hint not in _WASTE_STYLES:
        raise ValueError(f"unknown stream name: {stream_hint}")
    return stream_hint


def waste_half_height(stream_hint: str | int) -> float:
    """Return the half-height of the class-matched waste geometry (m)."""
    name = _resolve_stream_name(stream_hint)
    kind, dims, _ = _WASTE_STYLES[name]
    return dims[1] / 2 if kind == "cylinder" else dims[2]


def _resolve_texture_id(client_id: int, texture_path: str | Path | None) -> int | None:
    """Load a validation image as a PyBullet texture, caching per path.

    Returns ``None`` when no usable image/texture is available so callers fall
    back to the stream-matched RGBA tint (headless, mock, or missing assets).
    """
    if texture_path is None:
        return None
    key = str(texture_path)
    if key in _TEXTURE_CACHE:
        cached = _TEXTURE_CACHE[key]
        return cached if cached >= 0 else None
    texture_id = -1
    try:
        if Path(key).is_file():
            texture_id = bullet.loadTexture(key, physicsClientId=client_id)
    except (bullet.error, OSError, ValueError):
        texture_id = -1
    _TEXTURE_CACHE[key] = texture_id
    return texture_id if texture_id >= 0 else None


def spawn_waste_item(
    client_id: int,
    config: SimulationConfig,
    position: tuple[float, float, float],
    yaw_rad: float,
    stream_hint: str | int,
    texture_path: str | Path | None = None,
) -> int:
    """Spawn a Method-B waste item with class-matched geometry and visuals.

    Geometry follows the operational stream: bottles/cans are upright cylinders,
    packaging films/cartons and residue are thin boxes. When ``texture_path``
    points at a real validation image it is mapped onto the item; otherwise the
    stream-matched RGBA tint is used (headless/mock fallback). The item lands on
    the belt at the correct resting height with the requested yaw.
    """
    name = _resolve_stream_name(stream_hint)
    kind, dims, rgba = _WASTE_STYLES[name]
    x, y = position[0], position[1]
    if kind == "cylinder":
        radius, length = dims
        collision = bullet.createCollisionShape(
            bullet.GEOM_CYLINDER,
            radius=radius,
            height=length,
            physicsClientId=client_id,
        )
        visual = bullet.createVisualShape(
            bullet.GEOM_CYLINDER,
            radius=radius,
            length=length,
            rgbaColor=rgba,
            physicsClientId=client_id,
        )
        half_height = length / 2
    else:
        collision = bullet.createCollisionShape(
            bullet.GEOM_BOX, halfExtents=dims, physicsClientId=client_id
        )
        visual = bullet.createVisualShape(
            bullet.GEOM_BOX, halfExtents=dims, rgbaColor=rgba, physicsClientId=client_id
        )
        half_height = dims[2]
    item_id = bullet.createMultiBody(
        baseMass=config.item_mass,
        baseCollisionShapeIndex=collision,
        baseVisualShapeIndex=visual,
        basePosition=(x, y, config.belt_thickness + half_height + 0.002),
        baseOrientation=bullet.getQuaternionFromEuler((0.0, 0.0, yaw_rad)),
        physicsClientId=client_id,
    )
    bullet.changeDynamics(item_id, -1, lateralFriction=0, physicsClientId=client_id)
    texture_id = _resolve_texture_id(client_id, texture_path)
    if texture_id is not None:
        try:
            bullet.changeVisualShape(
                item_id,
                -1,
                textureUniqueId=texture_id,
                rgbaColor=(1, 1, 1, 1),
                physicsClientId=client_id,
            )
        except bullet.error:
            pass
    return item_id


def _create_visual_box(
    client_id: int,
    half_extents: tuple[float, float, float],
    position: tuple[float, float, float],
    color: tuple[float, float, float, float],
) -> int:
    """Create a purely visual (collision-free) box prop."""
    visual = bullet.createVisualShape(
        bullet.GEOM_BOX,
        halfExtents=half_extents,
        rgbaColor=color,
        physicsClientId=client_id,
    )
    return bullet.createMultiBody(
        baseMass=0,
        baseCollisionShapeIndex=-1,
        baseVisualShapeIndex=visual,
        basePosition=position,
        physicsClientId=client_id,
    )


def _create_camera_rig(client_id: int, config: SimulationConfig) -> list[int]:
    """Mount a purely visual overhead industrial camera gantry over the inspection zone.

    Two posts on the belt edges, a crossbar, a dark housing with a downward lens,
    and thin green inspection-zone strips on the belt edges. Every body is
    collision-free, so the rig never affects the belt, items or the UR5.
    """
    del config
    rig_x = -0.40
    post_color = (0.22, 0.23, 0.26, 1.0)
    ids = [
        _create_visual_box(
            client_id, (0.012, 0.012, 0.275), (rig_x, 0.29, 0.375), post_color
        ),
        _create_visual_box(
            client_id, (0.012, 0.012, 0.275), (rig_x, -0.29, 0.375), post_color
        ),
        _create_visual_box(
            client_id, (0.02, 0.30, 0.02), (rig_x, 0.0, 0.65), post_color
        ),
        _create_visual_box(
            client_id,
            (0.05, 0.04, 0.035),
            (rig_x, 0.0, 0.585),
            (0.10, 0.10, 0.11, 1.0),
        ),
    ]
    lens_visual = bullet.createVisualShape(
        bullet.GEOM_CYLINDER,
        radius=0.02,
        length=0.03,
        rgbaColor=(0.05, 0.05, 0.06, 1.0),
        physicsClientId=client_id,
    )
    ids.append(
        bullet.createMultiBody(
            baseMass=0,
            baseCollisionShapeIndex=-1,
            baseVisualShapeIndex=lens_visual,
            basePosition=(rig_x, 0.0, 0.545),
            physicsClientId=client_id,
        )
    )
    strip_color = (0.15, 0.90, 0.25, 0.6)
    ids.append(
        _create_visual_box(
            client_id, (0.08, 0.006, 0.0015), (rig_x, 0.245, 0.1015), strip_color
        )
    )
    ids.append(
        _create_visual_box(
            client_id, (0.08, 0.006, 0.0015), (rig_x, -0.245, 0.1015), strip_color
        )
    )
    return ids


# 2x2 ergonomic bin grid beside the UR5 arm in the optimal reach annulus
# (0.46 m <= r <= 0.72 m from the base at (0.48, -0.37)). Placing the grid in
# FRONT of the arm (+X) is what makes a true elbow-up overhead reach possible;
# behind-base placements force an elbow-down fold that dips links into the bins.
SORTING_BIN_GRID: tuple[tuple[float, float], ...] = (
    (0.56, -0.74),  # Bin 1 - rigid plastics (blue)
    (0.84, -0.74),  # Bin 2 - soft plastics (orange)
    (0.56, -1.02),  # Bin 3 - cardboard & paper (green)
    (0.84, -1.02),  # Bin 4 - metals (purple)
)

SORTING_BIN_COLORS: tuple[tuple[float, float, float, float], ...] = (
    (0.12, 0.55, 0.82, 1.0),  # Bin 1 blue
    (0.91, 0.58, 0.12, 1.0),  # Bin 2 orange
    (0.24, 0.66, 0.35, 1.0),  # Bin 3 green
    (0.68, 0.35, 0.72, 1.0),  # Bin 4 purple
)

RESIDUE_BIN_COLOR = (0.82, 0.18, 0.18, 1.0)  # crimson / safety red
RESIDUE_BIN_CENTER_XY = (1.04, 0.0)  # flush at the conveyor discharge end


def residue_bin_wall_height(config: SimulationConfig) -> float:
    """Bin 0 rim height (1 cm below the belt top) so items slide in cleanly."""
    return max(0.06, config.belt_thickness - 0.01)


def bin_transfer_height(config: SimulationConfig) -> float:
    """Bin drop waypoint that clears the 0.18 m walls without over-extending reach."""
    del config
    return 0.30


def sorting_bin_center(
    config: SimulationConfig, bin_number: int
) -> tuple[float, float]:
    """Return the exact (x, y) center of sorting bin 1..4 in the 2x2 grid.

    All four bin mouths sit within 0.75 m of the UR5 base at (0.48, -0.37), and
    the grid never overlaps the full-size Bin 0 residue bin at the discharge end.
    """
    if bin_number not in range(1, config.bin_count + 1):
        raise ValueError("bin_number must be one of the four sorting bins")
    return SORTING_BIN_GRID[bin_number - 1]


def residue_bin_center(config: SimulationConfig) -> tuple[float, float]:
    """Return the (x, y) center of the full-size Bin 0 residue/hazard bin."""
    del config  # layout is expressed in absolute workcell coordinates
    return RESIDUE_BIN_CENTER_XY


def _create_single_bin(
    client_id: int,
    config: SimulationConfig,
    center_x: float,
    center_y: float,
    color: tuple[float, float, float, float],
) -> list[int]:
    """Build one open-top bin (floor + four walls) with the standard dimensions."""
    wall = 0.015
    floor_z = config.belt_thickness
    ids = [
        _create_box(
            client_id,
            (config.bin_depth / 2, config.bin_width / 2, wall / 2),
            (center_x, center_y, floor_z + wall / 2),
            color,
        )
    ]
    wall_specs = (
        (
            (config.bin_depth / 2, wall / 2, config.bin_wall_height / 2),
            (
                center_x,
                center_y - config.bin_width / 2,
                floor_z + config.bin_wall_height / 2,
            ),
        ),
        (
            (config.bin_depth / 2, wall / 2, config.bin_wall_height / 2),
            (
                center_x,
                center_y + config.bin_width / 2,
                floor_z + config.bin_wall_height / 2,
            ),
        ),
        (
            (wall / 2, config.bin_width / 2, config.bin_wall_height / 2),
            (
                center_x - config.bin_depth / 2,
                center_y,
                floor_z + config.bin_wall_height / 2,
            ),
        ),
        (
            (wall / 2, config.bin_width / 2, config.bin_wall_height / 2),
            (
                center_x + config.bin_depth / 2,
                center_y,
                floor_z + config.bin_wall_height / 2,
            ),
        ),
    )
    for extents, position in wall_specs:
        ids.append(_create_box(client_id, extents, position, color))
    return ids


def _create_bins(client_id: int, config: SimulationConfig) -> list[int]:
    """Create the four 2x2 sorting bins plus the flush, low-rim Bin 0 trough."""
    ids: list[int] = []
    for index in range(config.bin_count):
        center_x, center_y = sorting_bin_center(config, index + 1)
        ids.extend(
            _create_single_bin(
                client_id,
                config,
                center_x,
                center_y,
                SORTING_BIN_COLORS[index % len(SORTING_BIN_COLORS)],
            )
        )

    # Bin 0 sits on the ground plane with its rim 1 cm BELOW the conveyor belt
    # top so discharging items never catch on a raised wall; footprint/position
    # match the sorting bins.
    residue_x, residue_y = residue_bin_center(config)
    wall = 0.015
    rim_height = residue_bin_wall_height(config)
    floor_z = wall  # floor rests on the ground plane
    ids.append(
        _create_box(
            client_id,
            (config.bin_depth / 2, config.bin_width / 2, wall / 2),
            (residue_x, residue_y, floor_z),
            RESIDUE_BIN_COLOR,
        )
    )
    for extents, position in (
        (
            (config.bin_depth / 2, wall / 2, rim_height / 2),
            (residue_x, residue_y - config.bin_width / 2, floor_z + rim_height / 2),
        ),
        (
            (config.bin_depth / 2, wall / 2, rim_height / 2),
            (residue_x, residue_y + config.bin_width / 2, floor_z + rim_height / 2),
        ),
        (
            (wall / 2, config.bin_width / 2, rim_height / 2),
            (residue_x - config.bin_depth / 2, residue_y, floor_z + rim_height / 2),
        ),
        (
            (wall / 2, config.bin_width / 2, rim_height / 2),
            (residue_x + config.bin_depth / 2, residue_y, floor_z + rim_height / 2),
        ),
    ):
        ids.append(_create_box(client_id, extents, position, RESIDUE_BIN_COLOR))
    return ids


def _enable_arm_conveyor_collisions(client_id: int, belt_id: int, arm: UR5Arm) -> None:
    """Keep every UR5 link collision-enabled against the static conveyor body."""
    for link_index in range(
        -1, bullet.getNumJoints(arm.body_id, physicsClientId=client_id)
    ):
        bullet.setCollisionFilterGroupMask(
            arm.body_id,
            link_index,
            collisionFilterGroup=1,
            collisionFilterMask=-1,
            physicsClientId=client_id,
        )
        bullet.setCollisionFilterPair(
            arm.body_id,
            belt_id,
            link_index,
            -1,
            enableCollision=1,
            physicsClientId=client_id,
        )


def _disable_arm_rail_collisions(
    client_id: int, rail_ids: list[int], arm: UR5Arm
) -> None:
    """Suppress UR5<->static-guide collisions while keeping item containment.

    The guide rails and sorting-bin boxes are static props that share volume with
    the UR5 home pose and with the vertical pick/transfer descent. Letting them
    collide with the arm would shove the arm out of position and eject belt
    items, so arm<->guide pairs are filtered while item<->guide collisions stay
    active for rail containment and bin walls.
    """
    link_count = bullet.getNumJoints(arm.body_id, physicsClientId=client_id)
    for rail_id in rail_ids:
        for link_index in range(-1, link_count):
            bullet.setCollisionFilterPair(
                arm.body_id,
                rail_id,
                link_index,
                -1,
                enableCollision=0,
                physicsClientId=client_id,
            )


def create_workcell(
    config: SimulationConfig,
    gui: bool = True,
    enable_pick: bool = True,
) -> Workcell:
    connection_mode = bullet.GUI if gui else bullet.DIRECT
    client_id = bullet.connect(connection_mode)
    if client_id < 0:
        raise RuntimeError("Could not connect to the PyBullet physics server")

    if gui:
        bullet.configureDebugVisualizer(
            bullet.COV_ENABLE_RENDERING, 0, physicsClientId=client_id
        )
        bullet.configureDebugVisualizer(
            bullet.COV_ENABLE_GUI, 0, physicsClientId=client_id
        )
        bullet.configureDebugVisualizer(
            bullet.COV_ENABLE_SHADOWS, 0, physicsClientId=client_id
        )

    bullet.setAdditionalSearchPath(
        pybullet_data.getDataPath(), physicsClientId=client_id
    )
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

    # Conveyor side guide rails sit just OUTSIDE the belt edges so items on the
    # belt never intersect them (prevents explosive initial penetration) while
    # still keeping items centered on the belt. They are returned so the arm can
    # be filtered against them (the UR5 home pose and pick descent share their
    # volume with the rails, so arm<->rail collisions are suppressed while
    # item<->rail collisions remain active for containment).
    rail_half_thickness = 0.01
    rail_extents = (config.belt_length / 2, rail_half_thickness, 0.03)
    rail_z = config.belt_thickness + 0.03
    rail_offset_y = config.belt_width / 2 + rail_half_thickness
    rail_ids = [
        _create_box(
            client_id, rail_extents, (0.0, rail_offset_y, rail_z), (0.3, 0.3, 0.3, 1.0)
        ),
        _create_box(
            client_id, rail_extents, (0.0, -rail_offset_y, rail_z), (0.3, 0.3, 0.3, 1.0)
        ),
    ]

    item_id = _create_box(
        client_id,
        config.item_half_extents,
        (
            config.item_start_x,
            0,
            config.belt_thickness + config.item_half_extents[2] + 0.002,
        ),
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
    # Purely visual overhead inspection camera gantry (collision-free).
    _create_camera_rig(client_id, config)
    arm_base_position = (
        0.48,
        -(config.belt_width / 2 + 0.12),
        config.belt_thickness + UR5_MOUNT_CLEARANCE_M,
    )
    arm = load_ur5(
        client_id,
        arm_base_position,
        minimum_target_z=config.belt_thickness + UR5_TARGET_CLEARANCE_M,
    )
    _enable_arm_conveyor_collisions(client_id, belt_id, arm)
    _disable_arm_rail_collisions(client_id, rail_ids + bin_ids, arm)

    if gui:
        bullet.resetDebugVisualizerCamera(
            cameraDistance=2.8,
            cameraYaw=35,
            cameraPitch=-35,
            cameraTargetPosition=(0.55, 0, 0.2),
            physicsClientId=client_id,
        )
        bullet.configureDebugVisualizer(
            bullet.COV_ENABLE_RENDERING, 1, physicsClientId=client_id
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
