# D33 Plan (Week 7 — Gate 7, Reza)

## Source of Truth

Appendix F of `tracesort_ai_agent_roadmap_v3_5_full_complete_lines_preserved.md` is the primary source of truth.

## D33 Tasks per Appendix F

| Task | Owner | Status | Deliverable | Acceptance |
|------|-------|--------|-------------|------------|
| Clutter annotation parser | Reza | TODO | `backend/clutter_parser.py` | Parses overlap tags cleanly with zero unhandled exceptions |

## Mode A: Plan & FAR (D33)

### FAR — File Addition Request for `backend/clutter_parser.py`

1. **Path:** `backend/clutter_parser.py`
2. **Purpose:** Clutter annotation parser module that takes dataset annotations with overlap/occlusion metadata as input and produces an overlap tag parser output for Abbas's clutter & tangle spawner. Parses bounding box overlap tags, occlusion ratios, and item tangle flags from JSON/dict inputs with robust error handling.
3. **Negative justification:** No clutter annotation parser exists in `backend/` or `tools/`. Existing modules handle deadline queues, event buses, and JWT auth but not clutter/overlap annotation parsing.
4. **Expected lifetime & cleanup:** Permanent project file; no cleanup planned.
5. **Risk analysis:** Low — pure Python module; no system changes; no external dependencies beyond stdlib; self-contained unit tests included.

### Execution Steps

1. Create `backend/clutter_parser.py`:
   - `parse_clutter_annotations(payload)` public API function
   - Parse bounding box overlap tags from JSON/dict inputs
   - Parse occlusion ratios and item tangle flags
   - Robust error handling for missing or malformed tags (zero unhandled exceptions)
   - Clean output structure ready for Abbas's clutter & tangle spawner consumption
   - Self-contained unit tests executable via pytest
2. Validate parser handles valid and malformed inputs correctly
3. Generate D33 Evidence Report following Appendix F structure
