# Implementation Plan: Task D23 - ByteTrack Multi-Object State Filter & Metric Conveyor Tracking

**Branch**: `015-d23-bytetrack-filter` | **Date**: 2026-12-16 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `/specs/015-d23-bytetrack-filter/spec.md`

## Summary

Deliver the D23 tracking subsystem in a new `simulation/bytetrack_filter.py` module that turns per-frame OBB detections into persistent metric conveyor tracks. Each frame is split into a high-confidence bucket (`conf >= tau_high = 0.50`) and a low-confidence bucket (`0.15 <= conf < 0.50`); stage 1 associates live tracks with high-confidence detections through a Euclidean gated cost matrix solved by a one-to-one linear-sum (Hungarian-style greedy) assignment, and stage 2 re-associates the tracks left over with low-confidence detections so occluded or motion-blurred items keep their integer `track_id`. Every OBB is projected into `(X_B, Y_B)` through the D21 `PlanarHomographyCalibration`, and each axis is smoothed by an independent constant-velocity Kalman filter (scalar 2-state math per axis) whose `v_x` estimate is weakly anchored to the nominal belt speed `v_b = 0.25 m/s` while `v_y` is anchored at zero. Tracks follow the ByteTrack lifecycle `NEW -> TRACKED -> LOST -> REMOVED` and are retired when `time_since_update_frames > max_time_lost` (`30`) or when `X_B > 0.90 m`. Every update returns deterministic, JSON-serializable `TrackedObjectState` records with `track_id`, `class_id`, `operational_stream`, `confidence`, `position_mm (x, y, z)`, `velocity_mps (vx, vy)`, `obb_theta_rad`, `track_age_frames`, `hits`, `time_since_update_frames`, `state` and the optional `grasp_descriptor` for D24 and Reza's schema v3.1 event bus. Tests live in `tests/test_d23_bytetrack_filter.py`; all D01-D22 modules and the `250` existing tests stay untouched.

## Technical Context

**Language/Version**: Python 3.10.1 (`D:\TraceSort-Data\.venv`)

**Primary Dependencies**: NumPy 2.2.6 (vectorised projection, cost matrix, argmin/argsort). Standard library `dataclasses`, `json`, `typing`, `time` (tests). No SciPy in the venv, so the assignment is a deterministic greedy one-to-one solver over the gated cost matrix instead of `scipy.optimize.linear_sum_assignment`. No new third-party dependency.

**Storage**: No database. The tracker is in-memory only, and the evidence report is a Markdown file.

**Testing**: `pytest` (`pytest.ini` sets `pythonpath = .`), run as `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q`.

**Target Platform**: Local Windows laptop, CPU only, offline, zero budget.

**Project Type**: Single Python simulation library (`simulation/`) with tests in `tests/`.

**Performance Goals**: Warmed per-frame association plus state update `< 2.0 ms` for 10 simultaneous tracks, so the `<= 50 ms` end-to-end budget survives.

**Constraints**: D01-D22 byte-identical with zero regressions (`250` existing tests); single picking arm; no SQLite; no D24 (`ttg_ms` urgency queue) or D25 (integrated FPS run); every emitted number finite; `ValueError` on invalid configuration.

**Scale/Scope**: One tracking module, one threshold pair, two association stages, one Kalman model, one record schema, one test module, one evidence report.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Gate | Status | Evidence |
|---|---|---|
| I. Zero-Budget Execution | PASS | Uses only the installed NumPy stack; no paid service, no SciPy install, no new dependency. |
| II. PyBullet Owns All Physics | PASS | D23 is pure perception/sensor fusion; it never imports PyBullet and adds no physics. |
| III. Two-Arm Scope Only | PASS | No arm, no second picking arm; only a per-item tracking state filter. |
| IV. Heavy Data on HDD | PASS | Synthetic frames are generated in memory; venv stays on `D:\TraceSort-Data`. |
| V. Pytest for Every Code Task | PASS | New `tests/test_d23_bytetrack_filter.py` plus a full-suite regression run (`257/257`). |
| Single SQLite database | PASS | No storage layer touched; the report is a Markdown file. |
| Day-level scope discipline | PASS | Scope limited to D23; D24/D25 explicitly excluded. |
| Open Item #3 honesty | PASS | Thresholds, gates, `max_time_lost` and Kalman noise levels are documented initial defaults, not empirically tuned values. |
| v3.1 contract keyed on `track_id` | PASS | `track_id` is persistent by construction and exposed on every emitted record. |

**Result**: No violations; Complexity Tracking not required.

**Post-design re-check**: PASS after Phase 1 design. The artifacts add no dependency, no physics, no second picking arm, no database and no D24/D25 scope; the `< 2.0 ms` budget and the retirement rules remain verifiable with `pytest`.


## Project Structure

### Documentation (this feature)

```text
specs/015-d23-bytetrack-filter/
├── plan.md              # This file
├── research.md          # Phase 0 output: algorithmic decisions and alternatives
├── data-model.md        # Phase 1 output: entities, validation and metric formulas
├── quickstart.md        # Phase 1 output: runnable validation guide
├── contracts/           # Phase 1 output: public API contract
│   └── bytetrack_filter_api.md
└── tasks.md             # Phase 2 output
```

### Source Code (repository root)

```text
simulation/
├── rgbd_calibration.py    # D21 (unchanged, consumed for pixel -> belt projection)
├── pca_grasp.py           # D22 (unchanged, consumed for the optional grasp_descriptor)
├── bytetrack_filter.py    # D23 NEW: two-stage ByteTrack filter + metric Kalman tracking
└── reports/
    └── d23_bytetrack_report.md   # D23 NEW evidence report

tests/
├── test_d22_pca_grasp.py          # unchanged (6 existing tests)
├── test_d23_bytetrack_filter.py   # D23 NEW test module (7 tests)
└── ...                            # 244 other existing tests unchanged
```

**Structure Decision**: The repository is a single Python simulation project. D23 adds exactly one tracking module under `simulation/`, one test module under `tests/` and one Markdown report under `simulation/reports/`, matching the D01-D22 convention. The module imports `simulation.rgbd_calibration` read-only, never imports PyBullet and never edits an existing module. `position_mm` is expressed in the belt frame `{B}` recovered from the D21 calibration, so the `{B} -> {R1}` mounting transform stays a D06/D18 workcell constant.

## Phase 0 / Phase 1 Outputs

- `research.md` records the eight decisions (bucket thresholds, stage-1 association and gate, stage-2 recovery, Kalman formulation and belt-speed anchor, lifecycle and retirement, record schema, projection reuse, latency strategy) with the rejected alternatives.
- `data-model.md` records every entity, field validation rule and the exact metric/Kalman formulas.
- `contracts/bytetrack_filter_api.md` records the public call signatures, return types and error contract.

## Complexity Tracking

> No constitution violations; this section is intentionally empty.

| Violation | Why Needed | Simpler Alternative Rejected Because |
|-----------|------------|-------------------------------------|
| None | N/A | N/A |

