# Implementation Plan: D11 TACO Ingestion and Split

**Branch**: `003-taco-ingestion-dual-hash-split` | **Date**: 2026-12-09 | **Spec**: [spec.md](spec.md)

## Summary

Build a deterministic COCO-to-manifest pipeline: resolve 60 categories into 18 targets, hash and deduplicate before splitting, stratify unique images, and write auditable artifacts only to the HDD output directory.

## Technical Context

**Language**: Python 3.10  
**Dependencies**: Pillow, NumPy (existing system packages); no new packages  
**Storage**: Source on D: read-only; manifests/cache/report under `D:\TraceSort-Data\datasets\taco_v34\`  
**Tests**: pytest via `D:\TraceSort-Data\.venv\Scripts\python.exe`  
**Performance/scale**: Single-pass image hashing; deterministic local processing.  
**Constraints**: Zero spend; no dataset artifacts on C:; no access to `raw\taco` or `reference_prev_repo` through search/indexing tools.

## Constitution Check

- **Pass**: Dataset and cache stay on the designated HDD; no service/database or physics changes.
- **Pass**: Tests are required; code and tests remain lightweight source in the repository.
- **Pass**: No third picking arm or Reza-owned backend work.

## Design

- `simulation/dataset_split.py`: taxonomy, safe source resolution, SHA-256/dHash, union deduplication, deterministic iterative multilabel split, manifests and leakage audit.
- `tests/test_d11_dataset_split.py`: synthetic image fixtures and focused acceptance tests.
- `simulation/reports/d11_dataset_split_audit.md`: concise results referencing the HDD JSON report.
- CLI defaults to the exact D: input/output paths and permits explicit temporary paths for tests.
- Split units are deduplicated image groups. Hash intersections are asserted before output is reported successful.

## Project Structure

```text
simulation/dataset_split.py
simulation/reports/d11_dataset_split_audit.md
tests/test_d11_dataset_split.py
specs/003-taco-ingestion-dual-hash-split/{spec,plan,tasks}.md
D:\TraceSort-Data\datasets\taco_v34\{manifests,splits,cache,split_leakage_report.json}
```

## Complexity Tracking

No constitution violations.
