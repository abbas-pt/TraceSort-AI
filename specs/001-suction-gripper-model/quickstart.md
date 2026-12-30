# D08 Quickstart and Validation

Run commands from the repository root using the constitution-compliant environment at `D:\TraceSort-Data\.venv` (Python 3.10.1, PyBullet 3.2.7, pytest 9.2.0). Do not use the workspace C: venv, which violates the storage rule. No paid service, dataset, database, or new runtime dependency is needed.

## Regression and Feature Tests

Run the complete suite after implementation:

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q
```

Expected result: all 39 existing D01-D07 tests and the new D08 gripper tests pass. The D08 tests cover quality bounds, seeded attachment/slip outcomes, constraint creation/removal, and workcell lifecycle integration.

Run only D08 coverage while iterating:

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q tests\test_d08_gripper.py
```

## Headless Workcell Smoke Run

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -m simulation.run --headless --seconds 10
```

Expected result: the existing command-line entry point creates a PyBullet DIRECT workcell, advances the conveyor and pick state machine, and exits cleanly. The D08 constraint behavior is separately verified by the DIRECT physics tests. The current 30-second smoke run remained in the arm's approach state and did not complete a pick; this pre-existing reach/IK limitation is recorded in `simulation/reports/d08_suction_gripper.md`.

## GUI Entry Point

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -m simulation.run --seconds 10
```

Expected result: the existing GUI mode and `--seconds`/`--belt-speed` options remain available. The one-second GUI smoke run opened and closed successfully. The gripper adds no external window or service.

## Manual Acceptance Review

- Check that attaching creates one PyBullet constraint and preserves the object's grasp-time relative pose.
- Check that normal release and simulated slip remove the constraint once and allow free motion.
- Check that invalid/out-of-bounds quality is rejected and seeded marginal-quality trials are reproducible.
- Confirm `simulation/sim_arm.py` API, `create_workcell` signature, and `simulation.run` CLI remain compatible.
- Confirm the gripper has no fluid, pressure-drop, leakage, or real-vacuum model; those physical checks remain D47.
