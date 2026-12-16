# Quickstart: Task D22 - Reprojection Audit & 8-Stage PCA Suction Pose Selection

**Feature**: `014-d22-reprojection-pca-grasp` | **Date**: 2026-12-16

## 1. Prerequisites

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q
```

The suite must be green before D22 work starts (`244` D01-D21 tests). D22 needs only NumPy and OpenCV, already installed in the venv.

## 2. Module layout

```text
simulation/pca_grasp.py                      # D22 8-stage engine (new)
simulation/reports/d22_reprojection_pca_report.md   # evidence report (new)
tests/test_d22_pca_grasp.py                  # D22 pytest module (new)
```

D21 (`simulation/rgbd_calibration.py`), v3.1 (`simulation/contracts.py`) and the gripper tilt bound (`simulation/sim_gripper.py`) are imported read-only.

## 3. Scenario A - reprojection accuracy audit

```python
from simulation import pca_grasp, rgbd_calibration as cal

report = pca_grasp.verify_reprojection_grid(homography, plane, camera, grid_size=3)
assert report.accepted
assert report.sample_count == 9
assert report.mean_error_mm < 1.0
assert report.max_error_mm <= 2.0
```

Expected on the synthetic tilted-camera calibration: nine samples, mean well below `1.0 mm`, max at or below `2.0 mm`. A corrupted homography must return `accepted = False`.

## 4. Scenario B - flat box grasp selection

```python
engine = pca_grasp.SuctionGraspEngine(camera, homography, plane)
selection = engine.select_grasp(
    object_id=1,
    depth=depth,
    mask=mask,
    obb=pca_grasp.ObbFootprint(corners_px),
    ttg_ms=420.0,
)
assert selection.status is pca_grasp.SelectionStatus.SELECTED
descriptor = selection.descriptor
fields = descriptor.to_pick_fields()
```

Expected: PCA normal within `2 deg` of the box top normal, height within `5 mm` of the known box height, `grasp_score` inside `[0, 1]`, every candidate metric finite.

## 5. Scenario C - rejection and fallback

```python
hole_selection = engine.select_grasp(object_id=2, depth=hole_depth, mask=hole_mask)
narrow_selection = engine.select_grasp(object_id=3, depth=narrow_depth, mask=narrow_mask)
```

Expected: the hole scene selects an `INTERIOR_MASK` candidate (never `OBB_CENTER`), the narrow strip is rejected with `rejection_code == "NO_VALID_GRASP_CANDIDATE"` and `fallback_action in {"RE_EVALUATE_NEXT_FRAME", "ADJUST_TIMING", "ROUTE_TO_RESIDUE_BYPASS"}`. An all-zero depth frame short-circuits to `RE_EVALUATE_NEXT_FRAME`.

## 6. Scenario D - v3.1 handoff and latency

```python
from simulation.contracts import Point3, GraspNormal, PickAndPlaceCommand

fields = selection.descriptor.to_pick_fields()
command = PickAndPlaceCommand(
    command_id="d22-demo",
    track_id=1,
    target_bin=1,
    operational_stream="rigid_plastics",
    grasp_position_mm=Point3(**fields["grasp_position_mm"]),
    grasp_normal=GraspNormal(**fields["grasp_normal"]),
    obb_theta_rad=0.0,
    grasp_score=fields["grasp_score"],
    contact_coverage=fields["contact_coverage"],
    surface_flatness=fields["surface_flatness"],
    edge_distance_mm=fields["edge_distance_mm"],
    depth_confidence=fields["depth_confidence"],
    trigger_timestamp_ms=0,
    ttg_ms=420.0,
    confidence=0.93,
)
command.validate()
```

Expected: validation passes with `schema_version == "3.1"`, and the warmed mean per-object selection latency measured by `tests/test_d22_pca_grasp.py` is `< 5.0 ms`.

## 7. Verification commands

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q tests/test_d22_pca_grasp.py
D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q
```

Expected: `6 passed` for D22 and `250 passed` overall with zero failures. The measured numbers are recorded in `simulation/reports/d22_reprojection_pca_report.md`.

## 8. Tuning knobs (Open Item #3)

`SuctionGraspConfig` exposes `pad_diameter_m`, `height_percentile`, `edge_margin_factor`, `min_edge_margin_mm`, `max_step_mm`, `max_normal_variance_deg`, `min_contact_area_ratio`, `max_tilt_rad` and `weights`. These are **initial** D22 defaults; empirical calibration against real RGB-D frames remains Open Item #3 for D47. Never change a threshold to make a failing test pass without recording the measured evidence in the report.
