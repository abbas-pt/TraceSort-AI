# Research: Task D28 - Sim Memory Profiling (Zero Memory Leaks)

**Feature**: `021-d28-sim-memory-profiling` | **Date**: 2026-12-19 | **Plan**: [plan.md](./plan.md)

## Decision 1 - Standard-library `tracemalloc` as the measurement tool

**Choice**: Measure Python allocation growth with `tracemalloc.get_traced_memory()` (current and peak traced bytes) and `tracemalloc.reset_peak()`, with `gc.collect()` before the baseline and after the measured window.

**Why**: The roadmap and the Week 6 security constraints require zero new dependencies and a lightweight, offline profiler. `tracemalloc` is in the standard library on Python 3.10, reports exact requested allocation sizes for Python objects (dicts, lists, item records, byte buffers), separates current from peak memory, and is deterministic enough to compare net growth over a cycle window against a fixed threshold.

**Rejected**: `psutil`/process RSS (third-party dependency, noisy on Windows and dominated by unrelated interpreter/heap arenas), `objgraph`/`pympler` (third-party), `gc.get_objects()` counting alone (no byte attribution and very slow), and manual `sys.getsizeof` accounting (misses containers and allocator overhead; reinvents the profiler).

## Decision 2 - Profiler bookkeeping allocated before the baseline

**Choice**: The per-cycle samples are stored in a preallocated `array.array("q")` created before the baseline reading; nothing in the profiler allocates persistent Python objects during the measured window. The final tuple/result is built after the final reading.

**Why**: If the profiler appended sampled integers to a Python list during the window, the list and its integer objects would themselves grow with `cycles` and appear as net growth, turning a clean run into a false leak as the cycle count increased. A preallocated C `array` assignment does not retain Python objects, so measured net growth reflects the workload.

**Rejected**: Not sampling per cycle at all (loses the per-cycle growth evidence and the max single-cycle growth metric), and subtracting an estimated profiler overhead (fragile and hard to explain in the report).

## Decision 3 - Warmup cycles plus `gc.collect()` around the window

**Choice**: Run `warmup_cycles` (default 3) unmeasured cycles, then `gc.collect()`, take the baseline, `reset_peak()`, run `cycles` measured cycles, `gc.collect()`, read `(final, peak)`. No per-cycle GC inside the measured window.

**Why**: The first cycles of a workload allocate one-time caches (interned strings, bound methods, container capacity) that are not leaks. Priming them before the baseline keeps the clean residual net growth near zero; GC before the baseline and after the window removes cyclic garbage so the net comparison is between two collected states. Per-cycle GC would slow the window and is unnecessary for net-growth leak detection.

**Rejected**: No warmup (first-cycle caches inflate net growth against a tight threshold), GC after every cycle (slower, and hides peak/garbage behaviour without improving net-leak detection), and measuring against absolute RSS.

## Decision 4 - Leak verdict = net growth over a configurable threshold; peak reported separately

**Choice**: `leak_detected = net_growth_bytes > max_growth_bytes` (default `65536` bytes = 64 KiB); `verdict = "FAIL"` when detected, `"PASS"` otherwise; `peak_growth_bytes = peak - baseline` is reported in every result but never decides the verdict; negative net growth is never a leak.

**Why**: "Zero memory leaks" means no unbounded retention across cycles, which is exactly net growth. Peak is useful evidence for transient per-cycle allocation spikes and for spotting a cycle that momentarily holds a large buffer, but a fully released spike is not a leak. A single threshold in bytes is simple to configure and explain to Reza at Gate 6.

**Rejected**: Per-cycle growth slope regression (more complex, noisy on small samples), peak-based failure (would fail clean workloads with a transient buffer), and a fixed zero-byte threshold (CPython runtime bookkeeping is not guaranteed to be exactly zero; a small documented residual allowance is honest).

## Decision 5 - Bounded deterministic clean workload (`SimulationCycleProbe`)

**Choice**: Each cycle spawns `items_per_cycle` (default 8) item dicts (`item_id`, `stream`, `x_m`, `confidence`, `steps`), advances every live item by `steps_per_item` (default 4) fixed `x_m` increments, completes and drops items whose step count reaches `2 * steps_per_item`, caps live items at `max_live_items` (default 16) counting dropped items, and retains only integer counters (`spawned_total`, `completed_total`, `dropped_total`, `cycle_count`, `max_live_observed`) between cycles.

