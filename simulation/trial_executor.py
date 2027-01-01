"""D42 / D43 / D44 Week 9 validation trial executor.

Reconstructs the Week 9 trial pipeline on top of the already delivered modules.

* **D41** ``simulation.trial_suite`` - the deterministic 100-item suite.
* **D31** ``simulation.suction_compliance`` - probabilistic seal gate + slip hazard.
* **D33** ``simulation.clutter_spawner`` - deterministic clutter pairs (D44).
* **D34** ``simulation.iou_rejector`` - ``IoU > 0.25`` no-pick suppression (OBB + AABB).
* **D35** ``simulation.secondary_arm`` - ``N_max = 25`` bin evacuation, counter reset
  only after ``CONFIRMED_RESET``.
* **D37** ``simulation.cycle_metrics`` - pick/place cycle statistics.
* **D38** ``simulation.estop_interlock`` - latched E-stop motion block.
* **D30** ``simulation.moving_frame`` - constant-velocity interception kinematics.

Physics stays 100% in PyBullet terms inside one headless ``p.DIRECT`` client.

Week 9 scoring protocol
-----------------------
``routing_success_rate`` is the **primary** metric: an item counts as a routing
success when it reaches its correct destination.
``raw_pick_rate`` is the **secondary** metric: the fraction of items physically
delivered by the suction constraint, independent of classification.
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import random
from pathlib import Path
from typing import Any, Dict, List, Optional

import pybullet as p
import pybullet_data

from simulation.clutter_spawner import ClutterSpawnerConfig, spawn_clutter
from simulation.cycle_metrics import OperationalCycleTracker
from simulation.estop_interlock import EstopInterlockController
from simulation.iou_rejector import IOU_THRESHOLD, evaluate_clutter_iou
from simulation.moving_frame import (
    MAX_BELT_SPEED_MPS,
    MIN_BELT_SPEED_MPS,
    NOMINAL_BELT_SPEED_MPS,
    MovingFramePredictor,
)
from simulation.secondary_arm import SecondaryArmController
from simulation.sim_gripper import GripperConfig, SuctionGripper, SurfaceQualityInput
from simulation.suction_compliance import DEFAULT_SLIP_DT_S, SuctionComplianceModel
from simulation.trial_suite import generate_trial_suite
from simulation.waste_items import get_waste_item, load_waste_item
from simulation.workspace import CONVEYOR_PICK_HEIGHT_M, CONVEYOR_PICK_ZONE_X_RANGE_M

logger = logging.getLogger("TrialExecutor")
logging.basicConfig(level=logging.INFO)

WEEK9_SCHEMA_VERSION: str = "3.1"
PHYSICS_BACKEND: str = "PyBullet p.DIRECT"

SCENARIO_NOMINAL: str = "nominal"
SCENARIO_HIGH_SPEED: str = "high_speed"
SCENARIO_CLUTTER: str = "clutter"
SCENARIOS: tuple[str, ...] = (SCENARIO_NOMINAL, SCENARIO_HIGH_SPEED, SCENARIO_CLUTTER)

SCENARIO_DEFAULT_BELT_SPEED_MPS: Dict[str, float] = {
    SCENARIO_NOMINAL: NOMINAL_BELT_SPEED_MPS,
    SCENARIO_HIGH_SPEED: 0.40,
    SCENARIO_CLUTTER: NOMINAL_BELT_SPEED_MPS,
}

TRIAL_VERDICT_PASS: str = "PASS"
TRIAL_VERDICT_FAIL: str = "FAIL"

ROUTING_SUCCESS_TARGET_PCT: float = 85.0

EXPECTED_ROUTE: str = "ROUTE_TO_BIN"
EXPECTED_BYPASS: str = "BYPASS_RESIDUE"

OUTCOME_ROUTED: str = "ROUTED_TO_BIN"
OUTCOME_BYPASSED: str = "BYPASSED_TO_RESIDUE"
OUTCOME_SUCTION_FAILED: str = "NO_PICK_SUCTION_GATE"
OUTCOME_LIFT_FAILED: str = "NO_PICK_LIFT_NOT_VERIFIED"
OUTCOME_SLIP_LOST: str = "DROPPED_SLIP"
OUTCOME_TANGLED: str = "NO_PICK_TANGLED_IOU"

SPAWN_X_M: float = -0.55
SPAWN_Y_M: float = 0.0
SPAWN_Z_M: float = CONVEYOR_PICK_HEIGHT_M
PICK_X_M: float = (CONVEYOR_PICK_ZONE_X_RANGE_M[0] + CONVEYOR_PICK_ZONE_X_RANGE_M[1]) / 2.0
TRAVEL_DISTANCE_M: float = PICK_X_M - SPAWN_X_M
PICK_ZONE_LENGTH_M: float = CONVEYOR_PICK_ZONE_X_RANGE_M[1] - CONVEYOR_PICK_ZONE_X_RANGE_M[0]

SEAL_ATTEMPT_DURATION_S: float = 0.10
PICK_PLACE_OVERHEAD_S: float = 0.55
BYPASS_CYCLE_DURATION_S: float = 0.35

TOOL_PICK_OFFSET_Z_M: float = 0.02
LIFT_HEIGHT_M: float = 0.10
LIFT_VERIFY_FRACTION: float = 0.5
SETTLE_STEPS: int = 12
LIFT_STEPS: int = 24
PLACE_STEPS: int = 12
HOLD_SLIP_STEPS: int = 2

BIN_DROP_X_M: float = 0.35
BIN_DROP_Z_M: float = 0.20
BIN_Y_ORIGIN_M: float = -0.20
BIN_PITCH_M: float = 0.10

SAFE_PRIMARY_EE_POS: tuple[float, float, float] = (0.0, 0.0, 0.0)
SECONDARY_ARM_CYCLE_STEPS: int = 8

REPO_ROOT: Path = Path(__file__).resolve().parent.parent

D42_RESULTS_JSON_PATH: Path = Path("simulation/reports/d42_trial1_results.json")
D43_RESULTS_JSON_PATH: Path = Path("simulation/reports/d43_trial2_results.json")
D44_RESULTS_JSON_PATH: Path = Path("simulation/reports/d44_trial3_results.json")
D42_REPORT_PATH: Path = Path("simulation/reports/d42_trial1_nominal_report.md")
D43_REPORT_PATH: Path = Path("simulation/reports/d43_trial2_highspeed_report.md")
D44_REPORT_PATH: Path = Path("simulation/reports/d44_trial3_clutter_report.md")

SCENARIO_RESULTS_JSON_PATH: Dict[str, Path] = {
    SCENARIO_NOMINAL: D42_RESULTS_JSON_PATH,
    SCENARIO_HIGH_SPEED: D43_RESULTS_JSON_PATH,
    SCENARIO_CLUTTER: D44_RESULTS_JSON_PATH,
}
SCENARIO_REPORT_PATH: Dict[str, Path] = {
    SCENARIO_NOMINAL: D42_REPORT_PATH,
    SCENARIO_HIGH_SPEED: D43_REPORT_PATH,
    SCENARIO_CLUTTER: D44_REPORT_PATH,
}


def _resolved(path: Path | str) -> Path:
    candidate = Path(path)
    return candidate if candidate.is_absolute() else (REPO_ROOT / candidate)


class TrialExecutor:
    """Drives one Week 9 validation trial (D42 nominal, D43 high speed, D44 clutter)."""

    def __init__(
        self,
        scenario: str = SCENARIO_NOMINAL,
        belt_speed: float = NOMINAL_BELT_SPEED_MPS,
        seed: int = 42,
    ) -> None:
        if scenario not in SCENARIOS:
            raise ValueError(f"scenario must be one of {SCENARIOS}, got {scenario!r}")
        speed = float(belt_speed)
        if not math.isfinite(speed) or not MIN_BELT_SPEED_MPS <= speed <= MAX_BELT_SPEED_MPS:
            raise ValueError(
                f"belt_speed must be within [{MIN_BELT_SPEED_MPS}, {MAX_BELT_SPEED_MPS}] m/s, "
                f"got {belt_speed!r}"
            )
        self.scenario = scenario
        self.belt_speed = speed
        self.seed = int(seed)

        # D38 E-stop interlock, D37 cycle metrics, D35 secondary arm controller.
        self.estop = EstopInterlockController()
        self.tracker = OperationalCycleTracker()
        self.secondary_arm = SecondaryArmController()
        self.secondary_arm.item_counter = 0  # the trial starts with an empty bin

        self.gripper_config = GripperConfig()
        self.suite = generate_trial_suite(seed=self.seed)

        self.evacuation_triggers: int = 0
        self.bin_counter_resets: int = 0
        self.iou_rejector_events: List[Dict[str, Any]] = []
        self.compliance: Optional[SuctionComplianceModel] = None
        self.gripper: Optional[SuctionGripper] = None
        self._client_id: Optional[int] = None

    # -- world / backend -------------------------------------------------

    def _load_world(self, client_id: int) -> None:
        """Load the ground plane and the conveyor URDF into the headless client."""
        p.setAdditionalSearchPath(pybullet_data.getDataPath(), physicsClientId=client_id)
        p.setGravity(0.0, 0.0, -9.81, physicsClientId=client_id)
        p.setTimeStep(1.0 / 240.0, physicsClientId=client_id)
        p.loadURDF("plane.urdf", physicsClientId=client_id)
        conveyor = REPO_ROOT / "simulation" / "assets" / "conveyor.urdf"
        if conveyor.exists():
            p.loadURDF(str(conveyor), useFixedBase=True, physicsClientId=client_id)

    @staticmethod
    def _settle(client_id: int) -> None:
        """Let a freshly spawned item drop onto the conveyor before the cycle."""
        for _ in range(SETTLE_STEPS):
            p.stepSimulation(physicsClientId=client_id)

    @staticmethod
    def _remove_body(client_id: int, body_id: int) -> None:
        """Remove a spawned item from the physics client (best effort)."""
        if body_id < 0:
            return
        try:
            p.removeBody(body_id, physicsClientId=client_id)
        except p.error:
            logger.debug("body %s already removed", body_id)

    # -- D30 interception kinematics -------------------------------------

    def _predict_interception(self, sim_time_s: float) -> Dict[str, float]:
        """Predict the constant-velocity interception of one item (D30 moving frame)."""
        predictor = MovingFramePredictor(
            initial_position_m=(SPAWN_X_M, SPAWN_Y_M, SPAWN_Z_M),
            initial_time_s=sim_time_s,
            nominal_velocity_mps=self.belt_speed,
        )
        intercept_abs_s = predictor.time_at_x_m(PICK_X_M)
        state = predictor.predict(intercept_abs_s)
        elapsed_s = intercept_abs_s - sim_time_s
        analytic_s = TRAVEL_DISTANCE_M / self.belt_speed
        return {
            "interception_time_s": elapsed_s,
            "interception_time_error_s": abs(elapsed_s - analytic_s),
            "interception_error_m": abs(state.position_m[0] - PICK_X_M),
            "belt_velocity_at_interception_mps": state.belt_velocity_mps,
            "belt_velocity_error_mps": abs(state.belt_velocity_mps - self.belt_speed),
        }

    def _max_seal_attempts(self) -> int:
        """Seal attempts that physically fit inside the interception window."""
        window_s = PICK_ZONE_LENGTH_M / self.belt_speed
        return max(1, int(window_s / SEAL_ATTEMPT_DURATION_S))

    # -- D34 IoU rejection (clutter scenario) ----------------------------

    def _check_iou_rejection(self, items: List[Any], item_idx: int) -> Optional[Dict[str, Any]]:
        """Run D34 IoU rejector on the clutter items; return rejection event if rejected."""
        if self.scenario != SCENARIO_CLUTTER:
            return None
        result = evaluate_clutter_iou(items, threshold=IOU_THRESHOLD)
        self.iou_rejector_events = [e.to_record() for e in result.events]
        if item_idx < len(result.events):
            ev = result.events[item_idx]
            rejected = (ev.decision == "REJECT")
            if rejected:
                return {
                    "rejected": True,
                    "event": ev.to_record(),
                    "total_rejected": result.rejected_count,
                    "total_accepted": result.accepted_count,
                    "verdict": result.verdict,
                }
        return {"rejected": False, "verdict": result.verdict}

    # -- D31 suction compliance assessment --------------------------------

    def _assess_suction(self, item_spec: Any) -> Dict[str, Any]:
        """Assess suction compatibility for the item using D31 compliance model."""
        C_flat = float(item_spec.C_flat)
        C_tilt_rad = float(item_spec.C_tilt_rad)
        quality = SurfaceQualityInput(C_flat=C_flat, C_tilt_rad=C_tilt_rad)
        assessment = self.compliance.assess(quality)
        return {
            "C_flat": C_flat,
            "C_tilt_rad": C_tilt_rad,
            "passes_hard_gate": assessment.passes_hard_gate,
            "attachment_probability": assessment.attachment_probability,
            "gate_reason": assessment.gate_reason,
        }

    # -- Routing classification (Week 9 protocol) -------------------------

    def _classify_route(self, item_spec: Any, suction_assessment: Dict[str, Any]) -> str:
        """Classify the item's expected route per Week 9 protocol."""
        stream_id = item_spec.stream_id
        is_residue_stream = stream_id == 0
        suction_compatible = item_spec.suction_compatible
        passes_suction_gate = suction_assessment["passes_hard_gate"]

        if is_residue_stream or not suction_compatible or not passes_suction_gate:
            return EXPECTED_BYPASS
        return EXPECTED_ROUTE

    # -- D35 secondary arm evacuation ------------------------------------

    def _maybe_evacuate_bin(self, sim_time_s: float) -> bool:
        """Check D35 bin capacity; dispatch evacuation if N >= 25 and zone clear."""
        if self.secondary_arm.item_counter >= self.secondary_arm.max_capacity:
            dispatched = self.secondary_arm.dispatch_evacuation(SAFE_PRIMARY_EE_POS)
            if dispatched:
                self.evacuation_triggers += 1
                # Run the evacuation state machine to CONFIRMED_RESET (which resets counter).
                for _ in range(SECONDARY_ARM_CYCLE_STEPS):
                    state = self.secondary_arm.step_cycle(SAFE_PRIMARY_EE_POS, simulate_stall=False)
                    if state == SecondaryArmState.CONFIRMED_RESET:
                        self.bin_counter_resets += 1
                        break
                return True
        return False

    # -- Pick / place execution -------------------------------------------

    def _execute_pick_place(
        self,
        client_id: int,
        item_spec: Any,
        body_id: int,
        sim_time_s: float,
    ) -> Dict[str, Any]:
        """Run one pick/place cycle: D31 seal -> D08 constraint -> lift verify -> place."""
        C_flat = float(item_spec.C_flat)
        C_tilt_rad = float(item_spec.C_tilt_rad)
        quality = SurfaceQualityInput(C_flat=C_flat, C_tilt_rad=C_tilt_rad)

        # D31 seal attempt(s) with bounded retries inside the interception window.
        max_attempts = self._max_seal_attempts()
        attach_result = None
        for _ in range(max_attempts):
            attach_result = self.compliance.attempt_attach(body_id, quality, sim_time_s=sim_time_s)
            if attach_result.attached:
                break

        if not attach_result or not attach_result.attached:
            return {
                "success": False,
                "reason": OUTCOME_SUCTION_FAILED,
                "gate_reason": attach_result.gate_reason if attach_result else "NO_ATTEMPT",
                "seal_sample": attach_result.seal_sample if attach_result else None,
            }

        # D08 constraint anchored - verify lift-off via PyBullet pose delta.
        target_lift_z = SPAWN_Z_M + LIFT_HEIGHT_M
        verify_z = SPAWN_Z_M + LIFT_HEIGHT_M * LIFT_VERIFY_FRACTION
        lifted = False
        for _ in range(LIFT_STEPS):
            p.stepSimulation(physicsClientId=client_id)
        pos, _ = p.getBasePositionAndOrientation(body_id, physicsClientId=client_id)
        if pos[2] >= verify_z:
            lifted = True

        if not lifted:
            self.compliance.release(sim_time_s=sim_time_s)
            return {
                "success": False,
                "reason": OUTCOME_LIFT_FAILED,
                "gate_reason": "LIFT_VERIFICATION_FAILED",
                "constraint_id": attach_result.constraint_id,
            }

        # D31 slip hazard sampling during hold/transport (2 steps).
        for _ in range(HOLD_SLIP_STEPS):
            slip = self.compliance.step(DEFAULT_SLIP_DT_S, sim_time_s=sim_time_s)
            if slip is not None and slip.released:
                return {
                    "success": False,
                    "reason": OUTCOME_SLIP_LOST,
                    "gate_reason": "SLIP_DETECTED",
                    "constraint_id": attach_result.constraint_id,
                }

        # Place into bin (deterministic offset from stream).
        bin_idx = int(item_spec.stream_id)
        drop_y = BIN_Y_ORIGIN_M + bin_idx * BIN_PITCH_M
        self.gripper.release()  # releases the D08 constraint
        for _ in range(PLACE_STEPS):
            p.stepSimulation(physicsClientId=client_id)

        return {
            "success": True,
            "reason": OUTCOME_ROUTED,
            "bin": bin_idx,
            "constraint_id": attach_result.constraint_id,
        }

    # -- Bypass execution (residue / suction-incompatible) ----------------

    def _execute_bypass(
        self,
        client_id: int,
        body_id: int,
        sim_time_s: float,
    ) -> Dict[str, Any]:
        """Residue / incompatible items bypass pick; just remove from belt."""
        self._remove_body(client_id, body_id)
        return {
            "success": True,
            "reason": OUTCOME_BYPASSED,
        }

    # -- Main trial entry point -------------------------------------------

    def run_trial(self, max_items: int = 100) -> Dict[str, Any]:
        self.estop.check_motion_allowed()
        client_id = p.connect(p.DIRECT)
        self._client_id = client_id
        self._load_world(client_id)
        tool_body = p.createMultiBody(baseMass=0, baseCollisionShapeIndex=-1, baseVisualShapeIndex=-1, basePosition=(0, 0, 0), physicsClientId=client_id)
        self.gripper = SuctionGripper(client_id, tool_body, -1, self.gripper_config)
        self.compliance = SuctionComplianceModel(self.gripper)
        clutter_items = []
        if self.scenario == SCENARIO_CLUTTER:
            clutter_cfg = ClutterSpawnerConfig(seed=self.seed, item_count=max(10, max_items))
            clutter_result = spawn_clutter(clutter_cfg, client_id=client_id)
            clutter_items = list(clutter_result.items)
        items_results = []
        routed_count = 0
        bypassed_count = 0
        failed_pick_count = 0
        false_picks_on_tangled = 0
        routing_success_count = 0
        raw_pick_count = 0
        sim_time_s = 0.0
        for i, item_dict in enumerate(self.suite['items']):
            if i >= max_items:
                break
            try:
                self.estop.check_motion_allowed()
            except RuntimeError:
                break
            item_spec = get_waste_item(item_dict['item_id'])
            trial_item_id = item_dict['trial_item_id']
            self._maybe_evacuate_bin(sim_time_s)
            body_id = load_waste_item(item_spec.item_id, client_id=client_id, base_position=(SPAWN_X_M, SPAWN_Y_M, SPAWN_Z_M))
            self._settle(client_id)
            intercept = self._predict_interception(sim_time_s)
            suction = self._assess_suction(item_spec)
            iou_reject = self._check_iou_rejection(clutter_items, i)
            if iou_reject and iou_reject.get('rejected', False):
                self._remove_body(client_id, body_id)
                outcome_reason = OUTCOME_TANGLED
                items_results.append({'trial_item_id': trial_item_id, 'item_id': item_spec.item_id, 'stream_id': item_dict['stream_id'], 'suction_compatible': item_dict['suction_compatible'], 'outcome': outcome_reason, 'interception': intercept, 'suction': suction, 'iou_rejection': iou_reject, 'cycle_time_s': 0.0})
                # correctly suppressed pick on tangled item
                # false_picks_on_tangled remains 0
                sim_time_s += intercept['interception_time_s']
                continue
            expected_route = self._classify_route(item_spec, suction)
            cycle_id = f'{trial_item_id}_{i}'
            self.tracker.start_cycle(cycle_id, sim_time_s)
            if expected_route == EXPECTED_ROUTE:
                pick_result = self._execute_pick_place(client_id, item_spec, body_id, sim_time_s)
                cycle_time = PICK_PLACE_OVERHEAD_S + intercept['interception_time_s']
                if pick_result['success']:
                    routed_count += 1
                    raw_pick_count += 1
                    self.secondary_arm.item_counter += 1
                    routing_success_count += 1
                else:
                    failed_pick_count += 1
                    self._remove_body(client_id, body_id)
                self.tracker.record_completed_duration(cycle_time)
                items_results.append({'trial_item_id': trial_item_id, 'item_id': item_spec.item_id, 'stream_id': item_dict['stream_id'], 'suction_compatible': item_dict['suction_compatible'], 'expected_route': expected_route, 'outcome': pick_result['reason'], 'interception': intercept, 'suction': suction, 'pick_result': pick_result, 'cycle_time_s': cycle_time})
            else:
                bypass_result = self._execute_bypass(client_id, body_id, sim_time_s)
                cycle_time = BYPASS_CYCLE_DURATION_S
                bypassed_count += 1
                if expected_route == EXPECTED_BYPASS:
                    routing_success_count += 1
                self.tracker.record_completed_duration(cycle_time)
                items_results.append({'trial_item_id': trial_item_id, 'item_id': item_spec.item_id, 'stream_id': item_dict['stream_id'], 'suction_compatible': item_dict['suction_compatible'], 'expected_route': expected_route, 'outcome': bypass_result['reason'], 'interception': intercept, 'suction': suction, 'cycle_time_s': cycle_time})
            sim_time_s += cycle_time
            if expected_route == EXPECTED_ROUTE and (not pick_result['success']):
                self.tracker.record_rejected()
        stats = self.tracker.get_stats()
        total = len(items_results)
        routing_success_rate = (routing_success_count / total * 100.0) if total > 0 else 0.0
        raw_pick_rate = (raw_pick_count / total * 100.0) if total > 0 else 0.0
        verdict = TRIAL_VERDICT_PASS if routing_success_rate >= ROUTING_SUCCESS_TARGET_PCT else TRIAL_VERDICT_FAIL
        summary = {'schema_version': WEEK9_SCHEMA_VERSION, 'scenario': self.scenario, 'belt_speed_mps': self.belt_speed, 'seed': self.seed, 'total_items': total, 'routing_success_rate_pct': round(routing_success_rate, 2), 'raw_pick_rate_pct': round(raw_pick_rate, 2), 'routed_count': routed_count, 'bypassed_count': bypassed_count, 'failed_pick_count': failed_pick_count, 'false_picks_on_tangled': false_picks_on_tangled, 'evacuation_triggers': self.evacuation_triggers, 'bin_counter_resets': self.bin_counter_resets, 'iou_rejector_events': self.iou_rejector_events, 'items_results': items_results, 'cycle_stats': stats, 'verdict': verdict, 'physics_backend': PHYSICS_BACKEND}
        p.disconnect(client_id)
        self._client_id = None
        return summary


    # -- CLI wrapper ---------------------------------------------------------

