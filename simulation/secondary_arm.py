"""
D35 Secondary 6-DoF Arm Evacuation & Bin Dumping Controller
Implements the state machine, interference zone mutual exclusion, 110° tilt sequence,
and the strict counter-reset invariant (reset ONLY on CONFIRMED_RESET).
"""

import time
import logging
from typing import Dict, Any, Optional
from simulation.d35_config import load_d35_provisional_config

logger = logging.getLogger("SecondaryArmController")

class SecondaryArmState:
    IDLE = "IDLE"
    ENGAGING_LUG = "ENGAGING_LUG"
    TILTING_110 = "TILTING_110"
    DUMPING = "DUMPING"
    RETURNING_HOME = "RETURNING_HOME"
    CONFIRMED_RESET = "CONFIRMED_RESET"
    STALLED = "STALLED"
    ABORTED = "ABORTED"

class SecondaryArmController:
    def __init__(self, config: Optional[Dict[str, Any]] = None):
        self.config = config or load_d35_provisional_config()
        self.n_dof = 6
        self.dof = 6
        self.state = SecondaryArmState.IDLE
        self.item_counter = 25  # Starting at N_max or accumulated count
        self.max_capacity = self.config.get("bin_geometry", {}).get("capacity_items", 25)
        self.tilt_angle = self.config.get("hinge_axis", {}).get("tilt_angle_deg", 110.0)
        self.interference_zone = self.config.get("interference_zone", {})
        self.primary_arm_in_zone = False

    def check_interference_zone(self, primary_ee_pos: tuple) -> bool:
        """
        Checks if primary arm end-effector position is inside the mutual-exclusion zone.
        Returns True if violation (primary in zone), False if clear.
        """
        aabb_min = self.interference_zone.get("aabb_min", [0.2, -0.4, 0.0])
        aabb_max = self.interference_zone.get("aabb_max", [1.2, 0.4, 0.8])
        
        in_zone = (
            aabb_min[0] <= primary_ee_pos[0] <= aabb_max[0] and
            aabb_min[1] <= primary_ee_pos[1] <= aabb_max[1] and
            aabb_min[2] <= primary_ee_pos[2] <= aabb_max[2]
        )
        self.primary_arm_in_zone = in_zone
        return in_zone

    def dispatch_evacuation(self, primary_ee_pos: tuple = (0.0, 0.0, 0.0)) -> bool:
        """
        Dispatches bin evacuation cycle if interference zone is clear.
        Note: Dispatch NEVER resets the item counter!
        """
        if self.check_interference_zone(primary_ee_pos):
            logger.warning("Interference zone violation! Primary arm is inside mutual exclusion zone. Aborting dispatch.")
            self.state = SecondaryArmState.ABORTED
            return False

        if self.state == SecondaryArmState.IDLE:
            self.state = SecondaryArmState.ENGAGING_LUG
            logger.info("Secondary arm dispatched: engaging bin lifting lugs.")
            return True
        return False

    def step_cycle(self, primary_ee_pos: tuple = (0.0, 0.0, 0.0), simulate_stall: bool = False) -> str:
        """
        Advances the bin evacuation state machine step by step.
        States: ENGAGING_LUG -> TILTING_110 -> DUMPING -> RETURNING_HOME -> CONFIRMED_RESET
        """
        # Always verify interference zone during cycle
        if self.check_interference_zone(primary_ee_pos):
            logger.error("Collision hazard! Primary arm entered interference zone during cycle. Triggering abort.")
            self.state = SecondaryArmState.ABORTED
            return self.state

        if simulate_stall:
            self.state = SecondaryArmState.STALLED
            logger.warning("Secondary arm stalled mid-cycle! Transitioning to STALLED state.")
            return self.state

        if self.state == SecondaryArmState.ENGAGING_LUG:
            self.state = SecondaryArmState.TILTING_110
            logger.info("Lugs engaged. Tilting bin to %.1f degrees.", self.tilt_angle)
        elif self.state == SecondaryArmState.TILTING_110:
            self.state = SecondaryArmState.DUMPING
            logger.info("Bin tilted to 110°. Discharging contents into chute.")
        elif self.state == SecondaryArmState.DUMPING:
            self.state = SecondaryArmState.RETURNING_HOME
            logger.info("Contents discharged. Returning bin to seated fixture.")
        elif self.state == SecondaryArmState.RETURNING_HOME:
            self.state = SecondaryArmState.CONFIRMED_RESET
            logger.info("Bin returned to seated fixture. Cycle confirmed successful.")
            # Enforce counter-reset invariant strictly here
            self.item_counter = 0
        elif self.state in [SecondaryArmState.CONFIRMED_RESET, SecondaryArmState.ABORTED, SecondaryArmState.STALLED]:
            # Ready to reset or idle
            if self.state == SecondaryArmState.CONFIRMED_RESET:
                self.state = SecondaryArmState.IDLE
        return self.state

    def recover_from_stall(self) -> bool:
        """Deterministic recovery from STALLED or ABORTED state back to safe fixture (IDLE)."""
        if self.state in [SecondaryArmState.STALLED, SecondaryArmState.ABORTED]:
            logger.info("Executing deterministic recovery: returning secondary arm to safe fixture.")
            self.state = SecondaryArmState.IDLE
            return True
        return False
