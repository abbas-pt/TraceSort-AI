# Requirements Quality Checklist: Task D24

**Feature**: `016-d24-deadline-scheduler` | **Date**: 2026-12-17

- [x] Scope is limited to D24 (deadline equations, feasibility gating, deterministic priority queue, v3.1 event emission).
- [x] D25 (integrated `>= 20 FPS` run, Gate 5 summary report) is explicitly excluded.
- [x] Each functional requirement is measurable or directly testable with `pytest`.
- [x] The exact `ttg_ms`/`slack_ms` equations and all configuration defaults are written down.
- [x] All four structured rejection codes plus residue bypass are specified.
- [x] Deterministic tie-breaking is stated (score, then `ttg_ms`, then `track_id`).
- [x] The v3.1 payload fields are named exactly as Reza's daemon expects.
- [x] The `< 1.0 ms` per-frame latency budget for 15 tracks is stated.
- [x] D01-D23 modules are read-only and `257` existing tests must not regress.
- [x] Single picking arm only and zero SQLite databases.
- [x] Invalid input behaviour (`ValueError`) is specified separately from valid-but-unpickable tracks (structured rejection).
- [x] Initial-default parameters are labelled honestly instead of claiming empirical tuning.
