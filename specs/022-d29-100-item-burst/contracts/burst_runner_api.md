# Contract: `simulation/burst_runner.py` Public API (D29)

**Feature**: `022-d29-100-item-burst` | **JSON schema**: `1.0` | **Owner**: Abbas (D29) | **Consumer**: Reza (D30 Gate 6 review, queue sync)

## Constants

| Name | Value | Meaning |
|---|---|---|
| `D29_BURST_SCHEMA_VERSION` | `"1.0"` | JSON result/probe schema version |
| `DEFAULT_BURST_ITEM_COUNT` | `100` | roadmap 100-item burst size |
| `DEFAULT_BURST_STREAMS` | `(1, 2, 3, 4)` | sortable operational streams cycled across the burst |
| `DEFAULT_BURST_BELT_SPEED_MPS` | `0.25` | D18/D24 nominal belt speed (m/s) |
| `DEFAULT_BURST_RELEASE_HEADWAY_M` | `0.10` | minimum headway between consecutive releases at the infeed (m) |
| `DEFAULT_BURST_TICK_S` | `0.05` | deterministic control tick (s) |
| `DEFAULT_BURST_PICK_DURATION_S` | `0.25` | single-arm pick duration = D24 `T_exec_min` (s) |
| `DEFAULT_BURST_INFEED_X_M` | `0.05` | conveyor infeed position (m) |
| `DEFAULT_BURST_MEMORY_CYCLES` | `3` | measured repeated-burst cycles |
| `DEFAULT_BURST_MEMORY_WARMUP_CYCLES` | `1` | unmeasured warmup burst cycles |
| `BURST_MAX_GROWTH_BYTES` | `65536` | memory threshold for the burst window (D28 default) |
| `BURST_WORKLOAD` | `"burst_100_item_cycle"` | D28 workload label for the repeated burst window |
| `BURST_JSON_PATH` | `runs/burst/d29_burst_report.json` | git-ignored default JSON artifact path |
| `BURST_REPORT_PATH` | `simulation/reports/d29_burst_report.md` | D29 evidence report |
| `BURST_VERDICT_PASS` | `"PASS"` | verdict string for a clean burst / passing probe |
| `BURST_VERDICT_FAIL` | `"FAIL"` | verdict string for drops, deadlock or a failed probe |
| `SATURATION_PICK_DURATION_S` | `2.0` | measured-pick saturation preset (s), near D20's `~2.04 s` interception |
| `SATURATION_TIGHT_HEADWAY_M` | `0.01` | tight-headway saturation preset (m) |
| `SATURATION_MAX_QUEUE_SIZE` | `10` | bounded drop-oldest queue preset |

## Types

```python
@dataclass(frozen=True) class BurstConfig: ...     # item_count, streams, belt_speed_mps,
                                                   # release_headway_m, tick_s, pick_duration_s,
                                                   # infeed_x_m, max_ticks, max_queue_size
@dataclass(frozen=True) class SaturationScenario: ... # name, pick_duration_s,
                                                   # release_headway_m, max_queue_size
@dataclass(frozen=True) class BurstItem: ...       # sequence, track_id, command_id,
                                                   # operational_stream, target_bin,
                                                   # grasp_score, depth_confidence, confidence
@dataclass(frozen=True) class BurstReceipt: ...    # .to_dict()
@dataclass(frozen=True) class BurstResult: ...     # .to_dict(), .to_json()
@dataclass(frozen=True) class BurstProbeResult: ...# .to_dict(), .to_json()
class BurstTestRunner: ...                         # ingestion gate + deterministic burst loop
```

## `class BurstTestRunner`

```python
def __init__(self, config: BurstConfig | None = None,
             scheduler: DeadlineScheduler | None = None) -> None
@property
def config(self) -> BurstConfig
@property
def ingested_count(self) -> int
@property
def receipts(self) -> tuple[BurstReceipt, ...]
def ingest(self, items: Iterable[BurstItem]) -> int
def run(self) -> BurstResult
```

- `ingest(items)` accepts the whole burst in one call, validates each entry (`BurstItem`, unique `track_id`, unique `sequence`), keeps ingest order, returns the accepted count and never silently drops a valid item; it raises `ValueError` for a non-iterable/`BurstItem`-less input or a duplicate, and `RuntimeError("burst runner has already been run")` after `run()`.
- `run()` executes the deterministic tick loop described in `data-model.md` (advance belt -> complete active pick -> `scheduler.schedule_frame` -> drop D24 rejects -> start rank-1 pick when idle -> release at most one intake item when `headway_ticks` have elapsed and the infeed is clear -> stop when empty or budget exhausted), stores and returns the `BurstResult`; a second call raises `RuntimeError`, a call with no ingested items raises `ValueError("burst runner has no ingested items")`.
- The runner never mutates the injected `DeadlineScheduler` or its config: it only calls `schedule_frame(...)`.

