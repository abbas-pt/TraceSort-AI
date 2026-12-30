# Implementation Plan: Operational Cycle Metric & OEE Calculator API (D37)

## 1. Technical Context
- **Language**: Python 3.10+
- **Modules**: `math`, `time`, `statistics`, `json`
- **Output**: JSON-serializable statistics dictionary for Reza's OEE Calculator.

## 2. Proposed Changes
- **`simulation/cycle_metrics.py`**:
  - Implement `OperationalCycleTracker` class to record cycle start, complete, abort, and reject events.
  - Calculate duration stats: count, mean, median (p50), p95, min, max, std, throughput, success rate.
  - Implement export (`to_dict()`, `get_stats()`) and `reset()`.
- **`tests/test_d37_operational_cycle_metric.py`**:
  - Test duration calculations, empty/single sample edge cases, percentile calculations (p50, p95), throughput, aborted/rejected cycles, and JSON serialization.
- **`simulation/reports/d37_operational_cycle_metric_report.md`**:
  - Evidence report documenting metric definitions, JSON API schema, edge-case guards, and test results.

## 3. Verification Plan
- Run `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest tests/test_d37_operational_cycle_metric.py -q`.
