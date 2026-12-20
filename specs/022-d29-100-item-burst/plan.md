# Implementation Plan: Task D29 - 100-Item Ingestion Burst (Gate 6 Burst Test Runner)

**Branch**: `022-d29-100-item-burst` | **Date**: 2026-12-20 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `/specs/022-d29-100-item-burst/spec.md`

## Summary

Deliver the Week 6 burst test as a new, additive module `simulation/burst_runner.py` that ingests a 100-item burst at once and processes it cleanly through the existing D24 deadline/urgency priority queue. `BurstTestRunner` is the ingestion gate plus a deterministic discrete-event loop: `ingest()` accepts the whole burst in order without silently dropping a valid item; `run()` advances the belt by `belt_speed_mps * tick_s` per tick, completes a pick after `pick_duration_s`, calls `DeadlineScheduler.schedule_frame(...)` on the live `TrackedObjectState` records, removes and counts D24-gate rejections, starts the rank-1 candidate whenever the arm is idle, records one `BurstReceipt` per completed pick (deterministic `command_id`, queue rank, urgency, `ttg_ms`, `slack_ms`, start/completion times) and releases at most one intake item per tick onto the infeed when the conveyor clearance allows. A deterministic tick budget bounds the loop: exhausting it with work remaining sets `deadlock_detected = True`, `dropped_count = ingested_count - completed_count` always holds, and the verdict is `PASS` only when the burst is not deadlocked, all 100 items are ingested and completed and nothing is dropped. `run_burst_probe()` adds the Gate 6 memory clause by reusing the D28 `SimulationMemoryProfiler` over repeated full 100-item burst cycles (`tracemalloc` + `gc`, threshold `65536` bytes) and returns `verdict_passed` only when the burst and the memory window both pass. Results serialise deterministically (fixed key order, schema `1.0`, compact JSON, `receipts_sha256`), `write_burst_json()` / `write_burst_report()` write the git-ignored `runs/burst/d29_burst_report.json` and the tracked `simulation/reports/d29_burst_report.md`, and `tests/test_d29_burst.py` proves the clean burst, the drop/deadlock failure modes, the validation matrix, the bounded memory window and the untouched protected files. No D01-D28 module is modified.

## Technical Context

**Language/Version**: Python 3.10.1 (`D:\TraceSort-Data\.venv`)

**Primary Dependencies**: Standard library only - `dataclasses`, `hashlib`, `json`, `math`, `pathlib`, `typing` - plus the existing repository modules consumed read-only: `simulation.bytetrack_filter.TrackedObjectState` (D23 record), `simulation.deadline_scheduler` (D24 `DeadlineScheduler`, `DeadlineSchedulerConfig`, `BELT_DISCHARGE_X_M`, `ScheduleRejectionReason`) and `simulation.memory_profile` (D28 `SimulationMemoryProfiler`, `MemoryProfileConfig`, `MemoryProfileResult`, `MEMORY_VERDICT_PASS`), plus `pytest`. No new third-party dependency (NumPy arrives via the existing D23 module and is not imported by the D29 module itself); no PyBullet import; no database.

**Storage**: No database. One git-ignored JSON artifact (`runs/burst/d29_burst_report.json`) and one tracked Markdown evidence report (`simulation/reports/d29_burst_report.md`).

**Testing**: `pytest` (`pytest.ini` sets `pythonpath = .`), run as `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q`. Everything is in-process and deterministic: no sleeps, no threads, no wall-clock time, no randomness.

**Target Platform**: Local Windows laptop, CPU only, offline, zero budget.

**Project Type**: Single Python simulation library (`simulation/`) with tests in `tests/`.

**Performance Goals**: One default 100-item burst must run in well under a second (~800 ticks, <= ~10 live tracks per tick) so that the D29 test module and the repeated-burst memory window stay fast; the memory window reuses D28's preallocated sample array and never allocates profiler bookkeeping inside the measured window.

**Constraints**: `simulation/train_obb.py`, `d13_yolo11_obb_colab.ipynb`, `simulation/paths.py`, `simulation/robot_daemon.py`, `simulation/sim_pause.py`, `simulation/memory_profile.py`, `simulation/deadline_scheduler.py`, `tests/test_d26_security.py`, `tests/test_d27_pause.py`, `tests/test_d28_memory_profile.py`, `simulation/reports/d26_security_binding.md`, `simulation/reports/d27_safe_pause_report.md` and `simulation/reports/d28_memory_profile_report.md` stay unmodified; D24 thresholds/weights unchanged; no new dependency; no second picking arm; no SQLite; `ValueError`/`RuntimeError` on invalid configuration and usage; no `git commit`/`git push`.

