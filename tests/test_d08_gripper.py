"""D08 suction-gripper behavior in isolated PyBullet DIRECT clients."""

from __future__ import annotations

import inspect
import math
import random
from dataclasses import fields

import pybullet as bullet
import pytest

from simulation.sim_gripper import (
    AttachmentState,
    GripperConfig,
    SurfaceQualityInput,
    SuctionGripper,
)
from simulation.config import SimulationConfig
from simulation.world import create_workcell


@pytest.fixture
def physics_client():
    client_id = bullet.connect(bullet.DIRECT)
    assert client_id >= 0
    bullet.setGravity(0, 0, -9.81, physicsClientId=client_id)
    bullet.setTimeStep(1 / 240, physicsClientId=client_id)
    yield client_id
    if bullet.isConnected(client_id):
        bullet.disconnect(physicsClientId=client_id)


def test_gripper_config_validates_simulation_parameters():
    assert GripperConfig().min_flatness == pytest.approx(0.60)
    assert GripperConfig().max_tilt_rad == pytest.approx(0.5236)
    assert GripperConfig().slip_hazard_per_s == pytest.approx(0.20)
    for values in (
        {"min_flatness": -0.1},
        {"min_flatness": 1.0},
        {"max_tilt_rad": 0.0},
        {"slip_hazard_per_s": -1.0},
    ):
        with pytest.raises(ValueError):
            GripperConfig(**values)


@pytest.mark.parametrize(
    ("flatness", "tilt"),
    [(math.nan, 0.0), (0.5, math.inf), (-0.1, 0.0), (0.8, math.pi + 0.01)],
)
def test_surface_quality_input_rejects_invalid_values(flatness, tilt):
    with pytest.raises(ValueError):
        SurfaceQualityInput(flatness, tilt)


def test_attachment_state_defaults_to_detached():
    state = AttachmentState()
    assert state.state == "detached"
    assert state.object_id is None
    assert state.constraint_id is None
    assert state.attachment_probability == 0.0


def _create_tool_and_item(client_id):
    tool = bullet.createMultiBody(
        baseMass=0,
        basePosition=(0, 0, 0),
        physicsClientId=client_id,
    )
    shape = bullet.createCollisionShape(bullet.GEOM_BOX, halfExtents=(0.03, 0.03, 0.03), physicsClientId=client_id)
    item = bullet.createMultiBody(
        baseMass=0.2,
        baseCollisionShapeIndex=shape,
        basePosition=(0.20, 0, 0),
        baseOrientation=bullet.getQuaternionFromEuler((0, 0, math.pi / 2)),
        physicsClientId=client_id,
    )
    return tool, item


def test_good_surface_attaches_with_constraint_and_preserves_relative_pose(physics_client):
    tool, item = _create_tool_and_item(physics_client)
    gripper = SuctionGripper(physics_client, tool, -1, rng=random.Random(1))

    assert gripper.try_attach(item, 1.0, 0.0)
    assert gripper.attachment.state == "attached"
    assert gripper.attachment.object_id == item
    assert isinstance(gripper.constraint_id, int)
    assert bullet.getNumConstraints(physicsClientId=physics_client) == 1

    tool_rotation = bullet.getQuaternionFromEuler((0, 0, math.pi / 2))
    bullet.resetBasePositionAndOrientation(tool, (1, 0, 0), tool_rotation, physicsClientId=physics_client)
    for _ in range(120):
        bullet.stepSimulation(physicsClientId=physics_client)
    item_position, _ = bullet.getBasePositionAndOrientation(item, physicsClientId=physics_client)
    assert item_position[0] == pytest.approx(1.0, abs=0.04)
    assert item_position[1] == pytest.approx(0.20, abs=0.04)
    item_orientation = bullet.getBasePositionAndOrientation(item, physicsClientId=physics_client)[1]
    assert bullet.getEulerFromQuaternion(item_orientation)[2] == pytest.approx(math.pi, abs=0.05)


def test_workcell_factory_keeps_existing_call_shape():
    parameters = inspect.signature(create_workcell).parameters
    assert list(parameters) == ["config", "gui", "enable_pick"]
    assert parameters["gui"].default is True
    assert parameters["enable_pick"].default is True
    workcell = create_workcell(SimulationConfig(), gui=False, enable_pick=True)
    try:
        assert workcell.enable_pick
        assert workcell.arm is not None
    finally:
        workcell.close()


@pytest.mark.parametrize(
    ("flatness", "tilt"),
    [(0.60, 0.0), (0.59, 0.0), (0.9, 0.5236), (0.9, 0.6)],
)
def test_hard_surface_quality_bounds_deny_attachment(physics_client, flatness, tilt):
    tool, item = _create_tool_and_item(physics_client)
    gripper = SuctionGripper(physics_client, tool, -1, rng=random.Random(4))
    assert not gripper.try_attach(item, flatness, tilt)
    assert not gripper.is_attached
    assert gripper.constraint_id is None
    assert bullet.getNumConstraints(physicsClientId=physics_client) == 0


def test_worse_flatness_or_tilt_lowers_attachment_reliability():
    config = GripperConfig()
    probabilities = [
        SuctionGripper.attachment_probability(SurfaceQualityInput(flatness, tilt), config)
        for flatness, tilt in ((0.95, 0.05), (0.8, 0.05), (0.95, 0.25))
    ]
    assert probabilities[0] > probabilities[1]
    assert probabilities[0] > probabilities[2]


