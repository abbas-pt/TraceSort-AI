# Implementation Plan: Task D28 - Sim Memory Profiling (Zero Memory Leaks)

**Branch**: `021-d28-sim-memory-profiling` | **Date**: 2026-12-19 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `/specs/021-d28-sim-memory-profiling/spec.md`

## Summary

Deliver the Week 6 memory profiling evidence as a new, additive, standard-library-only module `simulation/memory_profile.py`. `SimulationMemoryProfiler` wraps `tracemalloc` (started/stopped only when the caller was not already tracing) and `gc.collect()`: it runs `warmup_cycles` unmeasured cycles, collects garbage, records the baseline traced bytes, resets the peak, runs `cycles` measured cycles sampling current traced bytes after each cycle into a preallocated `array('q')` (so the profiler's own bookkeeping does not appear as growth), collects garbage again, reads `final` and `peak`, and computes `net_growth_bytes = final - baseline`, `peak_growth_bytes = peak - baseline`, `growth_per_cycle_bytes`, `max_single_cycle_growth_bytes`, `leak_detected = net_growth > max_growth_bytes` and verdict `PASS`/`FAIL`. `SimulationCycleProbe` is the deterministic bounded spawn/step/cleanup workload (spawn `items_per_cycle`, step each live item `steps_per_item` times, complete and release items past their window, cap live items at `max_live_items`, keep counters only). `LeakyCycleProbe` retains every spawned record as the intentional-leak negative control. `run_memory_probe()` profiles the clean probe and the leaky control in separate tracing sessions and returns a `MemoryProbeResult` whose `verdict_passed` requires the clean run PASS and the leaky control detected. `MemoryProfileResult`/`MemoryProbeResult` expose `to_dict()`/`to_json()` with fixed key order and schema `1.0`; `write_memory_json()` writes the compact JSON artifact (`runs/memory/d28_memory_profile.json` default, git-ignored) and `write_memory_report()` renders `simulation/reports/d28_memory_profile_report.md` with methodology, measured clean/control values, PASS/FAIL verdicts and pytest counts. Tests live in `tests/test_d28_memory_profile.py`; the D13/D15/D26/D27 files stay byte-identical and no dependency, database, second arm or D29/D30 work is added.

## Technical Context

**Language/Version**: Python 3.10.1 (`D:\TraceSort-Data\.venv`)

**Primary Dependencies**: Standard library only - `array`, `dataclasses`, `gc`, `json`, `math`, `pathlib`, `tracemalloc`, `typing` - plus `pytest` for the tests. No PyBullet import, no NumPy requirement, no new third-party dependency.

**Storage**: No database. The JSON artifact is a single JSON file (default under the git-ignored `runs/` tree, caller-overridable) and the D28 evidence report is Markdown under `simulation/reports/`.

**Testing**: `pytest` (`pytest.ini` sets `pythonpath = .`), run as `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q`. Profiling runs in-process with no sleeps and no GUI.

**Target Platform**: Local Windows laptop, CPU only, offline, zero budget.

**Project Type**: Single Python simulation library (`simulation/`) with tests in `tests/`.

**Performance Goals**: Profiling is a test/evidence tool, not a hot path: the clean probe (30 cycles x 8 items x 4 steps = ~1000 small object updates) must finish in well under a second; tracemalloc overhead is confined to the measured window; no simulation tick budget is affected because no simulation module is changed.

**Constraints**: `simulation/train_obb.py`, `d13_yolo11_obb_colab.ipynb`, `simulation/paths.py`, `simulation/robot_daemon.py`, `simulation/sim_pause.py`, `tests/test_d26_security.py`, `tests/test_d27_pause.py`, `simulation/reports/d26_security_binding.md` and `simulation/reports/d27_safe_pause_report.md` stay unmodified; no new dependency; no SQLite; no second picking arm; no D29/D30 scope; `ValueError` on invalid configuration; no git commit/push.

**Scale/Scope**: One new module (`simulation/memory_profile.py`), one new test module (`tests/test_d28_memory_profile.py`), one new report (`simulation/reports/d28_memory_profile_report.md`), one git-ignored JSON artifact (`runs/memory/d28_memory_profile.json`) and this Spec-Kit folder.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Gate | Status | Evidence |
|---|---|---|
| I. Zero-Budget Execution | PASS | Standard library only; no paid service, no new dependency. |
| II. PyBullet Owns All Physics | PASS | The profiler only observes allocations of Python simulation state; it adds no physics, no integrator and no alternative physics model, and imports no PyBullet. |
| III. Two-Arm Scope Only | PASS | Single primary UR5 scope; no new arm is built. |
| IV. Heavy Data on HDD | PASS | No datasets or checkpoints; the JSON artifact is a small file under the git-ignored `runs/` tree. |
| V. Pytest for Every Code Task | PASS | New `tests/test_d28_memory_profile.py` plus a full-suite regression run. |
| Single SQLite database | PASS | No storage layer touched; the JSON artifact is a plain file. |
| Day-level scope discipline | PASS | Scope limited to D28 (memory profiling module, tests, evidence); no D29/D30 work. |
| Automatic Weekly Summary Rule | PASS | The Week 6 summary is a D30 deliverable and is not claimed here. |
| Open Item honesty | PASS | `max_growth_bytes = 65536` and the leaky control threshold `16384` are recorded as documented initial defaults, not tuned values; `tracemalloc` scope (Python allocations, not PyBullet C++ arena) is stated explicitly. |
| v3.1 contract fidelity | PASS | No D09 IPC file or payload is touched; D27's pause hook and D26's secure binding stay byte-identical. |

**Result**: No violations; Complexity Tracking is not required (no constitution violation). The one design note is recorded in Research Decision 2 (profiler bookkeeping allocated before the baseline).

## Project Structure

### Documentation (this feature)

```text
specs/021-d28-sim-memory-profiling/
├── plan.md              # This file
├── research.md          # Phase 0 output: measurement, threshold, determinism and scope decisions
├── data-model.md        # Phase 1 output: entities, validation and JSON contracts
├── quickstart.md        # Phase 1 output: runnable validation guide
├── contracts/           # Phase 1 output: public API contract
│   └── memory_profile_api.md
├── checklists/
│   └── requirements.md  # Spec quality checklist
└── tasks.md             # Phase 3 output ($speckit-tasks)
```

### Source Code (repository root)

```text
simulation/
├── memory_profile.py          # D28 NEW: tracemalloc/gc profiler, probes, JSON/report writers
├── sim_pause.py               # D27 UNCHANGED
├── robot_daemon.py            # D09/D26 UNCHANGED
├── paths.py                   # UNCHANGED
└── reports/
    └── d28_memory_profile_report.md   # D28 NEW memory-profiling evidence

tests/
├── test_d28_memory_profile.py  # D28 NEW test module
├── test_d27_pause.py           # D27 UNCHANGED
├── test_d26_security.py        # D26 UNCHANGED
└── ...                         # all other existing tests unchanged
```

**Structure Decision**: The repository is a single Python simulation project. D28 adds exactly one module under `simulation/`, one test module under `tests/` and one Markdown report, matching the D21-D27 convention. The profiler is purely additive: it accepts any cycle callable, imports no simulation module, and leaves the simulation, daemon, pause hook and every other protected file byte-identical.

## Phase 0 / Phase 1 Outputs

- `research.md` records the eight D28 decisions (tracemalloc over psutil/objgraph/rss, profiler bookkeeping allocated before baseline, warmup + gc before baseline, net-growth threshold verdict with peak reported separately, bounded deterministic clean probe, leaky negative control, deterministic fixed-key-order JSON/report, and isolated tracing sessions with caller-state preservation) with rejected alternatives.
- `data-model.md` records every entity, field validation rule and the JSON/report contracts.
- `contracts/memory_profile_api.md` records the public call signatures, return types and error contract.
- `quickstart.md` records the runnable validation commands and expected outcomes.

## Complexity Tracking

> No constitution violations: the plan adds no dependency, no physics, no second picking arm, no database and no D29+ scope. The profiler's own sample buffer is preallocated before the baseline (Research Decision 2) so the measured net growth reflects the workload, not the profiler.

**Post-design re-check**: PASS after Phase 1 design. Bounded clean growth, intentional-leak detection, deterministic JSON/report evidence and protected-file isolation are all verifiable with `pytest`.
