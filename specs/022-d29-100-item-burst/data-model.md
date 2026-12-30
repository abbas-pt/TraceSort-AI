# Data Model: Task D29 - 100-Item Ingestion Burst (Gate 6 Burst Test Runner)

**Feature**: `022-d29-100-item-burst` | **Date**: 2026-12-20 | **Plan**: [plan.md](./plan.md)

## Entity: `BurstConfig` (frozen dataclass)

| Field | Type | Default | Validation (all raise `ValueError`) |
|---|---|---|---|
| `item_count` | `int` | `100` (`DEFAULT_BURST_ITEM_COUNT`) | positive int, `bool` rejected; `item_count must be a positive integer` |
| `streams` | `tuple[int, ...]` | `(1, 2, 3, 4)` (`DEFAULT_BURST_STREAMS`) | non-empty tuple/list of ints in `1..4`, `bool` rejected; `streams must be a non-empty tuple of operational streams in 1..4` (stored as a tuple) |
| `belt_speed_mps` | `float` | `0.25` (`DEFAULT_BURST_BELT_SPEED_MPS`) | positive finite number, `bool` rejected; `belt_speed_mps must be a positive finite number` |
| `release_headway_m` | `float` | `0.10` (`DEFAULT_BURST_RELEASE_HEADWAY_M`) | positive finite number, `bool` rejected; `release_headway_m must be a positive finite number` |
| `tick_s` | `float` | `0.05` (`DEFAULT_BURST_TICK_S`) | positive finite number, `bool` rejected; `tick_s must be a positive finite number` |
| `pick_duration_s` | `float` | `0.25` (`DEFAULT_BURST_PICK_DURATION_S`) | positive finite number, `bool` rejected; `pick_duration_s must be a positive finite number` |
| `infeed_x_m` | `float` | `0.05` (`DEFAULT_BURST_INFEED_X_M`) | positive finite number, `bool` rejected; `infeed_x_m must be a positive finite number` |
| `max_ticks` | `int` | `0` (auto budget) | non-negative int, `bool` rejected; `max_ticks must be a non-negative integer` |

**Invariants**: `max_ticks == 0` means the deterministic auto budget; `infeed_x_m` must be smaller than `BELT_DISCHARGE_X_M` (0.90 m) or `run()` raises `ValueError("infeed_x_m must be < BELT_DISCHARGE_X_M (0.9 m)")`. Derived read-only properties: `pick_ticks = max(1, ceil(round(pick_duration_s / tick_s, 9)))` (default 5), `headway_ticks = max(1, ceil(round((release_headway_m / belt_speed_mps) / tick_s, 9)))` (default 8) and `auto_max_ticks = ceil((item_count * (release_headway_m / belt_speed_mps + pick_duration_s) + BELT_DISCHARGE_X_M / belt_speed_mps) / tick_s) + 100` (default 1472, well above the measured 799).

## Entity: `BurstItem` (frozen dataclass)

| Field | Type | Notes |
|---|---|---|
| `sequence` | `int` | 1-based ingest order (`1..item_count`) |
| `track_id` | `int` | `== sequence` for `build_burst_items`; unique within a burst |
| `command_id` | `str` | deterministic `d29-burst-<track_id:04d>` |
| `operational_stream` | `int` | `1..4` (Stream 0 residue is not a burst stream) |
| `target_bin` | `int` | `== operational_stream` (roadmap bin mapping 1..4) |
| `grasp_score` | `float` | `0..1`, deterministic variation (`0.88..0.90`) |
| `depth_confidence` | `float` | `0..1`, deterministic variation (`0.75..0.79`) |
| `confidence` | `float` | `0..1`, deterministic variation (`0.90..0.94`) |

**Builder** `build_burst_items(item_count=100, *, streams=DEFAULT_BURST_STREAMS)`:
`sequence == track_id == k` for `k = 1..item_count`; `operational_stream = streams[(k - 1) % len(streams)]`; `target_bin = operational_stream`;
`grasp_score = round(0.88 + 0.02 * ((k % 4) / 3.0), 3)`; `depth_confidence = round(0.75 + 0.04 * ((k % 3) / 2.0), 3)`; `confidence = round(0.90 + 0.01 * (k % 5), 3)`.

## Entity: `BurstReceipt` (frozen dataclass)

