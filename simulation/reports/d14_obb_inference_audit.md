# D14 Technical Audit Report: YOLO11-OBB Inference Engine, Grasp Angle Extraction & Safety Routing

**Task ID:** D14  
**Roadmap Week:** Week 3 (Gate 3)  
**Track:** Track B (Direct Implementation & Validation) with Track A Spec Kit Documentation  
**Status:** Completed & Verified  
**Date:** December 11, 2026

---

## 1. Executive Summary

Task D14 successfully implements the **YOLO11-OBB Inference Engine** with oriented bounding box (OBB) inference, Principal Component / Edge-based grasp angle extraction, and **Safety Routing** (`is_hazard` flag for `stream_id == 0` / residue debris or low confidence `< 0.55`). 

All inference records are fully compatible with `simulation/contracts.py` schema v3.1 (`PickAndPlaceCommand`), and all outputs are strictly enforced to the D: drive (`D:\TraceSort-Data\runs\d14_obb_inference\`).

---

## 2. Implementation Artifacts

1. **Spec Kit (`specs/006-yolo11-obb-inference-grasp/`):**
   - `spec.md`: Complete functional and interface requirements for OBB inference, grasp angle extraction, and hazard routing.
   - `plan.md`: Step-by-step implementation and testing plan.
   - `tasks.md`: Detailed task breakdown and dependencies.
2. **Core Inference Engine (`simulation/inference_obb.py`):**
   - `OBBInferenceEngine`: Loads trained YOLO11-OBB weights from `D:\TraceSort-Data\models\yolo11n_obb_v34\best.pt` with graceful fallback to `yolo11n-obb.pt` and a deterministic `--mock` predictor for offline/CI execution.
   - `DetectionRecord`: Frozen dataclass mapping OBB detections to standardized schema compatible with `contracts.py` (`obb_theta_rad`, `confidence`, `target_bin`).
   - `grasp_angle_from_corners()`: Computes principal axis from OBB 4-corner coordinates and normalizes angle to gripper symmetry range `[-π/2, π/2]` (`[-90°, 90°]`).
   - Safety routing: Automatically flags `is_hazard = True` and sets `target_bin = 0` whenever `stream_id == 0` (residue_debris) or `confidence < 0.55`.
   - CLI support: `--source`, `--weights`, `--conf`, `--iou`, `--device`, `--output-dir`, `--mock`.
3. **Unit Tests (`tests/test_d14_obb_inference.py`):**
   - Comprehensive test suite covering center geometry, grasp angle calculation, gripper symmetry normalization `[-π/2, π/2]`, hazard routing logic, `contracts.py` compatibility, strict D: drive path enforcement, and offline `--mock` CLI inference.

---

## 3. Verification & Test Results

- **Unit Test Execution:** `16 passed in 1.27s` for `tests/test_d14_obb_inference.py`.
- **Full Test Suite:** All 123 tests (107 existing + 16 new D14 tests) passed successfully without errors or warnings.
- **Path Isolation:** Verified that `enforce_d_drive_path` strictly intercepts any non-D: drive output paths.

---

## 4. Handoff & Integration Notes for Reza

1. **Contracts Compatibility:** D14 `DetectionRecord` directly maps to Reza's D04 / D09 `PickAndPlaceCommand` contract via `.to_pick_command()`. Hazardous items (`stream_id == 0` or `conf < 0.55`) are safely isolated with `target_bin = 0` and raise ValueError if an actuation pick command is attempted.
2. **Active Learning Cache / Confusion Matrix UI:** OBB inference JSON Lines output (`detections.jsonl`) saved under `D:\TraceSort-Data\runs\d14_obb_inference/` provides the raw data structure needed for Reza's Gate 3 UI dashboard and confusion matrix logging.