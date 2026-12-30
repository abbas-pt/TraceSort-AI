# Research: Task D29 - 100-Item Ingestion Burst (Gate 6 Burst Test Runner)

**Feature**: `022-d29-100-item-burst` | **Date**: 2026-12-20 | **Plan**: [plan.md](./plan.md)

## Decision 1 - Drive the real D24 `DeadlineScheduler` queue instead of a second burst queue

**Choice**: Every tick the runner builds D23 `TrackedObjectState` records for the live items and calls the existing `DeadlineScheduler.schedule_frame(frame_id, timestamp_s, tracked_objects)`. D24 performs the gate (`BYPASS_RESIDUE`, `OUT_OF_WORKSPACE`, `BEYOND_DISCHARGE`, `NO_VALID_GRASP`, `DEADLINE_MISSED`), the composite urgency score and the deterministic ranking. The runner consumes `frame.ordered_queue` (rank-1 first) and `frame.rejected_tracks`; it never re-implements deadlines, scoring or ranking.

**Why**: The roadmap line is `D29 100-item ingestion burst — burst test runner passes cleanly [Sync <-> Reza's queue]`; the queue that must survive the burst is the D24 priority queue delivered in D24, not a test-only copy. Using the production scheduler means the burst exercises the exact thresholds that Gate 5 already signed off (`T_exec_min = 250 ms`, `T_margin = 100 ms`, `X_exit = 0.90 m`, `v_b = 0.25 m/s`, weights `0.70 / 0.20 / 0.10`), and any future D24 change is automatically covered by the D29 burst.

**Rejected**: A bespoke heap/deque inside `burst_runner.py` (would pass even if D24 broke; duplicates scoring logic), mocking `schedule_frame` (no real gate evidence), and sending v3.1 packets over the D09 socket (slow, thread-timed, non-deterministic, and would pull the protected daemon into a burst that is about the queue).

## Decision 2 - Deterministic discrete-event tick model instead of PyBullet stepping

**Choice**: The runner advances live items along the conveyor with `x += belt_speed_mps * tick_s`, completes a pick after `pick_ticks = max(1, ceil(pick_duration_s / tick_s))` ticks, and releases intake items at the infeed `x_infeed_m = 0.05 m` when the infeed is clear. No PyBullet world, no GUI, no threads, no wall-clock time, no randomness.

**Why**: The D24 queue is pure geometry/arithmetic on `TrackedObjectState`; stepping PyBullet would add non-deterministic timing, a physics dependency and minutes of runtime to a test that must be byte-reproducible for Reza. This mirrors D28's documented stance (in-process, deterministic, honest about scope). The report states that burst timing is modelled, not physics-stepped.

**Rejected**: Real `Workcell` stepping with the daemon (non-deterministic, slow, needs PyBullet, breaks determinism of receipts and pull the protected `robot_daemon.py` path into D29), and a closed-form queueing calculation without ticks (would not exercise the real per-frame `schedule_frame` gate).

## Decision 3 - "Ingestion burst" = 100 accepted items at the gate, released onto the belt at a deterministic headway

**Choice**: `build_burst_items(100)` produces 100 deterministic items (`track_id = sequence = 1..100`, streams cycling `1,2,3,4`, `target_bin == operational_stream`) and `ingest()` accepts all 100 at once. The runner then releases at most one item per tick onto the infeed when every live item is at or beyond `infeed_x_m + release_headway_m` and at least `headway_ticks = max(1, ceil((release_headway_m / belt_speed_mps) / tick_s))` ticks (default 8) have elapsed since the previous release. With `v_b = 0.25 m/s` that is a `0.4 s` headway, above the single arm's `0.25 s` pick, so the burst is feasible and completes with zero drops.

**Why**: The D24 pickable window is finite: an item is valid while `slack_ms = ttg_ms - 350 >= 0`, i.e. `x <= X_exit - 0.0875 m = 0.8125 m`; from the infeed `0.05 m` that is `0.7625 m` = `3.05 s` of residence, which holds at most ~12 items at a `0.25 s` pick and ~7 items at the `0.10 m` headway. A single frame cannot hold 100 valid candidates, and pretending it could would either trip the D24 gate or require weakening it. Release at a controlled headway is how a real conveyor presents a burst of 100 accepted items to the arm, and it keeps the burst test honest: all 100 are accepted at ingestion, and the belt/arm dynamics decide completion.

