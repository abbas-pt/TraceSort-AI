# Quickstart: Task D27 - Safe Sim Pause Hook (Clean State Suspend/Resume)

**Feature**: `020-d27-safe-sim-pause` | **Date**: 2026-12-19

> **Status**: these commands become runnable once `$speckit-implement` delivers `simulation/sim_pause.py` and `tests/test_d27_sim_pause.py`. Nothing here changes an existing module.

## Prerequisites

- Windows laptop, repository at `C:\Users\hp\Desktop\TraceSortAI`, virtual environment at `D:\TraceSort-Data\.venv` (HDD, per roadmap section 1).
- Python 3.10.1 and `pytest` from the virtual environment. No dataset, no checkpoint, no PyBullet GUI and no database are required: the pause tests use an in-process stepping probe and a real loopback daemon on an ephemeral port.
- Measured baseline before D27: `pytest -q` collects `300` tests (D01-D26) and reports `298 passed, 2 failed`. Both failures are pre-existing and outside D27 scope: `tests/test_d25_gate5_pipeline.py::test_d25_reports_exist_with_gate5_evidence` expects the pre-addendum `week_05_summary.md` heading numbering, and `tests/test_d18_moving_frame.py::test_d18_prediction_and_window_latency_budgets` is a load-sensitive `0.5 ms` window budget that passes when run alone on an idle host.

## 1. D27 test module

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest tests/test_d27_sim_pause.py -q
```

Expected: every D27 case passes - state preservation, step-for-step equality after resume, idempotent/thread-safe pause and resume, D09 IPC compatibility over a real loopback daemon, pause-aware deadline extension, the `PAUSE_TIMEOUT` cap and deterministic telemetry.

## 2. Pause a run by hand

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -c "from simulation.sim_pause import PausableWorkcell, SimulationPauseController`nclass Probe:`n    steps = 0`n    def step(self):`n        self.steps += 1`np = Probe(); c = SimulationPauseController(); w = PausableWorkcell(p, c)`nw.step(); c.pause(); w.step(); w.step(); c.resume(); w.step()`nprint(p.steps, w.skipped_steps, c.pause_count)"
```

Expected: `2 2 1` - two steps reached the workcell, two were skipped while paused, one pause window was opened.

## 3. Run the deterministic probe

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -c "from simulation.sim_pause import run_pause_probe`nr = run_pause_probe(cycles=3, paused_steps_per_cycle=10)`nprint(r.verdict_passed, r.state_preserved, r.trace_identical, r.paused_steps, r.executed_steps)"
```

Expected: `True True True 30 <executed>` - the paused state is preserved and the resumed trace is identical to the uninterrupted baseline.

## 4. Regenerate the D27 evidence report

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -c "from simulation.sim_pause import run_pause_probe, write_pause_report`nr = run_pause_probe(cycles=3, paused_steps_per_cycle=10)`nprint(write_pause_report(r, pytest_pass_count=0, pytest_total=0))"
```

Expected artifacts:

- `simulation/reports/d27_safe_pause_report.md`
- `runs/pause/d27_pause_events.jsonl` (only when `emit_telemetry=True`; git-ignored)

## 5. Confirm the protected files are untouched

```powershell
git status --porcelain simulation/robot_daemon.py tests/test_d26_security.py simulation/reports/d26_security_binding.md simulation/train_obb.py simulation/paths.py
git diff --stat -- simulation/robot_daemon.py tests/test_d26_security.py simulation/reports/d26_security_binding.md
```

Expected: no output for the tracked files and no diff at all - D27 is additive.

## 6. Full-suite regression

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q
```

Expected: the `300` pre-existing D01-D26 tests keep their measured baseline (`298 passed, 2 failed`, both failures pre-existing and outside D27 scope) plus the D27 tests passing - no new failure.

## 7. What "pass" looks like

| D27 criterion | Where it is proven |
|---|---|
| Pause suspends stepping | `PausableWorkcell.step()` returns without calling the wrapped `step()`; `skipped_steps` increases |
| State not corrupted | pre-pause and post-pause state snapshots are identical; `pick_state`/`state_steps`/attachment unchanged |
| Clean resume | resumed step trace equals the uninterrupted baseline trace |
| Idempotent and thread-safe | repeated `pause()`/`resume()` return the documented booleans; concurrent calls stay consistent |
| D09 IPC compatibility | real `RobotDaemon` on `port=0`: unchanged v3.1 receipts while paused, `BUSY` for an in-flight packet, completion after `resume()` |
| Pause-aware deadlines | `extend_deadline()` moves the deadline by exactly `paused_duration_s`; genuine expiry still reports `DEADLINE_EXPIRED` |
| Bounded pause | cap exceeded -> `timed_out`, one `pause_timeout` event, `PAUSE_TIMEOUT` error code, no auto-resume |
| Deterministic evidence | byte-identical JSONL with a fixed clock; `d27_safe_pause_report.md` exists with the verdicts and pytest counts |
