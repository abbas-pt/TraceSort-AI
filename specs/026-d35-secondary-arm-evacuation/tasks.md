# Tasks: Secondary 6-DoF Arm Evacuation & Bin Dumping (D35)

- [ ] **Task 1**: Create provisional YAML config `configs/d35_bin_provisional.yaml` and loader `simulation/d35_config.py` with `PROVISIONAL` tags and derivations for $N_{\max} = 25$ and conveyor $W = 0.5\,\text{m}$.
- [ ] **Task 2**: Implement secondary arm controller and state machine in `simulation/secondary_arm.py` (110° tilt, lug engagement, counter reset invariant, interference zone mutual exclusion, deterministic stall recovery).
- [ ] **Task 3**: Implement comprehensive unit tests in `tests/test_d35_secondary_arm.py`.
- [ ] **Task 4**: Create `simulation/reports/d35_secondary_arm_report.md` and `simulation/reports/week_07_summary.md` (with the four mandatory §0.1 sections).
- [ ] **Task 5**: Run pytest verification on D35 and consolidated Week 7 suite.
