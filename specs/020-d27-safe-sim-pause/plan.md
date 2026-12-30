# Implementation Plan: Task D27 - Safe Sim Pause Hook (Clean State Suspend/Resume)

**Branch**: `020-d27-safe-sim-pause` | **Date**: 2026-12-19 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `/specs/020-d27-safe-sim-pause/spec.md`

## Summary

Deliver the Week 6 pause hook as a new, additive module `simulation/sim_pause.py` that suspends simulation stepping without corrupting state and without touching the D09/D26 daemon. `SimulationPauseController` is a thread-safe, mutex-protected state machine exposing `pause()`, `resume()`, `toggle()`, the read-only `is_paused` flag, `paused_duration_s`, `pause_count`, `timed_out`, `wait_if_paused()` and `extend_deadline()`. `PausableWorkcell` is a delegating proxy that wraps a `Workcell` (or any stepping object), forwards every attribute unchanged (`arm`, `config`, `client_id`, `start_commanded_pick`, `commanded_pick`, `command_result`, ...) and turns `step()` into a complete no-op while paused, so PyBullet does not advance, belt traction is not applied, the suction seal timer does not decay and the pick state machine does not move; `resume()` therefore continues from an identical state and a pause inserts zero physics steps. The D09 integration is the existing `RobotDaemon(workcell=PausableWorkcell(workcell, controller))` constructor argument - the daemon module stays byte-identical, the listener and owner threads keep polling (the pause never blocks the owner thread), and a packet received while idle and paused is still validated and accepted with the unchanged v3.1 receipt and executes after `resume()`. Because the D09/D26 deadline guard is wall-clock based, the controller reports the exact paused duration and `extend_deadline(deadline_monotonic)` shifts an active operation's deadline by exactly that duration on resume; a `max_pause_duration_s` cap (default `300.0`) marks the pause timed out, emits one `pause_timeout` telemetry event and fails a pending operation with the structured receipt code `PAUSE_TIMEOUT` instead of resuming motion unattended. Pause/resume/timeout events are emitted as deterministic JSONL records, `run_pause_probe()` produces the deterministic evidence and `write_pause_report()` renders `simulation/reports/d27_safe_pause_report.md`. Tests live in `tests/test_d27_sim_pause.py`; no D01-D26 module is modified.

## Technical Context

**Language/Version**: Python 3.10.1 (`D:\TraceSort-Data\.venv`)

**Primary Dependencies**: Standard library only - `dataclasses`, `enum`, `json`, `math`, `threading`, `time`, `pathlib`, `typing` - plus the existing `simulation.robot_daemon` (consumed read-only by the IPC test) and `pytest`. No new third-party dependency, no NumPy requirement in the pause module, no SciPy.

**Storage**: No database. Pause telemetry is one JSONL file (default under the git-ignored `runs/` tree, caller-overridable) and the D27 evidence report is Markdown under `simulation/reports/`.

**Testing**: `pytest` (`pytest.ini` sets `pythonpath = .`), run as `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q`. Timing is driven by an injected monotonic `clock` callable, so the tests do not sleep and stay deterministic.

**Target Platform**: Local Windows laptop, CPU only, offline, zero budget.

**Project Type**: Single Python simulation library (`simulation/`) with tests in `tests/`.

**Performance Goals**: `pause()`/`resume()` and the `is_paused` gate must be negligible next to the `1/240 s` (`4.17 ms`) workcell tick: a single lock-protected boolean read on the `step()` path and no allocation on the hot path, so the D09 IPC `< 2 ms` budget and the D25 `>= 20 FPS` integrated budget are unaffected.

**Constraints**: `simulation/robot_daemon.py`, `tests/test_d26_security.py`, `simulation/reports/d26_security_binding.md`, `simulation/train_obb.py`, `d13_yolo11_obb_colab.ipynb` and `simulation/paths.py` stay unmodified; D09 v3.1 IPC unchanged; no new dependency; no second picking arm; no SQLite; `ValueError` on invalid configuration.

