# Implementation Plan: Software E-Stop Interlock & PyBullet Motion Halt (D38)

## 1. Technical Context
- **Language**: Python 3.10+
- **Physics**: PyBullet (`p.DIRECT` or GUI)
- **Integration**: Reza's D38 UI E-stop sync via JSON contracts.

## 2. Proposed Changes
- **`simulation/estop_interlock.py`**:
  - Implement `EstopInterlockController` class managing `ARMED`, `TRIPPED`, `RESET_PENDING` states.
  - Implement PyBullet velocity-zeroing hook (`halt_motion()`).
  - Provide `trip()`, `reset()`, `check_motion_allowed()`, and `to_dict()` JSON-serializable API.
- **`tests/test_d38_estop_interlock.py`**:
  - Test latched E-stop blocks motion, PyBullet velocity zeroing on bodies and joints, idempotent double trip, explicit reset, JSON schema, and edge cases.
- **`simulation/reports/d38_estop_interlock_report.md`**:
  - Evidence report documenting E-stop state machine, PyBullet hook, JSON contract, and test results.

## 3. Verification Plan
- Run `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest tests/test_d38_estop_interlock.py -q`.
