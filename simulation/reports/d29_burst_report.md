# D29 100-Item Ingestion Burst Report (Gate 6)

**Feature**: `022-d29-100-item-burst` | **Date**: 2026-12-20 | **JSON schema**: `1.0` | **Method**: deterministic D24 queue tick loop + standard-library `tracemalloc` (D28 profiler) | **Owner**: Abbas (D29) | **Consumer**: Reza (D30 Gate 6 review, queue sync)

## 1. Executive Summary
D29 adds a deterministic 100-item ingestion burst runner (`BurstTestRunner` in `simulation/burst_runner.py`) that accepts the whole burst at the ingestion gate and processes it through the existing D24 deadline/urgency priority queue: every valid item is scheduled by `DeadlineScheduler.schedule_frame`, the rank-1 candidate is picked whenever the single arm is idle and each completed pick emits one deterministic receipt. The default burst completes with zero dropped items, zero D24 rejections and no deadlock, and repeated full burst cycles measured with the D28 profiler stay within the bounded growth threshold. Timing is modelled by the deterministic tick loop (not PyBullet stepping) and the memory scope is Python-side traced allocations (D28). No D01-D28 module was modified by D29; the later G-3/G-6 hardening made additive changes to `simulation/robot_daemon.py` (exclusive loopback bind, public daemon helpers, additive `PAUSE`/`RESUME` packets).

## 2. Burst Methodology
- **Burst**: `100` deterministic valid items (`build_burst_items`) cycling the sortable streams `1, 2, 3, 4` with `target_bin == operational_stream`.
- **Queue**: the existing D24 `DeadlineScheduler.schedule_frame` gate/ranking is called on the live D23 `TrackedObjectState` records every tick; the runner consumes `ordered_queue` (rank-1) and `rejected_tracks` and changes no D24 threshold or weight.
- **Tick model**: the conveyor advances `belt_speed * tick_s` per tick, a pick occupies `max(1, ceil(pick_duration_s / tick_s))` ticks, and at most one intake item is released at the infeed per `release_headway_m` of belt travel when the infeed is clear.
- **Accounting**: `dropped_count = ingested_count - completed_count`; `rejected_count` is the D24-gate subset; a tick budget bounds the loop and an exhausted budget sets `deadlock_detected`.
- **Memory window (D28)**: `SimulationMemoryProfiler` (`tracemalloc` + `gc.collect()`) over `3` repeated full burst cycles after `1` warmup cycles, workload `burst_100_item_cycle`, threshold `65536` bytes.

## 3. Burst Results

| Metric | Value |
|---|---|
| Items in burst | 100 |
| Ingested (accepted) | 100 |
| Completed (receipted) | 100 |
| Dropped (`ingested - completed`) | 0 |
| Rejected by the D24 gate | 0 |
| Max queue depth | 1 |
| Ticks | 799 |
| Simulated time (s) | 39.95 |
| Throughput (items/s) | 2.503 |
| Minimum slack at pick start (ms) | 3000.0 |
| Deadlock detected | NO |
| Verdict | PASS |

### 3.1 Saturation & Bounded-Queue Regimes (G-2)

Presets from `run_saturation_scenarios()` (100 items each, triples are `completed / rejected by D24 gate / dropped by bounded-queue overflow`, 0 deadlocks in every regime).

| Scenario | Regime | Completed / rejected / overflow | Deadlock | Verdict |
|---|---|---|---|---|
| `default_non_saturating` | `0.25 s` pick, `0.10 m` headway, unbounded queue | `100/0/0` | NO | PASS |
| `measured_pick_saturation` | `2.0 s` pick, `0.10 m` headway, unbounded queue | `24/76/0` | NO | FAIL |
| `tight_headway_saturation` | `0.25 s` pick, `0.01 m` headway, unbounded queue | `32/68/0` | NO | FAIL |
| `bounded_queue_overflow` | `0.25 s` pick, `0.01 m` headway, `max_queue_size = 10` | `30/0/70` | NO | FAIL |

## 4. Memory Stability (D28)

| Metric | Value |
|---|---|
| Workload | `burst_100_item_cycle` |
| Burst cycles measured | 3 |
| Warmup cycles | 1 |
| Growth threshold (bytes) | 65536 |
| Baseline traced bytes | 1004 |
| Final traced bytes | 1383 |
| Net growth (bytes) | 379 |
| Peak growth (bytes) | 410399 |
| Growth per cycle (bytes/cycle) | 126.333 |
| Leak detected | NO |
| Verdict | PASS |

## 5. Deterministic Receipts
- Receipts recorded: `100`
- `receipts_sha256`: `f9811f71fd9cc58c2ffeb073c7e831bd3b20aecb94bd44ca27440ee85b12a328`
- First receipt: `pick_sequence=1 track_id=1 command_id=d29-burst-0001 target_bin=1 queue_rank=1 urgency_score=0.2544 ttg_ms=3350.0 slack_ms=3000.0 started_at_s=0.1 completed_at_s=0.35 status=completed`
- Last receipt: `pick_sequence=100 track_id=100 command_id=d29-burst-0100 target_bin=4 queue_rank=1 urgency_score=0.253 ttg_ms=3350.0 slack_ms=3000.0 started_at_s=39.7 completed_at_s=39.95 status=completed`

## 6. Verdicts

| D29 criterion | Verdict | Evidence |
|---|---|---|
| Burst completes cleanly (all items ingested and completed, zero drops) | PASS | ingested 100/100, completed 100/100, dropped 0, rejected 0 |
| No deadlock (deterministic tick budget not exhausted) | PASS | ticks 799, deadlock NO |
| Bounded memory across repeated bursts (Gate 6) | PASS | net growth 379 bytes over 3 cycles vs threshold 65536 bytes (126.333 bytes/cycle), leak NO |
| Deterministic receipts and metrics | PASS | `receipts_sha256` digest, schema `1.0`, fixed key order, byte-identical for identical runs |
| Deterministic JSON report | PASS | schema `1.0`, fixed key order, compact JSON, byte-identical for identical results |
| Deterministic Markdown report | PASS | rendered from the probe result with fixed sections and measured values |
| Probe verdict (burst PASS + memory PASS) | PASS | burst `PASS`, memory `PASS`, dropped 0, leak NO |
| JSON artifact | `runs\burst\d29_burst_report.json` | deterministic compact JSON schema `1.0` |

## 7. Pytest Verification
- `python -m pytest tests/test_d29_burst.py -q`: **25 passed** out of **25 collected**, 0 failures, 0 skipped.
- Scope statement: standard library plus the existing `simulation.deadline_scheduler`, `simulation.bytetrack_filter` and `simulation.memory_profile` modules, consumed read-only; no PyBullet import, no SQLite database, no second picking arm, no new third-party dependency and no D30 scope.
- Protected files unchanged as of the original D29 run (2026-12-20), prior to the later G-3/G-6 hardening: `simulation/train_obb.py`, `d13_yolo11_obb_colab.ipynb`, `simulation/paths.py`, `simulation/robot_daemon.py`, `simulation/sim_pause.py`, `simulation/memory_profile.py`, `simulation/deadline_scheduler.py`, `tests/test_d26_security.py`, `tests/test_d27_pause.py`, `tests/test_d28_memory_profile.py`, `simulation/reports/d26_security_binding.md`, `simulation/reports/d27_safe_pause_report.md` and `simulation/reports/d28_memory_profile_report.md`. Later G-3/G-6 hardening made additive changes to `simulation/robot_daemon.py` (exclusive loopback bind, public daemon helpers, additive `PAUSE`/`RESUME`) and grew `tests/test_d26_security.py` to 17 tests.
