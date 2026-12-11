# Feature Specification: D13 YOLO11-OBB Baseline Training, Colab Export & Evaluation Pipeline

**Feature Branch**: `005-yolo11-obb-baseline-training`  
**Created**: 2026-12-11  
**Status**: Ready for implementation  
**Input**: D13 from `tracesort_ai_abbas_coding_agent_roadmap_v3_4.md` and D12 dataset under `D:\TraceSort-Data\datasets\taco_v34\obb\`.

## User Scenarios & Testing

### User Story 1 - Train and Evaluate YOLO11-OBB Baseline on D12 OBB Dataset (P1)
As Abbas, I need a robust training and evaluation script (`simulation/train_obb.py`) and a Google Colab notebook (`simulation/notebooks/d13_yolo11_obb_colab.ipynb`) to train `yolo11n-obb.pt` on the 5-stream TACO dataset, strictly enforcing `D:` drive path isolation (`D:\TraceSort-Data\runs\d13_obb_baseline\` and `D:\TraceSort-Data\models\yolo11n_obb_v34\`), extracting `mAP@50`, `mAP@50-95`, and per-class AP (highlighting `residue_debris` / broken glass safety recall), and supporting offline `--dry-run` testing.

**Independent Test**: Run unit tests in `tests/test_d13_obb_training.py` verifying `data.yaml` schema, CLI argument parsing, strict `D:` path enforcement, metrics JSON schema, and offline `--dry-run` execution.

**Acceptance Scenarios**:
1. Given `D:\TraceSort-Data\datasets\taco_v34\obb\data.yaml`, when validated, then it specifies `nc: 5` and the correct 5 operational stream names.
2. Given `simulation/train_obb.py`, when run with `--dry-run` or offline mode, then ultralytics is gracefully handled or mocked so unit tests pass reliably without downloading heavy weights or crashing.
3. Given training/evaluation runs, when weights and metrics are saved, then they are written strictly under `D:\TraceSort-Data\runs\d13_obb_baseline\` and `D:\TraceSort-Data\models\yolo11n_obb_v34\`, with zero artifact writes to `C:`.
4. Given evaluation outputs, when parsed, then metrics JSON contains `mAP50`, `mAP50_95`, and per-class metrics with particular emphasis on `residue_debris`.

## Requirements

### Functional Requirements
- **FR-001**: Load dataset configuration from `D:\TraceSort-Data\datasets\taco_v34\obb\data.yaml` (`nc: 5`: `residue_debris`, `rigid_plastics`, `soft_plastics`, `cardboard_paper`, `metals`).
- **FR-002**: Implement training and evaluation script `simulation/train_obb.py` supporting `yolo11n-obb.pt` with clean CLI flags (`--data`, `--epochs`, `--imgsz`, `--batch`, `--device`, `--project`, `--name`, `--dry-run`).
- **FR-003**: Enforce strict `D:` drive isolation: save all runs, weights (`best.pt`, `last.pt`), and metrics JSON under `D:\TraceSort-Data\runs\d13_obb_baseline\` and export production weights to `D:\TraceSort-Data\models\yolo11n_obb_v34\`. Never write large artifacts to `C:`.
- **FR-004**: Create Google Colab training notebook `simulation/notebooks/d13_yolo11_obb_colab.ipynb` for T4 GPU training, Drive mounting, dataset unzipping, training, and metrics export.
- **FR-005**: Write technical audit summary to `simulation/reports/d13_obb_training_audit.md`.
- **FR-006**: Create unit tests in `tests/test_d13_obb_training.py` and ensure all tests pass.
