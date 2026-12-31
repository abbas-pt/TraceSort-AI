"""
Headless Simulation Batch API & Runner (D39)
WARNING: batch_runner.py is currently a smoke runner (steps empty PyBullet sessions)
and MUST NOT be used to generate D42–D45 pick-success percentages.
Executes deterministic batches of headless PyBullet scenarios and aggregates metrics for Reza's D39 Batch Evaluator.
"""

import json
import time
import random
from typing import Any, Dict, List, Optional
import pybullet as p

from simulation.cycle_metrics import OperationalCycleTracker
from simulation.estop_interlock import EstopInterlockController


class SimBatchRunner:
    """
    Runs deterministic batches of simulation scenarios in isolated headless PyBullet (p.DIRECT)
    sessions and aggregates execution metrics for Reza's Batch Evaluator API.
    """

    def __init__(self, batch_id: str, scenarios: List[Dict[str, Any]]) -> None:
        self.batch_id = batch_id
        self.scenarios = scenarios
        self._results: List[Dict[str, Any]] = []
        self._summary: Dict[str, Any] = {}

    def run_batch(self) -> Dict[str, Any]:
        self._results = []
        start_time = time.time()

        succeeded_count = 0
        failed_count = 0

        for idx, scn in enumerate(self.scenarios):
            scenario_id = scn.get(f"scenario_id_{idx}", scn.get("scenario_id", f"run_{idx}"))
            seed = scn.get("seed", 42)
            steps = scn.get("steps", 50)

            run_record = {
                "scenario_id": scenario_id,
                "seed": seed,
                "status": "SUCCESS",
                "error_message": None,
                "cycles_completed": 0,
                "duration_seconds": 0.0,
            }

            run_start = time.time()
            client_id = -1

            try:
                if not isinstance(steps, int) or steps < 0:
                    raise ValueError(f"Invalid step count: {steps}")

                # 1. Initialize isolated headless PyBullet session
                client_id = p.connect(p.DIRECT)
                p.setGravity(0, 0, -9.81)

                # Set random seed for determinism
                random.seed(seed)

                # 2. Initialize domain controllers
                tracker = OperationalCycleTracker()
                estop = EstopInterlockController()

                # 3. Execute scenario steps
                for step in range(steps):
                    if not estop.is_tripped:
                        # Simulate cycle progress
                        cycle_name = f"{scenario_id}_cycle_{step}"
                        tracker.start_cycle(cycle_name)
                        p.stepSimulation()
                        tracker.complete_cycle(cycle_name)

                stats = tracker.get_stats()
                run_record["cycles_completed"] = stats["completed_cycles_count"]
                run_record["duration_seconds"] = round(time.time() - run_start, 4)
                succeeded_count += 1

            except Exception as e:
                run_record["status"] = "FAILED"
                run_record["error_message"] = str(e)
                run_record["duration_seconds"] = round(time.time() - run_start, 4)
                failed_count += 1

            finally:
                if client_id >= 0 and p.isConnected(client_id):
                    try:
                        p.disconnect(client_id)
                    except p.error:
                        pass

            self._results.append(run_record)

        total_wall_time = round(time.time() - start_time, 4)

        self._summary = {
            "schema_version": "3.1",
            "batch_id": self.batch_id,
            "total_scenarios": len(self.scenarios),
            "succeeded_count": succeeded_count,
            "failed_count": failed_count,
            "batch_success_rate_percent": round((succeeded_count / len(self.scenarios) * 100.0) if self.scenarios else 0.0, 2),
            "wall_duration_seconds": total_wall_time,
            "scenario_results": self._results,
        }

        return self._summary

    def to_dict(self) -> Dict[str, Any]:
        if not self._summary:
            return self.run_batch()
        return self._summary

    def serialize(self) -> str:
        return json.dumps(self.to_dict(), separators=(",", ":"), allow_nan=False)
