# Implementation Plan: Task D25 - Mid-Point Integrated Pipeline Run, `>= 20 FPS` Benchmark & Gate 5 Closure

**Branch**: `017-d25-gate5-pipeline` | **Date**: 2026-12-17 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `/specs/017-d25-gate5-pipeline/spec.md`

## Summary

Deliver the Week 5 mid-point milestone in a new `simulation/gate5_pipeline.py` module that runs D21 -> D22 -> D23 -> D24 back-to-back on one deterministic frame clock. Each frame renders a synthetic QVGA (`256 x 192`) RGB-D view of the conveyor pick zone, estimates the plane-relative height `Z` per item through D21 (`fit_conveyor_plane` calibration once at start, `estimate_object_height` per item, homography `(X, Y)` for the metric position), selects an eight-stage RGB-D/PCA suction pose per operational item through D22 (`SuctionGraspEngine.select_grasp` with the nine-point rejection filter and `GraspPoseDescriptor`), associates the detections through D23 (`ByteTrackConveyorTracker.update`, two-stage high/low-confidence association with the separable Kalman `v_x, v_y` filter) and schedules them through D24 (`DeadlineScheduler.schedule_frame`, `ttg_ms`/`slack_ms` gating, `BYPASS_RESIDUE` routing and the deterministic `v3.1` priority queue). `run_gate5_benchmark(...)` drives a 50+ frame stream with four concurrent Stream 1-4 items, two Stream 0 residue items and a five-frame low-confidence dip, writes deterministic JSONL telemetry, and reports mean/median/p25/p95 frame time, FPS, per-stage cost, ID switches, queue/reject/bypass counts and schema violations. The benchmark writes `simulation/reports/d25_gate5_report.md` and `simulation/reports/week_05_summary.md` from the measured evidence. Tests live in `tests/test_d25_gate5_pipeline.py`; all D01-D24 modules and the `267` existing tests stay untouched.

## Technical Context

**Language/Version**: Python 3.10.1 (`D:\TraceSort-Data\.venv`)

**Primary Dependencies**: NumPy 2.2.6, OpenCV 5.1.0 (already used by D21/D22 for median filtering, `minAreaRect`, `distanceTransform` and polygon fill), plus the standard library `dataclasses`, `json`, `math`, `time`, `pathlib`. No new third-party dependency, no PyBullet, no SciPy.

**Storage**: No database. The benchmark writes one JSONL telemetry file (default under the git-ignored `runs/` directory, caller-overridable) and two Markdown reports under `simulation/reports/`.

**Testing**: `pytest` (`pytest.ini` sets `pythonpath = .`), run as `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q`.

**Target Platform**: Local Windows laptop, CPU only, offline, zero budget.

**Project Type**: Single Python simulation library (`simulation/`) with tests in `tests/`.

**Performance Goals**: Sustained integrated throughput `>= 20 FPS` (`<= 50 ms` per frame) on the warmed steady state (median and p25 blocking; mean and p95 reported), i.e. the D25 mid-point milestone. On this host the dominant costs are elementwise NumPy passes over the depth image and the per-object D22 ROI work, so the renderer composites flat-top items with `cv2.fillConvexPoly` into a precomputed ray-cast lattice and every D21/D22 call runs on a per-object ROI crop (the same convention D22 already uses), keeping calibration out of the per-frame path.

**Constraints**: D01-D24 byte-identical with zero regressions (`267` existing tests); single picking arm; no SQLite; no new dependency; every emitted frame schema `v3.1` and JSON-serializable; `ValueError` on invalid configuration.

**Scale/Scope**: One integration module (`Gate5Pipeline`, `ConveyorSceneRenderer`, `Gate5BenchmarkReport` + writers), one benchmark runner, one scenario definition (6 items / 60 frames), one test module, two Markdown reports.


## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Gate | Status | Evidence |
|---|---|---|
| I. Zero-Budget Execution | PASS | Local CPU only, existing NumPy/OpenCV stack, no paid service or new dependency. |
| II. PyBullet Owns All Physics | PASS | D25 is perception-to-schedule integration; it never steps or replaces PyBullet physics and adds no physics model. The synthetic RGB-D renderer is test data, not a physics engine. |
| III. Two-Arm Scope Only | PASS | One primary UR5 picking arm implied by the D24 queue; no second picking arm code or assets. |
| IV. Heavy Data on HDD | PASS | No datasets or checkpoints; telemetry defaults to the git-ignored `runs/` tree, reports are Markdown. |
| V. Pytest for Every Code Task | PASS | New `tests/test_d25_gate5_pipeline.py` plus a full-suite regression run (`267` + D25). |
| Single SQLite database | PASS | No storage layer touched. |
| Day-level scope discipline | PASS | Scope limited to D25 (integration, FPS benchmark, Gate 5 closure, Week 5 summary). |
| Automatic Weekly Summary Rule | PASS | `simulation/reports/week_05_summary.md` is a D25 deliverable with the four mandated sections. |
| Open Item honesty | PASS | D22 Open Item #3 weights and D24 `T_exec_min`/`T_margin` remain documented defaults; the `candidate_budget` reduction is reported as an explicit tuning choice. |
| v3.1 contract fidelity | PASS | Every frame emits `schema_version == "3.1"` with `ttg_ms`, `grasp_position_mm`, `grasp_normal` and `BYPASS_RESIDUE` rejections. |

**Result**: No violations; Complexity Tracking records only the user-requested Spec-Kit artifact deviation.


## Project Structure

### Documentation (this feature)

```text
specs/017-d25-gate5-pipeline/
├── plan.md              # This file
├── research.md          # Phase 0 output: integration and performance decisions
├── data-model.md        # Phase 1 output: entities, validation and frame contracts
├── quickstart.md        # Phase 1 output: runnable validation guide
├── contracts/           # Phase 1 output: public API contract
│   └── gate5_pipeline_api.md
├── checklists/
│   └── requirements.md  # Phase 2 output: requirement quality checklist
└── tasks.md             # Phase 3 output
```

### Source Code (repository root)

```text
simulation/
├── rgbd_calibration.py     # D21 (unchanged, consumed read-only)
├── pca_grasp.py            # D22 (unchanged, consumed read-only)
├── bytetrack_filter.py     # D23 (unchanged, consumed read-only)
├── deadline_scheduler.py   # D24 (unchanged, consumed read-only)
├── gate5_pipeline.py       # D25 NEW: integrated runner + benchmark + report writers
└── reports/
    ├── d25_gate5_report.md      # D25 NEW Gate 5 closure evidence
    └── week_05_summary.md       # D25 NEW Week 5 summary

tests/
├── test_d24_deadline_scheduler.py  # unchanged
├── test_d25_gate5_pipeline.py      # D25 NEW test module
└── ...                             # 257 other existing tests unchanged
```

**Structure Decision**: The repository is a single Python simulation project. D25 adds exactly one integration module under `simulation/`, one test module under `tests/`, and two Markdown reports plus one runtime JSONL path, matching the D01-D24 convention. The module imports D21-D24 read-only and never edits an existing module.

## Phase 0 / Phase 1 Outputs

- `research.md` records the eight integration decisions (belt-frame reconciliation, synthetic acquisition camera, ROI-based D21 height path, D22 budget, detection construction, occlusion dip, deterministic telemetry, timing methodology) with rejected alternatives.
- `data-model.md` records every entity, field validation rule and the per-frame and per-run contracts.
- `contracts/gate5_pipeline_api.md` records the public call signatures, return types and error contract.
- `quickstart.md` records the runnable validation commands and expected outcomes.

## Complexity Tracking

| Violation | Why Needed | Simpler Alternative Rejected Because |
|-----------|------------|-------------------------------------|
| Spec-Kit artifacts for a Track B day | The user explicitly requested the full Spec-Kit lifecycle for D25 so the Week 5 artifact chain (`013`-`017`) stays continuous; the roadmap and constitution route D25 through Track B. | Skipping the artifacts would honour the roadmap routing but contradict the explicit instruction; only documentation is added, no scope or code beyond D25. |

**Post-design re-check**: PASS after Phase 1 design. The design adds no dependency, no physics, no second picking arm, no database and no D26+ scope; throughput, identity stability, residue bypass, schema conformance and report generation are all verifiable with `pytest`.
