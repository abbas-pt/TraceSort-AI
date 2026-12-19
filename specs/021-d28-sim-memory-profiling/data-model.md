# Data Model: Task D28 - Sim Memory Profiling (Zero Memory Leaks)

**Feature**: `021-d28-sim-memory-profiling` | **Date**: 2026-12-19 | **Plan**: [plan.md](./plan.md)

## Entity: `MemoryProfileConfig` (frozen dataclass)

| Field | Type | Default | Validation (all raise `ValueError`) |
|---|---|---|---|
| `cycles` | `int` | `30` (`DEFAULT_PROFILE_CYCLES`) | positive int, `bool` rejected; message `cycles must be a positive integer` |
| `warmup_cycles` | `int` | `3` (`DEFAULT_WARMUP_CYCLES`) | non-negative int, `bool` rejected; message `warmup_cycles must be a non-negative integer` |
| `max_growth_bytes` | `int` | `65536` (`DEFAULT_MAX_GROWTH_BYTES`) | non-negative int, `bool` rejected; message `max_growth_bytes must be a non-negative integer` |
| `gc_collect` | `bool` | `True` | must be a `bool`; message `gc_collect must be a bool` |

**Invariants**: `max_growth_bytes == 0` is valid and means any positive net growth is a leak; `warmup_cycles == 0` is valid; the profiler never reads real time except via `tracemalloc` measurements (no clock field is required).

## Entity: `MemoryProfileResult` (frozen dataclass)

| Field | Type | Notes |
|---|---|---|
| `schema_version` | `str` | `"1.0"` (`D28_MEMORY_SCHEMA_VERSION`) |
| `workload` | `str` | label passed to `profile(..., workload=...)`; `"simulation_cycle_probe"` for the clean probe, `"leaky_control"` for the control |
| `cycles` | `int` | measured cycles in the window |
| `warmup_cycles` | `int` | unmeasured warmup cycles before the baseline |
| `max_growth_bytes` | `int` | threshold this window was judged against |
| `baseline_bytes` | `int` | traced memory current after warmup + GC, before the window |
| `final_bytes` | `int` | traced memory current after the window + GC |
| `net_growth_bytes` | `int` | `final_bytes - baseline_bytes` (may be negative) |
| `peak_growth_bytes` | `int` | `peak - baseline_bytes`, `>= 0` |
| `growth_per_cycle_bytes` | `float` | `round(net_growth_bytes / cycles, 3)` |
| `max_single_cycle_growth_bytes` | `int` | max of `(sample[0] - baseline_bytes)` and `(sample[i] - sample[i-1])` for `i >= 1` |
| `cycle_samples_bytes` | `tuple[int, ...]` | traced memory current sampled after every measured cycle (length `cycles`) |
| `leak_detected` | `bool` | `net_growth_bytes > max_growth_bytes` |
| `verdict` | `str` | `"FAIL"` when `leak_detected` else `"PASS"` |

**`to_dict()` key order** (fixed):
`schema_version`, `workload`, `cycles`, `warmup_cycles`, `max_growth_bytes`, `baseline_bytes`, `final_bytes`, `net_growth_bytes`, `peak_growth_bytes`, `growth_per_cycle_bytes`, `max_single_cycle_growth_bytes`, `cycle_samples_bytes` (list), `leak_detected`, `verdict`.

**`to_json()`**: `json.dumps(self.to_dict(), separators=(",", ":"), sort_keys=False, allow_nan=False)`; byte-identical for identical results.

## Entity: `MemoryProbeResult` (frozen dataclass)

| Field | Type | Notes |
|---|---|---|
| `schema_version` | `str` | `"1.0"` |
| `cycles` | `int` | clean measured cycles |
| `warmup_cycles` | `int` | clean warmup cycles |
| `items_per_cycle` | `int` | clean probe spawn rate |
| `steps_per_item` | `int` | clean probe steps per item per cycle |
| `clean` | `MemoryProfileResult` | clean `SimulationCycleProbe` measurement |
| `leaky_control` | `MemoryProfileResult` | intentional-leak control measurement |
| `verdict_passed` | `bool` | `clean.verdict == "PASS" and not clean.leak_detected and leaky_control.leak_detected and leaky_control.verdict == "FAIL"` |

**`to_dict()` key order** (fixed): `schema_version`, `cycles`, `warmup_cycles`, `items_per_cycle`, `steps_per_item`, `clean`, `leaky_control`, `verdict_passed` (`clean`/`leaky_control` are nested `MemoryProfileResult.to_dict()` dicts in their fixed order).

**`to_json()`**: same compact JSON rules as `MemoryProfileResult`.

## Entity: `SimulationMemoryProfiler`

| Member | Type | Contract |
|---|---|---|
| `__init__(config=None)` | construction | default `MemoryProfileConfig()`; non-config argument raises `ValueError("config must be a MemoryProfileConfig or None")` |
| `config` | property | the validated `MemoryProfileConfig` in use |
| `profile(cycle, *, workload="cycle")` | measurement | validates `cycle` callable and non-blank `workload`; runs the warmup/baseline/window/final sequence; returns a `MemoryProfileResult`; preserves caller `tracemalloc` state |

