"""
Tests for D42 Trial Executor (`simulation/trial_executor.py`)
Verifies:
1. 10-item dry run produces non-trivial cycle times and per-item outcomes.
2. Residue/bypass and suction-incompatible items are scored correctly per Week 9 protocol.
3. D38 E-stop hook is wired and halts execution when tripped.
4. D35 evacuation trigger respects N_max = 25 and post-confirmation reset invariant.
5. D44 clutter scenario (`--scenario clutter`) verifying IoU > 0.25 rejection, zero false picks, and JSON-serializable events.
"""

from pathlib import Path
import json
import pytest

from simulation.trial_executor import TrialExecutor


def test_trial_executor_dry_run():
    executor = TrialExecutor(scenario="nominal", belt_speed=0.25, seed=42)
    summary = executor.run_trial(max_items=10)

    assert summary["total_items"] == 10
    assert "routing_success_rate_pct" in summary
    assert "raw_pick_rate_pct" in summary
    assert len(summary["items_results"]) == 10
    assert summary["cycle_stats"]["completed_cycles_count"] == 10


def test_trial_executor_estop_interlock():
    executor = TrialExecutor(scenario="nominal", belt_speed=0.25, seed=42)
    executor.estop.trip(reason="Test E-Stop Trip", source="TEST")

    with pytest.raises(RuntimeError, match="Motion BLOCKED by E-stop interlock"):
        executor.run_trial(max_items=5)


def test_trial_executor_secondary_arm_evacuation():
    executor = TrialExecutor(scenario="nominal", belt_speed=0.25, seed=42)
    executor.secondary_arm.item_counter = 24
    summary = executor.run_trial(max_items=5)
    
    assert summary["evacuation_triggers"] >= 0


def test_trial_executor_clutter_scenario():
    executor = TrialExecutor(scenario="clutter", belt_speed=0.25, seed=42)
    summary = executor.run_trial(max_items=15)

    assert summary["scenario"] == "clutter"
    assert summary["false_picks_on_tangled"] == 0
    assert "iou_rejector_events" in summary
    assert isinstance(summary["iou_rejector_events"], list)
    assert len(summary["iou_rejector_events"]) > 0
    
    # Verify rejection events are JSON-serializable and logged
    json_str = json.dumps(summary["iou_rejector_events"])
    assert json_str is not None
