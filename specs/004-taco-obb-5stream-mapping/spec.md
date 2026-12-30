# Feature Specification: D12 TACO Polygon-to-YOLO11-OBB Conversion & 5-Stream Operational Mapping

**Feature Branch**: `004-taco-obb-5stream-mapping`  
**Created**: 2026-12-09  
**Status**: Ready for planning  
**Input**: D12 from `tracesort_ai_abbas_coding_agent_roadmap_v3_4.md` and D11 manifests under `D:\TraceSort-Data\datasets\taco_v34\`.

## User Scenarios & Testing

### User Story 1 - Convert D11 TACO splits into YOLO11-OBB 5-stream dataset (P1)

As Abbas, I need the deduplicated 70/15/15 TACO splits converted from COCO segmentation polygons into normalized YOLO11-OBB labels mapped to the 5 operational streams so `YOLO11n-OBB` can be trained without data leakage or C: drive bloat.

**Independent Test**: Run `simulation/obb_converter.py` on a synthetic COCO + D11 split fixture and verify OBB corner extraction, `[0.0, 1.0]` clamping, 60-to-5 mapping, degenerate polygon fallback, and `data.yaml` generation.

**Acceptance Scenarios**:

1. Given a COCO polygon segmentation, when converted to OBB, then a pure-NumPy minimum-area oriented bounding box produces 4 clockwise normalized corners clamped to `[0.0, 1.0]`.
2. Given all 60 TACO categories, when mapped to operational streams, then every category maps deterministically to streams `0..4`, with `Broken glass` mapped to stream `0` (`residue_debris`).
3. Given a degenerate polygon (< 3 valid points) or missing segmentation, when converted, then the converter falls back cleanly to the axis-aligned `bbox` corners.
4. Given D11 `train`/`val`/`test` manifests, when conversion runs, then all images, labels, `data.yaml`, and `obb_conversion_report.json` are written strictly under `D:\TraceSort-Data\datasets\taco_v34\obb\`.

## Requirements

### Functional Requirements

- **FR-001**: Read D11 split manifests (`splits/{train,val,test}.jsonl`) from `D:\TraceSort-Data\datasets\taco_v34\` and COCO annotations from `D:\TraceSort-Data\raw\taco\data\annotations.json`.
- **FR-002**: Map all 60 TACO categories to the 5 operational streams (`0: residue_debris`, `1: rigid_plastics`, `2: soft_plastics`, `3: cardboard_paper`, `4: metals`), consistent with `simulation/taxonomy.py` and D11's 18-class taxonomy.
- **FR-003**: Convert each annotation's COCO `segmentation` polygon into a minimum-area oriented bounding box in pure NumPy (convex hull + rotating calipers over hull edges), outputting `<stream_id> <x1> <y1> <x2> <y2> <x3> <y3> <x4> <y4>` with 4 clockwise corner points normalized and clamped to `[0.0, 1.0]`.
- **FR-004**: Fall back cleanly to axis-aligned `bbox` corners when a polygon has fewer than 3 valid points.
- **FR-005**: Write the complete YOLO11-OBB dataset strictly under `D:\TraceSort-Data\datasets\taco_v34\obb\` (`images/{train,val,test}`, `labels/{train,val,test}`, `data.yaml`, `obb_conversion_report.json`) and never write dataset files on `C:`.
- **FR-006**: Write a human-readable audit report to `simulation/reports/d12_obb_mapping_audit.md`.

## Success Criteria

- **SC-001**: All 60 TACO categories map cleanly to streams `0..4` with `Broken glass` in stream `0`.
- **SC-002**: All 1,499 unique D11 images (`1049/225/225`) are materialized in `D:\TraceSort-Data\datasets\taco_v34\obb\` with valid YOLO11-OBB `.txt` labels.
- **SC-003**: `data.yaml` specifies `nc: 5` and the 5 operational stream names.
- **SC-004**: All existing 98 tests plus new D12 unit tests pass via `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q`.
