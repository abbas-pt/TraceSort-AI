# Plan: Task D15 — End-to-End YOLO11-OBB & PyBullet Robotics Closed-Loop Integration

## 1. Architecture & Components
- **Perception Pipeline (`inference_obb.py`):** Captures overhead PyBullet RGB frames via `p.getCameraImage`, processes through `OBBInferenceEngine` (supporting both `--mock` and real model weights at `D:\TraceSort-Data\models\yolo11n_obb_v34\best.pt`), extracts OBB corners, centers, and grasp angles (`grasp_angle_rad`), and classifies items into the 5-stream taxonomy.
- **Coordinate Calibration (`calibration.py`):** Uses calibrated homography to map normalized camera coordinates `(cx_norm, cy_norm)` to belt/world coordinates `(X_world, Y_world, Z_world)`.
- **Workcell & Safety Routing (`world.py`, `integration.py`, `run.py`):**
  - Spawns multi-item stream instances on the conveyor.
  - Inspects items at the camera station.
  - Evaluates `is_hazard`: if true (or confidence `< 0.55`), allows item to bypass picking and drop into `Bin 0`. If valid, triggers oriented suction pick (`yaw = grasp_angle_rad`) and places into target bin (`Bins 1..4`).
- **Persistence (`D:\TraceSort-Data\runs\d15_integration/`):** Logs structured execution events, detection records, and JSONL telemetry.

## 2. Execution Steps
1. Create Spec Kit artifacts (`spec.md`, `plan.md`, `tasks.md`).
2. Update simulation runtime / workcell modules to support multi-item 5-bin closed-loop flow.
3. Write comprehensive tests in `tests/test_d15_integration.py`.
4. Generate `simulation/reports/d15_integration_audit.md` and weekly `summary.md`.
5. Run full pytest test suite and verify.
