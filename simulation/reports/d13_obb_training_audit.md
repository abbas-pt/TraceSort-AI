# D13 Technical Audit Report: YOLO11-OBB Baseline Training & Evaluation

**Task ID**: D13  
**Feature**: YOLO11-OBB Baseline Training, Colab Export & Evaluation Pipeline  
**Date**: 2026-12-11  
**Author**: Abbas Lotfi (Coding Agent)

## 1. Executive Summary
Task D13 establishes the training, evaluation, and export pipeline for `YOLO11n-OBB` on the 5-stream TACO dataset (`taco_v34`). Strict drive isolation (`D:\TraceSort-Data`) is enforced across all training runs, weights, metrics, and exports. A Google Colab notebook is provided for free T4 GPU training, alongside a robust CLI training script and comprehensive pytest test suite.

## 2. Dataset & Taxonomy Configuration
- **Dataset Path**: `D:\TraceSort-Data\datasets\taco_v34\obb\`
- **Classes (`nc: 5`)**:
  0. `residue_debris` (Includes Broken glass safety recall / residue items)
  1. `rigid_plastics` (Bin 1)
  2. `soft_plastics` (Bin 2)
  3. `cardboard_paper` (Bin 3)
  4. `metals` (Bin 4)

## 3. Conveyor Top-Down OBB Data Augmentation Parameters
To ensure robust domain adaptation from synthetic/TACO waste images to conveyor top-down transport, the following hyperparameters are configured in `simulation/train_obb.py` and `simulation/notebooks/d13_yolo11_obb_colab.ipynb`:

| Hyperparameter | Value | Description |
|----------------|-------|-------------|
| `epochs` | 60 | Total training epochs (with patience=15) |
| `degrees` | 180.0 | Full rotational invariance for items on conveyor |
| `flipud` | 0.5 | Vertical flip probability |
| `fliplr` | 0.5 | Horizontal flip probability |
| `scale` | 0.5 | Image scaling gain (±50%) |
| `translate` | 0.1 | Image translation (+-10%) |
| `shear` | 2.0 | Shear angle (degrees) |
| `mosaic` | 1.0 | Mosaic augmentation probability |
| `mixup` | 0.1 | Mixup augmentation probability |
| `close_mosaic` | 10 | Disable mosaic in final 10 epochs for stable convergence |
| `hsv_h` | 0.015 | HSV-Hue image fraction |
| `hsv_s` | 0.6 | HSV-Saturation image fraction |
| `hsv_v` | 0.4 | HSV-Value image fraction |
| `patience` | 15 | Early stopping patience epochs |
| `save` | True | Save train checkpoints |

## 4. Pipeline Architecture & Storage Isolation
- **Training Script**: `simulation/train_obb.py`
  - Enforces strict `D:` drive path checks.
  - Supports `--dry-run` for offline unit testing without heavy dependencies or GPU requirements.
  - Saves run artifacts and weights strictly under `D:\TraceSort-Data\runs\d13_obb_baseline\`.
  - Exports production weights to `D:\TraceSort-Data\models\yolo11n_obb_v34\best.pt`.
- **Google Colab Notebook**: `simulation/notebooks/d13_yolo11_obb_colab.ipynb`
  - Configured for free T4 GPU instance.
  - Mounts Google Drive, unzips dataset, trains `yolo11n-obb.pt` with full augmentation suite, and exports metrics JSON & checkpoints to Drive.

## 5. Verification & Unit Tests
- Unit tests implemented in `tests/test_d13_obb_training.py` verify:
  - `data.yaml` structure and `nc: 5`.
  - CLI argument parsing and strict `D:` path enforcement (rejecting `C:` paths).
  - Offline `--dry-run` execution and metrics JSON schema (`mAP50`, `mAP50_95`, per-class AP).
