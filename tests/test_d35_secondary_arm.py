"""
Unit tests for D35 Secondary 6-DoF Arm Evacuation & Bin Dumping
Verifies YAML config metadata, 110° tilt, lug engagement/return, counter-reset invariant,
interference zone mutual exclusion, and deterministic stall recovery.
"""

import pytest
from simulation.d35_config import load_d35_provisional_config
from simulation.secondary_arm import SecondaryArmController, SecondaryArmState

def test_d35_provisional_config_loading():
    config = load_d35_provisional_config()
    assert "bin_geometry" in config
    assert "hinge_axis" in config
    assert "payload" in config
    assert "interference_zone" in config

    # Check PROVISIONAL tags & derivations
    assert config["bin_geometry"]["status"] == "PROVISIONAL"
    assert config["bin_geometry"]["capacity_items"] == 25
    assert config["hinge_axis"]["tilt_angle_deg"] == 110.0
    assert config["payload"]["empty_mass_kg"] > 0
    assert config["payload"]["full_mass_kg_est"] > 0
    assert "aabb_min" in config["interference_zone"]

def test_secondary_arm_lifecycle_and_counter_invariant():
    controller = SecondaryArmController()
    assert controller.state == SecondaryArmState.IDLE
    assert controller.item_counter == 25  # Starting at N_max

    # Dispatch should not reset counter
    dispatched = controller.dispatch_evacuation(primary_ee_pos=(0.0, 0.0, 0.0))
    assert dispatched is True
    assert controller.state == SecondaryArmState.ENGAGING_LUG
    assert controller.item_counter == 25  # Counter NOT reset on dispatch

    # Step through cycle: ENGAGING_LUG -> TILTING_110 -> DUMPING -> RETURNING_HOME -> CONFIRMED_RESET
    controller.step_cycle() # TILTING_110
    assert controller.state == SecondaryArmState.TILTING_110
    assert controller.item_counter == 25

    controller.step_cycle() # DUMPING
    assert controller.state == SecondaryArmState.DUMPING

    controller.step_cycle() # RETURNING_HOME
    assert controller.state == SecondaryArmState.RETURNING_HOME

    controller.step_cycle() # CONFIRMED_RESET
    assert controller.state == SecondaryArmState.CONFIRMED_RESET
    assert controller.item_counter == 0  # Counter reset strictly on CONFIRMED_RESET

    # Step back to IDLE
    controller.step_cycle()
    assert controller.state == SecondaryArmState.IDLE

def test_dual_arm_interference_zone():
    controller = SecondaryArmController()
    
    # Primary arm safely outside interference zone
    safe_pos = (0.0, 0.0, 1.0)
    assert controller.check_interference_zone(safe_pos) is False
    assert controller.dispatch_evacuation(safe_pos) is True

    # Reset controller state
    controller.state = SecondaryArmState.IDLE

    # Primary arm inside mutual exclusion interference zone
    hazard_pos = (0.5, 0.0, 0.2)
    assert controller.check_interference_zone(hazard_pos) is True
    assert controller.dispatch_evacuation(hazard_pos) is False
    assert controller.state == SecondaryArmState.ABORTED

def test_stall_and_deterministic_recovery():
    controller = SecondaryArmController()
    controller.dispatch_evacuation((0.0, 0.0, 1.0))
    assert controller.state == SecondaryArmState.ENGAGING_LUG

    # Simulate stall mid-cycle
    controller.step_cycle(primary_ee_pos=(0.0, 0.0, 1.0), simulate_stall=True)
    assert controller.state == SecondaryArmState.STALLED
    assert controller.item_counter == 25  # Counter NOT reset on stall/failure

    # Execute recovery back to safe fixture
    recovered = controller.recover_from_stall()
    assert recovered is True
    assert controller.state == SecondaryArmState.IDLE
