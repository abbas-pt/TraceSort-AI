# Phase 1 Quickstart - Task D21 Calibration Validation

**Feature**: `013-rgbd-conveyor-calibration` | **Date**: 2026-12-16

This guide proves the D21 calibration deliverable works. It references the API contract and data model instead of duplicating implementation detail.

## Prerequisites

- Windows laptop with the project venv on the HDD: `D:\TraceSort-Data\.venv\Scripts\python.exe`
- Repository root: `C:\Users\hp\Desktop\TraceSortAI`
- Installed: NumPy 2.2.6, OpenCV 5.1.0 with `cv2.aruco`, pytest.
- No network, GPU, PyBullet, database, or PyYAML required.

## 1. Run the D21 unit tests

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q tests/test_d21_rgbd_calibration.py
```

Expected: all D21 tests pass. The suite covers ArUco detection + homography accuracy, noisy-calibration rejection, tilted-camera plane fitting, known-height box recovery, low-depth flagging, deterministic JSON/YAML export and the `< 2.0 ms` warmed projection latency.

## 2. Run the full regression suite

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q
```

Expected: all 235 pre-existing D01-D20 tests plus the new D21 tests pass. The D16 latency test is scheduler-sensitive; if a single Windows scheduler spike exceeds `1 ms`, re-run the suite and confirm the median/mean remain inside budget with no D21 regression.

## 3. Calibrate `(X, Y)` from a synthetic ArUco frame

```python
from simulation.rgbd_calibration import calibrate_from_aruco, standard_marker_layout

layout = standard_marker_layout(marker_size_m=0.06, inset_m=0.15)
# `frame` is an RGB/BGR image containing the four belt markers rendered in the layout.
calibration = calibrate_from_aruco(frame, layout)
assert calibration.audit.accepted, calibration.audit.reason
x_m, y_m = calibration.pixel_to_belt(640.0, 360.0)
u, v = calibration.belt_to_pixel(x_m, y_m)
```

Expected: `mean_error_mm < 1.0`, `max_error_mm <= 2.0`, and the `(u, v)` round trip returns the original pixel.

## 4. Calibrate `pi_b` and estimate a height

```python
from simulation.rgbd_calibration import (
    CameraIntrinsics, fit_conveyor_plane, estimate_object_height,
)

camera = CameraIntrinsics(fx=600.0, fy=600.0, cx=320.0, cy=240.0, width=640, height=480)
plane = fit_conveyor_plane(empty_belt_depth_m, camera)
print(plane.a, plane.b, plane.c, plane.d, plane.inlier_ratio)

estimate = estimate_object_height(
    object_id=7, depth=box_depth_m, intrinsics=camera, plane=plane,
    homography=calibration, percentile=95.0,
)
print(estimate.estimated_height_m, estimate.valid_depth_ratio, estimate.depth_confidence)
```

Expected: the plane coefficients are unit-normalized and finite; the estimate reports `object_id`, `X`, `Y`, `estimated_height_m`, `depth_confidence` and `valid_depth_ratio`; empty or sparse footprints are flagged `low_confidence=True` with height `0.0` (never `NaN`/`Inf`).

## 5. Build the `config.yaml` handoff artifact

```python
from simulation.rgbd_calibration import RGBDCalibrationEngine

engine = RGBDCalibrationEngine(
    camera=camera,
    homography=calibration,
    plane=plane,
    calibration_id="belt-rgbd-2026-12-16",
    created_utc="2026-12-16T00:00:00Z",
)
artifact = engine.build_artifact()
json_text = artifact.to_json()
yaml_text = artifact.to_yaml()
```

Expected: both exports are deterministic, contain `schema_version`, `calibration_id`, `created_utc`, `camera`, `homography`, `belt_plane`/`plane` coefficients and the reprojection audit, and can be handed to Reza for D22 `config.yaml` validation. `CalibrationArtifact.from_json(json_text)` reconstructs an equivalent artifact.

## 6. Validate the latency budget

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q tests/test_d21_rgbd_calibration.py -k latency
```

Expected: the warmed 1,000-pixel batch projection is below `2.0 ms` per frame. The test warms the engine before timing, matching the D16 methodology.

## Acceptance evidence to report

- D21 test pass count and full-suite pass count.
- `mean_error_mm` and `max_error_mm` from the synthetic ArUco calibration.
- Plane normal/offset agreement with the synthetic ground truth and the recovered box height.
- Byte-identical JSON/YAML export statement and measured per-frame projection latency.
- Explicit note that D22-D25 remain unimplemented and no D01-D20 module was modified.
