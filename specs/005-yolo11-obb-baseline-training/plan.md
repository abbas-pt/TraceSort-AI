# Implementation Plan: D13 YOLO11-OBB Baseline Training, Colab Export & Evaluation Pipeline

## Technical Context
- **Language**: Python 3.10+
- **Libraries**: Ultralytics (YOLO11-OBB), PyTorch, NumPy, Pytest
- **Storage**: Strict `D:\TraceSort-Data` drive isolation (no artifacts on `C:`)
- **Dataset**: `D:\TraceSort-Data\datasets\taco_v34\obb\` (`nc: 5`, 5 operational streams)

## Constitution & Safety Check
- Zero-budget execution ($0.00, local simulation + free Colab T4).
- Heavy storage strictly on `D:\TraceSort-Data`.
- Pytest verification for all code tasks.

## Phase 0: Research & Design (`research.md`)
- Ultralytics YOLO OBB API (`YOLO("yolo11n-obb.pt")`, `.train()`, `.val()`)
- Dry-run / mock strategy for offline pytest execution.
- Metrics extraction schema (`mAP@50`, `mAP@50-95`, per-class AP).

## Phase 1: Data Model & Contracts (`data-model.md`, `contracts/`)
- Training config & CLI argument schema.
- Metrics JSON schema.

## Phase 2: Implementation Tasks (`tasks.md`)
- T001: Create `simulation/train_obb.py` with CLI parser, strict `D:` path enforcement, training, validation, and offline `--dry-run` mode.
- T002: Create Google Colab training notebook `simulation/notebooks/d13_yolo11_obb_colab.ipynb`.
- T003: Write technical audit report `simulation/reports/d13_obb_training_audit.md`.
- T004: Create unit tests in `tests/test_d13_obb_training.py`.
- T005: Run pytest suite and verify all tests pass.
