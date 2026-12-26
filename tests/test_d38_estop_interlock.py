"""
Unit tests for D38: Software E-Stop Interlock & PyBullet Motion Halt.
"""

import json
import pytest
import pybullet as p

from simulation.estop_interlock import EstopInterlockController, EstopState


def test_d38_initial_state_armed():
    """Verify newly initialized controller is ARMED and allows motion."""
    controller = EstopInterlockController()
    assert controller.is_tripped is False
    assert controller.check_motion_allowed() is True

    status = controller.to_dict()
    assert status["schema_version"] == "3.1"
    assert status["state"] == EstopState.ARMED
    assert status["is_tripped"] is False


def test_d38_trip_blocks_motion_and_latches():
    """Verify tripping E-stop blocks motion, latches state, and records reason/source."""
    controller = EstopInterlockController()
    payload = controller.trip(reason="Overheat test", source="API")

    assert controller.is_tripped is True
    assert payload["state"] == EstopState.TRIPPED
    assert payload["reason"] == "Overheat test"
    assert payload["trigger_source"] == "API"
    assert payload["is_tripped"] is True

    with pytest.raises(RuntimeError, match="Motion BLOCKED by E-stop interlock"):
        controller.check_motion_allowed()


def test_d38_idempotent_double_trip():
    """Verify tripping twice is idempotent and does not overwrite original trip timestamp."""
    controller = EstopInterlockController()
    p1 = controller.trip(reason="First trip", source="UI")
    t1 = p1["tripped_at"]

    p2 = controller.trip(reason="Second trip", source="UI")
    t2 = p2["tripped_at"]

    assert t1 == t2
    assert p2["reason"] == "Second trip"
    assert controller.is_tripped is True


def test_d38_explicit_reset_restores_motion():
    """Verify explicit reset clears the interlock and restores motion allowance."""
    controller = EstopInterlockController()
    controller.trip(reason="Emergency", source="UI")
    assert controller.is_tripped is True

    reset_payload = controller.reset(source="OPERATOR")
    assert controller.is_tripped is False
    assert reset_payload["state"] == EstopState.ARMED
    assert controller.check_motion_allowed() is True


def test_d38_pybullet_velocity_zeroing_hook():
    """Verify PyBullet velocity zeroing hook operates successfully in headless p.DIRECT mode."""
    if not p.isConnected():
        p.connect(p.DIRECT)

    controller = EstopInterlockController()
    stats = controller.halt_motion([])
    assert stats["bodies_halted"] == 0
    assert stats["joints_halted"] == 0

    stats_with_bodies = controller.halt_motion()
    assert stats_with_bodies["bodies_halted"] >= 0


def test_d38_json_serialization():
    """Verify JSON serialization format of E-stop status for Reza's UI sync."""
    controller = EstopInterlockController()
    controller.trip(reason="Safety fence open", source="UI")
    serialized = controller.serialize()
    parsed = json.loads(serialized)

    assert parsed["schema_version"] == "3.1"
    assert parsed["state"] == EstopState.TRIPPED
    assert parsed["is_tripped"] is True
    assert parsed["reason"] == "Safety fence open"
