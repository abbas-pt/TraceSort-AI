# Quickstart: Task D29 - 100-Item Ingestion Burst (Gate 6 Burst Test Runner)

**Feature**: `022-d29-100-item-burst` | **Date**: 2026-12-20

> **Status**: these commands become runnable once `$speckit-implement` delivers `simulation/burst_runner.py` and `tests/test_d29_burst.py`. Nothing here changes an existing module.

## Prerequisites

- Windows laptop, repository at `C:\Users\hp\Desktop\TraceSortAI`, virtual environment at `D:\TraceSort-Data\.venv` (HDD, per roadmap section 1).
- Python 3.10.1 and `pytest` from the virtual environment. No PyBullet GUI, no GPU, no dataset and no database are required: the burst runs the real D24 queue in-process on a deterministic tick loop and the memory window uses the D28 profiler.
- Measured baseline before D29: `pytest -q` collects `333` tests (`300` D01-D26 + `17` D27 + `16` D28). The two pre-existing full-suite failures recorded since D27 are outside D29 scope: `tests/test_d25_gate5_pipeline.py::test_d25_reports_exist_with_gate5_evidence` (pre-addendum `week_05_summary.md` heading numbering) and `tests/test_d18_moving_frame.py::test_d18_prediction_and_window_latency_budgets` (load-sensitive `0.5 ms` window budget that passes alone on an idle host).

## 1. D29 test module

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest tests/test_d29_burst.py -q
```

Expected: every D29 case passes - the 100-item burst completes with zero drops/rejections and no deadlock, deterministic receipts/metrics, dense-burst drop detection, tick-budget deadlock detection, configuration/input validation, bounded memory across repeated bursts, the probe verdict, deterministic JSON/Markdown output and the checked-in report evidence.

## 2. Run the 100-item burst by hand

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -c "from simulation.burst_runner import run_burst`nr = run_burst()`nprint(r.verdict, r.item_count, r.ingested_count, r.completed_count, r.dropped_count, r.rejected_count, r.max_queue_depth, r.ticks, r.simulated_time_s, r.throughput_items_per_s, r.deadlock_detected)`nprint(r.receipts_sha256)"
```

Expected: `PASS 100 100 100 0 0 <small queue depth> <ticks> <sim seconds> <throughput> False` and a stable 64-hex SHA-256 - identical on a repeated run.

## 3. Inspect a receipt and the drop/deadlock failure modes

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -c "from simulation.burst_runner import run_burst`nr = run_burst()`nprint(r.receipts[0].to_dict())`nd = run_burst(release_headway_m=0.01)`nprint('dense:', d.verdict, d.dropped_count, d.rejected_count)`nk = run_burst(max_ticks=3)`nprint('deadlock:', k.deadlock_detected, k.verdict)"
```

Expected: the first receipt has `queue_rank == 1`, `slack_ms >= 0`, `status == "completed"`; the dense burst reports `FAIL` with drops; the `max_ticks=3` run reports `True FAIL` - the runner is not a rubber stamp.

## 4. Run the deterministic probe (burst + repeated-burst memory window)

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -c "from simulation.burst_runner import run_burst_probe`np = run_burst_probe()`nprint(p.verdict_passed, p.burst.verdict, p.memory.verdict, p.memory.leak_detected, p.memory.net_growth_bytes, p.burst_cycles, p.burst_warmup_cycles)"
```

Expected: `True PASS PASS False <small net bytes> 3 1` - the reference 100-item burst passes and the repeated burst window shows no unbounded memory growth.

## 5. Regenerate the D29 evidence report and JSON artifact

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -c "from simulation.burst_runner import BURST_JSON_PATH, BURST_REPORT_PATH, run_burst_probe, write_burst_json, write_burst_report`np = run_burst_probe()`nprint(write_burst_json(p, BURST_JSON_PATH))`nprint(write_burst_report(p, BURST_REPORT_PATH, json_path=BURST_JSON_PATH, pytest_pass_count=0, pytest_total=0))"
```

Expected artifacts:

- `simulation/reports/d29_burst_report.md`
- `runs/burst/d29_burst_report.json` (git-ignored)

## 6. Confirm the protected files are untouched

```powershell
git status --porcelain simulation/train_obb.py d13_yolo11_obb_colab.ipynb simulation/paths.py simulation/robot_daemon.py simulation/sim_pause.py simulation/memory_profile.py simulation/deadline_scheduler.py tests/test_d26_security.py tests/test_d27_pause.py tests/test_d28_memory_profile.py simulation/reports/d26_security_binding.md simulation/reports/d27_safe_pause_report.md simulation/reports/d28_memory_profile_report.md
git diff --stat -- simulation/train_obb.py simulation/paths.py simulation/robot_daemon.py simulation/sim_pause.py simulation/memory_profile.py simulation/deadline_scheduler.py tests/test_d26_security.py tests/test_d27_pause.py tests/test_d28_memory_profile.py
```

Expected: no output for the tracked files and no diff at all - D29 is additive.

## 7. Full-suite regression

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q
```

Expected: the `333` pre-existing D01-D28 tests keep their baseline plus the D29 tests passing - no new failure.

## 8. What "pass" looks like

| D29 criterion | Where it is proven |
|---|---|
| 100-item burst completes cleanly | `run_burst()` -> `ingested_count == 100`, `completed_count == 100`, `dropped_count == 0`, `rejected_count == 0`, `deadlock_detected is False`, `verdict == "PASS"` |
| No valid command dropped | every accepted item has a receipt (clean burst) or is counted in `dropped_count` (fail runs); `ingested_count == completed_count + dropped_count` always |
| No deadlock | deterministic tick budget; the loop terminates and `deadlock_detected` flags an exhausted budget (`max_ticks=3` -> `FAIL`) |
| Real D24 queue used | `DeadlineScheduler.schedule_frame` drives every tick; receipts carry the queue rank, urgency and slack at pick start |
| Deterministic receipts/metrics | fixed key order, rounded floats, `receipts_sha256`, byte-identical `to_json()` on repeated runs |
| Bounded memory (Gate 6) | D28 `SimulationMemoryProfiler` over repeated full burst cycles -> `leak_detected is False`, memory `PASS`; retained-result leak -> `FAIL` |
| Deterministic report | `write_burst_report()` renders fixed sections with burst results, memory stability table, receipt digest, PASS/FAIL and pytest counts |
| Scope preserved | stdlib + `simulation.deadline_scheduler` / `bytetrack_filter` / `memory_profile` only; no PyBullet, no database, protected files byte-identical |
