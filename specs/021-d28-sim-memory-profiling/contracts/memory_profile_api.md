# Contract: `simulation/memory_profile.py` Public API (D28)

**Feature**: `021-d28-sim-memory-profiling` | **JSON schema**: `1.0` | **Owner**: Abbas (D28) | **Consumer**: Reza (D30 Gate 6 review)

## Constants

| Name | Value | Meaning |
|---|---|---|
| `D28_MEMORY_SCHEMA_VERSION` | `"1.0"` | JSON result/probe schema version |
| `DEFAULT_MAX_GROWTH_BYTES` | `65536` | documented initial bounded-growth threshold (64 KiB net growth per window) |
| `DEFAULT_PROFILE_CYCLES` | `30` | default measured cycles |
| `DEFAULT_WARMUP_CYCLES` | `3` | default unmeasured warmup cycles |
| `DEFAULT_PROBE_ITEMS_PER_CYCLE` | `8` | clean probe items spawned per cycle |
| `DEFAULT_PROBE_STEPS_PER_ITEM` | `4` | clean probe conveyor steps per live item per cycle |
| `DEFAULT_LEAKY_CONTROL_CYCLES` | `8` | leaky control measured cycles |
| `DEFAULT_LEAKY_CONTROL_ITEMS_PER_CYCLE` | `8` | leaky control retained records per cycle |
| `DEFAULT_LEAKY_CONTROL_PAYLOAD_BYTES` | `1024` | fixed payload bytes per retained leaky record |
| `LEAKY_CONTROL_MAX_GROWTH_BYTES` | `16384` | leaky control threshold (negative control must exceed it) |
| `MEMORY_JSON_PATH` | `runs/memory/d28_memory_profile.json` | git-ignored default JSON artifact path |
| `MEMORY_REPORT_PATH` | `simulation/reports/d28_memory_profile_report.md` | D28 evidence report |
| `MEMORY_VERDICT_PASS` | `"PASS"` | verdict string when `leak_detected` is `False` |
| `MEMORY_VERDICT_FAIL` | `"FAIL"` | verdict string when `leak_detected` is `True` |

## Types

```python
@dataclass(frozen=True) class MemoryProfileConfig: ...   # cycles, warmup_cycles, max_growth_bytes, gc_collect
@dataclass(frozen=True) class MemoryProfileResult: ...   # .to_dict(), .to_json()
@dataclass(frozen=True) class MemoryProbeResult: ...     # .to_dict(), .to_json()
class SimulationMemoryProfiler: ...                      # tracemalloc/gc measurement wrapper
class SimulationCycleProbe: ...                          # bounded spawn/step/cleanup workload
class LeakyCycleProbe: ...                               # intentional-leak negative control
```

## `class SimulationMemoryProfiler`

```python
def __init__(self, config: MemoryProfileConfig | None = None) -> None
@property
def config(self) -> MemoryProfileConfig
def profile(self, cycle: Callable[[], None], *, workload: str = "cycle") -> MemoryProfileResult
```

- `profile(cycle, workload=...)` validates `cycle` (callable) and `workload` (non-blank `str`), runs `warmup_cycles` unmeasured cycles, `gc.collect()` when `gc_collect` is `True`, reads the traced baseline, calls `tracemalloc.reset_peak()`, runs `cycles` measured cycles sampling current traced bytes after each cycle into a preallocated `array("q")`, `gc.collect()` again when enabled, reads final and peak traced bytes, computes the result, and preserves `tracemalloc` state (starts/stops only when it was not already tracing; restores on exception).
- `MemoryProfileResult.verdict` is `"PASS"` when `net_growth_bytes <= max_growth_bytes`, else `"FAIL"`; `leak_detected` is `net_growth_bytes > max_growth_bytes`.

## `class SimulationCycleProbe`

```python
def __init__(self, *, items_per_cycle: int = 8, steps_per_item: int = 4, max_live_items: int = 16,
             conveyor_speed_m_s: float = 0.25, time_step_s: float = 1.0 / 240.0) -> None
def cycle(self) -> None
```

- `cycle()` spawns `items_per_cycle` items, advances every live item `steps_per_item` times, releases items whose `steps >= 2 * steps_per_item` (incrementing `completed_total`), enforces `max_live_items` by dropping the oldest (incrementing `dropped_total`), increments `cycle_count` and tracks `max_live_observed`. Only counters persist between cycles.

## `class LeakyCycleProbe`

```python
def __init__(self, *, items_per_cycle: int = 8, payload_bytes: int = 1024) -> None
def cycle(self) -> None
```

- `cycle()` appends `items_per_cycle` retained records `{"item_id": int, "payload": bytes}` to `self.retained` (never released) - the intentional leak used as the probe negative control.

## Module functions

### `profile_memory_growth(cycle, *, config=None, workload="cycle") -> MemoryProfileResult`

Convenience wrapper: validates via `SimulationMemoryProfiler(config).profile(cycle, workload=workload)`.

