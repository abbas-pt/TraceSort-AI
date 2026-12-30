from pathlib import Path

import pytest

from simulation.config import SimulationConfig


ROOT = Path(__file__).resolve().parents[1]


def test_simulation_config_matches_d01_core_constants() -> None:
    config = SimulationConfig()

    assert config.belt_length == pytest.approx(1.8)
    assert config.belt_width == pytest.approx(0.5)
    assert config.belt_speed == pytest.approx(0.25)
    assert config.belt_static_friction == pytest.approx(0.5)
    assert config.belt_kinetic_friction == pytest.approx(0.35)
    assert config.time_step == pytest.approx(1 / 240)
    assert config.bin_count == 4


@pytest.mark.parametrize("speed", [0.1, 0.5])
def test_simulation_config_accepts_roadmap_speed_limits(speed: float) -> None:
    assert SimulationConfig(belt_speed=speed).belt_speed == speed


@pytest.mark.parametrize("speed", [0.099, 0.501])
def test_simulation_config_rejects_speed_outside_roadmap_range(speed: float) -> None:
    with pytest.raises(ValueError, match="between 0.1 and 0.5"):
        SimulationConfig(belt_speed=speed)


def test_readiness_audit_records_all_roadmap_core_constants() -> None:
    report = (ROOT / "simulation/reports/d01_d05_readiness.md").read_text(
        encoding="utf-8"
    )
    required_values = (
        "d1 = 0.089",
        "a2 = 0.425",
        "a3 = 0.392",
        "d4 = 0.109",
        "d5 = 0.095",
        "d6 = 0.082",
        "R = 0.85 m",
        "N_max = 25",
        "110 deg",
        "< 1.0 mm",
        "<= 2.0 mm",
        "<= 50 ms",
        "<= 1 ms",
        "<= 100 ms",
        ">= 80%",
        ">= 82%",
    )
    for value in required_values:
        assert value in report


def test_readiness_audit_does_not_claim_external_split_report() -> None:
    report = (ROOT / "simulation/reports/d01_d05_readiness.md").read_text(
        encoding="utf-8"
    )
    assert "Reza's D01 SHA-256 leakage report is not present" in report
    assert "not certified" in report
