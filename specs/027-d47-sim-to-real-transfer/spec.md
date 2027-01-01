# Specification: Task D47 - Sim-to-Real Transfer Calibration & Report

**Status**: In Progress — Spec Kit creation (`specs/027-d47-sim-to-real-transfer/`), calibration config, helper, test, and transfer report.

## 1. User Scenario & Requirements
- **Sim-to-Real Transfer Calibration (Gate 10)**: Consolidate physical transfer bounds and Open Item #3 parameters:
  * Physical vacuum switch & seal-loss model bounds.
  * Conveyor belt friction bounds (`mu_s = 0.5`, `mu_k = 0.35`, tolerance range).
  * Open Item #3 empirical calibration parameters: RGB-D height percentile (`90th–95th`), edge-distance threshold relative to suction pad diameter `D`, and composite grasp scoring weights `w1..w6`.
  * Honest documentation of unquantized CPU two-stage perception latency (`~370.82–443.34 ms`) vs. `<= 50 ms` target and mitigation.
- **Protected Files**: Do NOT modify protected files (`DEFAULT_WEIGHTS`, `simulation/inference_obb.py`, `simulation/taxonomy.py`, `simulation/paths.py`, `simulation/robot_daemon.py`, or Week 7–9 / D46 reports).
