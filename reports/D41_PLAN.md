# D41 Implementation Plan — Automated Trial Logger (Week 9 / Gate 9, Reza)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Implement an automated trial logging service that records 100-item test-suite trial runs to SQLite, tracking trial configuration, individual pick events, timing data, and final trial summary statistics.

**Architecture:** A SQLite migration (`008_trials.sql`) creates idempotent `trials` and `trial_events` tables; a `TrialLogger` service (`backend/services/trial_logger.py`) exposes `start_trial`, `log_event`, `end_trial`, `get_trial`, and `list_trials` using synchronous `sqlite3`. Trial config and event payloads are stored as JSON.

**Tech Stack:** Python 3, sqlite3 (stdlib), JSON serialization.

**Spec:** Appendix F of `tracesort_ai_agent_roadmap_v3_5_full_complete_lines_preserved.md` ("D41 (Reza) Automated trial logger — in: SQLite | out: trial logging script â†’ Abbas | accept: automated run logs"); exact file contents provided by the human partner for `backend/migrations/008_trials.sql` and `backend/services/trial_logger.py`.

## Global Constraints

- Migrations are idempotent: use `CREATE TABLE IF NOT EXISTS` / `CREATE INDEX IF NOT EXISTS` for safe re-application.
- Default DB path: `backend/tracesort.db` (matching existing services such as `no_pick_logger.py` / `oee_calculator.py`).
- Database access uses synchronous `sqlite3` only (per spec).
- Trial config and event `data` are stored as JSON in TEXT columns.
- Event types are fixed: `PICK_SUCCESS`, `PICK_FAILURE`, `REJECTION`, `EVACUATION`, `ERROR`.
- All public methods carry English docstrings and type hints.
- No hardcoded values; schema column names/types match `008_trials.sql` exactly.
- Migration filename: `backend/migrations/008_trials.sql`; service filename: `backend/services/trial_logger.py`.

## Review Focus

- Nonexistent `trial_id` passed to `log_event` / `get_trial` / `end_trial` — should not crash; `get_trial` returns `None` for missing trials.
- `start_trial` called with missing/empty `trial_name` or `config`.
- `end_trial` called with a `summary` missing expected keys — store what is provided, do not require all keys.
- JSON serialization of non-JSON-serializable `config`/`data` values.
- `status` transitions from `PENDING` (default) to `COMPLETED` on `end_trial`.

---

## Source of Truth

Appendix F of `tracesort_ai_agent_roadmap_v3_5_full_complete_lines_preserved.md` is the primary source of truth. The human partner supplied exact file contents for the migration and service.

## D41 Tasks per Appendix F

| Task | Owner | Status | Deliverable | Acceptance |
|------|-------|--------|-------------|------------|
| Migration | Reza | TODO | `backend/migrations/008_trials.sql` | Schema applies cleanly; `trials` + `trial_events` tables exist; no syntax errors |
| Apply migration | Reza | TODO | `backend/tracesort.db` | `trials` and `trial_events` present in `sqlite_master` |
| Trial Logger service | Reza | TODO | `backend/services/trial_logger.py` | All 5 methods implemented; type hints + docstrings; no hardcoded values |
| Validation | Reza | TODO | Ad-hoc test run | `start_trial`/`log_event`/`get_trial`/`list_trials`/`end_trial` all pass; final status `COMPLETED`, `success_rate` persisted |

---

## Mode A: Plan & FAR (D41)

### FAR — File Addition Request for `backend/migrations/008_trials.sql`

1. **Path:** `backend/migrations/008_trials.sql`
2. **Purpose:** Idempotent SQLite migration creating `trials` and `trial_events` tables plus indexes for automated trial run data storage.
3. **Negative justification:** No `trials`/`trial_events` tables exist; `006_oee_metrics.sql` is the latest applied migration and `007_trials.sql` was removed, so `008` is the next available number.
4. **Expected lifetime & cleanup:** Permanent project file; no cleanup planned.
5. **Risk analysis:** Low — DDL only, idempotent (`IF NOT EXISTS`), safe to re-apply.

### FAR — File Addition Request for `backend/services/trial_logger.py`

