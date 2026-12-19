# Quickstart: Task D28 - Sim Memory Profiling (Zero Memory Leaks)

**Feature**: `021-d28-sim-memory-profiling` | **Date**: 2026-12-19

> **Status**: these commands become runnable once `$speckit-implement` delivers `simulation/memory_profile.py` and `tests/test_d28_memory_profile.py`. Nothing here changes an existing module.

## Prerequisites

- Windows laptop, repository at `C:\Users\hp\Desktop\TraceSortAI`, virtual environment at `D:\TraceSort-Data\.venv` (HDD, per roadmap section 1).
- Python 3.10.1 and `pytest` from the virtual environment. No dataset, no checkpoint, no PyBullet GUI and no database are required: the profiler measures in-process simulation cycles with the standard-library `tracemalloc`.
- Measured baseline before D28: `pytest -q` collects `317` tests (`300` D01-D26 + `17` D27). The two pre-existing full-suite failures recorded at D27 specification time are outside D28 scope: `tests/test_d25_gate5_pipeline.py::test_d25_reports_exist_with_gate5_evidence` expects the pre-addendum `week_05_summary.md` heading numbering, and `tests/test_d18_moving_frame.py::test_d18_prediction_and_window_latency_budgets` is a load-sensitive `0.5 ms` window budget that passes when run alone on an idle host.

## 1. D28 test module

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest tests/test_d28_memory_profile.py -q
```

Expected: every D28 case passes - clean repeated simulation cycles within the bounded growth threshold, intentional leak detection (`leak_detected`/`FAIL`), the probe's leaky negative control, deterministic JSON and Markdown output, configuration/tracing edge cases and the checked-in report evidence.

## 2. Profile a clean workload by hand

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -c "from simulation.memory_profile import SimulationCycleProbe, profile_memory_growth`np = SimulationCycleProbe()`nr = profile_memory_growth(p.cycle, workload='simulation_cycle_probe')`nprint(r.verdict, r.leak_detected, r.net_growth_bytes, r.peak_growth_bytes, r.growth_per_cycle_bytes)"
```

Expected: `PASS False <small net bytes> <positive peak bytes> <near-zero bytes/cycle>` - the bounded spawn/step/cleanup workload shows no unbounded growth.

## 3. Run the deterministic probe (clean run + leaky control)

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -c "from simulation.memory_profile import run_memory_probe`nr = run_memory_probe()`nprint(r.verdict_passed, r.clean.verdict, r.leaky_control.verdict, r.clean.net_growth_bytes, r.leaky_control.net_growth_bytes)"
```

Expected: `True PASS FAIL <small clean net bytes> <leaky net bytes above 16384>` - the clean run passes and the intentional leak is detected.

## 4. Regenerate the D28 evidence report and JSON artifact

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -c "from simulation.memory_profile import MEMORY_JSON_PATH, MEMORY_REPORT_PATH, run_memory_probe, write_memory_json, write_memory_report`nr = run_memory_probe()`nprint(write_memory_json(r, MEMORY_JSON_PATH))`nprint(write_memory_report(r, MEMORY_REPORT_PATH, json_path=MEMORY_JSON_PATH, pytest_pass_count=0, pytest_total=0))"
```

Expected artifacts:

- `simulation/reports/d28_memory_profile_report.md`
- `runs/memory/d28_memory_profile.json` (git-ignored)

## 5. Confirm the protected files are untouched

```powershell
git status --porcelain simulation/train_obb.py d13_yolo11_obb_colab.ipynb simulation/paths.py simulation/robot_daemon.py simulation/sim_pause.py tests/test_d26_security.py tests/test_d27_pause.py simulation/reports/d26_security_binding.md simulation/reports/d27_safe_pause_report.md
git diff --stat -- simulation/train_obb.py simulation/paths.py simulation/robot_daemon.py simulation/sim_pause.py tests/test_d26_security.py tests/test_d27_pause.py simulation/reports/d26_security_binding.md simulation/reports/d27_safe_pause_report.md
```

Expected: no output for the tracked files and no diff at all - D28 is additive.

## 6. Full-suite regression

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q
```

Expected: the `317` pre-existing D01-D27 tests keep their baseline plus the D28 tests passing - no new failure.

## 7. What "pass" looks like

| D28 criterion | Where it is proven |
|---|---|
| Clean repeated simulation cycles bounded | `SimulationCycleProbe` profiled for 30 cycles after 3 warmup cycles -> `leak_detected is False`, verdict `PASS`, `net_growth_bytes <= max_growth_bytes` |
| Zero unbounded leak | live items stay bounded across cycles; only counters persist; net growth is far below the 64 KiB threshold |
| Intentional leak detected | `LeakyCycleProbe` -> `net_growth_bytes > threshold`, `leak_detected is True`, verdict `FAIL`; the probe's negative control must be detected for `verdict_passed` |
| Peak vs net separated | a released per-cycle buffer raises `peak_growth_bytes` while net growth stays bounded (`PASS`) |
| Deterministic JSON | `to_json()` / `write_memory_json()` byte-identical for identical results, fixed key order, schema `1.0` |
| Deterministic report | `write_memory_report()` renders fixed sections with methodology, measured values, PASS/FAIL and pytest counts |
| Scope preserved | standard library only; no PyBullet import; protected D13/D15/D26/D27 files byte-identical |
