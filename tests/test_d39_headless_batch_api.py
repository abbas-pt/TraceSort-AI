"""
Unit tests for D39: Headless Simulation Batch API & Runner.
"""

import json
import pytest

from simulation.batch_runner import SimBatchRunner


def test_d39_batch_execution_success():
    """Verify successful execution of a multi-scenario batch in headless PyBullet."""
    scenarios = [
        {"scenario_id": "scn_1", "seed": 42, "steps": 10},
        {"scenario_id": "scn_2", "seed": 123, "steps": 15},
    ]
    runner = SimBatchRunner(batch_id="batch_test_01", scenarios=scenarios)
    summary = runner.run_batch()

    assert summary["schema_version"] == "3.1"
    assert summary["batch_id"] == "batch_test_01"
    assert summary["total_scenarios"] == 2
    assert summary["succeeded_count"] == 2
    assert summary["failed_count"] == 0
    assert summary["batch_success_rate_percent"] == 100.0
    assert len(summary["scenario_results"]) == 2
    assert summary["scenario_results"][0]["status"] == "SUCCESS"


def test_d39_fault_isolation():
    """Verify that a failing scenario is isolated and does not abort the batch."""
    # Force a scenario with invalid step count or trigger an error
    scenarios = [
        {"scenario_id": "scn_good", "seed": 42, "steps": 5},
        {"scenario_id": "scn_bad", "seed": 42, "steps": -99},  # invalid steps
    ]
    runner = SimBatchRunner(batch_id="batch_fault_test", scenarios=scenarios)
    summary = runner.run_batch()

    assert summary["total_scenarios"] == 2
    assert summary["succeeded_count"] == 1
    assert summary["failed_count"] == 1
    assert summary["scenario_results"][0]["status"] == "SUCCESS"
    assert summary["scenario_results"][1]["status"] == "FAILED"
    assert summary["scenario_results"][1]["error_message"] is not None


def test_d39_empty_batch_guard():
    """Verify graceful handling of an empty scenario list."""
    runner = SimBatchRunner(batch_id="batch_empty", scenarios=[])
    summary = runner.run_batch()

    assert summary["total_scenarios"] == 0
    assert summary["succeeded_count"] == 0
    assert summary["batch_success_rate_percent"] == 0.0
    assert summary["scenario_results"] == []


def test_d39_json_serialization():
    """Verify JSON serialization of batch report for Reza's D39 Batch Evaluator."""
    scenarios = [{"scenario_id": "scn_1", "seed": 42, "steps": 5}]
    runner = SimBatchRunner(batch_id="batch_json", scenarios=scenarios)
    serialized = runner.serialize()
    parsed = json.loads(serialized)

    assert parsed["schema_version"] == "3.1"
    assert parsed["batch_id"] == "batch_json"
    assert parsed["total_scenarios"] == 1
    assert "wall_duration_seconds" in parsed
    assert "scenario_results" in parsed
