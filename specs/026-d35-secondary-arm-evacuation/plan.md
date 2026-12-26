# Implementation Plan: Secondary 6-DoF Arm Evacuation & Bin Dumping (D35)

## 1. Technical Approach
- **Config & Loader**: Create `configs/d35_bin_provisional.yaml` with all provisional parameters (bin dimensions, hinge axis, payload estimates, interference zone) and loader module `simulation/d35_config.py`.
- **Secondary Arm Controller**: Implement `simulation/secondary_arm.py` managing the secondary arm kinematics, state machine (`IDLE` → `ENGAGING_LUG` → `TILTING_110` → `DUMPING` → `RETURNING_HOME` → `CONFIRMED_RESET` / `STALLED` / `ABORTED`), interference zone check, and counter reset invariant.
- **Testing**: Implement `tests/test_d35_secondary_arm.py` verifying YAML config metadata, 110° tilt, lug engagement/return, counter-reset invariant, interference zone mutual exclusion, and stall recovery.
- **Reports**: Create `simulation/reports/d35_secondary_arm_report.md` and `simulation/reports/week_07_summary.md`.

## 2. File Manifest
- `specs/026-d35-secondary-arm-evacuation/spec.md`
- `specs/026-d35-secondary-arm-evacuation/plan.md`
- `specs/026-d35-secondary-arm-evacuation/tasks.md`
- `configs/d35_bin_provisional.yaml`
- `simulation/d35_config.py`
- `simulation/secondary_arm.py`
- `tests/test_d35_secondary_arm.py`
- `simulation/reports/d35_secondary_arm_report.md`
- `simulation/reports/week_07_summary.md`

## 3. Verification Steps
- Run pytest on `tests/test_d35_secondary_arm.py`
- Run consolidated Week 7 pytest suite across tests D31-D35.
