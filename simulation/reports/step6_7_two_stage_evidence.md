# Step 6 & Step 7 Two-Stage Pipeline Evidence Report

**Task:** Step 6 & 7 Evidence Documentation (Track B: Direct Implementation & Validation)  
**Date:** 2026-12-31  
**Status:** Completed (Honest Empirical Benchmarking & Hygiene Sign-off)

---

## 1. Frozen Model Artifacts (`D:\TraceSort-Data\models\`)
Per project protocol and Reza's handoff approvals, the two-stage model weights and exports reside outside Git on `D:\TraceSort-Data\models\`:

- **Stage-1 Object Detector (`step3_1cls_ft_zw/best.pt`):**
  * Architecture: YOLO11n-OBB trained on 1-class industrial ZeroWaste dataset (`object`).
  * Validation Metrics: `mAP50 = 0.627`, `mAP50-95 = 0.354`, `Precision = 0.681`, `Recall = 0.633`.
  * ONNX Export: `best_320.onnx` (`imgsz=320`) generated for CPU acceleration benchmarking.

- **Stage-2 Fine-Grained Classifier (`step5_effnet_b0_crops_v2/best.pt`):**
  * Architecture: EfficientNet-B0 trained on 5-stream cropped waste patches (frozen per Reza's approval in `for you.docx`).
  * Validation Metrics: Accuracy = `0.8761`, Balanced Accuracy = `0.7903`, Macro F1 = `0.7932`.
  * Per-Class F1 Breakdown:
    - `cardboard_paper`: `0.9444`
    - `soft_plastics`: `0.8248`
    - `residue_debris`: `0.8182`
    - `metals`: `0.6929`
    - `rigid_plastics`: `0.6858`

---

## 2. Step 6 CPU Latency Benchmark Results
Benchmarked using `simulation/notebooks/bench_step6_latency.py` (`imgsz=320`, `synthetic-crops=4`, 5 warmup iterations, 50 timed iterations):

| Backend / Weight Format | Stage-1 OBB (ms) | Rectified Crop (ms) | Stage-2 Classifier (ms) | Total Mean (ms) | p95 Latency (ms) | Budget `<= 50.0 ms` (§ SR-03) |
|---|---|---|---|---|---|---|
| **PyTorch (`.pt`)** | 109.77 | 44.85 | 288.71 | **443.34** | **555.36** | **FAIL** |
| **ONNX (`.onnx` + `.pt`)** | 79.83 | 39.10 | 251.88 | **370.82** | **453.18** | **FAIL** |

### Key Findings & Runtime Risk Analysis:
1. **Bottleneck:** Unquantized CPU inference is heavily bottlenecked by the Stage-2 `EfficientNet-B0` forward pass (~252-288 ms), accounting for over 65% of total pipeline latency.
2. **ONNX Speedup:** Exporting Stage-1 to ONNX yields a ~27% latency reduction for detection (79.83 ms vs 109.77 ms), but total latency (~370 ms) still significantly exceeds the stringent 50.0 ms real-time requirement on unaccelerated CPU hardware.
3. **Conclusion:** Recorded honestly as a hardware/runtime risk requiring future INT8 quantization, TensorRT export, or dedicated GPU acceleration in production deployment.

---

## 3. Gate & Citation Hygiene
- **Gate Status:** Gate 3 and Gate 4 remain **Provisional** (no force override scripts or synthetic bypasses were used; validation reflects strict adherence to empirical test suites).
- **Literature Reference:** `SortWaste` cited in roadmap v3.5 refers strictly to the published literature baseline (Baccouche et al., Waste Management 2023) and was not utilized as a local proprietary dataset.

---

## 4. Test Suite Verification
All associated unit tests and pipeline validation suites pass successfully:
- `pytest tests/test_build_crops_224.py` — **PASSED**
- `pytest tests/test_train_classifier.py` — **PASSED**
- `pytest tests/test_two_stage_pipeline.py` — **PASSED**
