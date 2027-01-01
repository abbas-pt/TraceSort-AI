"""
Tests for Task D47 Sim-to-Real Transfer Calibration & Configuration.
"""

import pytest
from simulation.sim_to_real_calibration import (
    load_calibration_config,
    validate_calibration_config,
)

def test_d47_load_calibration_yaml():
    """Verify that calibration YAML loads successfully and contains required keys."""
    cfg = load_calibration_config()
    assert cfg["task"] == "D47"
    assert "friction_bounds" in cfg
    assert "vacuum_model" in cfg
    assert "open_item_3" in cfg
    assert "perception_latency" in cfg

def test_d47_friction_bounds_validity():
    """Verify static vs kinetic friction bounds (mu_k < mu_s)."""
    cfg = load_calibration_config()
    fb = cfg["friction_bounds"]
    assert fb["mu_s"] == 0.50
    assert fb["mu_k"] == 0.35
    assert fb["mu_k"] < fb["mu_s"]

def test_d47_open_item_3_parameters():
    """Verify Open Item #3 calibration ranges and weights."""
    cfg = load_calibration_config()
    oi3 = cfg["open_item_3"]
    assert 90.0 <= oi3["rgb_d_height_percentile_calibrated"] <= 95.0
    assert len(oi3["weights_w1_w6"]) == 6
    assert all(w >= 0.0 for w in oi3["weights_w1_w6"])

def test_d47_vacuum_and_latency_sanity():
    """Verify vacuum switch thresholds and perception latency bounds."""
    cfg = load_calibration_config()
    vm = cfg["vacuum_model"]
    assert vm["switch_threshold_kpa"] > 0.0
    
    pl = cfg["perception_latency"]
    assert pl["unquantized_cpu_latency_ms_max"] > pl["target_latency_ms"]

def test_d47_validation_logic():
    """Verify validation function passes valid config and catches invalid ones."""
    cfg = load_calibration_config()
    assert validate_calibration_config(cfg) is True

    # Test invalid friction
    bad_cfg = load_calibration_config()
    bad_cfg["friction_bounds"]["mu_k"] = 0.60
    with pytest.raises(ValueError):
        validate_calibration_config(bad_cfg)