| Field | Type | Notes |
|---|---|---|
| `pick_sequence` | `int` | 1-based completion order (`1..completed_count`) |
| `item_sequence` | `int` | ingest order of the picked item |
| `track_id` | `int` | D23 track id |
| `command_id` | `str` | deterministic `d29-burst-<track_id:04d>` |
| `operational_stream` | `int` | `1..4` |
| `target_bin` | `int` | `== operational_stream` |
| `queue_rank` | `int` | D24 rank at pick start (always `1`: the arm takes the queue head) |
| `urgency_score` | `float` | D24 composite urgency at pick start, rounded 6 |
| `ttg_ms` | `float` | D24 time-to-go at pick start, rounded 3 |
| `slack_ms` | `float` | D24 slack at pick start, rounded 3 (`>= 0` for any valid pick) |
| `started_at_s` | `float` | simulated pick start, rounded 6 |
| `completed_at_s` | `float` | simulated pick completion (`started_at_s + pick_ticks * tick_s`), rounded 6 |
| `pick_duration_s` | `float` | `pick_ticks * tick_s`, rounded 6 |
| `status` | `str` | `"completed"` |

**`to_dict()` key order** (fixed): `pick_sequence`, `item_sequence`, `track_id`, `command_id`, `operational_stream`, `target_bin`, `queue_rank`, `urgency_score`, `ttg_ms`, `slack_ms`, `started_at_s`, `completed_at_s`, `pick_duration_s`, `status`.

## Entity: `BurstResult` (frozen dataclass)

| Field | Type | Notes |
|---|---|---|
| `schema_version` | `str` | `"1.0"` (`D29_BURST_SCHEMA_VERSION`) |
| `item_count` | `int` | configured burst size (`ingested_count == item_count` for a full burst) |
| `ingested_count` | `int` | items accepted by `ingest()` |
| `completed_count` | `int` | picks completed and receipted |
| `dropped_count` | `int` | `ingested_count - completed_count` (D24 rejections + deadline misses + deadlock leftovers) |
| `rejected_count` | `int` | D24-gate rejections (subset of drops) |
| `max_queue_depth` | `int` | maximum `DeadlineScheduleFrame.queue_length` observed |
| `ticks` | `int` | ticks executed by the loop (`<= budget`) |
| `simulated_time_s` | `float` | `round(ticks * tick_s, 6)` |
| `throughput_items_per_s` | `float` | `round(completed_count / simulated_time_s, 3)`; `0.0` when `simulated_time_s == 0` |
| `min_slack_ms` | `float` | minimum `slack_ms` over completed receipts, rounded 3 (`0.0` when no receipts) |
| `deadlock_detected` | `bool` | tick budget exhausted with work remaining |
| `receipts` | `tuple[BurstReceipt, ...]` | completion-ordered receipts |
| `receipts_sha256` | `str` | SHA-256 of the compact JSON of `[r.to_dict() for r in receipts]` |
| `verdict` | `str` | `"PASS"` iff not deadlocked, `ingested_count == item_count`, `completed_count == item_count`, `dropped_count == 0`; else `"FAIL"` |

**`to_dict()` key order** (fixed): `schema_version`, `item_count`, `ingested_count`, `completed_count`, `dropped_count`, `rejected_count`, `max_queue_depth`, `ticks`, `simulated_time_s`, `throughput_items_per_s`, `min_slack_ms`, `deadlock_detected`, `receipts` (list of `BurstReceipt.to_dict()`), `receipts_sha256`, `verdict`.

**Invariants**: `ingested_count == completed_count + dropped_count`; `0 <= rejected_count <= dropped_count`; `len(receipts) == completed_count`; `completed_at_s` non-decreasing along `receipts`; every completed receipt has `slack_ms >= 0`.

## Entity: `BurstProbeResult` (frozen dataclass)

| Field | Type | Notes |
|---|---|---|
| `schema_version` | `str` | `"1.0"` |
| `item_count` | `int` | burst size measured |
| `burst_cycles` | `int` | measured memory-window burst cycles |
| `burst_warmup_cycles` | `int` | unmeasured warmup burst cycles |
| `burst` | `BurstResult` | the reference 100-item burst result |
| `memory` | `MemoryProfileResult` | D28 result of the repeated burst window (`workload == "burst_100_item_cycle"`) |
| `verdict_passed` | `bool` | `burst.verdict == "PASS" and burst.completed_count == item_count and burst.dropped_count == 0 and not burst.deadlock_detected and memory.verdict == "PASS" and not memory.leak_detected` |