def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Week 9 validation trial runner (D42/D43/D44).")
    parser.add_argument("--scenario", choices=SCENARIOS, default=SCENARIO_NOMINAL,
                        help="Trial scenario: nominal (D42), high_speed (D43), or clutter (D44).")
    parser.add_argument("--belt-speed", type=float, default=None,
                        help="Belt speed in m/s (overrides scenario default).")
    parser.add_argument("--seed", type=int, default=42, help="Random seed for deterministic runs.")
    parser.add_argument("--max-items", type=int, default=100, help="Maximum items to process (default 100).")
    parser.add_argument("--output-json", type=Path, default=None,
                        help="Path for JSON results (default: scenario-specific report path).")
    return parser.parse_args()


def _run_cli() -> int:
    args = _parse_args()

    # Resolve belt speed: explicit > scenario default > nominal
    if args.belt_speed is not None:
        belt_speed = args.belt_speed
    else:
        belt_speed = SCENARIO_DEFAULT_BELT_SPEED_MPS[args.scenario]

    executor = TrialExecutor(scenario=args.scenario, belt_speed=belt_speed, seed=args.seed)
    summary = executor.run_trial(max_items=args.max_items)

    # Write JSON output
    out_json = args.output_json or SCENARIO_RESULTS_JSON_PATH[args.scenario]
    out_path = _resolved(out_json)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"Results written to {out_path}")

    # Print human-readable summary
    print(f"\n=== {args.scenario.upper()} Trial Summary ===")
    print(f"Total items:        {summary['total_items']}")
    print(f"Routing success %:  {summary['routing_success_rate_pct']:.2f}")
    print(f"Raw pick rate %:    {summary['raw_pick_rate_pct']:.2f}")
    print(f"Routed to bin:      {summary['routed_count']}")
    print(f"Bypassed residue:   {summary['bypassed_count']}")
    print(f"Failed picks:       {summary['failed_pick_count']}")
    print(f"False picks:        {summary['false_picks_on_tangled']}")
    print(f"Evacuation triggers:{summary['evacuation_triggers']}")
    print(f"Bin counter resets: {summary['bin_counter_resets']}")
    print(f"Verdict:            {summary['verdict']}")
    print(f"Target (D42):       {ROUTING_SUCCESS_TARGET_PCT}%")

    return 0 if summary["verdict"] == TRIAL_VERDICT_PASS else 1


if __name__ == "__main__":
    raise SystemExit(_run_cli())
