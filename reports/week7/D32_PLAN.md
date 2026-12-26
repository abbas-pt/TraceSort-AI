# D32 Plan (Week 7 — Gate 7, Reza)

## Source of Truth

Appendix F of `tracesort_ai_agent_roadmap_v3_5_full_complete_lines_preserved.md` is the primary source of truth.

## D32 Tasks per Appendix F

| Task | Owner | Status | Deliverable | Acceptance |
|------|-------|--------|-------------|------------|
| Waste metadata catalog | Reza | TODO | `backend/waste_metadata.json` | Valid JSON schema; all 10 items present; loadable via standard json.load() without errors |

## Mode A: Plan & FAR (D32)

### FAR — File Addition Request for `backend/waste_metadata.json`

1. **Path:** `backend/waste_metadata.json`
2. **Purpose:** Structured JSON catalog containing specifications for all 10 waste item types defined by Abbas's D32 URDFs. Provides static item metadata (mass, dimensions, material class, grasp difficulty score) for the React dashboard and active learning pipeline.
3. **Negative justification:** No `waste_metadata.json` exists anywhere in the repo. No existing backend JSON catalog covers waste item specifications for the dashboard or active learning pipeline.
4. **Expected lifetime & cleanup:** Permanent project file; no cleanup planned.
5. **Risk analysis:** Low — static JSON data file; no code execution; no system changes; loadable via standard `json.load()`.

### Execution Steps

1. Create `backend/waste_metadata.json` with 10 waste item entries, each containing:
   - `item_id` — unique identifier
   - `name` — human-readable item name
   - `mass_kg` — mass in kilograms
   - `dimensions_mm` — {length, width, height} in millimeters
   - `material_class` — material classification (e.g., plastic, metal, organic, paper)
   - `grasp_difficulty_score` — grasp difficulty score (0.0–1.0)
2. Validate JSON is parseable via `json.load()`
3. Confirm all 10 items are present
4. Generate D32 Evidence Report following Appendix F structure
