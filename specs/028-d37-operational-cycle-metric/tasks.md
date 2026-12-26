# Tasks: Operational Cycle Metric & OEE Calculator API (D37)

- [ ] T001 Create `simulation/cycle_metrics.py` with `OperationalCycleTracker`, duration math, p50/p95/std calculations, throughput, status tracking, and JSON export.
- [ ] T002 Create `tests/test_d37_operational_cycle_metric.py` covering stats calculation, edge cases (empty, single sample, negative), percentile logic, aborted/rejected cycles, and OEE JSON payload schema.
- [ ] T003 Create `simulation/reports/d37_operational_cycle_metric_report.md` documenting implementation details, schema, and verification verdict.
- [ ] T004 Run pytest and verify all tests pass successfully.
