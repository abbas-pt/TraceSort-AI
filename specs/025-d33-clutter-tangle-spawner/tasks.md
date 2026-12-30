# Tasks: Task D33 - Clutter and Tangle Spawner

**Input**: Design documents from `/specs/025-d33-clutter-tangle-spawner/`

## Format: `[ID] [P?] [Story] Description`

- [ ] T001 Create `simulation/clutter_spawner.py`: spawner configuration, deterministic seeded random placement of D32 waste items on the conveyor zone in PyBullet (`p.DIRECT`), isolated vs. overlapping pair generation, spawn metadata export, and JSON/report writers.
- [ ] T002 Create `tests/test_d33_clutter_spawner.py`: test deterministic seeded spawning, isolated vs. overlapping pair generation, valid conveyor bounds, clean PyBullet load/reset, JSON-serializable overlap metadata, and edge cases.
- [ ] T003 Generate `simulation/reports/d33_clutter_spawner_report.md` summarizing spawner parameters, overlap tag schema for Reza, headless PyBullet verification, and PASS/FAIL verdict.
- [ ] T004 Run `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest tests/test_d33_clutter_spawner.py -q` and verify success.
