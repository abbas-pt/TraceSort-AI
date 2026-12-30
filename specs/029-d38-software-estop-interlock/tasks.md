# Tasks: Software E-Stop Interlock & PyBullet Motion Halt (D38)

- [ ] T001 Create `simulation/estop_interlock.py` with `EstopInterlockController`, latched state machine, PyBullet velocity zeroing hook, motion block checks, and JSON state export.
- [ ] T002 Create `tests/test_d38_estop_interlock.py` covering state transitions, PyBullet velocity zeroing, motion blocking, idempotent trips, explicit reset, and JSON schema.
- [ ] T003 Create `simulation/reports/d38_estop_interlock_report.md` documenting architecture, state machine, JSON contract, and test results.
- [ ] T004 Run pytest and verify all tests pass successfully.
