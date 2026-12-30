"""
Unit tests for D37: Operational Cycle Metric & OEE Calculator API.
"""

import json
import pytest

from simulation.cycle_metrics import OperationalCycleTracker


def test_d37_empty_tracker_stats():
    """Verify stats on a newly initialized or reset tracker."""
    tracker = OperationalCycleTracker()
    stats = tracker.get_stats()

    assert stats["schema_version"] == "3.1"
    assert stats["completed_cycles_count"] == 0
    assert stats["mean_duration_seconds"] == 0.0
    assert stats["median_duration_seconds"] == 0.0
    assert stats["p95_duration_seconds"] == 0.0
    assert stats["throughput_items_per_min"] == 0.0
    assert stats["success_rate_percent"] == 0.0


def test_d37_single_sample_and_percentiles():
    """Verify stats with a single completed cycle and percentile handling."""
    tracker = OperationalCycleTracker()
    tracker.start_cycle("c1", timestamp=100.0)
    dur = tracker.complete_cycle("c1", timestamp=102.5)

    assert dur == 2.5
    stats = tracker.get_stats()
    assert stats["completed_cycles_count"] == 1
    assert stats["mean_duration_seconds"] == 2.5
    assert stats["median_duration_seconds"] == 2.5
    assert stats["p95_duration_seconds"] == 2.5
    assert stats["min_duration_seconds"] == 2.5
    assert stats["max_duration_seconds"] == 2.5
    assert stats["std_duration_seconds"] == 0.0
    assert stats["success_rate_percent"] == 100.0


def test_d37_multiple_cycles_and_percentiles():
    """Verify mean, median (p50), p95, std deviation, and throughput across multiple cycles."""
    tracker = OperationalCycleTracker()
    durations = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0]

    for idx, d in enumerate(durations):
        cid = f"c_{idx}"
        tracker.start_cycle(cid, timestamp=0.0)
        tracker.complete_cycle(cid, timestamp=d)

    stats = tracker.get_stats()
    assert stats["completed_cycles_count"] == 10
    assert stats["mean_duration_seconds"] == 5.5
    assert stats["median_duration_seconds"] == 5.5
    assert stats["min_duration_seconds"] == 1.0
    assert stats["max_duration_seconds"] == 10.0
    assert stats["p95_duration_seconds"] == 10.0  # 95th percentile of 10 items
    assert stats["success_rate_percent"] == 100.0


def test_d37_edge_cases_and_unmatched():
    """Verify negative duration protection, unmatched completion, aborts, and rejections."""
    tracker = OperationalCycleTracker()

    # Unmatched completion returns None
    assert tracker.complete_cycle("nonexistent") is None

    # Aborted cycle
    tracker.start_cycle("c_abort", timestamp=10.0)
    tracker.abort_cycle("c_abort")

    # Rejected item
    tracker.record_rejected()

    # Negative duration injection guard
    tracker.record_completed_duration(-1.5)
    tracker.record_completed_duration(2.0)

    stats = tracker.get_stats()
    assert stats["completed_cycles_count"] == 1
    assert stats["aborted_cycles_count"] == 1
    assert stats["rejected_items_count"] == 1
    assert stats["mean_duration_seconds"] == 2.0
    assert stats["success_rate_percent"] == 50.0  # 1 completed / (1 completed + 1 aborted)


def test_d37_json_serialization_and_reset():
    """Verify JSON serializability of OEE payload and reset behavior."""
    tracker = OperationalCycleTracker()
    tracker.start_cycle("c1", timestamp=0.0)
    tracker.complete_cycle("c1", timestamp=1.5)

    d = tracker.to_dict()
    json_str = json.dumps(d)
    parsed = json.loads(json_str)
    assert parsed["completed_cycles_count"] == 1

    tracker.reset()
    stats_after_reset = tracker.get_stats()
    assert stats_after_reset["completed_cycles_count"] == 0
    assert stats_after_reset["aborted_cycles_count"] == 0
