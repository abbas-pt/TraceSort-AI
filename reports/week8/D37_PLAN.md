# D37 Plan (Week 8 — Gate 8, Reza)

## Source of Truth

Appendix F of `tracesort_ai_agent_roadmap_v3_5_full_complete_lines_preserved.md` is the primary source of truth.

## D37 Tasks per Appendix F

| Task | Owner | Status | Deliverable | Acceptance |
|------|-------|--------|-------------|------------|
| Industrial OEE calculator | Reza | TODO | `backend/services/oee_calculator.py` | A, P, Q metrics logged; composite OEE computed per industrial standard |

## Mode A: Plan & FAR (D37)

### FAR — File Addition Request for `backend/services/oee_calculator.py`

1. **Path:** `backend/services/oee_calculator.py`
2. **Purpose:** OEE (Overall Equipment Effectiveness) metrics engine that consumes `sort_events` from the SQLite database and calculates Availability (A), Performance (P), Quality (Q), and composite OEE per the industrial standard (OEE = A × P × Q).
3. **Negative justification:** No `oee_calculator.py` exists in `backend/services/`. No existing backend module computes OEE metrics from sort events.
4. **Expected lifetime & cleanup:** Permanent project file; no cleanup planned.
5. **Risk analysis:** Low — pure Python module; reads from SQLite; no system changes; no external dependencies beyond stdlib.

### Execution Steps

1. Create `backend/services/oee_calculator.py`:
   - `calculate_oee(db_path)` public API function
   - Read `sort_events` from the SQLite database
   - Compute Availability = Run Time / Planned Production Time
   - Compute Performance = (Ideal Cycle Time × Total Count) / Run Time
   - Compute Quality = Good Count / Total Count
   - Compute composite OEE = A × P × Q
   - Log A, P, Q, and OEE metrics to the database
2. Validate OEE calculation matches the industrial standard
3. Generate D37 Evidence Report following Appendix F structure
