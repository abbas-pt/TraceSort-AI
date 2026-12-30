# Week 6 — Step 1 (`C4` / `W-1`) Pre-Retraining OBB Diagnostic Report

**Generated UTC:** 2026-12-18T08:27:59Z  
**Scope:** Read-only diagnostic analysis of the baseline YOLO11n-OBB model (`best.pt`) on the `taco_v34` validation split before Week 6 retraining.  
**Provenance:** Inferences computed against `D:\TraceSort-Data\datasets\taco_v34\obb\val` using weights `D:\TraceSort-Data\models\yolo11n_obb_v34\best.pt`. Metric definitions adhere strictly to Gate 4 (`simulation.eval_obb_final`).

---

## 1. Executive Summary & Objectives

The primary objective of Step `W-1` (Gate 4 Pre-Retraining Diagnostic) is to decouple **localization error** from **classification error** for the baseline YOLO11n-OBB model (`d13_obb_baseline`). 

Key findings from the diagnostic run:
1. **Class-Agnostic OBB AP@0.5 (`38.02%`)** vs. **5-Stream mAP@0.5 (`20.50%`)**: The detector successfully locates 55.36% of ground-truth oriented bounding boxes at $\text{IoU} \ge 0.5$, but suffers severe classification degradation. When a box is successfully localized, its class label is correct only **53.23%** of the time.
2. **Extreme False-Positive Inflation on `residue_debris`**: `residue_debris` exhibits an 8.0× prediction inflation (2,058 predictions for 257 ground truths), driven overwhelmingly by background confusion (1,960 false positives from background clutter), resulting in a precision of just **3.30%**.
3. **Week 6 Retraining Roadmap**: To overcome these bottlenecks, Week 6 Colab retraining will transition from `yolo11n-obb` to `yolo11s-obb`/`yolo11m-obb`, extend training epochs to 150–200, enforce frequent checkpointing (`save_period=5`), and rebalance classification loss / focal loss parameters.

---

## 2. Training Curve & Checkpoint Analysis (`best.pt`)

Inspection of the checkpoint metadata from `D:\TraceSort-Data\models\yolo11n_obb_v34\best.pt` revealed the following training recipe and metrics:

### Training Arguments (`train_args`)
* **Model Architecture:** `yolo11n-obb.pt` (Nano OBB)
* **Dataset Config:** `/content/datasets/data.yaml` (`taco_v34` 5-stream OBB)
* **Epochs / Patience:** 60 epochs / patience 15 (Early stopped or completed)
* **Batch Size / Image Size:** Batch size = 16, `imgsz` = 640
* **Optimizer / LR:** AdamW, initial LR (`lr0`) = $1.111 \times 10^{-3}$, final LR fraction (`lrf`) = $0.01$, warmup epochs = 3.0
* **Loss Weights:** Box loss (`box`) = 7.5, Class loss (`cls`) = 0.5, DFL loss (`dfl`) = 1.5
* **Augmentations:** Degrees = 180.0°, Mosaic = 1.0, Mixup = 0.1, Close mosaic = 10 epochs
* **Checkpointing:** `save_period = -1` (Only `best.pt` and `last.pt` saved)

### Final Training Metrics (`train_metrics`)
* **Precision (Box):** `0.3238`
* **Recall (Box):** `0.2916`
* **mAP@0.5 (Box):** `0.2484`
* **mAP@0.5:0.95 (Box):** `0.1276`
* **Validation Losses:**
  * Box Loss (`val/box_loss`): `1.3909`
  * Class Loss (`val/cls_loss`): `2.1613` (Significantly elevated relative to box loss, indicating classification difficulty)
  * DFL Loss (`val/dfl_loss`): `1.4886`
  * Angle Loss (`val/angle_loss`): `0.1540`

---

## 3. Localization vs. Classification Mismatch

To isolate spatial localization quality from semantic class assignment, we evaluated the validation set under two distinct configurations:

| Evaluation Mode | Metric | Value | Interpretation |
| :--- | :--- | :---: | :--- |
| **Class-Agnostic OBB** | AP@0.5 | **38.02%** | Pure spatial alignment ($\text{IoU} \ge 0.5$ across collapsed classes) |
| **5-Stream OBB** | mAP@0.5 | **20.50%** | Standard multi-class evaluation (matches Gate 4 record) |
| **Localization Efficiency** | Recall / Precision | **55.36% / 10.52%** | 387 of 699 GT boxes matched against 3,677 total predictions |
| **Conditional Class Accuracy** | Accuracy | **53.23%** | Correct class assignment *given* a successfully localized box |

**Conclusion:** The nano model (`yolo11n-obb`) possesses non-trivial geometric localization capability (38.02% class-agnostic AP@0.5, over 55% GT recall), but its classification head (`cls_loss = 2.16`) fails to discriminate between visually overlapping waste categories and background clutter.

---

## 4. Per-Class Performance & False-Positive Analysis

Detailed breakdown across the 5 waste streams on the validation split (225 images, 699 ground truths, 3,677 predictions):

