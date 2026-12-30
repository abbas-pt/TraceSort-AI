# D13 Google Colab Training Notebook (`simulation/notebooks/d13_yolo11_obb_colab.ipynb`)

This directory contains the Google Colab Jupyter notebook used for OBB retraining on a free T4 GPU.

> **Retraining phase (TACO + ZeroWaste, prerequisites P1/P2/P3/P5, branch `Abbas`):**
> the notebook trains `yolo26s-obb.pt` (approved D13 deviation; roadmap baseline remains `YOLO11n-OBB`)
> on a merged `nc: 5` TACO + ZeroWaste YOLO-OBB dataset. `fl_gamma` stays omitted because the YOLO26
> training API does not support it (approved D12 deviation: Focal Loss is deferred in favour of
> `TACO + ZeroWaste` data balancing, targeted conveyor augmentations and `cls` loss weighting).
> ZeroWaste is downloaded/extracted inside Colab only (`/content/` + Drive); nothing is fetched locally.

## Notebook Structure (`d13_yolo11_obb_colab.ipynb`)

1. **Environment Setup & GPU Check**: verify PyTorch CUDA availability, mount Google Drive (`/content/drive`), install `ultralytics` and the optional `albumentations` package.
2. **Repo Clone (branch `Abbas`)**: clone `TraceSort-AI` into `/content/TraceSortAI` so `simulation.obb_converter` / `simulation.dataset_split` / `simulation.train_obb` are importable inside Colab.
3. **Config**: `MODEL_NAME` (`yolo26s-obb.pt`), `CLS=2.0`, `FREEZE=None`, `SAVE_PERIOD=5`, `HAMMING_THRESHOLD=6`, `SCENE_PREFIX_PARTS=1`.
4. **ZeroWaste Fetch (Colab only)**: extract `zerowaste.zip` from Drive (`raw/zerowaste/`) or download from an optional `ZEROWASTE_URL` into `/content/zerowaste`.
5. **TACO OBB Extraction**: unzip the existing `D: TraceSort-Data` mirror (`datasets/obb.zip`) into `/content/datasets/taco_v34/obb/`.
6. **P2 ZeroWaste → 5-stream OBB**: convert ZeroWaste COCO-polygon annotations to YOLO-OBB label lines using `map_zerowaste_class` (unknown classes fail loudly).
7. **P1 / T-4 Merge + Scene-Disjoint / dHash Hamming Split**: merge TACO + ZeroWaste, group ZeroWaste frames per video sequence (`scene_group_key`) and cluster near-duplicate frames (`hamming_threshold=6`), then write the `70/15/15` split, `data.yaml` (`nc: 5`) and a compact `split_manifest.json` (split counts, SHA-256 + dHash summaries, class histogram) for Reza's zero-leakage certificate.
8. **Optional Conveyor Augmentations (Reza)**: guarded `albumentations` cell built on `simulation.train_obb.build_conveyor_augmentations()` — horizontal motion blur, dark conveyor-background CutMix and colour jitter; skipped cleanly when `albumentations` is absent.
9. **Training (P5 safe resume)**: `cls=2.0`, optional `freeze`, `save_period=5`, and Drive auto-resume (`resume=True` only when `weights/last.pt` exists).
10. **Artifacts & Export**: `results.csv`, checkpoint SHA-256 (best/last), `split_manifest.json` and a zip bundle ready to download back to `D:\TraceSort-Data`.

