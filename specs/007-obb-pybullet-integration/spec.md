# Specification: Task D15 — End-to-End YOLO11-OBB & PyBullet Robotics Closed-Loop Integration

## 1. Overview
Task D15 establishes the full closed-loop integration between the YOLO11-OBB perception engine and the PyBullet robotic workcell. It closes the perception-to-action loop by capturing overhead vision frames from the conveyor inspection zone, running OBB inference with grasp angle extraction, mapping pixel coordinates to world coordinates via calibration homography, applying safety routing (hazard bypass into Bin 0 vs. oriented suction pick into Bins 1..4), and persisting structured run telemetry.

## 2. Requirements & Acceptance Criteria
- **5-Stream Workcell Layout:** Maintain 4 active sorting bins (`Bins 1..4`: `rigid_plastics`, `soft_plastics`, `cardboard_paper`, `metals`) beside the UR5 arm, and add/verify the 5th end-of-belt residue/hazard drop bin (`Bin 0`: `residue_debris` & `[HAZARD]` fallback).
- **Multi-Item Spawning & Vision Pipeline:** Sequential spawning of varied waste items (diverse stream classes, dimensions, random yaw rotations) on the conveyor belt. Capture overhead camera frames (`p.getCameraImage`) at the inspection zone and feed them into `OBBInferenceEngine`.
- **Coordinate Mapping & Oriented Grasp:** Convert normalized OBB center `(cx_norm, cy_norm)` and `grasp_angle_rad` into robot/world coordinates via `calibration.py` and `PickAndPlaceCommand` (`contracts.py`).
- **Safety Routing Execution:** Items flagged `is_hazard == True` (`stream_id == 0` or `conf < 0.55`) bypass robotic pick actuation and travel safely off the end of the conveyor into `Bin 0`; valid detections (`Bins 1..4`, `conf >= 0.55`) trigger oriented suction grasp (`yaw = grasp_angle_rad`) and placement into the matching target bin.
- **Data Separation:** Save all structured run telemetry, pick/place outcomes, and JSONL logs strictly to `D:\TraceSort-Data\runs\d15_integration\`.
- **Test Coverage:** All unit and closed-loop integration tests in `tests/test_d15_integration.py` pass successfully along with the entire test suite.
