# Implementation Plan: D12 TACO Polygon-to-YOLO11-OBB Conversion & 5-Stream Mapping

**Branch**: `004-taco-obb-5stream-mapping` | **Date**: 2026-12-09 | **Spec**: [spec.md](spec.md)

## Summary

Convert D11's leak-free 70/15/15 TACO split manifests and COCO polygon annotations into a YOLO11-OBB dataset under `D:\TraceSort-Data\datasets\taco_v34\obb\` using pure-NumPy minimum-area oriented bounding boxes and a complete 60-to-5 operational stream mapping.

## Technical Context

**Language**: Python 3.10  
**Dependencies**: NumPy, PyYAML (existing packages; no `cv2` or unapproved dependencies)  
**Storage**: Inputs from `D:\TraceSort-Data\datasets\taco_v34\` and `D:\TraceSort-Data\raw\taco\data\`; outputs strictly under `D:\TraceSort-Data\datasets\taco_v34\obb\`  
**Tests**: pytest via `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q`  
**Constraints**: Zero spend; no dataset artifacts on `C:`; no scanning/indexing of `D:\TraceSort-Data\raw\taco` or `D:\TraceSort-Data\reference_prev_repo`.

## Constitution Check

- **Pass**: All dataset files remain on `D:`; lightweight code and audit report live in the repository.
- **Pass**: `Broken glass` routes to Stream `0` (`residue_debris`).
- **Pass**: Dedicated `tests/test_d12_obb_conversion.py` added and verified.

## Design

- `simulation/obb_converter.py`:
  - `TACO_CATEGORY_TO_STREAM`: explicit 60-category dictionary mapping to `OperationalStream` (`0..4`).
  - `convex_hull_2d(points)` & `min_area_obb_corners(points)`: pure-NumPy Andrew's monotone chain + rotating-calipers minimum-area rectangle, ordered clockwise in image coordinates.
  - `annotation_to_obb_line(annotation, category_name, width, height)`: extracts polygon points (or falls back to `bbox`), computes normalized `[0.0, 1.0]` clamped OBB coordinates, and formats YOLO11-OBB line.
  - `convert_dataset(...)`: reads D11 `splits/{train,val,test}.jsonl` and `annotations.json`, hardlinks/copies images into `obb/images/{train,val,test}` with collision-free `batch_X_stem.ext` names, writes `obb/labels/{train,val,test}/*.txt`, `data.yaml`, and `obb_conversion_report.json`.
- `tests/test_d12_obb_conversion.py`: unit tests for OBB corner extraction, normalization/clamping, 60-to-5 mapping, degenerate polygon fallback, and `data.yaml` generation.
- `simulation/reports/d12_obb_mapping_audit.md`: audit report summarizing split counts, stream/annotation counts, and fallback statistics.