**`to_dict()` key order** (fixed): `schema_version`, `item_count`, `burst_cycles`, `burst_warmup_cycles`, `burst`, `memory`, `verdict_passed` (`burst` is a nested `BurstResult.to_dict()`, `memory` a nested D28 `MemoryProfileResult.to_dict()`).

**`to_json()`** (both result types): `json.dumps(self.to_dict(), separators=(",", ":"), sort_keys=False, allow_nan=False)`; byte-identical for identical results.

## Entity: `BurstTestRunner`

| Member | Contract |
|---|---|
| `__init__(config=None, *, scheduler=None)` | `config` must be `BurstConfig` or `None` (`ValueError("config must be a BurstConfig or None")`); `scheduler` must be `DeadlineScheduler` or `None` (`ValueError("scheduler must be a DeadlineScheduler or None")`); defaults to `BurstConfig()` and `DeadlineScheduler(DeadlineSchedulerConfig())` |
| `config` | property: the validated `BurstConfig` in use |
| `ingested_count` | property: number of accepted items |
| `receipts` | property: tuple of receipts recorded so far (empty before `run()`) |
| `ingest(items)` | accepts an iterable of `BurstItem` in one call; validates type/uniqueness; returns the accepted count; `ValueError("items must be an iterable of BurstItem")`, `ValueError("duplicate track_id <id>")`, `ValueError("duplicate sequence <n>")`; `RuntimeError("burst runner has already been run")` after `run()` |
| `run()` | `ValueError("burst runner has no ingested items")` when nothing was ingested; `RuntimeError("burst runner has already been run")` on a second call; otherwise runs the tick loop and returns the `BurstResult` |

**Loop state (internal, released with the runner)**: `intake` (remaining accepted items in ingest order), `live` (dict `track_id -> x_m` on the belt), `active` (optional `(item, started_at_s, end_at_s, queue_rank, urgency_score, ttg_ms, slack_ms)`), `tick` (int), `completed`/`rejected` counters, `receipts` list, `max_queue_depth`.

**Per-tick order** (deterministic): (1) `tick += 1; t = round(tick * tick_s, 9)`; (2) advance every live item `x += belt_speed_mps * tick_s`; (3) complete an active pick when `t >= end_at_s` and append its receipt; (4) if `live`, build `TrackedObjectState` records and call `scheduler.schedule_frame(f"burst_frame_{tick:05d}", t, states)`; remove and count `frame.rejected_tracks`; update `max_queue_depth`; if no active pick and `frame.ordered_queue`, claim rank-1 (remove from `live`, start the pick); (5) release at most one intake item at `infeed_x_m` when at least `headway_ticks` ticks have elapsed since the previous release and every live item has `x >= infeed_x_m + release_headway_m`; (6) stop when intake, live and active are all empty, or when `tick == budget` (deadlock if work remains).

**Tracked-object construction**: `TrackedObjectState(track_id=item.track_id, class_id=1, operational_stream=item.operational_stream, confidence=item.confidence, position_mm={"x": x_m * 1000.0, "y": 0.0, "z": 40.0}, velocity_mps={"vx": belt_speed_mps, "vy": 0.0}, obb_theta_rad=0.1, track_age_frames=5, hits=5, time_since_update_frames=0, state="TRACKED", grasp_descriptor={"grasp_score": item.grasp_score, "depth_confidence": item.depth_confidence, "grasp_position_mm": {"x": x_m * 1000.0, "y": 0.0, "z": 140.0}, "grasp_normal": {"nx": 0.0, "ny": 0.0, "nz": 1.0}})`.

## JSON artifact contract

- **File**: one compact JSON object (a `BurstProbeResult.to_dict()`), UTF-8, `to_json()` plus a single trailing `"\n"`.
- **Default path**: `runs/burst/d29_burst_report.json` (`BURST_JSON_PATH`, git-ignored); caller-overridable.
- **Determinism**: identical result -> identical bytes (fixed key order, `separators=(",", ":")`, `allow_nan=False`).
- **Errors**: uncreatable parent directory or directory destination -> `OSError`; wrong result type -> `ValueError("result must be a BurstResult or BurstProbeResult")`.