## Module functions

### `build_burst_items(item_count=100, *, streams=DEFAULT_BURST_STREAMS) -> tuple[BurstItem, ...]`

Returns the deterministic ordered burst (`sequence == track_id == 1..item_count`, stream cycling, `target_bin == operational_stream`, deterministic scores, `command_id = f"d29-burst-{k:04d}"`). Validates `item_count` and `streams` with the `BurstConfig` rules.

### `run_burst(*, item_count=DEFAULT_BURST_ITEM_COUNT, streams=DEFAULT_BURST_STREAMS, belt_speed_mps=DEFAULT_BURST_BELT_SPEED_MPS, release_headway_m=DEFAULT_BURST_RELEASE_HEADWAY_M, tick_s=DEFAULT_BURST_TICK_S, pick_duration_s=DEFAULT_BURST_PICK_DURATION_S, infeed_x_m=DEFAULT_BURST_INFEED_X_M, max_ticks=0, max_queue_size=None) -> BurstResult`

Builds items, creates a `BurstTestRunner`, ingests and returns the run result. Raises the `BurstConfig`/runner `ValueError`s. `max_queue_size=None` leaves the pending queue unbounded (the original behaviour).

### `run_burst_probe(*, item_count=DEFAULT_BURST_ITEM_COUNT, streams=DEFAULT_BURST_STREAMS, belt_speed_mps=..., release_headway_m=..., tick_s=..., pick_duration_s=..., infeed_x_m=..., max_ticks=0, max_queue_size=None, memory_cycles=DEFAULT_BURST_MEMORY_CYCLES, memory_warmup_cycles=DEFAULT_BURST_MEMORY_WARMUP_CYCLES, max_growth_bytes=BURST_MAX_GROWTH_BYTES) -> BurstProbeResult`

Runs one reference `run_burst(...)` and profiles `memory_cycles` repeated full burst cycles (after `memory_warmup_cycles`) with the D28 `SimulationMemoryProfiler(MemoryProfileConfig(cycles=memory_cycles, warmup_cycles=memory_warmup_cycles, max_growth_bytes=max_growth_bytes, gc_collect=True))` and `workload=BURST_WORKLOAD`. Returns a `BurstProbeResult` with `verdict_passed` true only when the burst is `PASS` with all items completed, zero drops and no deadlock AND the memory window is `PASS` with no leak.

### `SATURATION_SCENARIOS` / `run_saturation_scenarios(*, item_count=DEFAULT_BURST_ITEM_COUNT) -> dict[str, BurstResult]`

`SATURATION_SCENARIOS` is the fixed-order preset tuple:

| Preset | `pick_duration_s` | `release_headway_m` | `max_queue_size` |
|---|---|---|---|
| `default_non_saturating` | `0.25` | `0.10` | `None` |
| `measured_pick_saturation` | `2.0` | `0.10` | `None` |
| `tight_headway_saturation` | `0.25` | `0.01` | `None` |
| `bounded_queue_overflow` | `0.25` | `0.01` | `10` |

`run_saturation_scenarios` runs each preset through `run_burst` and returns the results keyed by preset name in that fixed order, so a saturated regime is evidenced by its own counters instead of a silent pass.

### `write_burst_json(result, path=BURST_JSON_PATH) -> Path`

Accepts a `BurstResult` or `BurstProbeResult`; resolves relative paths against the repository root; creates parent directories; writes `to_json() + "\n"` as UTF-8; returns the destination path. Raises `ValueError` for a wrong result type and `OSError` when the directory cannot be created or the destination is a directory.

### `write_burst_report(result, path=BURST_REPORT_PATH, *, json_path=None, pytest_pass_count=None, pytest_total=None) -> Path`

Renders the deterministic D29 Markdown evidence report from a `BurstProbeResult` (sections: Executive Summary, Burst Methodology, Burst Results, Memory Stability (D28), Deterministic Receipts, Verdicts, Pytest Verification), creates parent directories and returns the written path. Raises `ValueError` for a non-`BurstProbeResult`, a non-path `json_path` or invalid counts.

## JSON key contract

- `BurstReceipt.to_dict()` keys in order: `pick_sequence`, `item_sequence`, `track_id`, `command_id`, `operational_stream`, `target_bin`, `queue_rank`, `urgency_score`, `ttg_ms`, `slack_ms`, `started_at_s`, `completed_at_s`, `pick_duration_s`, `status`.
- `BurstResult.to_dict()` keys in order: `schema_version`, `item_count`, `ingested_count`, `completed_count`, `dropped_count`, `rejected_count`, `dropped_overflow_count`, `max_queue_depth`, `ticks`, `simulated_time_s`, `throughput_items_per_s`, `min_slack_ms`, `deadlock_detected`, `receipts`, `receipts_sha256`, `verdict`.
- `BurstProbeResult.to_dict()` keys in order: `schema_version`, `item_count`, `burst_cycles`, `burst_warmup_cycles`, `burst`, `memory`, `verdict_passed`.
- `to_json()`: compact (`separators=(",", ":")`), `sort_keys=False`, `allow_nan=False`, no trailing newline inside `to_json()` (the file writer adds exactly one `"\n"`).

