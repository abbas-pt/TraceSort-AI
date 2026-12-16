# Implementation Plan: Task D22 - Reprojection Accuracy Audit & 8-Stage RGB-D / Point-Cloud PCA Suction Pose Selection

**Branch**: `014-d22-reprojection-pca-grasp` | **Date**: 2026-12-16 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `/specs/014-d22-reprojection-pca-grasp/spec.md`

## Summary

Deliver the D22 perception subsystem in a new `simulation/pca_grasp.py` module that consumes the accepted D21 `simulation/rgbd_calibration.py` calibration and turns a masked RGB-D item into a schema v3.1 suction grasp pose. Stage 1 maps the OBB/mask centroid to conveyor `(X, Y)` through `PlanarHomographyCalibration`; stage 2 recovers the plane-relative top-surface height from the 90th-95th percentile through `ConveyorPlane` and `estimate_object_height` and rejects low-confidence depth frames; stage 3 back-projects only valid mask pixels and strips belt points with `h(P) > h_min`; stage 4 seeds candidates at the OBB geometric centre plus `3 x 3` interior mask candidates and evaluates each over a local 3D window at least as wide as the pad contact diameter `D`; stage 5 estimates the local PCA normal from the centroid and covariance with the smallest-eigenvalue eigenvector oriented toward the camera, plus normal variance and flatness; stage 6 applies the nine rejection criteria; stage 7 ranks survivors with `S = w1*C_contact + w2*C_flat + w3*C_depth + w4*C_edge + w5*C_clearance - w6*C_tilt` and emits the `GraspPoseDescriptor`; stage 8 emits `NO_VALID_GRASP_CANDIDATE` with a structured fallback action and never forces the OBB centre. A belt-frame reprojection grid audit re-verifies the D21 homography (`mean < 1.0 mm`, `max <= 2.0 mm`). Tests are added in `tests/test_d22_pca_grasp.py`, evidence is recorded in `simulation/reports/d22_reprojection_pca_report.md`, and all D01-D21 modules and the 244 existing tests remain untouched.

## Technical Context

**Language/Version**: Python 3.10.1 (`D:\TraceSort-Data\.venv`)

**Primary Dependencies**: NumPy 2.2.6, OpenCV 5.1.0 (`cv2` for `distanceTransform`, `minAreaRect`, `fillConvexPoly`); standard library `math`, `dataclasses`, `enum`, `time`. No new third-party dependency.

**Storage**: No database. The only artifact is a Markdown evidence report; perception works in memory on NumPy arrays.

**Testing**: `pytest` (`pytest.ini` sets `pythonpath = .`), run as `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q`.

**Target Platform**: Local Windows laptop, CPU only, offline, zero budget.

**Project Type**: Single Python simulation library (`simulation/`) with tests in `tests/`.

**Performance Goals**: Warmed per-object grasp selection `< 5.0 ms`, so nine candidates fit inside the `<= 50 ms` end-to-end budget.

**Constraints**: D01-D21 byte-identical with zero regressions (244 existing tests); single picking arm; no SQLite; no D23-D25 work; every emitted number finite; the OBB centre is never a forced fallback; `ValueError` on invalid input.

**Scale/Scope**: One perception module, one belt frame, nine rejection criteria, one descriptor schema, one test module, one evidence report.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Gate | Status | Evidence |
|---|---|---|
| I. Zero-Budget Execution | PASS | Uses only the installed NumPy/OpenCV stack; no paid service or new dependency. |
| II. PyBullet Owns All Physics | PASS | D22 is pure perception/geometry; no physics, no new PyBullet client. |
| III. Two-Arm Scope Only | PASS | No arm or second picking arm is introduced; only grasp pose selection. |
| IV. Heavy Data on HDD | PASS | Synthetic frames are generated in memory; venv stays on `D:\TraceSort-Data`. |
| V. Pytest for Every Code Task | PASS | New `tests/test_d22_pca_grasp.py` plus a full-suite regression run. |
| Single SQLite database | PASS | No storage layer touched; the report is a Markdown file. |
| Day-level scope discipline | PASS | Scope limited to D22; D23-D25 explicitly excluded. |
| Open Item #3 honesty | PASS | Pad diameter `D`, percentile, edge factor and weights are documented initial defaults, not empirically tuned values. |
| OBB-centre rule | PASS | The centre is only a seed; stage 8 can only emit a structured rejection. |

**Result**: No violations; Complexity Tracking not required.

**Post-design re-check**: PASS after Phase 1 design. The artifacts add no dependency, no physics, no second picking arm, no database and no D23-D25 scope; the `< 5.0 ms` and `< 1.0 mm` budgets remain verifiable with `pytest`.


## Project Structure

### Documentation (this feature)

```text
specs/014-d22-reprojection-pca-grasp/
├── plan.md              # This file ($speckit-plan command output)
├── research.md          # Phase 0 output: algorithmic decisions and alternatives
├── data-model.md        # Phase 1 output: entities, validation and metric formulas
├── quickstart.md        # Phase 1 output: runnable validation guide
├── contracts/           # Phase 1 output: public API contract
│   └── pca_grasp_api.md
└── tasks.md             # Phase 2 output ($speckit-tasks command)
```

### Source Code (repository root)

```text
simulation/
├── rgbd_calibration.py  # D21 (unchanged, consumed)
├── pca_grasp.py         # D22 NEW: 8-stage RGB-D/PCA suction pose selection
├── contracts.py         # v3.1 command contract (unchanged, consumed)
├── sim_gripper.py       # GripperConfig.max_tilt_rad tilt bound (unchanged, consumed)
└── reports/
    └── d22_reprojection_pca_report.md   # D22 NEW evidence report

tests/
├── test_d21_rgbd_calibration.py   # unchanged (9 existing tests)
├── test_d22_pca_grasp.py          # D22 NEW test module
└── ...                            # 235 other existing tests unchanged
```

**Structure Decision**: The repository is a single Python simulation project. D22 adds exactly one perception module under `simulation/`, one test module under `tests/` and one Markdown report under `simulation/reports/`, matching the D01-D21 convention. The module imports `simulation.rgbd_calibration`, `simulation.contracts` and `simulation.sim_gripper` read-only; it never imports PyBullet and never edits an existing module. Grasp poses are expressed in the belt frame `{B}` recovered from the D21 calibration, exposed explicitly so the `{B} -> {R1}` mounting transform stays a D06/D18 workcell constant.

## Phase 0 / Phase 1 Outputs

- `research.md` records the nine decisions (frame construction, belt stripping, candidate seeding, PCA formulation, normal-variance measurement, coverage/edge measurement, corridor test, scoring, fallback precedence) with the rejected alternatives.
- `data-model.md` records every entity, field validation rule and the exact metric formulas.
- `contracts/pca_grasp_api.md` records the public call signatures, return types and error contract.

## Complexity Tracking

> No constitution violations; this section is intentionally empty.

| Violation | Why Needed | Simpler Alternative Rejected Because |
|-----------|------------|-------------------------------------|
| None | N/A | N/A |