**Scale/Scope**: One new module (`simulation/sim_pause.py`), one new test module (`tests/test_d27_sim_pause.py`), one new report (`simulation/reports/d27_safe_pause_report.md`), one JSONL telemetry path and this Spec-Kit folder.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Gate | Status | Evidence |
|---|---|---|
| I. Zero-Budget Execution | PASS | Standard library only; no paid service, no new dependency. |
| II. PyBullet Owns All Physics | PASS | The hook only decides whether `Workcell.step()` runs; it adds no physics, no integrator and no state estimator. Freezing physics is the absence of a `stepSimulation` call, not an alternative physics model. |
| III. Two-Arm Scope Only | PASS | Single primary UR5 picking arm; only the existing workcell is wrapped. |
| IV. Heavy Data on HDD | PASS | No datasets or checkpoints; the telemetry is a small JSONL file under the git-ignored `runs/` tree. |
| V. Pytest for Every Code Task | PASS | New `tests/test_d27_sim_pause.py` plus a full-suite regression run. |
| Single SQLite database | PASS | No storage layer touched; telemetry is a JSONL file. |
| Day-level scope discipline | PASS | Scope limited to D27 (pause hook, D09 compatibility, evidence); no D28/D29 work. |
| Automatic Weekly Summary Rule | PASS | The Week 6 summary is a D30 deliverable and is not claimed here. |
| Open Item honesty | PASS | `max_pause_duration_s = 300.0` is recorded as a documented initial safety default, not a tuned value. |
| v3.1 contract fidelity | PASS | No packet or receipt key is added, renamed or removed; `PAUSE_TIMEOUT` uses the existing free-form `error_code` field. |

**Result**: No violations; Complexity Tracking records the single daemon-internal read/write used for pause-aware deadline extension.

## Project Structure

### Documentation (this feature)

```text
specs/020-d27-safe-sim-pause/
├── plan.md              # This file
├── research.md          # Phase 0 output: pause-gate, IPC and deadline decisions
├── data-model.md        # Phase 1 output: entities, validation and event contracts
├── quickstart.md        # Phase 1 output: runnable validation guide
├── contracts/           # Phase 1 output: public API contract
│   └── sim_pause_api.md
├── checklists/
│   └── requirements.md  # Phase 2 output: requirement quality checklist
└── tasks.md             # Phase 3 output
```

### Source Code (repository root)

```text
simulation/
├── sim_pause.py               # D27 NEW: pause controller, workcell proxy, probe, report writer
├── robot_daemon.py            # D09/D26 UNCHANGED (consumed through the workcell= constructor argument)
├── world.py                   # D15 workcell UNCHANGED (wrapped, never edited)
├── paths.py                   # UNCHANGED
└── reports/
    └── d27_safe_pause_report.md   # D27 NEW pause evidence

tests/
├── test_d09_daemon.py         # UNCHANGED
├── test_d26_security.py       # UNCHANGED
├── test_d27_sim_pause.py      # D27 NEW test module
└── ...                        # all other existing tests unchanged
```

**Structure Decision**: The repository is a single Python simulation project. D27 adds exactly one module under `simulation/`, one test module under `tests/` and one Markdown report, matching the D21-D25 convention. The pause hook is wired by delegation (the proxy is passed to the existing `RobotDaemon(workcell=...)` argument), so the D09/D26 daemon and every other protected file remain byte-identical - the strongest possible guarantee that the IPC contract is intact.

## Phase 0 / Phase 1 Outputs

- `research.md` records the eight D27 decisions (gate on `step()` instead of blocking the owner thread, proxy instead of daemon edit, zero physics steps instead of a frozen-world snapshot, monotonic clock injection, pause-aware deadline extension on resume, bounded pause cap with `PAUSE_TIMEOUT`, deterministic event telemetry, and real-daemon IPC compatibility testing) with rejected alternatives.
- `data-model.md` records every entity, field validation rule and the event/telemetry contracts.
- `contracts/sim_pause_api.md` records the public call signatures, return types and error contract.
- `quickstart.md` records the runnable validation commands and expected outcomes.

## Complexity Tracking

| Violation | Why Needed | Simpler Alternative Rejected Because |
|-----------|------------|-------------------------------------|
| Pause-aware deadline extension reads the daemon's active-operation record (`_active` / `_lock`) instead of a public daemon API | `simulation/robot_daemon.py` is a protected file for D27, and a wall-clock `ttg_ms` deadline would otherwise expire every in-flight command during a pause. | Editing the daemon to add a public deadline API would violate the "do not modify `simulation/robot_daemon.py`" constraint; letting deadlines expire during a pause would break the roadmap's "safe pause" requirement. The helper performs one lock-guarded read/modify of an existing documented runtime field and changes no daemon logic. |
| Probe + report artifact for a hook (beyond the roadmap's "pytest" wording) | D27 is `[Share -> Reza]` and the Week 6 chain (`017`-`020`) records each day's evidence as a Markdown report. | Reporting only the pytest count would leave the pause evidence undocumented for Reza's operator console and the D30 Gate 6 review; the probe is a pure in-process helper with no new dependency. |

**Post-design re-check**: PASS after Phase 1 design. The design adds no dependency, no physics, no second picking arm, no database and no D28+ scope; state preservation, D09 IPC compatibility, deadline extension and telemetry determinism are all verifiable with `pytest`.