## Error contract

| Condition | Behaviour |
|---|---|
| `item_count` not positive int (or `bool`) | `ValueError("item_count must be a positive integer")` |
| `streams` empty / not tuple-list / value outside `1..4` or `bool` | `ValueError("streams must be a non-empty tuple of operational streams in 1..4")` |
| `belt_speed_mps` / `release_headway_m` / `tick_s` / `pick_duration_s` / `infeed_x_m` not a positive finite number | `ValueError("<field> must be a positive finite number")` |
| `infeed_x_m >= BELT_DISCHARGE_X_M` | `ValueError("infeed_x_m must be < BELT_DISCHARGE_X_M (0.9 m)")` |
| `max_ticks` negative / non-int / `bool` | `ValueError("max_ticks must be a non-negative integer")` |
| `max_queue_size` not a positive int (or `bool`) and not `None` | `ValueError("max_queue_size must be a positive integer or None")` |
| `config` not `BurstConfig`/`None` | `ValueError("config must be a BurstConfig or None")` |
| `scheduler` not `DeadlineScheduler`/`None` | `ValueError("scheduler must be a DeadlineScheduler or None")` |
| `ingest` non-iterable / non-`BurstItem` entry | `ValueError("items must be an iterable of BurstItem")` |
| `ingest` duplicate track / sequence | `ValueError("duplicate track_id <id>")` / `ValueError("duplicate sequence <n>")` |
| `run()` with no ingested items | `ValueError("burst runner has no ingested items")` |
| second `run()` or `ingest()` after `run()` | `RuntimeError("burst runner has already been run")` |
| `write_burst_json` wrong result type | `ValueError("result must be a BurstResult or BurstProbeResult")` |
| `write_burst_report` wrong result type | `ValueError("result must be a BurstProbeResult")` |
| `write_burst_report` invalid `json_path` | `ValueError("json_path must be a path or None")` |
| `write_burst_report` invalid counts | `ValueError("pytest_pass_count must be a non-negative integer or None")` / `ValueError("pytest_total must be a non-negative integer or None")` |
| JSON/report directory cannot be created, or destination is a directory | `OSError` |
| invalid D28 window parameters | D28 `ValueError` messages propagate unchanged |

## Guarantees

- The default 100-item burst completes with `ingested_count == 100`, `completed_count == 100`, `dropped_count == 0`, `rejected_count == 0`, `deadlock_detected is False`, `verdict == "PASS"` and 100 deterministic receipts.
- `ingested_count == completed_count + dropped_count` for every outcome; a dense burst and an exhausted tick budget both report `FAIL`.
- `max_queue_size` bounds the pending queue (drop-oldest): when more items are live than the bound allows, the oldest waiting item is evicted and counted in `dropped_overflow_count`, which is reported separately from `rejected_count` and from the completed receipts. A completed run therefore satisfies `completed_count + rejected_count + dropped_overflow_count == item_count`; `max_queue_size is None` reproduces the original unbounded run exactly.
- `run_saturation_scenarios()` covers the four regimes above: every preset finishes with `deadlock_detected is False`, the measured-pick (`2.0 s`) and tight-headway (`0.01 m`) presets degrade with `rejected_count > 0` (`24/100` and `32/100` completed) and the bounded preset (`max_queue_size=10`) overflows with `dropped_overflow_count > 0` (`30/100` completed, `70` dropped by the bound); every saturated preset reports `FAIL`.
- Repeated 100-item burst cycles measured by the D28 profiler report `leak_detected is False` and memory verdict `PASS`; the probe `verdict_passed` requires both the burst and the memory verdict.
- The module imports only the standard library (`dataclasses`, `hashlib`, `json`, `math`, `pathlib`, `typing`) plus `simulation.bytetrack_filter`, `simulation.deadline_scheduler` and `simulation.memory_profile`; no PyBullet, no `sqlite3`, no third-party package, no D09/D26/D27 module.
- No protected file is modified (`simulation/train_obb.py`, `d13_yolo11_obb_colab.ipynb`, `simulation/paths.py`, `simulation/robot_daemon.py`, `simulation/sim_pause.py`, `simulation/memory_profile.py`, `simulation/deadline_scheduler.py`, `tests/test_d26_security.py`, `tests/test_d27_pause.py`, `tests/test_d28_memory_profile.py`, `simulation/reports/d26_security_binding.md`, `simulation/reports/d27_safe_pause_report.md`, `simulation/reports/d28_memory_profile_report.md`); no new dependency, no database, no second picking arm and no D30 scope.
