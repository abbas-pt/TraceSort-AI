# Tasks: Task D47 - Sim-to-Real Transfer Calibration & Report

**Input**: Design documents from `/specs/027-d47-sim-to-real-transfer/`

- [x] T001 Create `specs/027-d47-sim-to-real-transfer/spec.md`, `plan.md`, `tasks.md`.
- [x] T002 Create `configs/d47_sim_to_real_calibration.yaml` with vacuum switch, friction, Open Item #3 parameters, and perception latency documentation.
- [x] T003 Create `simulation/sim_to_real_calibration.py` helper to load and validate calibration config.
- [x] T004 Create `tests/test_d47_sim_to_real.py` verifying YAML loading, friction bounds, Open Item #3 ranges, and vacuum switch logic.
- [x] T005 Create `simulation/reports/d47_sim_to_real_transfer_report.md` documenting transfer matrix and handoff readiness.
- [x] T006 Run pytest and verify pass count.
