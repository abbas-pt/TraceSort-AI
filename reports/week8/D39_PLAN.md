# D39 Plan (Week 8 — Gate 8, Reza)

## Source of Truth

Appendix F of `tracesort_ai_agent_roadmap_v3_5_full_complete_lines_preserved.md` is the primary source of truth.

## D39 Tasks per Appendix F

| Task | Owner | Status | Deliverable | Acceptance |
|------|-------|--------|-------------|------------|
| Automated batch evaluator | Reza | DONE | `backend/routers/batch_evaluator.py` | Endpoints respond correctly; batch runs complete asynchronously |

## Mode A: Plan & FAR (D39)

### FAR — File Addition Request for `backend/routers/batch_evaluator.py`

1. **Path:** `backend/routers/batch_evaluator.py`
2. **Purpose:** FastAPI router that provides asynchronous batch evaluation endpoints: `POST /api/batch/run` to start a run with configuration (item_count, belt_speed, clutter_density, seed), `GET /api/batch/status/{batch_id}` for progress percentage, `GET /api/batch/results/{batch_id}` for full results (pick success rate, avg cycle time, rejection breakdown, OEE metrics), and `GET /api/batch/history` for past batch runs. An asyncio task queue runs batches in the background and results are persisted in the SQLite `batch_evaluations` table.
3. **Negative justification:** No `batch_evaluator.py` exists in `backend/routers`. Existing routers (`events.py`, `classes.py`, `video_stream.py`, `emergency.py`) handle REST/DB queries, WebSocket video, and emergency stop, but none provide asynchronous batch evaluation with background task queue and result persistence.
4. **Expected lifetime & cleanup:** Permanent project file; no cleanup planned.
5. **Risk analysis:** Low — pure Python/FastAPI module; reads/writes to SQLite; uses stdlib asyncio for background task queue; no external dependencies beyond FastAPI/Pydantic already in the project.

### Execution Steps

1. Create `backend/routers/batch_evaluator.py`:
   - FastAPI `APIRouter` with prefix `/api/batch`
   - `POST /api/batch/run` — accepts `BatchRunRequest` (item_count, belt_speed, clutter_density, seed), inserts a `batch_evaluations` record, launches an asyncio background task, returns `batch_id`
   - `GET /api/batch/status/{batch_id}` — returns `BatchStatusResponse` (batch_id, status, progress_percentage)
   - `GET /api/batch/results/{batch_id}` — returns `BatchResult` (full results including pick_success_rate, avg_cycle_time_ms, rejection_breakdown, oee_metrics)
   - `GET /api/batch/history` — returns `list[BatchHistoryItem]` ordered by created_at DESC
   - Async background coroutine `_run_batch_evaluation` that simulates item processing, updates progress, and stores final results
   - SQLite table `batch_evaluations` created idempotently with WAL mode
   - Pydantic models: `BatchRunRequest`, `BatchRunResponse`, `BatchStatusResponse`, `BatchResult`, `BatchHistoryItem`
   - `BatchStatus` enum: QUEUED, RUNNING, COMPLETED, FAILED
2. Register `batch_evaluator_router` in `backend/main.py` via `app.include_router(batch_evaluator_router)`
3. Validate endpoints respond correctly; batch runs complete asynchronously
4. Generate D39 Evidence Report following Appendix F structure
