# D37 Operational Cycle Metric & OEE Calculator API Report

- **Task ID**: D37
- **Week**: Week 8 (Gate 8)
- **Track**: Track A (Full 4-Spec-Kit Lifecycle)
- **Status**: PASSED

## 1. Deliverables Summary
1. **Spec-Kit**: Created `specs/028-d37-operational-cycle-metric/` (`spec.md`, `plan.md`, `tasks.md`).
2. **Implementation**: Implemented `OperationalCycleTracker` in `simulation/cycle_metrics.py`.
3. **Tests**: Implemented comprehensive test suite in `tests/test_d37_operational_cycle_metric.py`.
4. **Report**: Generated this evidence report in `simulation/reports/d37_operational_cycle_metric_report.md`.

## 2. Technical Architecture & OEE Calculator Schema
- **Metric Tracking**: Records monotonic start timestamps for pick/place cycles, computes accurate execution durations on completion, and tracks aborts/rejections.
- **Statistical Aggregations**: Computes sample count, mean duration, median (p50), 95th percentile (p95), min, max, standard deviation, throughput (items/minute), and success rate percentage.
- **JSON API Payload (v3.1 for Reza's OEE Calculator)**:
  ```json
  {
    "schema_version": "3.1",
    "total_cycles_started": 10,
    "completed_cycles_count": 10,
    "aborted_cycles_count": 0,
    "rejected_items_count": 0,
    "success_rate_percent": 100.0,
    "mean_duration_seconds": 2.15,
    "median_duration_seconds": 2.1,
    "p95_duration_seconds": 3.4,
    "min_duration_seconds": 1.5,
    "max_duration_seconds": 3.8,
    "std_duration_seconds": 0.45,
    "throughput_items_per_min": 28.5,
    "active_uncompleted_count": 0
  }
  ```

## 3. Edge-Case Guards
- **Empty / Single Sample**: Returns zeroes for empty buffers and `std = 0.0`, `median = value` for single samples.
- **Negative Durations**: Clamped to `0.0` or ignored.
- **Unmatched Events**: Gracefully returns `None` for unknown cycle completions.

## 4. Verification & Test Results
- Ran `python -m pytest tests/test_d37_operational_cycle_metric.py -q`.
- **Verdict**: **PASS** (all tests passed successfully).
