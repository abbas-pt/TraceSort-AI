# Tasks: YOLO11-OBB Inference Engine, Grasp Angle Extraction & Safety Routing

**Task ID:** D14  
**Spec:** `spec.md`  
**Plan:** `plan.md`

---

## Task Breakdown

### T1: Create `simulation/inference_obb.py` — Core Inference Engine

- [ ] **T1.1** Import dependencies and define constants (stream names, safety threshold 0.55)
- [ ] **T1.2** Define `DetectionRecord` frozen dataclass with all required fields
- [ ] **T1.3** Implement `grasp_angle_from_corners(corners_norm)` function:
  - Input: 8 normalized coords (x1,y1,x2,y2,x3,y3,x4,y4) clockwise
  - Output: (angle_rad, angle_deg) in [-π/2, π/2] and [-90°, 90°]
- [ ] **T1.4** Implement `OBBInferenceEngine` class:
  - `__init__(weights_path, conf, iou, device, mock)` with fallback chain
  - `predict(source)` → `list[DetectionRecord]`
  - `_load_model()` with try/except for Ultralytics import
  - `_mock_predict(source)` for deterministic synthetic detections
  - `_postprocess_results(results, source)` → `list[DetectionRecord]`
- [ ] **T1.5** Implement CLI `main()` with argparse:
  - `--source`, `--weights`, `--conf`, `--iou`, `--device`, `--output-dir`, `--mock`
  - Strict D: drive enforcement via `enforce_d_drive_path`
  - Save JSON Lines + annotated images to output directory

### T2: Create `tests/test_d14_obb_inference.py` — Unit Tests

- [ ] **T2.1** Test `grasp_angle_from_corners` geometry:
  - Axis-aligned box → 0° or ±90°
  - Rotated box 45° → 45°
  - Rotated box 135° → -45° (symmetry normalization)
  - Rotated box -120° → 60° (symmetry normalization)
- [ ] **T2.2** Test gripper symmetry normalization `[-π/2, π/2]`
- [ ] **T2.3** Test hazard routing:
  - `stream_id=0` → `is_hazard=True`, `target_bin=0`
  - `confidence=0.50` (< 0.55) → `is_hazard=True`, `target_bin=0`
  - `stream_id=1, confidence=0.90` → `is_hazard=False`, `target_bin=1`
- [ ] **T2.4** Test `DetectionRecord` → `PickAndPlaceCommand` field mapping compatibility
- [ ] **T2.5** Test D: drive enforcement on output paths
- [ ] **T2.6** Test `--mock` CLI mode produces valid JSON Lines output

### T3: Run Verification & Create Audit Report

- [ ] **T3.1** Run `pytest tests/test_d14_obb_inference.py -q` — verify new tests pass
- [ ] **T3.2** Run `pytest -q` — verify all 107+ existing + new tests pass
- [ ] **T3.3** Write `simulation/reports/d14_obb_inference_audit.md` with:
  - Implementation summary
  - Test results (exact pass count)
  - CLI usage examples
  - Any deviations from spec

### T4: Update Codebase Memory Index

- [ ] **T4.1** Run `codebase-memory` skill to update repository source file index (excluding D:)

---

## Task Dependencies

```
T1.1 → T1.2 → T1.3 → T1.4 → T1.5
                ↓
T2.1 ← T2.2 ← T2.3 ← T2.4 ← T2.5 ← T2.6 (all depend on T1 complete)
                ↓
T3.1 → T3.2 → T3.3
                ↓
T4.1
```

---

## Estimated Effort

| Task | Est. Time |
|------|-----------|
| T1: Core implementation | 2-3 hours |
| T2: Unit tests | 1-2 hours |
| T3: Verification & audit | 30 min |
| T4: Memory index update | 5 min |
| **Total** | **~4-5 hours** |

---

## Completion Criteria

- [ ] `simulation/inference_obb.py` exists and runs via CLI
- [ ] `tests/test_d14_obb_inference.py` exists and all tests pass
- [ ] `pytest -q` shows 107+ existing + new tests passing
- [ ] `simulation/reports/d14_obb_inference_audit.md` created
- [ ] Codebase memory index updated