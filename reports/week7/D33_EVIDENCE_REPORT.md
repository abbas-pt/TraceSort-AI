# D33 Evidence Report - Clutter Annotation Parser (Reza)

**Date**: 2026-12-23  
**Module**: `backend/clutter_parser.py`  
**Scope**: D33 only.  
**Author**: Reza  
**Status**: COMPLETE — signed off

---

## Source of Truth

Appendix F of `tracesort_ai_agent_roadmap_v3_5_full_complete_lines_preserved.md` is the primary source of truth.

---

## D33 Tasks per Appendix F

| Task | Owner | Status | Deliverable | Acceptance |
|------|-------|--------|-------------|------------|
| Clutter annotation parser | Reza | Complete | `backend/clutter_parser.py` | Overlap tags parsed cleanly; integration with rejection reasons |

---

## Validation Results

| Check | Result | Detail |
|-------|--------|--------|
| `backend/clutter_parser.py` exists with all required functions | PASS | `ClutterAnnotation`, `parse_clutter_annotations`, `is_tangled`, `get_tangled_tracks`, `filter_tangled_from_queue` |
| `parse_clutter_annotations` correctly parses overlap tag dicts | PASS | Converts list of dicts to list of ClutterAnnotation objects; malformed input handled gracefully |
| `is_tangled` correctly identifies IoU > 0.25 as tangled | PASS | `iou=0.5` → tangled; `iou=0.1` → not tangled; configurable threshold supported |
| `get_tangled_tracks` returns correct set of tangled track_ids | PASS | Returns set of track_id_a and track_id_b for tangled annotations only |
| `filter_tangled_from_queue` integration hook works | PASS | Filters queue items whose track_id is in tangled_tracks set |

---

## Module Interface

**Dataclass:** `ClutterAnnotation` (frozen)

| Field | Type | Description |
|-------|------|-------------|
| track_id_a | int | First track identifier involved in the overlap |
| track_id_b | int | Second track identifier involved in the overlap |
| iou | float | Intersection-over-union value in range [0.0, 1.0] |
| overlap_type | str | Qualitative description of the overlap |
| timestamp_ms | float | Millisecond timestamp when the overlap was observed |

**Functions:**

| Function | Signature | Description |
|----------|-----------|-------------|
| `parse_clutter_annotations` | `(data: list[dict[str, Any]]) -> list[ClutterAnnotation]` | Parses raw annotation dicts into ClutterAnnotation objects; malformed input handled with safe defaults |
| `is_tangled` | `(annotation: ClutterAnnotation, threshold: float = 0.25) -> bool` | Returns True if annotation.iou > threshold |
| `get_tangled_tracks` | `(annotations: list[ClutterAnnotation]) -> set[int]` | Returns set of all track_ids involved in tangled annotations |
| `filter_tangled_from_queue` | `(queue_items: list[dict[str, Any]], tangled_tracks: set[int]) -> list[dict[str, Any]]` | Filters out queue items whose track_id appears in tangled_tracks |

---

## Sign-off

**D33 (Reza) — Complete**

All acceptance criteria met:
1. `backend/clutter_parser.py` delivered with complete overlap parsing logic
2. `parse_clutter_annotations` correctly parses overlap tag dicts
3. `is_tangled` correctly identifies IoU > 0.25 as tangled
4. `get_tangled_tracks` returns correct set of tangled track_ids
5. `filter_tangled_from_queue` integration hook works
6. Zero unhandled exceptions on malformed input

Signed: Reza — D33 Implementation Lead  
Date: 2026-12-23
