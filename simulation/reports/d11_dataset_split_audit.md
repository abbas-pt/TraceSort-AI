# D11 TACO Split Audit

**Status**: Pipeline completed; dual-hash leakage checks passed.  
**Source**: `D:\TraceSort-Data\raw\taco\data\annotations.json` and referenced batch images.  
**Machine-readable report**: `D:\TraceSort-Data\datasets\taco_v34\split_leakage_report.json`.

| Check | Result |
|---|---:|
| Source images / missing files | 1,500 / 0 |
| Source categories → target classes | 60 → 18 |
| Duplicate groups removed / unique images | 1 / 1,499 |
| Train | 1,049 (69.98%) |
| Val | 225 (15.01%) |
| Test | 225 (15.01%) |
| Cross-split SHA-256 overlap | **0** |
| Cross-split 8×8 dHash overlap | **0** |

All 18 target classes occur in each split; the rare `Broken glass` class is distributed 11/2/2. Every split entry points to one canonical source image, with duplicate provenance retained in `manifests/duplicates.jsonl`. No images were copied. The 18-class mapping follows TACO `map_17.csv` with `Broken glass` kept separate from `Other`.

Artifacts are confined to `D:\TraceSort-Data\datasets\taco_v34\`: class map, dataset/duplicate manifests, train/val/test manifests, hash cache, and the JSON leakage report. Verification: 5 focused tests passed; the full repository suite passed **98 tests**.