### `run_memory_probe(*, cycles=DEFAULT_PROFILE_CYCLES, warmup_cycles=DEFAULT_WARMUP_CYCLES, items_per_cycle=DEFAULT_PROBE_ITEMS_PER_CYCLE, steps_per_item=DEFAULT_PROBE_STEPS_PER_ITEM, max_growth_bytes=DEFAULT_MAX_GROWTH_BYTES, leaky_cycles=DEFAULT_LEAKY_CONTROL_CYCLES, leaky_items_per_cycle=DEFAULT_LEAKY_CONTROL_ITEMS_PER_CYCLE, leaky_payload_bytes=DEFAULT_LEAKY_CONTROL_PAYLOAD_BYTES, leaky_max_growth_bytes=LEAKY_CONTROL_MAX_GROWTH_BYTES) -> MemoryProbeResult`

Drives the clean `SimulationCycleProbe` and the `LeakyCycleProbe` control in separate tracing sessions, returns a `MemoryProbeResult` with `verdict_passed = clean.verdict == "PASS" and not clean.leak_detected and leaky_control.leak_detected and leaky_control.verdict == "FAIL"`. Raises `ValueError` for invalid arguments.

### `write_memory_json(result, path=MEMORY_JSON_PATH) -> Path`

Accepts a `MemoryProfileResult` or a `MemoryProbeResult`; resolves relative paths against the repository root; creates parent directories; writes `to_json() + "\n"` as UTF-8; returns the destination path. Raises `ValueError` for a wrong result type and `OSError` when the directory cannot be created or the destination is a directory.

### `write_memory_report(result, path=MEMORY_REPORT_PATH, *, json_path=None, pytest_pass_count=None, pytest_total=None) -> Path`

Renders the Markdown evidence report deterministically from a `MemoryProbeResult` (sections: Executive Summary, Methodology, Probe Summary table with clean/control columns, Verdicts table, Pytest Verification), creates parent directories, returns the written path. Raises `ValueError` for a non-`MemoryProbeResult`, a non-path `json_path`, or invalid counts.

## JSON key contract

- `MemoryProfileResult.to_dict()` keys in order: `schema_version`, `workload`, `cycles`, `warmup_cycles`, `max_growth_bytes`, `baseline_bytes`, `final_bytes`, `net_growth_bytes`, `peak_growth_bytes`, `growth_per_cycle_bytes`, `max_single_cycle_growth_bytes`, `cycle_samples_bytes`, `leak_detected`, `verdict`.
- `MemoryProbeResult.to_dict()` keys in order: `schema_version`, `cycles`, `warmup_cycles`, `items_per_cycle`, `steps_per_item`, `clean`, `leaky_control`, `verdict_passed`.
- `to_json()`: compact (`separators=(",", ":")`), `sort_keys=False`, `allow_nan=False`, no trailing newline inside `to_json()` (the file writer adds exactly one `"\n"`).

## Error contract

| Condition | Behaviour |
|---|---|
| `cycles` not positive int (or bool) | `ValueError("cycles must be a positive integer")` |
| `warmup_cycles` negative / non-int / bool | `ValueError("warmup_cycles must be a non-negative integer")` |
| `max_growth_bytes` negative / non-int / bool | `ValueError("max_growth_bytes must be a non-negative integer")` |
| `gc_collect` not bool | `ValueError("gc_collect must be a bool")` |
| `config` not `MemoryProfileConfig`/`None` | `ValueError("config must be a MemoryProfileConfig or None")` |
| `cycle` not callable | `ValueError("cycle must be callable")` |
| `workload` blank / not string | `ValueError("workload must be a non-blank string")` |
| probe `items_per_cycle` / `steps_per_item` / `leaky_cycles` / `leaky_items_per_cycle` / `leaky_payload_bytes` invalid | `ValueError` naming the field (positive integer) |
| probe `leaky_max_growth_bytes` invalid | `ValueError("leaky_max_growth_bytes must be a non-negative integer")` |
| `write_memory_json` wrong result type | `ValueError("result must be a MemoryProfileResult or MemoryProbeResult")` |
| `write_memory_report` wrong result type | `ValueError("result must be a MemoryProbeResult")` |
| `write_memory_report` invalid `json_path` | `ValueError("json_path must be a path or None")` |
| `write_memory_report` invalid `pytest_pass_count` / `pytest_total` | `ValueError("pytest_pass_count must be a non-negative integer or None")` / `ValueError("pytest_total must be a non-negative integer or None")` |
| JSON/report directory cannot be created, or destination is a directory | `OSError` |
| cycle callable raises | exception propagates unchanged; tracing state restored |

## Guarantees

- Clean repeated simulation cycles stay within `max_growth_bytes` with `leak_detected is False` and verdict `PASS`; an intentional unbounded leak sets `leak_detected is True` and verdict `FAIL`.
- Profiling imports only the standard library (`array`, `dataclasses`, `gc`, `json`, `math`, `pathlib`, `tracemalloc`, `typing`) and no simulation/PyBullet/database module.
- No `D01-D27` module is modified; the protected files (`simulation/train_obb.py`, `d13_yolo11_obb_colab.ipynb`, `simulation/paths.py`, `simulation/robot_daemon.py`, `simulation/sim_pause.py`, `tests/test_d26_security.py`, `tests/test_d27_pause.py`, `simulation/reports/d26_security_binding.md`, `simulation/reports/d27_safe_pause_report.md`) remain byte-identical.
- No new dependency, no database and no second picking arm.
