# Implementation Plan: Task D21 - ArUco Planar Homography & RGB-D Conveyor Plane Calibration

**Branch**: `013-rgbd-conveyor-calibration` | **Date**: 2026-12-16 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `/specs/013-rgbd-conveyor-calibration/spec.md`

## Summary

Deliver the D21 calibration subsystem in a new `simulation/rgbd_calibration.py` module. Stage 1 detects or accepts four ArUco corner correspondences on the `1.8 m x 0.5 m` conveyor, estimates the `3 x 3` planar homography `H` for `(u, v) <-> (X_B, Y_B)`, and audits reprojection error against Appendix I.1 (mean `< 1.0 mm`, max `<= 2.0 mm`). Stage 2 back-projects valid RGB-D depth samples through the camera intrinsics, fits the empty-belt reference plane `pi_b: ax + by + cz + d = 0` with a unit normal using SVD plus a seeded RANSAC inlier pass, computes perpendicular plane-relative height `h(P)`, and produces robust 90th-95th percentile top-surface estimates with `valid_depth_ratio` and `depth_confidence` flags. A deterministic `CalibrationArtifact` serializes homography, intrinsics, plane coefficients and audit metrics to JSON and YAML for Reza's `config.yaml` validation. Tests are added in `tests/test_d21_rgbd_calibration.py`; all D01-D20 modules and 235 existing tests remain untouched.

## Technical Context

**Language/Version**: Python 3.10.1 (`D:\TraceSort-Data\.venv`)

**Primary Dependencies**: NumPy 2.2.6, OpenCV 5.1.0 (`cv2`, including `cv2.aruco`); standard library `json`, `dataclasses`, `math`, `statistics`, `time`. No PyYAML (absent) and no new dependency.

**Storage**: No database. Deterministic JSON/YAML text files only; export is performed by the caller.

**Testing**: `pytest` (`pytest.ini` sets `pythonpath = .`), run as `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q`.

**Target Platform**: Local Windows laptop, CPU only, offline, zero budget.

**Project Type**: Single Python simulation library (`simulation/`) with tests in `tests/`.

**Performance Goals**: Warmed per-frame batch projection `< 2.0 ms`; plane fit and height estimation are offline calibration operations.

**Constraints**: Keep D01-D20 intact with zero regressions (235 existing tests); single picking arm; no SQLite; do not implement D22-D25; all estimates finite (no `NaN`/`Inf`); deterministic exports; raise `ValueError` on invalid input.

**Scale/Scope**: One calibration engine, two calibrated stages (homography + plane), one artifact schema, one new test module.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Gate | Status | Evidence |
|---|---|---|
| I. Zero-Budget Execution | PASS | Uses only the installed OpenCV/NumPy stack; no paid service or new dependency. |
| II. PyBullet Owns All Physics | PASS | D21 is perception calibration only; no physics added or duplicated. |
| III. Two-Arm Scope Only | PASS | No arm code, assets or second picking arm introduced. |
| IV. Heavy Data on HDD | PASS | No heavy artifacts; synthetic frames are generated in memory; venv stays on `D:\TraceSort-Data`. |
| V. Pytest for Every Code Task | PASS | New `tests/test_d21_rgbd_calibration.py` plus full-suite regression run. |
| Single SQLite database | PASS | No storage layer touched; exports are files only. |
| Day-level scope discipline | PASS | Scope limited to D21; D22-D25 explicitly excluded. |
| Open Item #3 honesty | PASS | Percentile window is implemented as a D21 output and documented as not yet empirically tuned. |

**Result**: No violations; Complexity Tracking not required.

**Post-design re-check**: PASS after Phase 1 design. The artifacts introduce no new dependency, no physics, no second picking arm, no database, and no D22-D25 scope. Deterministic export and `pytest` verification remain satisfied.

## Project Structure

### Documentation (this feature)

```text
specs/013-rgbd-conveyor-calibration/
├── plan.md              # This file ($speckit-plan command output)
├── research.md          # Phase 0 output: calibration decisions and alternatives
├── data-model.md        # Phase 1 output: entities, validation and serialization schema
├── quickstart.md        # Phase 1 output: runnable validation guide
├── contracts/           # Phase 1 output: public API contract
│   └── rgbd_calibration_api.md
└── tasks.md             # Phase 2 output ($speckit-tasks command)
```

### Source Code (repository root)

```text
simulation/
├── calibration.py       # D02 planar helpers (unchanged)
├── config.py            # Belt constants (unchanged)
├── rgbd_calibration.py  # D21 NEW: ArUco homography + RGB-D plane + artifact
└── ...                  # D01-D20 modules unchanged

tests/
├── test_d02_calibration.py          # unchanged (4 existing tests)
├── test_d21_rgbd_calibration.py     # D21 NEW test module
└── ...                              # 231 other existing tests unchanged
```

**Structure Decision**: The repository is a single Python simulation project. D21 adds exactly one module under `simulation/` and one test module under `tests/`, matching the established D01-D20 convention. The module does not import PyBullet and does not alter existing modules; it may reuse the D02 `calibration` helpers only if that preserves behavior (no edits to `calibration.py`).

## Complexity Tracking

> No constitution violations; this section is intentionally empty.

| Violation | Why Needed | Simpler Alternative Rejected Because |
|-----------|------------|-------------------------------------|
| None | N/A | N/A |
