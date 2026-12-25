"""PyBullet constraint-based suction gripper with a simple seal-quality gate.

All quality and slip values are configurable simulation heuristics. This module
does not model fluid flow, vacuum pressure, or air leakage.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

import pybullet as bullet


@dataclass(frozen=True)
class GripperConfig:
    """Uncalibrated, simulation-only seal parameters."""

    min_flatness: float = 0.60
    max_tilt_rad: float = 0.5236
    slip_hazard_per_s: float = 0.20

    def __post_init__(self) -> None:
        values = {
            "min_flatness": self.min_flatness,
            "max_tilt_rad": self.max_tilt_rad,
            "slip_hazard_per_s": self.slip_hazard_per_s,
        }
        if any(not math.isfinite(value) for value in values.values()):
            raise ValueError("gripper configuration values must be finite")
        if not 0 <= self.min_flatness < 1:
            raise ValueError("min_flatness must be in [0, 1)")
        if not 0 < self.max_tilt_rad <= math.pi:
            raise ValueError("max_tilt_rad must be in (0, pi]")
        if self.slip_hazard_per_s < 0:
            raise ValueError("slip_hazard_per_s must be non-negative")


@dataclass(frozen=True)
class SurfaceQualityInput:
    """Normalized local flatness and angular deviation from approach, in radians."""

    C_flat: float
    C_tilt_rad: float

    def __post_init__(self) -> None:
        if not math.isfinite(self.C_flat) or not 0 <= self.C_flat <= 1:
            raise ValueError("C_flat must be finite and in [0, 1]")
        if not math.isfinite(self.C_tilt_rad) or not 0 <= self.C_tilt_rad <= math.pi:
            raise ValueError("C_tilt_rad must be finite and in [0, pi]")


@dataclass(frozen=True)
class AttachmentState:
    """Current attachment record; detached state has no object or constraint."""

    object_id: int | None = None
    constraint_id: int | None = None
    C_flat: float | None = None
    C_tilt_rad: float | None = None
    attachment_probability: float = 0.0
    state: str = "detached"


class SuctionGripper:
    """Own one fixed PyBullet constraint between a tool link and an object base."""

    def __init__(
        self,
        client_id: int,
        parent_body_id: int,
        parent_link_index: int,
        config: GripperConfig | None = None,
        rng: random.Random | None = None,
    ) -> None:
        self.client_id = client_id
        self.parent_body_id = parent_body_id
        self.parent_link_index = parent_link_index
        self.config = config or GripperConfig()
        self._rng = rng or random.Random()
        self.attachment = AttachmentState()

    @property
    def is_attached(self) -> bool:
        return self.attachment.state == "attached"

    @property
    def constraint_id(self) -> int | None:
        return self.attachment.constraint_id

    @staticmethod
    def attachment_probability(
        quality: SurfaceQualityInput, config: GripperConfig
    ) -> float:
        """Return the monotonic, normalized seal score for values inside hard bounds."""
        if (
            quality.C_flat <= config.min_flatness
            or quality.C_tilt_rad >= config.max_tilt_rad
        ):
            return 0.0
        flatness = (quality.C_flat - config.min_flatness) / (1 - config.min_flatness)
        alignment = 1 - quality.C_tilt_rad / config.max_tilt_rad
        return max(0.0, min(1.0, flatness * alignment))

    def _parent_world_pose(self) -> tuple[tuple[float, ...], tuple[float, ...]]:
        if self.parent_link_index < 0:
            return bullet.getBasePositionAndOrientation(
                self.parent_body_id, physicsClientId=self.client_id
            )
        state = bullet.getLinkState(
            self.parent_body_id,
            self.parent_link_index,
            computeForwardKinematics=True,
            physicsClientId=self.client_id,
        )
        return state[4], state[5]

    def try_attach(
        self,
        object_id: int,
        C_flat: float | SurfaceQualityInput,
        C_tilt_rad: float | None = None,
    ) -> bool:
        """Attach on a sampled acceptable seal, preserving the current relative pose."""
        if self.is_attached:
            return self.attachment.object_id == object_id
        try:
            quality = (
                C_flat
                if isinstance(C_flat, SurfaceQualityInput)
                else SurfaceQualityInput(C_flat, C_tilt_rad)  # type: ignore[arg-type]
            )
        except (TypeError, ValueError):
            return False
        probability = self.attachment_probability(quality, self.config)
        if probability <= 0 or self._rng.random() >= probability:
            self.attachment = AttachmentState(
                C_flat=quality.C_flat,
                C_tilt_rad=quality.C_tilt_rad,
                attachment_probability=probability,
            )
            return False
        if not bullet.isConnected(self.client_id):
            return False
        try:
            parent_position, parent_orientation = self._parent_world_pose()
            child_position, child_orientation = bullet.getBasePositionAndOrientation(
                object_id, physicsClientId=self.client_id
            )
            inverse_position, inverse_orientation = bullet.invertTransform(
                parent_position, parent_orientation
            )
            frame_position, frame_orientation = bullet.multiplyTransforms(
                inverse_position,
                inverse_orientation,
                child_position,
                child_orientation,
            )
            constraint_id = bullet.createConstraint(
                parentBodyUniqueId=self.parent_body_id,
                parentLinkIndex=self.parent_link_index,
                childBodyUniqueId=object_id,
                childLinkIndex=-1,
                jointType=bullet.JOINT_FIXED,
                jointAxis=(0, 0, 0),
                parentFramePosition=frame_position,
                childFramePosition=(0, 0, 0),
                parentFrameOrientation=frame_orientation,
                childFrameOrientation=(0, 0, 0, 1),
                physicsClientId=self.client_id,
            )
        except (bullet.error, TypeError, ValueError):
            return False
        self.attachment = AttachmentState(
            object_id=object_id,
            constraint_id=constraint_id,
            C_flat=quality.C_flat,
            C_tilt_rad=quality.C_tilt_rad,
            attachment_probability=probability,
            state="attached",
        )
        return True

    def step(self, dt: float) -> bool:
        """Sample the timestep-normalized slip hazard; return true when it slips."""
        if not self.is_attached:
            return False
        if not math.isfinite(dt) or dt <= 0:
            raise ValueError("dt must be a finite positive number")
        quality = self.attachment
        hazard = self.config.slip_hazard_per_s * (1 - quality.attachment_probability)
        slip_probability = -math.expm1(-hazard * dt)
        if self._rng.random() < slip_probability:
            self.release()
            return True
        return False

    def release(self) -> None:
        """Remove the active constraint once; detached release is idempotent."""
        constraint_id = self.attachment.constraint_id
        if constraint_id is not None and bullet.isConnected(self.client_id):
            try:
                bullet.removeConstraint(constraint_id, physicsClientId=self.client_id)
            except bullet.error:
                # A server-side teardown may already have removed all constraints.
                pass
        self.attachment = AttachmentState()
