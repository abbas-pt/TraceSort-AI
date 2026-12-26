# Feature Specification: Headless Simulation Batch API & Runner (D39)

## 1. Overview & Objectives
Implements the headless simulation batch API and runner for Gate 8 (`tracesort_ai_abbas_coding_agent_roadmap_v3_4.md` §8, D39).
Responsibilities:
- Provide a deterministic headless batch runner API accepting batch configurations (batch ID, list of scenarios, step counts, random seeds).
- Execute each scenario cleanly in isolated headless PyBullet (`p.DIRECT`) sessions with guaranteed client cleanup.
- Aggregate per-run and batch-level summary metrics (success/failure counts, seeded runs, cycle duration stats via D37, E-stop stats via D38) into a JSON-serializable schema for Reza's D39 Batch Evaluator.
- Isolate per-run failures so a single scenario failure does not crash the entire batch.

## 2. Requirements & Constraints
- **Execution**: Isolated headless PyBullet (`p.DIRECT`) sessions.
- **Determinism**: Seeded scenarios produce reproducible results.
- **Fault Isolation**: Single run errors are caught and logged without aborting the batch.
- **Output Schema**: JSON-serializable batch summary metrics ready for Reza's D39 Batch Evaluator.
- **Budget**: $0.00.

## 3. Success Criteria
- Batch runner executes multi-run scenarios successfully in `p.DIRECT`.
- Per-run failures are isolated gracefully.
- Aggregated batch metrics are fully JSON-serializable and correct.
- All unit tests in `tests/test_d39_headless_batch_api.py` pass.
