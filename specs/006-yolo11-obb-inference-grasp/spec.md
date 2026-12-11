# Spec: YOLO11-OBB Inference Engine, Grasp Angle Extraction & Safety Routing

**Task ID:** D14  
**Roadmap Week:** 3 (Gate 3)  
**Track:** B (Direct Implementation & Validation) — *Note: User requested Track A artifacts for documentation completeness*  
**Status:** Draft

---

## 1. Context & Motivation

D13 produced a trained YOLO11n-OBB model checkpoint at `D:\TraceSort-Data\models\yolo11n_obb_v34\best.pt` (or dry-run dummy). D14 builds the **inference engine** that:

- Loads the trained weights (with graceful fallback to base `yolo11n-obb.pt` or a deterministic `--mock` predictor for offline/CI tests).
- Runs oriented bounding box inference on image sources (files, directories, webcam, video).
- Parses OBB output (4-corner normalized coordinates or `cx, cy, w, h, angle`) into **standardized detection records** compatible with `simulation/contracts.py` (`PickAndPlaceCommand` schema v3.1).
- Extracts **grasp geometry**: center point, principal-axis angle normalized to gripper symmetry `[-π/2, π/2]`.
- Enforces **safety routing**: `stream_id == 0` (residue_debris) or confidence `< 0.55` → `is_hazard = True`, routes to residue bin 0, bypasses actuation.
- Writes inference JSON and annotated outputs strictly under `D:\TraceSort-Data\runs\d14_obb_inference\`.

This delivers the **interim mAP@0.5 ≥ 80%** evidence required for Gate 3.

---

## 2. Requirements

### 2.1 Functional Requirements

| ID | Requirement | Priority |
|----|-------------|----------|
| FR-1 | Load YOLO11-OBB weights from `D:\TraceSort-Data\models\yolo11n_obb_v34\best.pt` by default; fallback to `yolo11n-obb.pt` if missing; support `--mock` for deterministic offline inference. | Must |
| FR-2 | Accept `--source` (image path, directory, glob, webcam index, video file) and run batched inference with `--conf`, `--iou`, `--device` thresholds. | Must |
| FR-3 | Parse Ultralytics OBB results (xyxyxyxy normalized 8-vector or `cx, cy, w, h, angle`) into detection records with: `stream_id (0..4)`, `stream_name`, `confidence`, `center_px (cx, cy)`, `center_norm`, `grasp_angle_rad`, `grasp_angle_deg`, `is_hazard`. | Must |
| FR-4 | Normalize grasp angle to gripper symmetry range `[-π/2, π/2]` (principal axis of OBB, accounting for 180° symmetry of parallel-jaw suction gripper). | Must |
| FR-5 | Set `is_hazard = True` iff `stream_id == 0` (residue_debris) OR `confidence < 0.55`. Hazardous detections route to residue bin 0 and are excluded from pick commands. | Must |
| FR-6 | Output detection records as JSON Lines compatible with `contracts.py` field names (e.g., `obb_theta_rad`, `confidence`, `target_bin` mapping). | Must |
| FR-7 | Save annotated images and JSON Lines output under `D:\TraceSort-Data\runs\d14_obb_inference\{run_name}\` with strict D: drive enforcement. | Must |
| FR-8 | CLI supports `--dry-run` / `--mock` mode that emits synthetic detections without requiring model weights or Ultralytics install. | Must |

### 2.2 Non-Functional Requirements

| ID | Requirement |
|----|-------------|
| NFR-1 | Strict D: drive path enforcement for all outputs (reuse `enforce_d_drive_path` from `train_obb.py`). |
| NFR-2 | Inference latency ≤ 50 ms/frame (end-to-end pipeline budget per roadmap). |
| NFR-3 | Zero external dependencies for `--mock` mode (runs in CI without GPU/weights). |
| NFR-4 | Code passes `pytest -q` with existing 107 tests + new D14 tests. |

---

## 3. Interface Specification

### 3.1 CLI (`simulation/inference_obb.py`)

```bash
python -m simulation.inference_obb \
    --source <path|dir|glob|0|video.mp4> \
    --weights D:\TraceSort-Data\models\yolo11n_obb_v34\best.pt \
    --conf 0.25 \
    --iou 0.45 \
    --device 0 \
    --output-dir D:\TraceSort-Data\runs\d14_obb_inference\run_001 \
    --mock  # optional: deterministic synthetic detections
