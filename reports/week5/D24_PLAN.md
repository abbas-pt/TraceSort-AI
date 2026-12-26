# D24 Plan (Week 5 — Gate 5, Reza)

## Source of Truth
Appendix F of `tracesort_ai_agent_roadmap_v3_5_full_complete_lines_preserved.md` is the primary source of truth.

## D24 Tasks per Appendix F

| Task | Owner | Status | Deliverable | Acceptance |
|------|-------|--------|-------------|------------|
| Interception deadline | Abbas | Already complete | `simulation/deadline_scheduler.py` | Urgency sorting math (ttg_ms/slack_ms deadlines) |
| Deadline priority queue + W5 `.env` JWT init | Reza | TODO | `backend/deadline_queue.py` + `backend/.env.template` | Urgency-sorted queue; JWT secrets in `.env` (zero hardcoded) |

## Evidence: D24 (Abbas) Already Complete
Per `simulation/reports/week_05_summary.md`:
- D24: velocity-based `ttg_ms`/`slack_ms` deadlines, `BYPASS_RESIDUE` routing, deterministic schema v3.1 priority queue (`simulation/deadline_scheduler.py`)
- 197 queued / 81 rejected, deadline gating PASS

## Mode B: Execute Reza's D24

### FAR 1 — `backend/deadline_queue.py`
1. **Path:** `backend/deadline_queue.py`
2. **Purpose:** Urgency-sorted priority queue consuming `ttg_ms` from Abbas's deadline equations (`simulation/deadline_scheduler.py`); lower `ttg_ms` = higher urgency = dispatched first
3. **Negative justification:** `backend/queue.py` (D06) is a basic priority queue keyed on `ttg_ms` but lacks urgency-sorted ordering guarantees, slack-based gating, and deadline-missed detection needed for D24
4. **Lifetime:** Permanent project file
5. **Risk:** Low — pure Python asyncio module; reads ttg_ms from command dicts; no system changes

### FAR 2 — `backend/.env.template`
1. **Path:** `backend/.env.template`
2. **Purpose:** Template file documenting required JWT environment variables (JWT_SECRET_KEY, JWT_ALGORITHM, JWT_ACCESS_TOKEN_EXPIRE_MINUTES) with placeholder values; zero hardcoded secrets
3. **Negative justification:** No `.env` or `.env.template` exists anywhere in the repo; W5 requires JWT secrets in `.env` (zero hardcoded) per Appendix F / Appendix G
4. **Lifetime:** Permanent project file (template only; `.env` itself is user-created at runtime)
5. **Risk:** Low — template contains no real secrets, only placeholder variable names

### Execution Steps
1. Create `backend/deadline_queue.py`: `DeadlineQueue` class with urgency-sorted enqueue/dequeue, ttg_ms-based priority, slack_ms gating, deadline-missed detection
2. Create `backend/.env.template`: JWT env var placeholders (no real values)
3. Test urgency sorting (lower ttg_ms dequeued first) and zero hardcoded secrets
4. Run full test suite to confirm no regressions
