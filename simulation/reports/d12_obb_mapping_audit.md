# D12 TACO OBB Mapping Audit

**Result**: Conversion completed; all artifacts are under `D:\TraceSort-Data\datasets\taco_v34\obb\`.

- 60 TACO categories mapped to the five operational streams; `Broken glass` maps to stream `0` (`residue_debris`).
- Source splits retained: train `1,049`, val `225`, test `225`; each image has one matching label file.
- OBB annotations: train `3,311`, val `699`, test `772` (`4,782` total). All real annotations converted from polygons; degenerate polygon fallback uses the COCO bbox and is unit-tested.
- Every normalized corner coordinate is clamped to `[0.0, 1.0]`. All 1,499 source images were hardlinked on D:.
- `data.yaml` declares `nc: 5` and paths for train/val/test. Machine-readable stream and conversion counts are in `D:\TraceSort-Data\datasets\taco_v34\obb\obb_conversion_report.json`.

| Stream | Train | Val | Test |
|---|---:|---:|---:|
| 0 residue_debris | 1,343 | 257 | 351 |
| 1 rigid_plastics | 635 | 174 | 132 |
| 2 soft_plastics | 592 | 118 | 139 |
| 3 cardboard_paper | 357 | 66 | 74 |
| 4 metals | 384 | 84 | 76 |
