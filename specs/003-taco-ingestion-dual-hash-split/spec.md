# Feature Specification: D11 TACO Ingestion and Disjoint Split

**Feature Branch**: `003-taco-ingestion-dual-hash-split`  
**Created**: 2026-12-09  
**Status**: Ready for planning  
**Input**: D11 from `tracesort_ai_abbas_coding_agent_roadmap_v3_4.md`.

## User Scenarios & Testing

### User Story 1 - Prepare a leak-free TACO dataset (P1)

As Abbas, I need the TACO image annotations deduplicated and split so training, validation, and test data remain image-disjoint and reproducible.

**Independent Test**: Run the pipeline on a small COCO-format fixture and inspect its manifests and leakage report.

**Acceptance Scenarios**:

1. Given exact or 8x8 dHash duplicates, when ingestion runs, then only one canonical image enters the split and duplicate provenance is recorded.
2. Given valid unique images, when splitting runs, then counts follow 70/15/15, class presence is stratified where sample counts allow, and hash overlap is zero.
3. Given a missing image, when ingestion runs, then it is recorded and excluded without stopping other images.

### Edge Cases

- An image with no annotations remains eligible for splitting.
- A target class with fewer than three unique images cannot appear in all splits; report the per-split counts.
- Unknown category IDs or paths escaping the TACO root fail clearly.

## Requirements

### Functional Requirements

- **FR-001**: Read only `D:\TraceSort-Data\raw\taco\data\annotations.json` and referenced files under `batch_*` folders.
- **FR-002**: Map all 60 source categories to exactly 18 stable target classes, retaining `Broken glass` as a distinct class.
- **FR-003**: Compute exact SHA-256 and grayscale 8x8 difference hash before splitting; merge duplicate records deterministically and retain source provenance.
- **FR-004**: Create deterministic, image-disjoint train/val/test manifests in 70/15/15 proportions with multilabel class stratification.
- **FR-005**: Write all manifests, hash cache, class map, and leakage report only under `D:\TraceSort-Data\datasets\taco_v34\`.
- **FR-006**: Report missing images and prove zero SHA-256 and dHash intersection across the three splits.
- **FR-007**: Add focused pytest coverage for dual-hash deduplication, ratios/stratification, leakage, and missing files.

## Key Entities

- **Image record**: Source relative path, source category IDs/classes, hashes, and split.
- **Duplicate group**: Canonical image and duplicate paths joined by SHA-256 or dHash.
- **Split audit**: Split counts, class counts, missing files, duplicate groups, and cross-split hash intersections.

## Success Criteria

- **SC-001**: The full source annotations resolve to 60 mapped categories and 18 output classes.
- **SC-002**: Split sizes are the deterministic largest-remainder allocation of 70/15/15 unique image groups.
- **SC-003**: SHA-256 and dHash cross-split overlaps are both zero.
- **SC-004**: All focused and repository pytest tests pass.

## Assumptions

- The TACO COCO annotation filenames are relative to the `data` root and images reside in its `batch_*` folders.
- The output consists of manifests referencing source files; image files are not copied.
- The established TACO 17-class grouping is extended by keeping Broken glass separate from `Other`, yielding 18 classes.