**Rejected**: Putting all 100 items in one frame (most would be `DEADLINE_MISSED`/`BEYOND_DISCHARGE` by geometry), raising `execution_time_min_ms`/`belt_half_width_m` to force them through (would change the D24 contract), and shrinking the burst below 100 (does not round-trip the roadmap line or the Gate 6 wording).

## Decision 4 - Tick and pick-duration defaults

**Choice**: `DEFAULT_BURST_TICK_S = 0.05` (20 Hz control tick), `DEFAULT_BURST_PICK_DURATION_S = 0.25` (D24 `T_exec_min = 250 ms`), `DEFAULT_BURST_BELT_SPEED_MPS = 0.25` (nominal belt speed), `DEFAULT_BURST_RELEASE_HEADWAY_M = 0.10`, `DEFAULT_BURST_INFEED_X_M = 0.05`. A pick occupies `max(1, ceil(pick_duration_s / tick_s))` ticks so a `tick_s` larger than the pick duration can never create a zero-tick busy loop.

**Why**: The road-map control cadence is a 30 Hz dashboard / 240 Hz physics split; a 20 Hz tick keeps the frame count (~800 ticks for 100 items) and runtime (~0.1-0.4 s per burst) small enough for repeated memory cycles in pytest while still resolving each `0.25 s` pick and the D24 gate. All values are documented initial defaults, not tuned figures.

**Rejected**: 240 Hz ticks (~9600 frames per burst; ~10x slower for no extra evidence), 1 Hz ticks (too coarse: the D24 slack margin is `100 ms`), and event-driven jumps (complex, and the D24 gate is a per-frame decision by design).

## Decision 5 - Drop, rejection and deadlock accounting

**Choice**: `dropped_count = ingested_count - completed_count` (every accepted item that did not complete: D24-gate rejections, deadline misses, items still queued/in pick when the tick budget ran out). `rejected_count` is the D24-gate subset (frames whose `rejected_tracks` contain the track). The tick budget is `max_ticks = 0` -> deterministic auto budget `ceil((item_count * (release_headway_m / belt_speed_mps + pick_duration_s) + belt_length / belt_speed_mps) / tick_s) + 100`; if the loop exhausts the budget with intake, belt or an active pick still holding work, `deadlock_detected = True`. `verdict = "PASS"` only when not deadlocked, `ingested_count == item_count`, `completed_count == item_count` and `dropped_count == 0`.

**Why**: A single accounting identity (`ingested == completed + dropped`) that holds for every outcome is easy to audit at Gate 6 and impossible to game: an item can never vanish from the report. Separating `rejected_count` keeps the D24 gate visible (it is the reason drops happen in a dense burst) without conflating it with deadlock leftovers. The auto budget is derived from the configured pace, so a correct configuration always finishes well inside it and a mis-configured/infeasible loop stops deterministically.

**Rejected**: Raising an exception on a drop (the runner is supposed to report a FAIL verdict with evidence, not abort), counting only D24 rejections as drops (deadlocked leftovers would vanish), and an unbounded `while` loop with a wall-clock timeout (non-deterministic and could hang pytest).

## Decision 6 - Priority order and receipt contents

**Choice**: When the arm is idle the runner starts the `rank == 1` candidate from the current D24 frame; the candidate's `queue_rank`, `urgency_score`, `ttg_ms` and `slack_ms` are copied into the receipt at pick start, and `started_at_s` / `completed_at_s` come from the simulated clock. Receipts carry `pick_sequence`, `item_sequence`, `track_id`, `command_id` (`d29-burst-0001` ...), `operational_stream`, `target_bin`, `queue_rank`, `urgency_score`, `ttg_ms`, `slack_ms`, `started_at_s`, `completed_at_s`, `pick_duration_s` and `status == "completed"`.

**Why**: The D24 contract says the queue is served in rank order; recording the rank, urgency and slack at pick start makes the receipt auditable ("the earliest-deadline item was picked first and still had margin") and lets the test assert `slack_ms >= 0` for every completed pick. Keeping the command id deterministic (`d29-burst-<track_id:04d>`) makes the receipts byte-reproducible and matches the v3.1 `command_id` shape used by the daemon.

**Rejected**: UUIDs (non-deterministic), recording only the final counts (no per-item evidence), and recomputing urgency after the pick (would not prove what the queue ranked at decision time).

## Decision 7 - Bounded memory over repeated 100-item bursts via the D28 profiler

