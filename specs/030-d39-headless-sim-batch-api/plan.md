# Implementation Plan: Headless Simulation Batch API & Runner (D39)

## 1. Technical Context
- **Language**: Python 3.10+
- **Physics**: PyBullet (`p.DIRECT`)
- **Integration**: Reza's D39 Batch Evaluator via JSON batch report schema.

## 2. Proposed Changes
- **`simulation/batch_runner.py`**:
  - Implement `SimBatchRunner` class to execute batch configurations.
  - Manage isolated `p.DIRECT` sessions per scenario run with guaranteed cleanup (`p.disconnect()`).
  - Integrate D37 `OperationalCycleTracker` and D38 `EstopInterlockController` per run.
  - Aggregate batch metrics into JSON-serializable output.
- **`tests/test_d39_headless_batch_api.py`**:
  - Test batch execution, determinism, fault isolation, cleanup, and JSON schema.
- **`simulation/reports/d39_headless_batch_api_report.md`**:
  - Evidence report documenting batch runner API contract, JSON schema, and test results.

## 3. Verification Plan
- Run `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest tests/test_d39_headless_batch_api.py -q`.