```

### 3.2 Python API

```python
from simulation.inference_obb import OBBInferenceEngine, DetectionRecord

engine = OBBInferenceEngine(
    weights_path=Path(r"D:\TraceSort-Data\models\yolo11n_obb_v34\best.pt"),
    conf=0.25,
    iou=0.45,
    device="0",
    mock=False,
)

detections: list[DetectionRecord] = engine.predict(source="path/to/image.jpg")
# Each DetectionRecord has:
#   stream_id: int
#   stream_name: str
#   confidence: float
#   center_px: tuple[float, float]
#   center_norm: tuple[float, float]
#   corners_norm: tuple[float, ...]  # 8 values x1 y1 x2 y2 x3 y3 x4 y4
#   grasp_angle_rad: float
#   grasp_angle_deg: float
#   is_hazard: bool
#   target_bin: int  # 0 for hazard/residue, 1-4 for sort bins
```

### 3.3 DetectionRecord Dataclass (contracts.py compatible)

```python
@dataclass(frozen=True)
class DetectionRecord:
    stream_id: int                    # 0..4
    stream_name: str                  # "residue_debris", "rigid_plastics", ...
    confidence: float                 # 0.0..1.0
    center_px: tuple[float, float]    # (cx, cy) in pixels
    center_norm: tuple[float, float]  # (cx, cy) normalized 0..1
    corners_norm: tuple[float, ...]   # 8 normalized coords
    grasp_angle_rad: float            # [-pi/2, pi/2]
    grasp_angle_deg: float            # [-90, 90]
    is_hazard: bool                   # True if stream_id==0 or confidence<0.55
    target_bin: int                   # 0 for hazard, 1..4 for sort bins
    obb_theta_rad: float              # alias for grasp_angle_rad (contracts.py field)
```

---

## 4. Algorithm: Grasp Angle Extraction from OBB Corners

Given 4 normalized corners `(x1,y1, x2,y2, x3,y3, x4,y4)` in **clockwise order** (as produced by `obb_converter.py`):

1. Compute center: `cx = mean(xi)`, `cy = mean(yi)`.
2. Compute edge vectors for two adjacent edges:
   - `e1 = (x2-x1, y2-y1)`
   - `e2 = (x3-x2, y3-y2)`
3. Select the **longer edge** as the principal axis (major side of OBB).
4. Angle of principal axis: `theta = atan2(e_y, e_x)` ∈ `[-π, π]`.
5. **Normalize to gripper symmetry** `[-π/2, π/2]`:
   - While `theta > π/2`: `theta -= π`
   - While `theta < -π/2`: `theta += π`
   (This accounts for 180° rotational symmetry of the parallel-jaw suction gripper.)
6. Convert to degrees: `theta_deg = degrees(theta)`.

---

## 5. Safety Routing Logic

| Condition | `is_hazard` | `target_bin` | Action |
|-----------|-------------|--------------|--------|
| `stream_id == 0` (residue_debris) | `True` | `0` | Route to residue bin, no pick |
| `confidence < 0.55` | `True` | `0` | Route to residue bin, no pick |
| Otherwise | `False` | `stream_id` (1..4) | Eligible for pick command |

---

## 6. Acceptance Criteria (Gate 3 / D14)

1. **Interim mAP@0.5 ≥ 80%** on TACO v34 test split (reported by D13 training metrics or D14 evaluation run).
2. **CLI runs successfully** with `--mock` producing valid JSON Lines output.
3. **Grasp angle normalization** verified: output angles always in `[-90°, 90°]`.
4. **Hazard routing** verified: `stream_id=0` or `conf<0.55` → `is_hazard=True`, `target_bin=0`.
5. **Contracts compatibility**: DetectionRecord fields map to `PickAndPlaceCommand` (`obb_theta_rad`, `confidence`, `target_bin`).
6. **D: drive enforcement**: All outputs written under `D:\TraceSort-Data\runs\d14_obb_inference\`.
7. **All tests pass**: Existing 107 tests + new D14 tests via `pytest -q`.

---

## 7. Out of Scope

- Full 8-stage RGB-D/PCA grasp pipeline (D21–D22).
- DLS IK solving or robot daemon integration (D16, D09).
- Active learning cache or confusion matrix UI (Reza's Gate 3 deliverables).
- Training or hyperparameter tuning (D13 complete).