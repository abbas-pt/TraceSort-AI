# Feature Specification: Operational Cycle Metric & OEE Calculator API (D37)

## 1. Overview & Objectives
Implements the operational cycle metric tracker and summary statistics API for Gate 8 (`tracesort_ai_abbas_coding_agent_roadmap_v3_4.md` §8, D37).
Responsibilities:
- Track pick/place cycle durations using monotonic timestamps.
- Classify successful vs. aborted/rejected cycles.
- Expose comprehensive summary statistics (count, mean, median/p50, p95, min, max, std, throughput items/min, and availability/cycle-time ratios) for Reza's OEE Calculator.
- Provide clean JSON-serializable export and reset support.
- Guard edge cases (empty buffer, single sample, negative durations, unmatched start/end events).

## 2. Requirements & Constraints
- **Timing**: Monotonic timestamps for cycle duration accuracy.
- **Metrics**: Count, mean, median (p50), p95, min, max, std deviation, throughput (items/min), success/abort counts.
- **Export**: JSON-serializable dictionary output (`to_dict()`, `get_stats()`).
- **Resilience**: Graceful handling of empty/single-sample states, invalid durations, and unmatched events.
- **Budget**: $0.00.

## 3. Success Criteria
- Cycle durations computed accurately.
- Summary statistics (p50, p95, throughput, std) calculated correctly without external math libraries.
- Edge cases handled robustly.
- All unit tests in `tests/test_d37_operational_cycle_metric.py` pass.
