# Step 6 & Step 7 Two-Stage Pipeline Evidence Report

**Task:** Step 6 & 7 Evidence Documentation (Track B: Direct Implementation & Validation)  
**Date:** 2026-12-31  
**Status:** Completed (Honest Empirical Benchmarking, Class-Index Fix, & Gate Sign-off)

---

## 1. Frozen Model Artifacts (`D:\TraceSort-Data\models\`)
Per project protocol and Reza's handoff approvals, the two-stage model weights and exports reside outside Git on `D:\TraceSort-Data\models\`:

- **Stage-1 Object Detector (`step3_1cls_ft_zw/best.pt`):**
  * Architecture: **`yolo26s-obb`** trained on 1-class industrial ZeroWaste dataset (`object`).
  * Validation Metrics: `mAP50 = 0.627`, `mAP50-95 = 0.354`, `Precision = 0.681`, `Recall = 0.633`.
  * ONNX Export: `best_320.onnx` (`imgsz=320`) generated for CPU acceleration benchmarking.

- **Stage-2 Fine-Grained Classifier (`step5_effnet_b0_crops_v2/best.pt`):**
  * Architecture: EfficientNet-B0 trained on 5-stream cropped waste patches.
  * Validation Metrics: Accuracy = `0.8761`, Balanced Accuracy = `0.7903`, Macro F1 = `0.7932`.
  * **Gate Checks & Waivers:** Stage-2 own gate checks explicitly state **failed-but-waived (frozen per Reza's approval in `for you.docx`)**:
    - Macro-F1 = `0.7932 < 0.82` (target 0.82)
    - Rigid plastics F1 = `0.6858 < 0.70` (target 0.70)
    - Metals F1 = `0.6929 < 0.70` (target 0.70)
  * Per-Class F1 Breakdown:
    - `cardboard_paper`: `0.9444`
    - `soft_plastics`: `0.8248`
    - `residue_debris`: `0.8182`
    - `metals`: `0.6929`
    - `rigid_plastics`: `0.6858`

---

## 2. Critical Class-Order Bug Fix (`TS-1`)
- **Discovery:** An independent Pre-Week 9 audit confirmed a critical class-index mismatch (`TS-1`) in `step5_effnet_b0_crops_v2/best.pt`.
- **Root Cause:** `ckpt['val_metrics']['class_names']` is in alphabetical `ImageFolder` order (`['cardboard_paper', 'metals', 'residue_debris', 'rigid_plastics', 'soft_plastics']`), which did **not** match roadmap stream order (`0: residue_debris, 1: rigid_plastics, 2: soft_plastics, 3: cardboard_paper, 4: metals`).
- **Resolution:** Implemented dynamic index-to-stream mapping in `simulation/two_stage_pipeline.py` reading `ckpt['val_metrics']['class_names']` directly and raising a `ValueError` for unknown names, ensuring fail-closed safety and correct stream routing.

---

## 3. Step 6 CPU Latency Benchmark Results & Roadmap Citation
- **Roadmap Citation:** Aligned with Roadmap **`v3.4`** (with `v3.5` pipeline integration references).
- **Environment & Hardware:** Benchmarked on CPU, `imgsz=320`, using `simulation/notebooks/bench_step6_latency.py` (`synthetic-crops=4` fallback vs real detector):

| Backend / Weight Format | Stage-1 OBB (ms) | Rectified Crop (ms) | Stage-2 Classifier (ms) | Total Mean (ms) | p95 Latency (ms) | Budget `<= 50.0 ms` (§ SR-03) |
|---|---|---|---|---|---|---|
| **PyTorch (`.pt`)** | 109.77 | 44.85 | 288.71 | **443.34** | **555.36** | **FAIL** |
| **ONNX (`.onnx` + `.pt`)** | 79.83 | 39.10 | 251.88 | **370.82** | **453.18** | **FAIL** |

### Key Findings & Runtime Risk Analysis:
1. **Bottleneck:** Unquantized CPU inference is heavily bottlenecked by the Stage-2 `EfficientNet-B0` forward pass (~252-288 ms).
2. **ONNX Speedup:** Yields ~27% latency reduction for detection, but total latency (~370 ms) exceeds the 50.0 ms real-time requirement on unaccelerated CPU hardware (recorded as a hardware/runtime risk).

---

## 4. Test Suite Verification
All associated unit tests and pipeline validation suites pass successfully:
- `pytest tests/test_build_crops_224.py` — **PASSED**
- `pytest tests/test_train_classifier.py` — **PASSED**
- `pytest tests/test_two_stage_pipeline.py` — **PASSED**

