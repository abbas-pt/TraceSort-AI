# Plan: YOLO11-OBB Inference Engine, Grasp Angle Extraction & Safety Routing

**Task ID:** D14  
**Spec:** `spec.md`  
**Track:** B (Direct Implementation) — Spec Kit artifacts for documentation only

---

## Implementation Approach

### Phase 1: Core Inference Module (`simulation/inference_obb.py`)

1. **DetectionRecord dataclass** — frozen dataclass with all required fields, compatible with `contracts.py` PickAndPlaceCommand schema.
2. **OBBInferenceEngine class** — encapsulates model loading, inference, and post-processing:
   - `weights_path` resolution with fallback chain: production → base → mock
   - `predict(source)` method accepting file, dir, glob, webcam, video
   - Internal `_postprocess_obb_results()` converting Ultralytics OBB output to DetectionRecord list
   - Grasp angle extraction from 4-corner normalized coordinates
   - Gripper symmetry normalization `[-π/2, π/2]`
   - Safety routing logic (stream_id==0 or conf<0.55 → hazard)
3. **CLI entrypoint** — argparse with all required flags, strict D: drive output enforcement
4. **Mock predictor** — deterministic synthetic detections for `--mock` mode (no Ultralytics dependency)

### Phase 2: Output & Path Management

- Reuse `enforce_d_drive_path` from `train_obb.py` for all output paths
- Create run directory: `D:\TraceSort-Data\runs\d14_obb_inference\{timestamp}\`
- Save JSON Lines: `detections.jsonl` (one DetectionRecord per line)
- Save annotated images (if not mock): `annotated_{frame_idx}.jpg`

### Phase 3: Unit Tests (`tests/test_d14_obb_inference.py`)

- OBB corner-to-angle & center geometry math
- Gripper angle normalization `[-π/2, π/2]`
- Hazard routing: `stream_id==0` and low-confidence → `is_hazard=True`, `target_bin=0`
- Contracts compatibility: DetectionRecord → PickAndPlaceCommand field mapping
- D: drive enforcement: outputs strictly under `D:\TraceSort-Data\runs\d14_obb_inference\`
- Offline `--mock` CLI inference

### Phase 4: Verification & Audit Report

- Run full test suite: `pytest -q` (target: 107 existing + new D14 tests pass)
- Write `simulation/reports/d14_obb_inference_audit.md` technical summary

---

## File Changes

| File | Action |
|------|--------|
| `simulation/inference_obb.py` | Create new (main implementation) |
| `tests/test_d14_obb_inference.py` | Create new (unit tests) |
| `simulation/reports/d14_obb_inference_audit.md` | Create new (audit report) |
| `specs/006-yolo11-obb-inference-grasp/spec.md` | Created (this spec) |
| `specs/006-yolo11-obb-inference-grasp/plan.md` | This file |
| `specs/006-yolo11-obb-inference-grasp/tasks.md` | Task breakdown |

---

## Dependencies

- `ultralytics` (optional, only for real inference; `--mock` works without)
- `numpy` (already in project)
- `simulation.contracts` (for PickAndPlaceCommand compatibility)
- `simulation.train_obb.enforce_d_drive_path` (reuse path enforcement)
- `simulation.obb_converter.OBB_STREAM_NAMES` (stream name mapping)

---

## Risk Mitigation

| Risk | Mitigation |
|------|------------|
| Ultralytics not installed in CI | `--mock` mode provides deterministic synthetic output without any ML deps |
| Model weights not yet trained | Fallback chain: production `best.pt` → base `yolo11n-obb.pt` → mock |
| D: drive not available | `enforce_d_drive_path` raises clear error; tests use tmp_path on D: |
| OBB output format changes | Parse both `obb.xyxyxyxy` (8-vector) and `obb.xywhr` (cx,cy,w,h,angle) formats |

---

## Acceptance Verification

1. `python -m simulation.inference_obb --source test.jpg --mock --output-dir D:\TraceSort-Data\runs\d14_obb_inference\test_run` → produces valid JSON Lines
2. `pytest tests/test_d14_obb_inference.py -q` → all tests pass
3. `pytest -q` → 107+ existing + new tests pass
4. `simulation/reports/d14_obb_inference_audit.md` exists with technical summary