**Scale/Scope**: One new module (`simulation/burst_runner.py`), one new test module (`tests/test_d29_burst.py`), one new report (`simulation/reports/d29_burst_report.md`), one git-ignored JSON artifact path and this Spec-Kit folder.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Gate | Status | Evidence |
|---|---|---|
| I. Zero-Budget Execution | PASS | Standard library plus existing repository modules; no paid service, no new dependency. |
| II. PyBullet Owns All Physics | PASS | D29 adds no physics model and no integrator; it is a queue/ingestion test that models conveyor timing on a deterministic tick and drives the existing D24 scheduler read-only. The report states that PyBullet stepping is out of scope, exactly as D28 does for its cycle probe. |
| III. Two-Arm Scope Only | PASS | Single primary UR5 picking arm; the burst is served by one arm at `pick_duration_s` per item. No second picking arm is built. |
| IV. Heavy Data on HDD | PASS | No datasets or checkpoints; the JSON artifact is a small file under the git-ignored `runs/` tree. |
| V. Pytest for Every Code Task | PASS | New `tests/test_d29_burst.py` plus a full-suite regression run. |
| Single SQLite database | PASS | No storage layer touched. |
| Day-level scope discipline | PASS | Scope limited to D29 (burst runner, burst test, evidence); no D30 work. |
| Automatic Weekly Summary Rule | PASS | The Week 6 summary is a D30 deliverable and is not claimed here. |
| Open Item honesty | PASS | The tick/headway/pick defaults and the `65536`-byte threshold are recorded as documented initial defaults; modelled timing and Python-side memory scope are stated. |
| v3.1 / D24 contract fidelity | PASS | D24 thresholds, weights and `DeadlineScheduleFrame` contract are consumed unchanged; receipt `command_id`s follow the v3.1 shape; no packet or receipt key of D09/D24 is changed. |

**Result**: No violations; Complexity Tracking records the single deliberate modelling assumption (tick-driven conveyor instead of PyBullet stepping).

## Project Structure

### Documentation (this feature)

```text
specs/022-d29-100-item-burst/
├── plan.md              # This file
├── research.md          # Phase 0 output: queue, tick, accounting, memory and evidence decisions
├── data-model.md        # Phase 1 output: entities, validation, loop order and artifact contracts
├── quickstart.md        # Phase 1 output: runnable validation guide
├── contracts/           # Phase 1 output: public API contract
│   └── burst_runner_api.md
├── checklists/
│   └── requirements.md  # Requirement quality checklist
└── tasks.md             # Phase 2 output ($speckit-tasks)
```

### Source Code (repository root)

```text
simulation/
├── burst_runner.py            # D29 NEW: burst config/items/receipts, runner, probe, report writer
├── deadline_scheduler.py      # D24 UNCHANGED (queue consumed read-only)
├── bytetrack_filter.py        # D23 UNCHANGED (TrackedObjectState consumed read-only)
├── memory_profile.py          # D28 UNCHANGED (SimulationMemoryProfiler consumed read-only)
├── robot_daemon.py            # D09/D26 UNCHANGED
├── paths.py                   # UNCHANGED
└── reports/
    └── d29_burst_report.md    # D29 NEW burst + memory evidence

tests/
├── test_d24_deadline_scheduler.py   # UNCHANGED
├── test_d28_memory_profile.py       # UNCHANGED
├── test_d29_burst.py                # D29 NEW test module
└── ...                              # all other existing tests unchanged

runs/
└── burst/
    └── d29_burst_report.json        # D29 NEW artifact, git-ignored
```

**Structure Decision**: The repository is a single Python simulation project. D29 adds exactly one module under `simulation/`, one test module under `tests/`, one Markdown report and one git-ignored JSON artifact, matching the D21-D28 convention. The burst runner is wired by composition: it receives the existing `DeadlineScheduler` (or builds the default one) and delegates memory measurement to the existing D28 profiler, so every existing module remains byte-identical - the strongest possible guarantee that the D24 queue contract and the D28 memory evidence are intact.

## Phase 0 / Phase 1 Outputs

- `research.md` records the nine D29 decisions (real D24 `schedule_frame` queue, deterministic tick model, 100 accepted items released at a deterministic headway, tick/pick defaults, drop/rejection/deadlock accounting, priority order and receipt contents, repeated-burst memory window via D28, deterministic JSON/Markdown evidence with `receipts_sha256`, and the additive stdlib import boundary) with rejected alternatives.
- `data-model.md` records every entity, field validation rule, the per-tick loop order, the tracked-object construction and the artifact/report contracts.
- `contracts/burst_runner_api.md` records the public call signatures, return types, JSON key order and error contract.
- `quickstart.md` records the runnable validation commands and expected outcomes.

## Complexity Tracking

| Violation | Why Needed | Simpler Alternative Rejected Because |
|-----------|------------|-------------------------------------|
| Burst timing is a deterministic tick model, not PyBullet stepping | D29 must be byte-reproducible (receipts digest, memory window, pytest) and must not touch the protected `robot_daemon.py` or need PyBullet/GUI in CI. The D24 queue itself is the production code. | Stepping a real `Workcell` through the daemon would add wall-clock/thread non-determinism, a PyBullet dependency to the test and minutes of runtime, and would drag the protected D09 path into a burst that is about the priority queue. The report states the modelling scope. |
| Burst items are released onto the belt at a configured headway after a single 100-item ingest | The D24 gate only accepts items with `slack_ms >= 0` (`x <= 0.8125 m`), so at most ~7 items are valid candidates at once; a 100-item single frame would be rejected by the unchanged D24 geometry. | Putting 100 items in one frame would either lose most of them to `DEADLINE_MISSED`/`BEYOND_DISCHARGE` or require weakening the D24 contract that Gate 5 signed off. |
| Probe + report artifact for a burst runner (beyond the roadmap's "burst test runner passes cleanly") | D29 is `[Sync <-> Reza's queue]` and the Week 6 chain records each day's evidence as a deterministic Markdown report plus a git-ignored JSON artifact. | Reporting only the pytest count would leave Reza without the burst/memory numbers at Gate 6; the probe reuses D28 and adds no dependency. |

**Post-design re-check**: PASS after Phase 1 design. The design adds no dependency, no physics, no second picking arm, no database and no D30 scope; clean completion, drop/deadlock detection, bounded memory and deterministic artifacts are all verifiable with `pytest`.