**Choice**: `run_burst_probe()` runs one reference burst and then profiles `memory_cycles` (default 3) repeated full burst cycles after `memory_warmup_cycles` (default 1) with the existing `simulation.memory_profile.SimulationMemoryProfiler` and `MemoryProfileConfig(cycles=..., warmup_cycles=..., max_growth_bytes=BURST_MAX_GROWTH_BYTES, gc_collect=True)`, `workload="burst_100_item_cycle"`. Each cycle constructs a fresh `BurstTestRunner`, ingests the 100 items, runs and drops the result. `verdict_passed` requires the burst `PASS` (100 completed, 0 dropped, no deadlock) **and** the memory `PASS` (`leak_detected is False`).

**Why**: Reusing D28 avoids a second profiler and makes the two Week 6 artifacts comparable; the repeated cycles are the "burst without memory leaks" evidence for Gate 6. A fresh runner per cycle is the honest test of release: if any per-run state were retained globally (caches, receipt lists, queues), net growth would show it. `BURST_MAX_GROWTH_BYTES = 65536` reuses the documented D28 default.

**Rejected**: A separate `tracemalloc` wrapper (duplicates D28), measuring only one burst (no leak signal), and reusing a single runner across cycles (would accumulate receipts and look like a leak by construction).

## Decision 8 - Deterministic JSON and Markdown evidence

**Choice**: `BurstResult.to_dict()` / `BurstProbeResult.to_dict()` return fixed key order; `to_json()` uses `json.dumps(..., separators=(",", ":"), sort_keys=False, allow_nan=False)`; floats are rounded (6 decimals for seconds/scores, 3 for ms and throughput); `receipts_sha256` is the SHA-256 of the compact JSON of the receipt dict list; `write_burst_json()` appends one trailing newline to `runs/burst/d29_burst_report.json` (git-ignored); `write_burst_report()` renders the seven fixed Markdown sections into `simulation/reports/d29_burst_report.md`. Relative paths resolve against the repository root; a directory destination or an uncreatable parent raises `OSError`.

**Why**: D29 is `[Sync <-> Reza's queue]` and the Week 6 chain records deterministic artifacts. A digest over the receipts lets Reza confirm that two runs agree on all 100 receipts without diffing a 100-row table, and the Markdown report is the human-readable Gate 6 record. `hashlib` is standard library, so no dependency is added.

**Rejected**: `sort_keys=True` with indentation (larger, no benefit), writing the JSON under `simulation/reports/` by default (would add a mutable measured artifact to the tracked evidence tree), and embedding the full 100-row receipt table in the report (the digest plus a sample is sufficient and keeps the report stable).

## Decision 9 - Additive scope and import boundary

**Choice**: `simulation/burst_runner.py` imports only the standard library (`dataclasses`, `hashlib`, `json`, `math`, `pathlib`, `typing`) plus `simulation.bytetrack_filter.TrackedObjectState`, `simulation.deadline_scheduler` (`BELT_DISCHARGE_X_M`, `DeadlineScheduler`, `DeadlineSchedulerConfig`, `ScheduleRejectionReason`) and `simulation.memory_profile` (`MEMORY_VERDICT_PASS`, `MemoryProfileConfig`, `MemoryProfileResult`, `SimulationMemoryProfiler`). It imports no PyBullet, no `sqlite3`, no third-party package, and no D09/D26/D27 module.

**Why**: Week 6 is a security-hardening week; an additive module with a narrow import boundary keeps Reza's D26 audit and the D27/D28 evidence untouched. `simulation.deadline_scheduler` already pulls `numpy` via `bytetrack_filter` (an existing dependency of the repository, not a new one), which is documented in the spec assumptions.

**Rejected**: Editing `deadline_scheduler.py` to add a burst helper (existing completed task; additive module is safer), and importing `robot_daemon` for receipts (not needed for the queue burst and would pull the D09 socket path into D29).

## Open Items

- `BURST_MAX_GROWTH_BYTES = 65536`, the 20 Hz tick, the `0.10 m` release headway and the pick/tick defaults are documented initial defaults; no empirical tuning is claimed for D29.
- Burst timing is modelled by the discrete-event tick loop, not stepped in PyBullet; the memory scope is Python-side traced allocations (D28). The report states both limits.
- D30 (Weekly Gate 6 review, Week 6 summary, Gate 6 report) is not covered by this research or the plan, and no `git commit`/`git push` is run.
