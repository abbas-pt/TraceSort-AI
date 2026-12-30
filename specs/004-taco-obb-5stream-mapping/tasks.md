# Tasks: D12 TACO Polygon-to-YOLO11-OBB Conversion & 5-Stream Mapping

**Input**: [spec.md](spec.md), [plan.md](plan.md)  
**Tests**: Required by user and project constitution.

## Phase 1: Setup & Spec Kit

- [x] T001 Inspect D11 manifests, `annotations.json` schema, and available Python packages.
- [x] T002 Create `specs/004-taco-obb-5stream-mapping/{spec,plan,tasks}.md`.

## Phase 2: Implementation

- [x] T003 Implement `simulation/obb_converter.py` with 60-to-5 stream mapping, pure-NumPy min-area OBB extraction, `[0.0, 1.0]` clamping, degenerate-polygon `bbox` fallback, and D:-isolated dataset writer.
- [x] T004 Run `simulation/obb_converter.py` to generate `D:\TraceSort-Data\datasets\taco_v34\obb\` (`images/`, `labels/`, `data.yaml`, `obb_conversion_report.json`).
- [x] T005 Write human-readable audit report `simulation/reports/d12_obb_mapping_audit.md`.

## Phase 3: Verification & Indexing

- [x] T006 Add comprehensive unit tests in `tests/test_d12_obb_conversion.py`.
- [x] T007 Run full pytest suite via `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q`; **103 passed** (98 existing + 5 D12).
- [x] T008 Update `codebase-memory` index for source code files only; **308 nodes / 1,568 edges**.
