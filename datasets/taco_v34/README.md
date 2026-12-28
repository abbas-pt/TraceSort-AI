# TACO v3.4 Dataset Manifests & Audit Records (D11–D13)

## Files Included
- `split_leakage_report.json` (2.5 KB): Dual-hash verification report confirming zero cross-split leakage (`sha256 = 0`, `dhash = 0`).
- `manifests/dataset_manifest.jsonl` (428 KB): Complete dataset manifest with image metadata and split assignments.
- `cache/image_hashes.jsonl` (241 KB): Perceptual and cryptographic hash cache for duplicate detection.

## Notes
- Raw training images and `.pt`/`.onnx` checkpoints remain on `D:\TraceSort-Data\datasets\taco_v34\obb\` and are ignored by `.gitignore`.
- Do NOT fabricate `datasets/taco_v34/obb/data.yaml`; unit tests use safe `pytest.skip` when raw data is not present on the local repo path.
