# D28 Sim Memory Profiling Report (Zero Memory Leaks)

**Feature**: `021-d28-sim-memory-profiling` | **Date**: 2026-12-19 | **JSON schema**: `1.0` | **Method**: standard-library `tracemalloc` + `gc` | **Owner**: Abbas (D28) | **Consumer**: Reza (D30 Gate 6 review)

## 1. Executive Summary
D28 adds a lightweight, standard-library-only simulation memory profiler (`SimulationMemoryProfiler` in `simulation/memory_profile.py`) that uses `tracemalloc` with `gc.collect()` around the measurement window to report peak and net traced memory growth across repeated simulation step/spawn/cleanup cycles and to flag unbounded growth against a configurable threshold. The bounded clean workload stays far below the threshold and the intentional-leak negative control is flagged `FAIL`, proving the detector is not a no-op. The measured scope is Python-side simulation state (traced allocations); PyBullet C++ arena memory is not covered by this lightweight profiler. No D01-D27 module was modified by D28; the later G-3/G-6 hardening made additive changes to `simulation/robot_daemon.py` (exclusive loopback bind, public daemon helpers, additive `PAUSE`/`RESUME` packets).

## 2. Methodology
- **Tooling**: `tracemalloc` (Python allocation tracing) started/stopped by the profiler when the caller was not already tracing, with `gc.collect()` before the baseline and after the measured window; no third-party profiler.
- **Clean cycle model (`SimulationCycleProbe`)**: each cycle spawns `8` conveyor items, advances every live item `4` fixed time steps (`x_m` and `confidence` updates), completes and releases items that reach the end of their window, and keeps a bounded live-item buffer; only integer counters persist between cycles.
- **Warmup**: `3` unmeasured clean cycles prime one-time caches before the baseline reading.
- **Measured window**: `30` clean cycles; current traced memory is sampled after every cycle, and peak traced memory is read after `reset_peak()` at the baseline.
- **Leak criterion**: `net_growth_bytes = final_bytes - baseline_bytes`; `leak_detected = net_growth_bytes > max_growth_bytes`; verdict is `PASS` iff no leak is detected. Peak growth is reported separately and a negative net growth is never a leak.
- **Negative control (`LeakyCycleProbe`)**: every spawned item record (fixed payload) is retained for the whole run; the control must exceed its own control threshold and be flagged `FAIL` for the probe verdict to pass.

## 3. Probe Summary

| Measurement | Clean simulation cycle probe | Intentional leak control |
|---|---|---|
| Workload | `simulation_cycle_probe` | `leaky_control` |
| Cycles | 30 | 8 |
| Warmup cycles | 3 | 1 |
| Growth threshold (bytes) | 65536 | 16384 |
| Baseline traced bytes | 1192 | 10728 |
| Final traced bytes | 1524 | 93852 |
| Net growth (bytes) | 332 | 83124 |
| Peak growth (bytes) | 2980 | 83268 |
| Growth per cycle (bytes/cycle) | 11.067 | 10390.500 |
| Max single-cycle growth (bytes) | 2512 | 10520 |
| Leak detected | NO | YES |
| Verdict | PASS | FAIL |

## 4. Verdicts

| D28 criterion | Verdict | Evidence |
|---|---|---|
| Bounded memory growth on clean repeated simulation cycles (zero unbounded leak) | PASS | net growth 332 bytes over 30 cycles vs threshold 65536 bytes (11.067 bytes/cycle) |
| Intentional leak detection (negative control) | PASS | control net growth 83124 bytes vs threshold 16384 bytes, verdict `FAIL` |
| Peak and net growth measured | PASS | clean peak growth 2980 bytes, net growth 332 bytes |
| Deterministic JSON report | PASS | schema `1.0`, fixed key order, compact JSON, byte-identical for identical results |
| Deterministic Markdown report | PASS | rendered from the probe result with fixed sections and measured values |
| Probe verdict (clean PASS + control detected) | PASS | clean `PASS`, control `FAIL`, clean leak NO, control leak YES |
| JSON artifact | `runs\memory\d28_memory_profile.json` | deterministic compact JSON schema `1.0` |

## 5. Pytest Verification
- `python -m pytest tests/test_d28_memory_profile.py -q`: **16 passed** out of **16 collected**, 0 failures, 0 skipped.
- Scope statement: standard library only (`tracemalloc`, `gc`, `json`, `array`); no PyBullet import, no SQLite database, no second picking arm, no new third-party dependency and no D29/D30 scope.
- Protected files unchanged as of the original D28 run (2026-12-19), prior to the later G-3/G-6 hardening: `simulation/train_obb.py`, `d13_yolo11_obb_colab.ipynb`, `simulation/paths.py`, `simulation/robot_daemon.py`, `simulation/sim_pause.py`, `tests/test_d26_security.py`, `tests/test_d27_pause.py`, `simulation/reports/d26_security_binding.md` and `simulation/reports/d27_safe_pause_report.md`. Later G-3/G-6 hardening made additive changes to `simulation/robot_daemon.py` (exclusive loopback bind, public daemon helpers, additive `PAUSE`/`RESUME`) and grew `tests/test_d26_security.py` to 17 tests.