def test_seeded_marginal_seal_slips_and_removes_constraint(physics_client):
    config = GripperConfig(slip_hazard_per_s=100.0)
    results = []
    for x in (0.2, 0.5):
        tool = bullet.createMultiBody(baseMass=0, basePosition=(x - 0.2, 0, 0), physicsClientId=physics_client)
        shape = bullet.createCollisionShape(bullet.GEOM_SPHERE, radius=0.02, physicsClientId=physics_client)
        item = bullet.createMultiBody(baseMass=0.1, baseCollisionShapeIndex=shape, basePosition=(x, 0, 0), physicsClientId=physics_client)
        gripper = SuctionGripper(physics_client, tool, -1, config, random.Random(1))
        attached = gripper.try_attach(item, 0.8, 0.1)
        slipped = gripper.step(0.1) if attached else False
        results.append((attached, slipped, gripper.is_attached))
    assert results == [(True, True, False), (True, True, False)]
    assert bullet.getNumConstraints(physicsClientId=physics_client) == 0


def test_workcell_does_not_lift_after_gripper_denial(monkeypatch):
    workcell = create_workcell(SimulationConfig(), gui=False, enable_pick=True)
    try:
        workcell.pick_state = "descend"
        workcell.target_positions = (-0.25, 0.0, 0.185)
        monkeypatch.setattr(workcell, "_command_end_effector", lambda _target: None)
        monkeypatch.setattr(workcell, "_end_effector_position", lambda: workcell.target_positions)
        assert workcell.gripper is not None
        monkeypatch.setattr(workcell.gripper, "try_attach", lambda *_args, **_kwargs: False)
        workcell._advance_pick_cycle()
        assert workcell.pick_state == "return_home"
        assert workcell.attachment_id is None
    finally:
        workcell.close()


def test_gripper_config_has_no_fluid_pressure_or_leak_parameters():
    names = {field.name.lower() for field in fields(GripperConfig)}
    assert names == {"min_flatness", "max_tilt_rad", "slip_hazard_per_s"}
    assert not any(token in name for name in names for token in ("fluid", "pressure", "leak", "kpa", "vacuum"))


def test_release_removes_constraint_and_object_resumes_free_motion(physics_client):
    tool, item = _create_tool_and_item(physics_client)
    gripper = SuctionGripper(physics_client, tool, -1, rng=random.Random(2))
    assert gripper.try_attach(item, 1.0, 0.0)
    before, _ = bullet.getBasePositionAndOrientation(item, physicsClientId=physics_client)

    gripper.release()
    gripper.release()  # releasing twice is safe
    assert not gripper.is_attached
    assert bullet.getNumConstraints(physicsClientId=physics_client) == 0
    for _ in range(30):
        bullet.stepSimulation(physicsClientId=physics_client)
    after, _ = bullet.getBasePositionAndOrientation(item, physicsClientId=physics_client)
    assert after[2] < before[2]


def test_workcell_close_releases_an_active_attachment():
    workcell = create_workcell(SimulationConfig(), gui=False, enable_pick=True)
    assert workcell.gripper is not None
    client_id = workcell.client_id
    assert workcell.gripper.try_attach(workcell.item_id, 1.0, 0.0)
    assert workcell.gripper.is_attached

    workcell.close()

    assert not workcell.gripper.is_attached
    assert not bullet.isConnected(client_id)


def test_workcell_transfer_releases_before_settling_in_bin(monkeypatch):
    workcell = create_workcell(SimulationConfig(), gui=False, enable_pick=True)
    try:
        assert workcell.gripper is not None
        assert workcell.gripper.try_attach(workcell.item_id, 1.0, 0.0)
        workcell.pick_state = "transfer"
        workcell.target_positions = (1.105, -0.3675, 0.55)
        monkeypatch.setattr(workcell, "_command_end_effector", lambda _target: None)
        monkeypatch.setattr(workcell, "_end_effector_position", lambda: workcell.target_positions)

        workcell._advance_pick_cycle()

        assert workcell.pick_state == "settle_in_bin"
        assert not workcell.gripper.is_attached
        assert bullet.getNumConstraints(physicsClientId=workcell.client_id) == 0
    finally:
        workcell.close()


def test_workcell_slip_takes_safe_return_path_without_bin_success(monkeypatch):
    workcell = create_workcell(SimulationConfig(), gui=False, enable_pick=True)
    try:
        assert workcell.gripper is not None
        workcell.gripper.config = GripperConfig(slip_hazard_per_s=1_000_000.0)
        workcell.gripper._rng = random.Random(1)
        assert workcell.gripper.try_attach(workcell.item_id, 0.8, 0.1)
        workcell.pick_state = "transfer"
        workcell.target_positions = (1.105, -0.3675, 0.55)
        home_commands = []
        monkeypatch.setattr(workcell.arm, "current_joint_positions", lambda: (1, 1, 1, 1, 1, 1))
        monkeypatch.setattr(workcell.arm, "command_joint_positions", lambda positions: home_commands.append(positions))

        workcell.step()

        assert workcell.pick_state == "return_home"
        assert not workcell.gripper.is_attached
        assert workcell.attachment_id is None
        assert home_commands == [workcell.arm.home_positions]
    finally:
        workcell.close()