## Markdown report contract (`simulation/reports/d29_burst_report.md`)

Fixed sections rendered by `write_burst_report(...)`:
1. `# D29 100-Item Ingestion Burst Report (Gate 6)` + feature/date/schema/owner/consumer header line.
2. `## 1. Executive Summary` - what was measured, the 100-item burst result and the scope statements (modelled tick timing, Python-side traced memory).
3. `## 2. Burst Methodology` - item generation, D24 queue use, tick/headway/pick model, drop/deadlock accounting, memory window.
4. `## 3. Burst Results` - item/ingested/completed/dropped/rejected/max queue depth/ticks/simulated time/throughput/min slack/deadlock/verdict rows.
5. `## 4. Memory Stability (D28)` - workload, cycles, warmup, threshold, baseline/final/net/peak growth, growth per cycle, leak detected, verdict.
6. `## 5. Deterministic Receipts` - receipt count, `receipts_sha256`, sample of the first and last receipts.
7. `## 6. Verdicts` - criterion / verdict / evidence rows (clean burst, zero drops, no deadlock, memory stability, deterministic JSON, deterministic Markdown, probe verdict, JSON artifact path).
8. `## 7. Pytest Verification` - D29 pytest pass/total line, scope/no-dependency statement, protected-file statement.

## Validation matrix (negative cases)

| Input | Expected behaviour |
|---|---|
| `BurstConfig(item_count=0)` / `-1` / `True` | `ValueError("item_count must be a positive integer")` |
| `BurstConfig(streams=())` / `(0,)` / `(5,)` / `("1",)` / `(True,)` | `ValueError("streams must be a non-empty tuple of operational streams in 1..4")` |
| `BurstConfig(belt_speed_mps=0)` / `float("nan")` | `ValueError("belt_speed_mps must be a positive finite number")` |
| `BurstConfig(release_headway_m=0)` / `-1` | `ValueError("release_headway_m must be a positive finite number")` |
| `BurstConfig(tick_s=0)` / `float("inf")` | `ValueError("tick_s must be a positive finite number")` |
| `BurstConfig(pick_duration_s=0)` / `True` | `ValueError("pick_duration_s must be a positive finite number")` |
| `BurstConfig(infeed_x_m=0)` / `2.0` (>= 0.90) | `ValueError` naming `infeed_x_m` |
| `BurstConfig(max_ticks=-1)` / `True` | `ValueError("max_ticks must be a non-negative integer")` |
| `BurstTestRunner("not-a-config")` | `ValueError("config must be a BurstConfig or None")` |
| `BurstTestRunner(scheduler="not-a-scheduler")` | `ValueError("scheduler must be a DeadlineScheduler or None")` |
| `runner.ingest(42)` / `runner.ingest(["x"])` | `ValueError("items must be an iterable of BurstItem")` |
| `runner.ingest([item, item])` | `ValueError("duplicate track_id ...")` |
| `runner.run()` with nothing ingested | `ValueError("burst runner has no ingested items")` |
| `runner.run()` twice / `ingest()` after `run()` | `RuntimeError("burst runner has already been run")` |
| Dense burst (`release_headway_m=0.01`) | `rejected_count > 0`, `dropped_count > 0`, `verdict == "FAIL"` |
| `max_ticks=3` (budget exhausted) | `deadlock_detected is True`, `dropped_count == ingested_count - completed_count`, `verdict == "FAIL"` |
| `write_burst_json("not-a-result")` | `ValueError("result must be a BurstResult or BurstProbeResult")` |
| `write_burst_report("not-a-result")` | `ValueError("result must be a BurstProbeResult")` |
| `write_burst_report(probe, path, json_path=42)` | `ValueError("json_path must be a path or None")` |
| `write_burst_report(probe, path, pytest_pass_count=-1)` | `ValueError("pytest_pass_count must be a non-negative integer or None")` |
| `write_burst_report(probe, path, pytest_total=1.5)` | `ValueError("pytest_total must be a non-negative integer or None")` |
| JSON/report destination is a directory or parent cannot be created | `OSError` (never silently skipped) |
| Clean burst with net growth `> max_growth_bytes` | `leak_detected = True`, memory `verdict = "FAIL"`, probe `verdict_passed = False` |
| Leaky burst cycle (results retained) | `leak_detected = True`, memory `verdict = "FAIL"` |
