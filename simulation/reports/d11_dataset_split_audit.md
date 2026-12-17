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

---

## Addendum - Duplicate image provenance for `duplicate_image_count = 1`

**Status**: Clarification requested by Reza for his D11 check (REVIEW -> PASS); no split data changed.
**Evidence inspected**: `D:\TraceSort-Data\datasets\taco_v34\split_leakage_report.json`,
`...\manifests\duplicates.jsonl`, `...\manifests\dataset_manifest.jsonl`,
`...\splits\train.jsonl`, `...\splits\val.jsonl`, `...\splits\test.jsonl` and
`D:\TraceSort-Data\raw\taco\data\annotations.json`.

### The duplicate pair

| Field | Canonical entry | Duplicate entry |
|---|---|---|
| COCO file name | `batch_7/000000.JPG` | `batch_8/000005.jpg` |
| COCO image id | `1173` | `1305` |
| Pixels | `6000 x 4000` | `6000 x 4000` |
| SHA-256 | `67b29696d90303cec710eb4a1da599fa0923bb0f815410857fb991bf3f3f1278` | identical |
| 8x8 dHash | `d81c0e06c7f16f2d` | identical |
| Annotations | 1 x `Other plastic wrapper` | 1 x `Other plastic wrapper` + 1 x `Unlabeled litter` |

Both hashes agree, so the two files are byte-identical; the match is detected twice
(`dedup_methods: ["sha256", "dhash"]`) and recorded once in
`manifests/duplicates.jsonl`.

### Verdict: **intra-split** duplicate (train / train)

| Check | Observation |
|---|---|
| `manifests/duplicates.jsonl` | exactly one record: `canonical = batch_7/000000.JPG`, `duplicate_paths = ["batch_8/000005.jpg"]` |
| `splits/train.jsonl` | contains that group with `"split": "train"`, `"image_id": 1173`, `"duplicate_count": 1`, `"class_names": ["Other", "Wrapper"]` |
| `splits/val.jsonl`, `splits/test.jsonl` | neither path appears in either file |
| `split_leakage_report.json` | `sha256_overlap_count = 0`, `dhash_overlap_count = 0`, `zero_cross_split_leakage = true` |
| Split arithmetic | `1049 + 225 + 225 = 1499 = unique_image_count`; `source_image_count - unique_image_count = 1` |

**Conclusion**: the pair is **not cross-split**. `batch_8/000005.jpg` is an upstream
TACO packaging artefact - the same photograph re-exported in a second batch folder
with a different filename case/extension - and the deduplicator folded it into the
canonical `batch_7/000000.JPG` group. That group was assigned to **train**, so both
copies live in `train` and the duplicate contributes zero information to `val` or
`test`.

### Consequences for the D11 check

- Cross-split SHA-256 and dHash overlap stay at **0** - nothing about the leakage
  verdict changes.
- No split count is inflated: the group is split-assigned once, and its
  `class_names` (`Other`, `Wrapper`) are the union of both files' annotations, so the
  duplicate's extra `Unlabeled litter` annotation is retained rather than dropped.
- No image bytes were copied or rewritten; the second path exists only as provenance
  in the duplicate manifest, which is the documented D11 behaviour.

