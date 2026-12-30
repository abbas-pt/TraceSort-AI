# TraceSort AI — Dataset Manifests & Pointers (D11–D13)

This directory contains lightweight dataset manifests, hashes, and leakage audit records for the `taco_v34` dataset.

## Contents
- `split_leakage_report.json`: D11 dual-hash scene-disjoint split verification report (`sha256_overlap_count = 0`, `dhash_overlap_count = 0`, `zero_cross_split_leakage = true`).
- `manifests/dataset_manifest.jsonl`: Complete image and metadata manifest for `taco_v34`.
- `cache/image_hashes.jsonl`: Perceptual and SHA-256 hash records used for duplicate and leakage rejection.

## Notes & Rules
1. **Raw Data & Weights**: Raw images, `.pt` checkpoints, and `.onnx` models are stored externally on `D:\TraceSort-Data\` and remain strictly ignored by `.gitignore`.
2. **ZeroWaste Expansion**: Subsequent Colab OBB training experiments merged `taco_v34` with ZeroWaste into `taco_zerowaste_obb` on Google Drive (`TraceSort-Data/datasets/taco_zerowaste_obb`), separate from the raw repository tree.
3. **Data YAML**: Do NOT fabricate `datasets/taco_v34/obb/data.yaml`. Unit tests (e.g. `test_d13_obb_training.py`) use a safe `pytest.skip` guard when raw datasets are absent.