| Stream Name | Ground Truths (GT) | Predictions (Pred) | True Positives (TP) | False Positives (FP) | Precision | Recall | False Positive Rate (FPR) | Dominant FP Source |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **residue_debris** | 257 | 2,058 | 68 | 1,990 | 3.30% | 26.46% | 96.70% | Background (1,960) |
| **rigid_plastics** | 174 | 585 | 54 | 531 | 9.23% | 31.03% | 90.77% | Background (490) |
| **soft_plastics** | 118 | 611 | 39 | 572 | 6.38% | 33.05% | 93.62% | Background (516) |
| **cardboard_paper** | 66 | 204 | 14 | 190 | 6.86% | 21.21% | 93.14% | Background (169) |
| **metals** | 84 | 219 | 31 | 188 | 14.16% | 36.90% | 85.84% | Background (155) |

### Deep Dive: `residue_debris` Anomaly
* **Prediction Inflation:** 8.01× ratio of predictions to ground truths (2,058 pred vs 257 GT).
* **Background Flooding:** 1,960 out of 1,990 false positives originate from background regions where the model detects fragmented debris textures in empty conveyor/bin areas.
* **Class Confusion:** When `residue_debris` ground truths are misclassified, they are most frequently absorbed by `soft_plastics` (21 instances) and `rigid_plastics` (11 instances), reflecting semantic overlap between amorphous residue and flexible packaging.

---

## 5. 5×5 Detection Confusion Matrix

Greedy IoU matching ($\text{IoU} \ge 0.5$) mapping Ground Truth classes (rows) to Prediction classes (columns), including the synthetic `background` row/column for missed and spurious detections:

| GT \ Pred | residue_debris | rigid_plastics | soft_plastics | cardboard_paper | metals | background (Missed) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **residue_debris** | **68** | 11 | 21 | 5 | 4 | 148 |
| **rigid_plastics** | 13 | **54** | 16 | 4 | 13 | 74 |
| **soft_plastics** | 8 | 10 | **39** | 12 | 6 | 43 |
| **cardboard_paper** | 6 | 6 | 15 | **14** | 10 | 15 |
| **metals** | 3 | 14 | 4 | 0 | **31** | 32 |
| **background (Spurious)** | 1,960 | 490 | 516 | 169 | 155 | 0 |

---

## 6. Concrete Week 6 Colab Retraining Recommendations

Based on the empirical diagnostics above, the following parameter adjustments and pipeline upgrades are mandated for Week 6 Colab retraining:

1. **Model Architecture Upgrade:**
   * Migrate from `yolo11n-obb.pt` to `yolo11s-obb.pt` (Small) or `yolo11m-obb.pt` (Medium) to increase network capacity for fine-grained feature discrimination.
2. **Resolution & Image Size (`imgsz`):**
   * Retain `imgsz=640` as baseline, but configure an ablation run at `imgsz=1024` if Colab T4/A100 VRAM permits, to better resolve small `residue_debris` and thin `metals`/`cardboard_paper`.
3. **Training Duration & Schedule:**
   * Increase epochs from 60 to **150–200 epochs** (with early stopping patience = 30) to allow proper convergence of the classification head.
   * Enable cosine learning rate scheduling (`cos_lr=True`).
4. **Loss Function & Hyperparameter Tuning:**
   * Increase class loss weight (`cls`) from `0.5` to **`1.5` or `2.0`** to heavily penalize classification confusion.
   * Explore Focal Loss (`gamma=2.0`) in Ultralytics training args to suppress background false positives on `residue_debris`.
5. **Checkpointing & Artifact Persistence:**
   * Explicitly set `save_period=5` to persist model checkpoints every 5 epochs (fixing the previous `save_period=-1` omission which limited mid-training analysis).
   * Ensure `results.csv`, `args.yaml`, and `confusion_matrix.png` are saved directly under the Google Drive run directory.

---

## 7. Post-Retraining Checkpoint Note (Saved `yolo26s-obb` Checkpoint)

- **Focal loss NOT applied (D12 unmet):** `fl_gamma=2.0` is **not present in the saved
  `yolo26s-obb` checkpoint's `train_args`** (`simulation/reports/w6_d1_obb_diagnostic.json`).
  The checkpoint records only `cls: 2.0` (no focal-loss argument), so focal loss was not
  applied for the retraining run and D12 remains **unmet**, despite `simulation/train_obb.py`
  and `simulation/notebooks/d13_yolo11_obb_colab.ipynb` requesting `fl_gamma=2.0`.
- **Three `mAP@0.5` figures, three different sources (not interchangeable):**
  - **`30.19%`** — Colab `yolo26s-obb` training metrics (`metrics/mAP50(B) = 0.30188` in the saved checkpoint `train_metrics`).
  - **`25.63%`** — diagnostic JSON for that same `yolo26s-obb` checkpoint (`summary.classwise_map50 = 0.256274`).
  - **`20.50%`** — this diagnostic Markdown's `yolo11n-obb` nano baseline figure (matches the Gate 4 record).
- **Approved exception / baseline-vs-retrain diff:** the Week 6 edits to `simulation/train_obb.py`
  and `d13_yolo11_obb_colab.ipynb` were made for the retraining run and are to be tracked
  explicitly as an approved exception / baseline-vs-retrain diff (baseline remains `yolo11n-obb`).
