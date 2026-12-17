# Implementation Plan: Task D24 - Velocity-Based Interception Deadline Equations & Deterministic Priority Queue Scoring

**Branch**: `016-d24-deadline-scheduler` | **Date**: 2026-12-17 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `/specs/016-d24-deadline-scheduler/spec.md`

## Summary

Deliver the D24 deadline/urgency subsystem in a new `simulation/deadline_scheduler.py` module that converts D23 `TrackedObjectState` records into a deterministic, schema v3.1 `DeadlineScheduleFrame`. For every live track the engine computes the downstream reachability exit `X_exit` on the item's constant-`Y` belt line from the D17 `R = 0.85 m` radial envelope intersected with the D18 `x <= 0.90 m` discharge boundary, the remaining distance `dX_rem = X_exit - X_B`, the raw time-to-go `ttg_ms = 1000 * max(dX_rem, 0) / v_eff` using the Kalman `v_x` anchored to the nominal `0.25 m/s` whenever it stalls/reverses and clamped to the `[0.1, 0.5] m/s` belt band, and the deadline slack `slack_ms = ttg_ms - T_exec_min - T_margin`. Stream 0 residue is routed as `BYPASS_RESIDUE`; negative slack, downstream overshoot, laterally unreachable `Y_B` and missing D22 grasp descriptors are rejected with `DEADLINE_MISSED`, `BEYOND_DISCHARGE`, `OUT_OF_WORKSPACE` and `NO_VALID_GRASP`. Feasible `operational_stream` 1-4 candidates are ranked by a bounded composite urgency score `(w_deadline * deadline_urgency + w_grasp * grasp_score + w_depth * depth_confidence) / sum(weights)` with deterministic tie-breaking on `(-urgency, ttg_ms, track_id)`; the emitted payload carries `frame_id`, `timestamp_s`, `ordered_queue` and `rejected_tracks` for Reza's D24 priority queue. Tests live in `tests/test_d24_deadline_scheduler.py`; all D01-D23 modules and the `257` existing tests stay untouched and D25 is not implemented.

## Technical Context

**Language/Version**: Python 3.10.1 (`D:\TraceSort-Data\.venv`)

**Primary Dependencies**: NumPy 2.2.6 plus the standard library `dataclasses`, `enum`, `json`, `math`, `time` (tests). No new third-party dependency and no SciPy/CV2 call on the scheduling hot path.

**Storage**: No database. The scheduler is in-memory only; the evidence report is a Markdown file.

**Testing**: `pytest` (`pytest.ini` sets `pythonpath = .`), run as `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q`.

**Target Platform**: Local Windows laptop, CPU only, offline, zero budget.

**Project Type**: Single Python simulation library (`simulation/`) with tests in `tests/`.

**Performance Goals**: Warmed per-frame scheduling for 15 tracked objects `< 1.0 ms`, so the `<= 50 ms` end-to-end budget and the D25 `>= 20 FPS` target survive.

**Constraints**: D01-D23 byte-identical with zero regressions (`257` existing tests); single picking arm; no SQLite; no D25 integrated FPS run / Gate 5 report; every emitted number finite; `ValueError` on invalid configuration or duplicate track ids.

**Scale/Scope**: One scheduling module, one configuration, five rejection reason codes, one composite score, three record types, one frame payload, one test module, one evidence report.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Gate | Status | Evidence |
|---|---|---|
| I. Zero-Budget Execution | PASS | Uses only the installed NumPy stack; no paid service, no new dependency. |
| II. PyBullet Owns All Physics | PASS | D24 is arithmetic on D23 state and D17/D18 geometry; it never imports PyBullet and adds no physics. |
| III. Two-Arm Scope Only | PASS | No arm, no second picking arm; only a per-frame target schedule for the single primary picker. |
| IV. Heavy Data on HDD | PASS | No data artifacts; venv stays on `D:\TraceSort-Data`. |
| V. Pytest for Every Code Task | PASS | New `tests/test_d24_deadline_scheduler.py` plus a full-suite regression run (`257` + D24). |
| Single SQLite database | PASS | No storage layer touched; the report is a Markdown file. |
| Day-level scope discipline | PASS | Scope limited to D24; D25 explicitly excluded. |
| Open Item #3 honesty | PASS | `T_exec_min`, `T_margin`, urgency horizon and composite weights are documented initial defaults, not empirically tuned values. |
| v3.1 contract fidelity | PASS | `ttg_ms`, `track_id`, `grasp_position_mm`, `grasp_normal` and `schema_version == "3.1"` are emitted on every queued candidate. |

**Result**: No violations; Complexity Tracking not required.

**Post-design re-check**: PASS after Phase 1 design. The artifacts add no dependency, no physics, no second picking arm, no database and no D25 scope; the analytic deadline equations, gating reason codes, deterministic ordering and `< 1.0 ms` budget remain verifiable with `pytest`.

## Project Structure

### Documentation (this feature)

```text
specs/016-d24-deadline-scheduler/
├── plan.md              # This file
├── research.md          # Phase 0 output: algorithmic decisions and alternatives
├── data-model.md        # Phase 1 output: entities, validation and exact formulas
├── quickstart.md        # Phase 1 output: runnable validation guide
├── contracts/           # Phase 1 output: public API contract
│   └── deadline_scheduler_api.md
├── checklists/
│   └── requirements.md  # Phase 2 output: requirement quality checklist
└── tasks.md             # Phase 3 output
```

### Source Code (repository root)

```text
simulation/
├── bytetrack_filter.py    # D23 (unchanged, consumed for TrackedObjectState)
├── workspace.py           # D17 (unchanged, consumed for R=0.85 m and belt bounds)
├── moving_frame.py        # D18 (unchanged, consumed for the interception window)
├── pca_grasp.py           # D22 (unchanged, optional descriptor typing)
├── deadline_scheduler.py  # D24 NEW: deadline equations + priority queue
└── reports/
    └── d24_deadline_scheduler_report.md   # D24 NEW evidence report

tests/
├── test_d23_bytetrack_filter.py    # unchanged (7 existing tests)
├── test_d24_deadline_scheduler.py  # D24 NEW test module
└── ...                             # 250 other existing tests unchanged
```

**Structure Decision**: The repository is a single Python simulation project. D24 adds exactly one scheduling module under `simulation/`, one test module under `tests/` and one Markdown report under `simulation/reports/`, matching the D01-D23 convention. The module imports D17/D18/D23 read-only, never imports PyBullet and never edits an existing module.

## Phase 0 / Phase 1 Outputs

- `research.md` records the eight decisions (exit-boundary derivation, effective velocity safeguard, slack definition, gating precedence, composite urgency, tie-breaking, payload shape, latency strategy) with rejected alternatives.
- `data-model.md` records every entity, field validation rule and the exact deadline/urgency formulas.
- `contracts/deadline_scheduler_api.md` records the public call signatures, return types and error contract.

## Complexity Tracking

> No constitution violations; this section is intentionally empty.

| Violation | Why Needed | Simpler Alternative Rejected Because |
|-----------|------------|-------------------------------------|
| None | N/A | N/A |