**Tracing invariants**: if `tracemalloc.is_tracing()` was `False`, the profiler calls `tracemalloc.start()` and always `tracemalloc.stop()` in `finally`; if it was already `True`, it reuses the session, calls `reset_peak()` at baseline, and leaves tracing active. A cycle exception propagates unchanged after cleanup.

## Entity: `SimulationCycleProbe`

| Member | Default | Behaviour |
|---|---|---|
| `items_per_cycle` | `8` | positive int; items spawned at the start of each `cycle()` |
| `steps_per_item` | `4` | positive int; conveyor steps applied to every live item per cycle |
| `max_live_items` | `16` | positive int; live buffer cap (oldest items dropped and counted) |
| `conveyor_speed_m_s` | `0.25` | finite number; `x_m += speed * time_step_s` per step |
| `time_step_s` | `1/240` | positive finite number; belt time step |
| `spawned_total`, `completed_total`, `dropped_total`, `cycle_count`, `max_live_observed` | `0` | integer counters only (the only state that persists across cycles) |
| `live_items` | `[]` | bounded list of item dicts (`item_id`, `stream`, `x_m`, `confidence`, `steps`) |
| `cycle()` | - | spawn -> step -> complete/release items with `steps >= 2 * steps_per_item` -> enforce `max_live_items` cap |

**Invariants**: `live_items` length never exceeds `max_live_items` after cleanup; no per-item history list grows across cycles; `spawned_total == completed_total + dropped_total + len(live_items)` after every cycle.

## Entity: `LeakyCycleProbe`

| Member | Default | Behaviour |
|---|---|---|
| `items_per_cycle` | `8` | positive int; records retained per cycle |
| `payload_bytes` | `1024` | positive int; fixed byte payload per retained record |
| `spawned_total` | `0` | integer counter |
| `retained` | `[]` | unbounded list of retained item records (`item_id`, `payload`) - the intentional leak |
| `cycle()` | - | appends `items_per_cycle` retained records |

## JSON artifact contract

- **File**: one compact JSON object (a `MemoryProbeResult.to_dict()`), UTF-8, `to_json()` plus a single trailing `"\n"`.
- **Default path**: `runs/memory/d28_memory_profile.json` (`MEMORY_JSON_PATH`, git-ignored); caller-overridable.
- **Determinism**: identical result -> identical bytes (fixed key order, `separators=(",", ":")`, `allow_nan=False`).
- **Errors**: uncreatable parent directory or directory destination -> `OSError`; wrong result type -> `ValueError("result must be a MemoryProfileResult or MemoryProbeResult")`.

## Markdown report contract (`simulation/reports/d28_memory_profile_report.md`)

Fixed sections rendered by `write_memory_report(...)`:
1. `# D28 Sim Memory Profiling Report (Zero Memory Leaks)` + feature/date/schema/owner/consumer header line.
2. `## 1. Executive Summary` - what was measured and the scope statement (`tracemalloc`, Python-side simulation state).
3. `## 2. Methodology` - measurement window, warmup + GC, leak criterion, negative control.
4. `## 3. Probe Summary` - two-column table: clean simulation cycle probe vs intentional leak control (cycles, warmup, threshold, baseline, final, net growth, peak growth, growth per cycle, max single-cycle growth, leak detected, verdict).
5. `## 4. Verdicts` - criterion / verdict / evidence rows (bounded clean growth, intentional leak detection, peak and net measurement, deterministic JSON, deterministic Markdown, probe verdict, JSON artifact path row).
6. `## 5. Pytest Verification` - D28 pytest pass/total line, scope/no-dependency statement, protected-file statement.

## Validation matrix (negative cases)

| Input | Expected behaviour |
|---|---|
| `MemoryProfileConfig(cycles=0)` / `-1` / `True` | `ValueError("cycles must be a positive integer")` |
| `MemoryProfileConfig(warmup_cycles=-1)` / `True` | `ValueError("warmup_cycles must be a non-negative integer")` |
| `MemoryProfileConfig(max_growth_bytes=-1)` / `True` | `ValueError("max_growth_bytes must be a non-negative integer")` |
| `MemoryProfileConfig(gc_collect="yes")` | `ValueError("gc_collect must be a bool")` |
| `SimulationMemoryProfiler("not-a-config")` | `ValueError("config must be a MemoryProfileConfig or None")` |
| `profiler.profile("not-callable")` | `ValueError("cycle must be callable")` |
| `profiler.profile(lambda: None, workload="   ")` | `ValueError("workload must be a non-blank string")` |
| `write_memory_json("not-a-result")` | `ValueError("result must be a MemoryProfileResult or MemoryProbeResult")` |
| `write_memory_report("not-a-result")` | `ValueError("result must be a MemoryProbeResult")` |
| `write_memory_report(result, path, json_path=42)` | `ValueError("json_path must be a path or None")` |
| `write_memory_report(result, path, pytest_pass_count=-1)` | `ValueError("pytest_pass_count must be a non-negative integer or None")` |
| JSON/report destination is a directory or parent cannot be created | `OSError` (never silently skipped) |
| `run_memory_probe(cycles=0)` / `items_per_cycle=0` / `steps_per_item=-1` / `leaky_cycles=0` | `ValueError` naming the field |
| Clean probe with net growth `> max_growth_bytes` | `leak_detected = True`, `verdict = "FAIL"` (probe `verdict_passed = False`) |
| Leaky control not detected | `verdict_passed = False` (report verdict `FAIL`) |
