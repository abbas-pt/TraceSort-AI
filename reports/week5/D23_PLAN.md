# D23 Plan (Week 5 — Gate 5)

## Source of Truth
Appendix F of `tracesort_ai_agent_roadmap_v3_5_full_complete_lines_preserved.md` is the primary source of truth.

## D23 Tasks per Appendix F

| Task | Owner | Status | Deliverable | Acceptance |
|------|-------|--------|-------------|------------|
| ByteTrack state filter | Abbas | **Already complete** | `simulation/bytetrack_filter.py` | Stable ID assignment (0 ID switches over 7 track IDs) |
| Asyncio event bus | Reza | **TODO** | Optimized event bus for FastAPI loop | Sub-ms event dispatch |

## Evidence: D23 (Abbas) Already Complete
Per `simulation/reports/week_05_summary.md`:
- Two-stage ByteTrack state filter in metric conveyor coordinates with Kalman `v_x, v_y` filter
- 0 ID switches over 7 track IDs (PASS: stable ID assignment)
- 7 distinct track ids (1-7)

## Mode B: Execute Reza's D23 (Asyncio event bus)

### FAR — File Addition Request for `backend/event_bus.py`
1. **Exact relative path:** `backend/event_bus.py`
2. **Concrete purpose:** Asyncio-based pub/sub event bus for the FastAPI loop with sub-ms event dispatch; integrates with the existing backend lifespan pattern in `backend/main.py`
3. **Negative justification:** No existing event bus in the backend; `backend/queue.py` is a priority queue for command dispatch, not a pub/sub event bus
4. **Expected lifetime & cleanup:** Permanent project file; no cleanup planned
5. **Risk analysis:** Low — pure Python asyncio module; no system changes; integrates via the existing FastAPI lifespan pattern

### Execution Steps
1. Create `backend/event_bus.py` with `AsyncEventBus` class (subscribe/publish, start/stop, stats)
2. Add module-level singleton with `get_event_bus()`, `start_event_bus()`, `stop_event_bus()`
3. Test sub-ms event dispatch latency (publish → subscribe → handler execution)
4. Verify integration pattern with FastAPI lifespan (startup/shutdown)
5. Run full test suite to confirm no regressions