1. **Path:** `backend/services/trial_logger.py`
2. **Purpose:** `TrialLogger` class recording automated trial runs to SQLite: start trial, log pick/timing events, end trial with summary, retrieve a trial, list trials.
3. **Negative justification:** No `trial_logger.py` exists; existing services (`no_pick_logger.py`, `oee_calculator.py`) are async/`aiosqlite`-based, but this spec requires synchronous `sqlite3`.
4. **Expected lifetime & cleanup:** Permanent project file; no cleanup planned.
5. **Risk analysis:** Low — isolated service, stdlib-only, no external dependencies; failure modes limited to DB path/JSON serialization.

---

## Execution Steps

### Task 1: Create `backend/migrations/008_trials.sql`

**Files:**
- Create: `backend/migrations/008_trials.sql`

**Interfaces:**
- Produces: DDL creating `trials(trial_id, trial_name, config_json, status, total_items, picked_items, success_rate, avg_latency_ms, started_at, completed_at, created_at)` and `trial_events(event_id, trial_id, event_type, track_id, timestamp_ms, data_json, created_at)` with FK `trial_id -> trials(trial_id)` and indexes on `trials(status)`, `trial_events(trial_id)`, `trial_events(event_type)`.

- [x] **Step 1: Write `backend/migrations/008_trials.sql`** with the exact DDL (idempotent `IF NOT EXISTS`, header comment, indexes).

- [x] **Step 2: Verify syntax** — review matches `006_oee_metrics.sql` style; tables and indexes declared correctly.

### Task 2: Apply migration to `backend/tracesort.db`

**Files:**
- Modify: `backend/tracesort.db` (schema only)

**Interfaces:**
- Consumes: `backend/migrations/008_trials.sql` (from Task 1).
- Produces: `trials` and `trial_events` rows in `sqlite_master`.

- [x] **Step 1: Run the migration script** (sqlite3 `executescript` of `008_trials.sql`, commit).

- [x] **Step 2: Verify tables exist** — query `sqlite_master` for `trials` and `trial_events`; assert both present.

### Task 3: Create `backend/services/trial_logger.py`

**Files:**
- Create: `backend/services/trial_logger.py`

**Interfaces:**
- Consumes: DB path `backend/tracesort.db`, tables from Task 2.
- Produces: `TrialLogger` class with signatures:
  - `start_trial(trial_name: str, config: dict) -> str`
  - `log_event(trial_id: str, event_type: str, track_id: int | None, data: dict) -> str`
  - `end_trial(trial_id: str, summary: dict) -> None`
  - `get_trial(trial_id: str) -> dict | None`
  - `list_trials(limit: int = 100) -> list[dict]`

- [x] **Step 1: Write `TrialLogger` class** — `__init__(db_path="backend/tracesort.db")`, all five methods with English docstrings and type hints; config/event data stored as JSON; `status` defaults `PENDING`, set `COMPLETED` on `end_trial`.

- [x] **Step 2: Verify no hardcoded values** — column names/types match `008_trials.sql`; event types are the fixed five.

### Task 4: Validate the trial logger

**Files:**
- Test: ad-hoc validation script (temporary, not committed)

**Interfaces:**
- Consumes: `backend.services.trial_logger.TrialLogger` (from Task 3), DB from Task 2.
- Produces: PASS/FAIL output and assertions.

- [x] **Step 1: Write validation script** — `start_trial`, `log_event` (PICK_SUCCESS with track_id + data), `get_trial`, `list_trials`, `end_trial` with summary (total_items, picked_items, success_rate, avg_latency_ms).

- [x] **Step 2: Run validation** — assert `start_trial` returns a `trial_id`, `log_event` returns an `event_id`, `get_trial` returns the trial name, `list_trials` returns ≥1 trial, `end_trial` sets `status == 'COMPLETED'` and persists `success_rate`.

- [x] **Step 3: Confirm acceptance** — print `ALL D41 TRIAL LOGGER TESTS PASSED`; temporary script removed.

---

**Plan complete and saved to `D41_PLAN.md`. Please review the plan. Does it capture what you want, and should I proceed with implementation (native, in this session)?**

