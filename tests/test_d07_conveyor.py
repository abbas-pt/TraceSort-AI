from pathlib import Path
import xml.etree.ElementTree as ET

import pybullet as bullet
import pytest

from simulation.config import SimulationConfig
from simulation.world import create_workcell


ROOT = Path(__file__).resolve().parents[1]
CONVEYOR_URDF = ROOT / "simulation/assets/conveyor.urdf"


def test_conveyor_has_explicit_static_inertial_block() -> None:
    root = ET.parse(CONVEYOR_URDF).getroot()
    inertial = root.find("./link/inertial")
    assert inertial is not None
    assert float(inertial.find("mass").attrib["value"]) == 0.0
    inertia = inertial.find("inertia").attrib
    assert all(float(inertia[key]) == 0.0 for key in ("ixx", "ixy", "ixz", "iyy", "iyz", "izz"))


@pytest.mark.parametrize("belt_speed", [0.1, 0.25, 0.5])
def test_active_belt_transports_item_within_two_percent(belt_speed: float) -> None:
    config = SimulationConfig(belt_speed=belt_speed)
    workcell = create_workcell(config, gui=False, enable_pick=False)
    try:
        for _ in range(3 * 240):
            workcell.step()
        velocity, _ = bullet.getBaseVelocity(
            workcell.item_id, physicsClientId=workcell.client_id
        )
        assert velocity[0] == pytest.approx(belt_speed, rel=0.02)
    finally:
        workcell.close()
