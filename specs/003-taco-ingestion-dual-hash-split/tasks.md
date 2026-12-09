# Tasks: D11 TACO Ingestion and Disjoint Split

**Input**: [spec.md](spec.md), [plan.md](plan.md), [research.md](research.md), [data-model.md](data-model.md)  
**Tests**: Required by user and project constitution.

## Phase 1: Setup

- [x] T001 Confirm Pillow/NumPy runtime and exact D: input/output paths without searching excluded directories.

## Phase 2: User Story 1 - Reproducible, leak-free TACO splits (P1)

**Independent test**: Synthetic COCO fixture verifies mapping, dual-hash grouping, ratios, no leakage, and missing-file handling.

### Tests first

- [x] T002 [P] [US1] Add focused tests in `tests/test_d11_dataset_split.py` for SHA/dHash dedup, 18-class stratification and exact ratios, zero overlap, and missing images.

### Implementation

- [x] T003 [US1] Implement mapping, safe source resolution, image hashing, duplicate unioning, and multilabel splitting in `simulation/dataset_split.py`.
- [x] T004 [US1] Implement D:-only manifests, split files, hash cache, class map, and `split_leakage_report.json` output in `simulation/dataset_split.py`.
- [x] T005 [US1] Run the pipeline on the specified TACO annotations and referenced `batch_*` images; write artifacts under `D:\TraceSort-Data\datasets\taco_v34`.
- [x] T006 [US1] Record actual counts and verified zero-overlap results in `simulation/reports/d11_dataset_split_audit.md`.

## Phase 3: Verification

- [x] T007 Run focused and full pytest suite using the requested D: venv; record exact pass count (**98 passed**).
- [x] T008 Re-index code files with codebase-memory without indexing either excluded D: tree.

## Dependencies

T001 -> T002 -> T003 -> T004 -> T005 -> T006 -> T007 -> T008.