**Why**: It mirrors the D15/D25 simulation pattern (spawn items, step the conveyor, pick/cleanup releases items) without importing PyBullet or creating a GUI world, so the clean measurement is fast, offline and deterministic, and the live item state is provably bounded by `max_live_items`.

**Rejected**: Profiling the full PyBullet `Workcell` (slow, GUI/physics-dependent, and the `tracemalloc` scope would still miss C++ arena memory), and a no-op workload (would not exercise spawn/step/cleanup allocation patterns).

## Decision 6 - Intentional leak as the probe's negative control

**Choice**: `LeakyCycleProbe` spawns item records carrying a fixed `1024`-byte payload and appends every record to a retained list (no cleanup). `run_memory_probe()` profiles it after the clean run against `LEAKY_CONTROL_MAX_GROWTH_BYTES = 16384`; `MemoryProbeResult.verdict_passed` is `True` only when the clean run passes AND the control is flagged `FAIL` with `leak_detected is True`.

**Why**: A detector that has never been shown to fail is not evidence. The negative control proves the threshold logic and verdict path work, and using a separate control threshold keeps the leaky run short (8 cycles) and clearly above its threshold without inflating the clean measurement.

**Rejected**: Relying only on unit tests for the leak path (the probe report itself would not show detection), and using the same 64 KiB threshold with a huge leaky workload (unnecessarily heavy for a control).

## Decision 7 - Deterministic JSON and Markdown from the result

**Choice**: `MemoryProfileResult.to_dict()`/`MemoryProbeResult.to_dict()` return fixed key order; `to_json()` uses `json.dumps(..., separators=(",", ":"), sort_keys=False, allow_nan=False)`; `write_memory_json()` appends one trailing newline; `write_memory_report()` renders fixed Markdown sections (Executive Summary, Methodology, Probe Summary table with clean and control columns, Verdicts table, Pytest Verification). Relative paths resolve against the repository root; an uncreatable directory or a directory destination raises `OSError`; report/JSON writers reject wrong result types with `ValueError`.

**Why**: D28 is `[Share -> Reza]` and the Week 6 chain records each day's evidence as deterministic artifacts. Fixed key order and compact JSON make the file byte-identical for identical results and easy to diff; the Markdown report is the human-readable Gate 6 record. Putting the default JSON under `runs/memory/` follows D27's git-ignored telemetry convention.

**Rejected**: `sort_keys=True` with pretty indentation (larger file, no benefit), writing the JSON inside `simulation/reports/` by default (would add a mutable measured artifact to the tracked evidence tree), and emitting the JSON from the report writer implicitly (keeps writing explicit and testable).

## Decision 8 - Tracing-session isolation and caller-state preservation

**Choice**: `SimulationMemoryProfiler.profile()` checks `tracemalloc.is_tracing()`: if tracing is off it calls `tracemalloc.start()` and always `stop()`s in a `finally` block; if tracing is already on it reuses the session, resets the peak at the baseline, and leaves tracing on. Validation errors (`cycles`, `warmup_cycles`, `max_growth_bytes`, `gc_collect`, non-callable `cycle`, blank `workload`) raise `ValueError` naming the field; a workload exception propagates unchanged after tracing is restored.

**Why**: `tracemalloc` is process-global; stopping a caller's tracing session would silently break other instrumentation, while leaking an active session after the probe would add overhead to the rest of the pytest process. Explicit validation keeps invalid measurements from being reported as PASS/FAIL.

**Rejected**: Always starting/stopping unconditionally (breaks callers already tracing), leaving tracing running after the probe (process-wide overhead), and swallowing workload exceptions into a FAIL verdict (hides real test errors).

## Open Items

- `max_growth_bytes = 65536` (64 KiB), the leaky control threshold `16384` bytes and `runs/memory/` artifact location are documented initial defaults; no empirical tuning is claimed for D28.
- PyBullet C++ arena memory is explicitly out of scope for this lightweight `tracemalloc` profiler; the report states that the zero-leak verdict covers Python-side simulation state.
- D29 (100-item ingestion burst) and D30 (Weekly Gate 6 review / Week 6 summary) are not covered by this research or the plan.
