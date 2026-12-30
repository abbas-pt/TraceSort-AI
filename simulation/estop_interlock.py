"""
Software E-Stop Interlock & PyBullet Motion Halt (D38)
Maintains latched E-stop state machine and PyBullet velocity-zeroing hook.
"""

import json
import time
from typing import Any, Dict, List, Optional
import pybullet as p


class EstopState:
    ARMED = "ARMED"
    TRIPPED = "TRIPPED"
    RESET_PENDING = "RESET_PENDING"


class EstopInterlockController:
    """
    Manages safety E-stop interlock state machine and immediate PyBullet motion halts.
    """

    def __init__(self) -> None:
        self.reset(source="INITIALIZATION")

    def reset(self, source: str = "OPERATOR") -> Dict[str, Any]:
        """Explicitly clear / reset the E-stop from TRIPPED back to ARMED."""
        self._state = EstopState.ARMED
        self._latched = False
        self._reason: Optional[str] = None
        self._trigger_source: Optional[str] = None
        self._tripped_at: Optional[float] = None
        self._reset_at = time.time()
        self._reset_source = source
        self._halted_bodies_count = 0
        self._halted_joints_count = 0
        return self.to_dict()

    def trip(self, reason: str = "Manual UI E-Stop Triggered", source: str = "UI") -> Dict[str, Any]:
        """
        Trip the E-stop interlock immediately: latch state, block motion, and zero PyBullet velocities.
        Idempotent if already tripped.
        """
        already_tripped = self._latched
        self._state = EstopState.TRIPPED
        self._latched = True
        self._reason = reason
        self._trigger_source = source
        if not already_tripped:
            self._tripped_at = time.time()

        # Execute PyBullet velocity zeroing hook
        halt_stats = self.halt_motion()
        self._halted_bodies_count = halt_stats["bodies_halted"]
        self._halted_joints_count = halt_stats["joints_halted"]

        return self.to_dict()

    @property
    def is_tripped(self) -> bool:
        return self._latched

    def check_motion_allowed(self) -> bool:
        """Raise RuntimeError if E-stop is tripped, blocking motion commands."""
        if self._latched:
            raise RuntimeError(f"Motion BLOCKED by E-stop interlock (State: {self._state}, Reason: {self._reason})")
        return True

    def halt_motion(self, body_ids: Optional[List[int]] = None) -> Dict[str, int]:
        """
        PyBullet velocity zeroing hook: zeroes linear/angular base velocities and
        disables/zeroes motor controls across active physics bodies.
        """
        bodies_halted = 0
        joints_halted = 0

        if not p.isConnected():
            return {"bodies_halted": 0, "joints_halted": 0}

        targets = body_ids if body_ids is not None else list(range(p.getNumBodies()))

        for b_id in targets:
            try:
                # 1. Zero base velocity
                p.resetBaseVelocity(b_id, linearVelocity=[0, 0, 0], angularVelocity=[0, 0, 0])
                bodies_halted += 1

                # 2. Zero joint velocities & motor forces
                num_joints = p.getNumJoints(b_id)
                for j in range(num_joints):
                    p.setJointMotorControl2(
                        b_id,
                        j,
                        controlMode=p.VELOCITY_CONTROL,
                        targetVelocity=0.0,
                        force=1000.0,  # apply max holding force to halt instantly
                    )
                    joints_halted += 1
            except p.error:
                continue

        return {"bodies_halted": bodies_halted, "joints_halted": joints_halted}

    def to_dict(self) -> Dict[str, Any]:
        """Return JSON-serializable state payload ready to sync with Reza's D38 UI E-stop."""
        return {
            "schema_version": "3.1",
            "state": self._state,
            "is_tripped": self._latched,
            "reason": self._reason,
            "trigger_source": self._trigger_source,
            "tripped_at": self._tripped_at,
            "halted_bodies_count": self._halted_bodies_count,
            "halted_joints_count": self._halted_joints_count,
        }

    def serialize(self) -> str:
        return json.dumps(self.to_dict(), separators=(",", ":"), allow_nan=False)
