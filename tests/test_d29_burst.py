"""D29 100-item ingestion burst tests.

Covers the clean 100-item burst through the D24 priority queue (zero drops, zero
rejections, no deadlock), deterministic receipts and metrics, dense-burst drop
detection, tick-budget deadlock detection, saturation and bounded-queue
(degradation without deadlock, drop-oldest overflow accounting),
configuration/usage validation, bounded memory over repeated bursts (D28
profiler), deterministic JSON/Markdown evidence and the additive module import
boundary.

No PyBullet GUI, no database and no real sleeps: the burst runs the real D24
``DeadlineScheduler`` in-process on a deterministic tick loop.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
import re
from typing import Any

import pytest

from simulation.burst_runner import (
    BURST_JSON_PATH,
    BURST_MAX_GROWTH_BYTES,
    BURST_REPORT_PATH,
    BURST_VERDICT_FAIL,
    BURST_VERDICT_PASS,
    BURST_WORKLOAD,
    D29_BURST_SCHEMA_VERSION,
    DEFAULT_BURST_BELT_SPEED_MPS,
    DEFAULT_BURST_INFEED_X_M,
    DEFAULT_BURST_ITEM_COUNT,
    DEFAULT_BURST_MEMORY_CYCLES,
    DEFAULT_BURST_MEMORY_WARMUP_CYCLES,
    DEFAULT_BURST_PICK_DURATION_S,
    DEFAULT_BURST_RELEASE_HEADWAY_M,
    DEFAULT_BURST_STREAMS,
    DEFAULT_BURST_TICK_S,
    SATURATION_MAX_QUEUE_SIZE,
    SATURATION_PICK_DURATION_S,
    SATURATION_SCENARIOS,
    SATURATION_TIGHT_HEADWAY_M,
    SaturationScenario,
    BurstConfig,
    BurstItem,
    BurstProbeResult,
    BurstReceipt,
    BurstResult,
    BurstTestRunner,
    build_burst_items,
    run_burst,
    run_burst_probe,
    run_saturation_scenarios,
    write_burst_json,
    write_burst_report,
)
from simulation.bytetrack_filter import TrackedObjectState
from simulation.deadline_scheduler import DeadlineScheduler, DeadlineSchedulerConfig
from simulation.memory_profile import (
    MEMORY_VERDICT_FAIL,
    MEMORY_VERDICT_PASS,
    MemoryProfileConfig,
    MemoryProfileResult,
    SimulationMemoryProfiler,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
RECEIPT_KEYS = [
    "pick_sequence",
    "item_sequence",
    "track_id",
    "command_id",
    "operational_stream",
    "target_bin",
    "queue_rank",
    "urgency_score",
    "ttg_ms",
    "slack_ms",
    "started_at_s",
    "completed_at_s",
    "pick_duration_s",
    "status",
]
RESULT_KEYS = [
    "schema_version",
    "item_count",
    "ingested_count",
    "completed_count",
    "dropped_count",
    "rejected_count",
    "dropped_overflow_count",
    "max_queue_depth",
    "ticks",
    "simulated_time_s",
    "throughput_items_per_s",
    "min_slack_ms",
    "deadlock_detected",
    "receipts",
    "receipts_sha256",
    "verdict",
]
PROBE_KEYS = [
    "schema_version",
    "item_count",
    "burst_cycles",
    "burst_warmup_cycles",
    "burst",
    "memory",
    "verdict_passed",
]
MEMORY_KEYS = [
    "schema_version",
    "workload",
    "cycles",
    "warmup_cycles",
    "max_growth_bytes",
    "baseline_bytes",
    "final_bytes",
    "net_growth_bytes",
    "peak_growth_bytes",
    "growth_per_cycle_bytes",
    "max_single_cycle_growth_bytes",
    "cycle_samples_bytes",
    "leak_detected",
    "verdict",
]
REPORT_HEADINGS = (
    "# D29 100-Item Ingestion Burst Report (Gate 6)",
    "## 1. Executive Summary",
    "## 2. Burst Methodology",
    "## 3. Burst Results",
    "## 4. Memory Stability (D28)",
    "## 5. Deterministic Receipts",
    "## 6. Verdicts",
    "## 7. Pytest Verification",
)


def make_receipt(pick_sequence: int, **overrides: Any) -> BurstReceipt:
    """Build a fixed deterministic receipt for serialisation and report tests."""
    data: dict[str, Any] = {
        "pick_sequence": pick_sequence,
        "item_sequence": pick_sequence,
        "track_id": pick_sequence,
        "command_id": f"d29-burst-{pick_sequence:04d}",
        "operational_stream": 1,
        "target_bin": 1,
        "queue_rank": 1,
        "urgency_score": 0.25,
        "ttg_ms": 3350.0,
        "slack_ms": 3000.0,
        "started_at_s": round(0.1 * pick_sequence, 6),
        "completed_at_s": round(0.1 * pick_sequence + 0.25, 6),
        "pick_duration_s": 0.25,
        "status": "completed",
    }
    data.update(overrides)
    return BurstReceipt(**data)


def make_burst_result(**overrides: Any) -> BurstResult:
    """Build a fixed deterministic clean burst result."""
    data: dict[str, Any] = {
        "schema_version": D29_BURST_SCHEMA_VERSION,
        "item_count": 3,
        "ingested_count": 3,
        "completed_count": 3,
        "dropped_count": 0,
        "rejected_count": 0,
        "max_queue_depth": 2,
        "ticks": 40,
        "simulated_time_s": 2.0,
        "throughput_items_per_s": 1.5,
        "min_slack_ms": 3000.0,
        "deadlock_detected": False,
        "receipts": tuple(make_receipt(index) for index in range(1, 4)),
        "receipts_sha256": "a" * 64,
        "verdict": BURST_VERDICT_PASS,
    }
    data.update(overrides)
    return BurstResult(**data)


def make_memory_result(**overrides: Any) -> MemoryProfileResult:
    """Build a fixed deterministic D28 memory profile result for the burst window."""
    data: dict[str, Any] = {
        "schema_version": "1.0",
        "workload": BURST_WORKLOAD,
        "cycles": 3,
        "warmup_cycles": 1,
        "max_growth_bytes": BURST_MAX_GROWTH_BYTES,
        "baseline_bytes": 1000,
        "final_bytes": 1400,
        "net_growth_bytes": 400,
        "peak_growth_bytes": 900,
        "growth_per_cycle_bytes": 133.333,
        "max_single_cycle_growth_bytes": 200,
        "cycle_samples_bytes": (1100, 1200, 1300),
        "leak_detected": False,
        "verdict": MEMORY_VERDICT_PASS,
    }
    data.update(overrides)
    return MemoryProfileResult(**data)


def make_probe_result(
    burst: BurstResult | None = None,
    memory: MemoryProfileResult | None = None,
    *,
    verdict_passed: bool = True,
) -> BurstProbeResult:
    """Build a fixed deterministic probe result (clean burst + passing memory window)."""
    burst_result = burst or make_burst_result()
    memory_result = memory or make_memory_result()
    return BurstProbeResult(
        schema_version=D29_BURST_SCHEMA_VERSION,
        item_count=burst_result.item_count,
        burst_cycles=memory_result.cycles,
        burst_warmup_cycles=memory_result.warmup_cycles,
        burst=burst_result,
        memory=memory_result,
        verdict_passed=verdict_passed,
    )


def tracked_state(
    track_id: int,
    x_m: float,
    *,
    stream: int = 1,
    v_x: float = DEFAULT_BURST_BELT_SPEED_MPS,
) -> TrackedObjectState:
    """Build a D23 tracked-object record at ``x_m`` for D24 cross-checks."""
    return TrackedObjectState(
        track_id=track_id,
        class_id=1,
        operational_stream=stream,
        confidence=0.90,
        position_mm={"x": x_m * 1000.0, "y": 0.0, "z": 40.0},
        velocity_mps={"vx": v_x, "vy": 0.0},
        obb_theta_rad=0.1,
        track_age_frames=5,
        hits=5,
        time_since_update_frames=0,
        state="TRACKED",
        grasp_descriptor={
            "grasp_score": 0.90,
            "depth_confidence": 0.80,
            "grasp_position_mm": {"x": x_m * 1000.0, "y": 0.0, "z": 140.0},
            "grasp_normal": {"nx": 0.0, "ny": 0.0, "nz": 1.0},
        },
    )


# --------------------------------------------------------------------------
# US1 - A 100-item ingestion burst is processed cleanly end to end
# --------------------------------------------------------------------------


def test_100_item_burst_completes_without_drops_or_deadlock() -> None:
    result = run_burst()

    assert isinstance(result, BurstResult)
    assert result.schema_version == D29_BURST_SCHEMA_VERSION == "1.0"
    assert result.item_count == DEFAULT_BURST_ITEM_COUNT == 100
    assert result.ingested_count == 100
    assert result.completed_count == 100
    assert result.dropped_count == 0
    assert result.rejected_count == 0
    assert result.deadlock_detected is False
    assert result.verdict == BURST_VERDICT_PASS == "PASS"
    assert len(result.receipts) == 100
    command_ids = [receipt.command_id for receipt in result.receipts]
    assert len(set(command_ids)) == 100
    assert all(receipt.target_bin == receipt.operational_stream for receipt in result.receipts)
    assert {receipt.operational_stream for receipt in result.receipts} == {1, 2, 3, 4}
    assert result.ticks > 0
    assert result.simulated_time_s > 0.0
    assert result.throughput_items_per_s > 0.0
    assert result.max_queue_depth >= 1
    assert result.min_slack_ms >= 0.0
    assert len(result.receipts_sha256) == 64


def test_build_burst_items_is_deterministic_and_covers_all_streams() -> None:
    items = build_burst_items(100)

    assert items == build_burst_items(DEFAULT_BURST_ITEM_COUNT, streams=DEFAULT_BURST_STREAMS)
    assert len(items) == 100
    assert [item.sequence for item in items] == list(range(1, 101))
    assert [item.track_id for item in items] == list(range(1, 101))
    assert [item.command_id for item in items] == [f"d29-burst-{k:04d}" for k in range(1, 101)]
    assert [item.operational_stream for item in items[:4]] == [1, 2, 3, 4]
    assert [item.operational_stream for item in items[4:8]] == [1, 2, 3, 4]
    assert {item.operational_stream for item in items} == {1, 2, 3, 4}
    for item in items:
        assert item.target_bin == item.operational_stream
        assert 0.0 <= item.grasp_score <= 1.0
        assert 0.0 <= item.depth_confidence <= 1.0
        assert 0.0 <= item.confidence <= 1.0

    custom = build_burst_items(3, streams=(2, 4))
    assert [item.operational_stream for item in custom] == [2, 4, 2]
    assert [item.target_bin for item in custom] == [2, 4, 2]
    assert build_burst_items(100) == items


def test_burst_ingestion_accepts_all_valid_items_in_order() -> None:
    items = build_burst_items(100)
    runner = BurstTestRunner()

    assert runner.ingested_count == 0
    assert runner.receipts == ()
    accepted = runner.ingest(items)

    assert accepted == 100
    assert runner.ingested_count == 100

    result = runner.run()
    assert result.ingested_count == 100
    assert runner.receipts == result.receipts
    track_ids = [receipt.track_id for receipt in result.receipts]
    assert sorted(track_ids) == list(range(1, 101))
    assert track_ids == sorted(track_ids)
    item_sequences = [receipt.item_sequence for receipt in result.receipts]
    assert item_sequences == track_ids


def test_burst_metrics_arithmetic_and_receipts_ordering() -> None:
    result = run_burst()

    assert result.ingested_count == result.completed_count + result.dropped_count
    assert result.dropped_count == 0
    assert result.simulated_time_s == round(result.ticks * DEFAULT_BURST_TICK_S, 6)
    assert result.throughput_items_per_s == round(
        result.completed_count / result.simulated_time_s, 3
    )
    assert result.max_queue_depth >= 1
    assert len(result.receipts) == result.completed_count

    assert [receipt.pick_sequence for receipt in result.receipts] == list(
        range(1, result.completed_count + 1)
    )
    completed_times = [receipt.completed_at_s for receipt in result.receipts]
    assert completed_times == sorted(completed_times)
    for receipt in result.receipts:
        assert receipt.completed_at_s > receipt.started_at_s
        assert receipt.completed_at_s - receipt.started_at_s == pytest.approx(
            receipt.pick_duration_s, abs=1e-6
        )
        assert receipt.status == "completed"
        assert 0.0 <= receipt.urgency_score <= 1.0
    assert result.min_slack_ms == min(receipt.slack_ms for receipt in result.receipts)


def test_burst_receipts_reflect_d24_queue_rank_and_positive_slack() -> None:
    config = BurstConfig()
    result = run_burst()
    expected_pick_duration = round(config.pick_ticks * config.tick_s, 6)
    assert expected_pick_duration == pytest.approx(DEFAULT_BURST_PICK_DURATION_S, abs=1e-9)

    scheduler = DeadlineScheduler(DeadlineSchedulerConfig())
    exit_x = scheduler.compute_deadline(tracked_state(1, 0.0)).x_exit_m
    assert exit_x == pytest.approx(0.90, abs=1e-9)

    for receipt in result.receipts:
        assert receipt.queue_rank == 1
        assert receipt.slack_ms >= 0.0
        assert receipt.pick_duration_s == pytest.approx(expected_pick_duration, abs=1e-9)
        x_m = exit_x - receipt.ttg_ms * DEFAULT_BURST_BELT_SPEED_MPS / 1000.0
        assert x_m >= DEFAULT_BURST_INFEED_X_M - 1e-6
        deadline = scheduler.compute_deadline(tracked_state(receipt.track_id, x_m))
        assert deadline.ttg_ms == pytest.approx(receipt.ttg_ms, abs=1e-2)
        assert deadline.slack_ms == pytest.approx(receipt.slack_ms, abs=1e-2)


# --------------------------------------------------------------------------
# US2 - The runner is a real test, not a rubber stamp
# --------------------------------------------------------------------------


def test_dense_burst_drops_items_and_fails_verdict() -> None:
    result = run_burst(release_headway_m=0.01)

    assert result.item_count == 100
    assert result.ingested_count == 100
    assert result.rejected_count > 0
    assert result.dropped_count > 0
    assert result.completed_count < result.item_count
    assert result.ingested_count == result.completed_count + result.dropped_count
    assert len(result.receipts) == result.completed_count
    assert result.verdict == BURST_VERDICT_FAIL == "FAIL"
    assert result.deadlock_detected is False


def test_burst_runner_detects_deadlock_when_tick_budget_is_exhausted() -> None:
    result = run_burst(max_ticks=3)

    assert result.deadlock_detected is True
    assert result.ticks == 3
    assert result.verdict == BURST_VERDICT_FAIL
    assert result.ingested_count == 100
    assert result.completed_count < 100
    assert result.dropped_count == result.ingested_count - result.completed_count
    assert result.simulated_time_s == round(3 * DEFAULT_BURST_TICK_S, 6)
    assert result.verdict != BURST_VERDICT_PASS


def test_configuration_and_input_validation_matrix() -> None:
    default = BurstConfig()
    assert default.item_count == DEFAULT_BURST_ITEM_COUNT == 100
    assert default.streams == DEFAULT_BURST_STREAMS == (1, 2, 3, 4)
    assert default.belt_speed_mps == DEFAULT_BURST_BELT_SPEED_MPS == 0.25
    assert default.release_headway_m == DEFAULT_BURST_RELEASE_HEADWAY_M == 0.10
    assert default.tick_s == DEFAULT_BURST_TICK_S == 0.05
    assert default.pick_duration_s == DEFAULT_BURST_PICK_DURATION_S == 0.25
    assert default.infeed_x_m == DEFAULT_BURST_INFEED_X_M == 0.05
    assert default.max_ticks == 0
    assert default.pick_ticks == 5
    assert default.headway_ticks == 8
    assert default.auto_max_ticks > default.item_count
    assert DEFAULT_BURST_MEMORY_CYCLES == 3
    assert DEFAULT_BURST_MEMORY_WARMUP_CYCLES == 1
    assert BURST_MAX_GROWTH_BYTES == 65536
    assert BURST_WORKLOAD == "burst_100_item_cycle"
    assert BURST_JSON_PATH == Path("runs/burst/d29_burst_report.json")
    assert BURST_REPORT_PATH == Path("simulation/reports/d29_burst_report.md")

    for value in (0, -1, 1.5, "100", True):
        with pytest.raises(ValueError, match="item_count must be a positive integer"):
            BurstConfig(item_count=value)  # type: ignore[arg-type]
    for value in ((), [], (0,), (5,), ("1",), (True,), "1234", 3):
        with pytest.raises(
            ValueError, match="streams must be a non-empty tuple of operational streams in 1..4"
        ):
            BurstConfig(streams=value)  # type: ignore[arg-type]
    for field_name, message in (
        ("belt_speed_mps", "belt_speed_mps must be a positive finite number"),
        ("release_headway_m", "release_headway_m must be a positive finite number"),
        ("tick_s", "tick_s must be a positive finite number"),
        ("pick_duration_s", "pick_duration_s must be a positive finite number"),
        ("infeed_x_m", "infeed_x_m must be a positive finite number"),
    ):
        for value in (0, -1, float("nan"), float("inf"), "0.25", True):
            with pytest.raises(ValueError, match=message):
                BurstConfig(**{field_name: value})  # type: ignore[arg-type]
    for value in (0.9, 0.95, 2.0):
        with pytest.raises(ValueError, match="infeed_x_m must be < BELT_DISCHARGE_X_M"):
            BurstConfig(infeed_x_m=value)
    for value in (-1, 1.5, "5", True):
        with pytest.raises(ValueError, match="max_ticks must be a non-negative integer"):
            BurstConfig(max_ticks=value)  # type: ignore[arg-type]

    with pytest.raises(ValueError, match="item_count must be a positive integer"):
        build_burst_items(0)
    with pytest.raises(
        ValueError, match="streams must be a non-empty tuple of operational streams in 1..4"
    ):
        build_burst_items(5, streams=(0,))
    with pytest.raises(ValueError, match="tick_s must be a positive finite number"):
        run_burst(tick_s=0)
    with pytest.raises(ValueError, match="item_count must be a positive integer"):
        run_burst(item_count=0)
    with pytest.raises(ValueError, match="release_headway_m must be a positive finite number"):
        run_burst(release_headway_m=-0.1)


def test_runner_usage_errors() -> None:
    with pytest.raises(ValueError, match="config must be a BurstConfig or None"):
        BurstTestRunner("not-a-config")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="scheduler must be a DeadlineScheduler or None"):
        BurstTestRunner(scheduler="not-a-scheduler")  # type: ignore[arg-type]

    empty_runner = BurstTestRunner()
    with pytest.raises(ValueError, match="burst runner has no ingested items"):
        empty_runner.run()
    with pytest.raises(ValueError, match="items must be an iterable of BurstItem"):
        empty_runner.ingest(42)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="items must be an iterable of BurstItem"):
        empty_runner.ingest(["not-an-item"])  # type: ignore[list-item]
    assert empty_runner.ingested_count == 0
    assert empty_runner.ingest([]) == 0
    with pytest.raises(ValueError, match="burst runner has no ingested items"):
        empty_runner.run()

    runner = BurstTestRunner(BurstConfig(item_count=2))
    items = build_burst_items(2)
    assert runner.ingest(items) == 2
    with pytest.raises(ValueError, match="duplicate track_id 1"):
        runner.ingest([items[0]])
    with pytest.raises(ValueError, match="duplicate sequence 1"):
        runner.ingest(
            [
                BurstItem(
                    sequence=1,
                    track_id=999,
                    command_id="d29-burst-0999",
                    operational_stream=1,
                    target_bin=1,
                    grasp_score=0.9,
                    depth_confidence=0.8,
                    confidence=0.9,
                )
            ]
        )
    assert runner.ingested_count == 2
    result = runner.run()
    assert result.completed_count == 2
    assert result.verdict == BURST_VERDICT_PASS
    with pytest.raises(RuntimeError, match="burst runner has already been run"):
        runner.run()
    with pytest.raises(RuntimeError, match="burst runner has already been run"):
        runner.ingest([items[0]])

    scheduled = BurstTestRunner(BurstConfig(item_count=2), scheduler=DeadlineScheduler())
    scheduled.ingest(items)
    scheduled_result = scheduled.run()
    assert scheduled_result.completed_count == 2
    assert scheduled_result.verdict == BURST_VERDICT_PASS


# --------------------------------------------------------------------------
# US3 - Repeated 100-item bursts stay within bounded memory growth
# --------------------------------------------------------------------------


def test_repeated_100_item_burst_cycles_stay_within_bounded_memory_growth() -> None:
    config = MemoryProfileConfig(cycles=2, warmup_cycles=1, max_growth_bytes=BURST_MAX_GROWTH_BYTES)
    def _cycle() -> None:
            run_burst()

    result = SimulationMemoryProfiler(config).profile(_cycle, workload=BURST_WORKLOAD)
    assert isinstance(result, MemoryProfileResult)
    assert result.workload == BURST_WORKLOAD == "burst_100_item_cycle"
    assert result.cycles == 2
    assert result.warmup_cycles == 1
    assert result.max_growth_bytes == BURST_MAX_GROWTH_BYTES
    assert result.net_growth_bytes <= result.max_growth_bytes
    assert result.leak_detected is False
    assert result.verdict == MEMORY_VERDICT_PASS
    assert len(result.cycle_samples_bytes) == 2
    assert result.net_growth_bytes == result.final_bytes - result.baseline_bytes
    assert result.growth_per_cycle_bytes == round(result.net_growth_bytes / result.cycles, 3)


def test_run_burst_probe_passes_and_reports_burst_and_memory_verdicts() -> None:
    probe = run_burst_probe(memory_cycles=2, memory_warmup_cycles=1)

    assert isinstance(probe, BurstProbeResult)
    assert probe.schema_version == D29_BURST_SCHEMA_VERSION == "1.0"
    assert probe.item_count == 100
    assert probe.burst_cycles == 2
    assert probe.burst_warmup_cycles == 1
    assert probe.burst.verdict == BURST_VERDICT_PASS
    assert probe.burst.completed_count == 100
    assert probe.burst.dropped_count == 0
    assert probe.burst.deadlock_detected is False
    assert probe.memory.workload == BURST_WORKLOAD
    assert probe.memory.cycles == 2
    assert probe.memory.verdict == MEMORY_VERDICT_PASS
    assert probe.memory.leak_detected is False
    assert probe.memory.net_growth_bytes <= probe.memory.max_growth_bytes
    assert probe.verdict_passed is True

    payload = probe.to_dict()
    assert list(payload) == PROBE_KEYS
    assert json.loads(probe.to_json()) == payload


def test_burst_probe_fails_when_burst_drops_items() -> None:
    probe = run_burst_probe(release_headway_m=0.01, memory_cycles=1, memory_warmup_cycles=0)

    assert probe.burst.verdict == BURST_VERDICT_FAIL
    assert probe.burst.dropped_count > 0
    assert probe.burst.rejected_count > 0
    assert probe.burst.completed_count < probe.item_count
    assert probe.memory.verdict == MEMORY_VERDICT_PASS
    assert probe.verdict_passed is False


def test_burst_memory_window_detects_retained_burst_results() -> None:
    retained: list[BurstResult] = []

    def cycle() -> None:
        retained.append(run_burst())

    config = MemoryProfileConfig(
        cycles=4, warmup_cycles=1, max_growth_bytes=BURST_MAX_GROWTH_BYTES
    )
    try:
        result = SimulationMemoryProfiler(config).profile(
            cycle, workload="leaky_burst_results"
        )
        assert result.net_growth_bytes > result.max_growth_bytes
        assert result.leak_detected is True
        assert result.verdict == MEMORY_VERDICT_FAIL
        assert len(retained) == 5
    finally:
        retained.clear()

    with pytest.raises(ValueError, match="cycles must be a positive integer"):
        run_burst_probe(memory_cycles=0)
    with pytest.raises(ValueError, match="warmup_cycles must be a non-negative integer"):
        run_burst_probe(memory_warmup_cycles=-1)
    with pytest.raises(ValueError, match="max_growth_bytes must be a non-negative integer"):
        run_burst_probe(max_growth_bytes=-1)


# --------------------------------------------------------------------------
# US4 - Deterministic evidence for Reza's queue and untouched existing contracts
# --------------------------------------------------------------------------


def test_burst_result_json_is_deterministic_and_schema_v1() -> None:
    first = run_burst()
    second = run_burst()

    assert first.to_dict() == second.to_dict()
    assert first.to_json() == second.to_json()
    assert first.receipts_sha256 == second.receipts_sha256

    payload = first.to_dict()
    assert list(payload) == RESULT_KEYS
    assert payload["schema_version"] == D29_BURST_SCHEMA_VERSION == "1.0"
    assert payload["verdict"] == BURST_VERDICT_PASS
    assert len(payload["receipts"]) == payload["completed_count"]
    assert list(payload["receipts"][0]) == RECEIPT_KEYS

    serialized = first.to_json()
    assert json.loads(serialized) == payload
    assert serialized == first.to_json()
    assert serialized == json.dumps(payload, separators=(",", ":"), sort_keys=False)
    assert serialized.startswith('{"schema_version":"1.0","item_count":100')
    assert "\n" not in serialized


def test_write_burst_json_is_deterministic(tmp_path: Path) -> None:
    probe = make_probe_result()
    first = write_burst_json(probe, tmp_path / "nested" / "first.json")
    second = write_burst_json(probe, tmp_path / "nested" / "second.json")

    assert first.read_bytes() == second.read_bytes()
    text = first.read_text(encoding="utf-8")
    assert text.endswith("\n") and not text.endswith("\n\n")
    assert text.count("\n") == 1
    parsed = json.loads(text)
    assert list(parsed) == PROBE_KEYS
    assert list(parsed["burst"]) == RESULT_KEYS
    assert list(parsed["burst"]["receipts"][0]) == RECEIPT_KEYS
    assert list(parsed["memory"]) == MEMORY_KEYS
    assert parsed["verdict_passed"] is True
    assert json.dumps(parsed, separators=(",", ":"), sort_keys=False) + "\n" == text

    single = write_burst_json(make_burst_result(), tmp_path / "single.json")
    assert list(json.loads(single.read_text(encoding="utf-8"))) == RESULT_KEYS


def test_write_burst_report_is_deterministic_and_contains_verdicts(tmp_path: Path) -> None:
    probe = make_probe_result()
    json_target = tmp_path / "artifact.json"
    first = write_burst_report(
        probe, tmp_path / "a.md", json_path=json_target, pytest_pass_count=19, pytest_total=19
    )
    second = write_burst_report(
        probe, tmp_path / "b.md", json_path=json_target, pytest_pass_count=19, pytest_total=19
    )
    text = first.read_text(encoding="utf-8")
    assert text == second.read_text(encoding="utf-8")
    for heading in REPORT_HEADINGS:
        assert heading in text
    assert "| Items in burst | 3 |" in text
    assert "| Ingested (accepted) | 3 |" in text
    assert "| Completed (receipted) | 3 |" in text
    assert "| Dropped (`ingested - completed`) | 0 |" in text
    assert "| Rejected by the D24 gate | 0 |" in text
    assert "| Max queue depth | 2 |" in text
    assert "| Ticks | 40 |" in text
    assert "| Simulated time (s) | 2.0 |" in text
    assert "| Throughput (items/s) | 1.5 |" in text
    assert "| Minimum slack at pick start (ms) | 3000.0 |" in text
    assert "| Deadlock detected | NO |" in text
    assert "| Workload | `burst_100_item_cycle` |" in text
    assert "| Burst cycles measured | 3 |" in text
    assert "| Warmup cycles | 1 |" in text
    assert f"| Growth threshold (bytes) | {BURST_MAX_GROWTH_BYTES} |" in text
    assert "| Baseline traced bytes | 1000 |" in text
    assert "| Final traced bytes | 1400 |" in text
    assert "| Net growth (bytes) | 400 |" in text
    assert "| Peak growth (bytes) | 900 |" in text
    assert "| Growth per cycle (bytes/cycle) | 133.333 |" in text
    assert "| Leak detected | NO |" in text
    assert text.count("| Verdict | PASS |") == 2
    assert f"`{'a' * 64}`" in text
    assert (
        "| Burst completes cleanly (all items ingested and completed, zero drops) | PASS | "
        "ingested 3/3, completed 3/3, dropped 0, rejected 0 |"
    ) in text
    assert (
        "| No deadlock (deterministic tick budget not exhausted) | PASS | ticks 40, deadlock NO |"
    ) in text
    assert "| Bounded memory across repeated bursts (Gate 6) | PASS |" in text
    assert "| Probe verdict (burst PASS + memory PASS) | PASS |" in text
    assert f"`{json_target}`" in text
    assert "**19 passed** out of **19 collected**" in text
    assert "tests/test_d29_burst.py" in text
    assert "simulation/burst_runner.py" in text
    assert "tracemalloc" in text

    unspecified = write_burst_report(probe, tmp_path / "c.md").read_text(encoding="utf-8")
    assert "Exact count not supplied for this regeneration" in unspecified
    assert "not written for this regeneration" in unspecified

    failing_burst = make_burst_result(
        item_count=3,
        ingested_count=3,
        completed_count=2,
        dropped_count=1,
        rejected_count=1,
        receipts=tuple(make_receipt(index) for index in (1, 2)),
        deadlock_detected=True,
        verdict=BURST_VERDICT_FAIL,
    )
    failing_probe = make_probe_result(burst=failing_burst, verdict_passed=False)
    failing_text = write_burst_report(failing_probe, tmp_path / "d.md").read_text(encoding="utf-8")
    assert (
        "| Burst completes cleanly (all items ingested and completed, zero drops) | FAIL | "
        "ingested 3/3, completed 2/3, dropped 1, rejected 1 |"
    ) in failing_text
    assert (
        "| No deadlock (deterministic tick budget not exhausted) | FAIL | ticks 40, deadlock YES |"
    ) in failing_text
    assert "| Deadlock detected | YES |" in failing_text
    assert "| Probe verdict (burst PASS + memory PASS) | FAIL |" in failing_text

    leaky_probe = make_probe_result(
        memory=make_memory_result(leak_detected=True, verdict=MEMORY_VERDICT_FAIL),
        verdict_passed=False,
    )
    leaky_text = write_burst_report(leaky_probe, tmp_path / "e.md").read_text(encoding="utf-8")
    assert "| Leak detected | YES |" in leaky_text
    assert "| Bounded memory across repeated bursts (Gate 6) | FAIL |" in leaky_text
    assert "| Probe verdict (burst PASS + memory PASS) | FAIL |" in leaky_text


def test_d29_burst_report_exists_with_evidence() -> None:
    report_path = REPO_ROOT / BURST_REPORT_PATH
    assert report_path.exists(), f"missing D29 evidence report: {report_path}"
    text = report_path.read_text(encoding="utf-8")
    for heading in REPORT_HEADINGS:
        assert heading in text

    probe = run_burst_probe()
    assert probe.verdict_passed is True
    assert probe.burst.verdict == BURST_VERDICT_PASS
    assert f"| Items in burst | {probe.item_count} |" in text
    assert f"| Ingested (accepted) | {probe.burst.ingested_count} |" in text
    assert f"| Completed (receipted) | {probe.burst.completed_count} |" in text
    assert f"| Ticks | {probe.burst.ticks} |" in text
    assert f"| Simulated time (s) | {probe.burst.simulated_time_s} |" in text
    assert f"| Throughput (items/s) | {probe.burst.throughput_items_per_s} |" in text
    assert f"| Burst cycles measured | {probe.burst_cycles} |" in text
    assert f"| Warmup cycles | {probe.burst_warmup_cycles} |" in text
    assert f"| Growth threshold (bytes) | {BURST_MAX_GROWTH_BYTES} |" in text
    assert "| Deadlock detected | NO |" in text
    assert "| Leak detected | NO |" in text
    assert "| Verdict | PASS |" in text
    assert f"`{probe.burst.receipts_sha256}`" in text
    assert "| Probe verdict (burst PASS + memory PASS) | PASS |" in text
    assert "simulation/burst_runner.py" in text
    assert "tests/test_d29_burst.py" in text
    assert "tracemalloc" in text
    assert re.search(r"\*\*\d+ passed\*\* out of \*\*\d+ collected\*\*", text)


def test_burst_runner_module_import_boundary_is_additive() -> None:
    source_path = REPO_ROOT / "simulation" / "burst_runner.py"
    source = source_path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported: set[str] = set()
    simulation_imports: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
            if node.module.startswith("simulation"):
                simulation_imports.add(node.module)
    assert imported <= {
        "__future__",
        "dataclasses",
        "hashlib",
        "json",
        "math",
        "pathlib",
        "typing",
        "simulation",
    }
    assert simulation_imports == {
        "simulation.bytetrack_filter",
        "simulation.deadline_scheduler",
        "simulation.memory_profile",
    }
    lowered = source.lower()
    assert "pybullet" not in lowered
    assert "sqlite3" not in lowered
    assert "import numpy" not in lowered
    assert "import tracemalloc" not in lowered
    assert "tracemalloc." not in lowered


def test_invalid_writer_inputs_and_paths_raise(tmp_path: Path) -> None:
    probe = make_probe_result()
    result = make_burst_result()
    with pytest.raises(
        ValueError, match="result must be a BurstResult or BurstProbeResult"
    ):
        write_burst_json("not-a-result", tmp_path / "x.json")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="result must be a BurstProbeResult"):
        write_burst_report(result, tmp_path / "x.md")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="json_path must be a path or None"):
        write_burst_report(probe, tmp_path / "x.md", json_path=42)  # type: ignore[arg-type]
    with pytest.raises(
        ValueError, match="pytest_pass_count must be a non-negative integer or None"
    ):
        write_burst_report(probe, tmp_path / "x.md", pytest_pass_count=-1)
    with pytest.raises(
        ValueError, match="pytest_pass_count must be a non-negative integer or None"
    ):
        write_burst_report(probe, tmp_path / "x.md", pytest_pass_count=True)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="pytest_total must be a non-negative integer or None"):
        write_burst_report(probe, tmp_path / "x.md", pytest_total=-2)
    with pytest.raises(ValueError, match="pytest_total must be a non-negative integer or None"):
        write_burst_report(probe, tmp_path / "x.md", pytest_total=1.5)  # type: ignore[arg-type]

    directory = tmp_path / "a_directory"
    directory.mkdir()
    with pytest.raises(OSError):
        write_burst_json(probe, directory)
    with pytest.raises(OSError):
        write_burst_report(probe, directory)

    blocked = tmp_path / "blocked"
    blocked.write_text("not a directory", encoding="utf-8")
    with pytest.raises(OSError):
        write_burst_json(probe, blocked / "nested" / "artifact.json")
    with pytest.raises(OSError):
        write_burst_report(probe, blocked / "nested" / "report.md")


# --------------------------------------------------------------------------
# G-2 - Saturation and bounded-queue regimes degrade gracefully (no deadlock)
# --------------------------------------------------------------------------


def test_measured_pick_saturation_degrades_gracefully_without_deadlock() -> None:
    result = run_burst(
        pick_duration_s=SATURATION_PICK_DURATION_S,
        release_headway_m=DEFAULT_BURST_RELEASE_HEADWAY_M,
    )

    assert SATURATION_PICK_DURATION_S == 2.0
    assert result.item_count == 100
    assert result.ingested_count == 100
    assert 0 < result.completed_count < 100
    assert result.rejected_count > 0
    assert result.dropped_overflow_count == 0
    assert result.deadlock_detected is False
    assert result.verdict == BURST_VERDICT_FAIL == "FAIL"
    assert result.ingested_count == result.completed_count + result.dropped_count
    assert result.dropped_count == result.rejected_count
    assert (
        result.completed_count + result.rejected_count + result.dropped_overflow_count
        == result.item_count
    )
    assert len(result.receipts) == result.completed_count
    assert {receipt.pick_duration_s for receipt in result.receipts} == {2.0}
    assert [receipt.pick_sequence for receipt in result.receipts] == list(
        range(1, result.completed_count + 1)
    )
    assert result.to_dict()["dropped_overflow_count"] == 0


def test_tight_headway_saturation_degrades_gracefully_without_deadlock() -> None:
    result = run_burst(
        pick_duration_s=DEFAULT_BURST_PICK_DURATION_S,
        release_headway_m=SATURATION_TIGHT_HEADWAY_M,
    )

    assert SATURATION_TIGHT_HEADWAY_M == 0.01
    assert result.item_count == 100
    assert result.ingested_count == 100
    assert 0 < result.completed_count < 100
    assert result.rejected_count > 0
    assert result.dropped_overflow_count == 0
    assert result.deadlock_detected is False
    assert result.verdict == BURST_VERDICT_FAIL
    assert result.ingested_count == result.completed_count + result.dropped_count
    assert (
        result.completed_count + result.rejected_count + result.dropped_overflow_count
        == result.item_count
    )
    assert [receipt.pick_sequence for receipt in result.receipts] == list(
        range(1, result.completed_count + 1)
    )


def test_bounded_queue_drops_oldest_with_separate_overflow_accounting() -> None:
    result = run_burst(
        pick_duration_s=DEFAULT_BURST_PICK_DURATION_S,
        release_headway_m=SATURATION_TIGHT_HEADWAY_M,
        max_queue_size=SATURATION_MAX_QUEUE_SIZE,
    )

    assert SATURATION_MAX_QUEUE_SIZE == 10
    assert result.item_count == 100
    assert result.ingested_count == 100
    assert result.dropped_overflow_count > 0
    assert result.completed_count > 0
    assert result.deadlock_detected is False
    assert result.verdict == BURST_VERDICT_FAIL
    assert (
        result.completed_count + result.rejected_count + result.dropped_overflow_count
        == result.item_count
    )
    assert result.dropped_count == result.ingested_count - result.completed_count
    assert result.dropped_count == result.rejected_count + result.dropped_overflow_count
    assert result.max_queue_depth <= SATURATION_MAX_QUEUE_SIZE
    assert len(result.receipts) == result.completed_count
    assert len({receipt.track_id for receipt in result.receipts}) == result.completed_count
    assert json.loads(result.to_json())["dropped_overflow_count"] == (
        result.dropped_overflow_count
    )


def test_bounded_queue_keeps_the_clean_burst_untouched_inside_the_bound() -> None:
    result = run_burst(max_queue_size=SATURATION_MAX_QUEUE_SIZE)

    assert result.item_count == 100
    assert result.completed_count == 100
    assert result.dropped_count == 0
    assert result.rejected_count == 0
    assert result.dropped_overflow_count == 0
    assert result.max_queue_depth <= SATURATION_MAX_QUEUE_SIZE
    assert result.deadlock_detected is False
    assert result.verdict == BURST_VERDICT_PASS
    assert result.to_dict() == run_burst().to_dict()


def test_bounded_queue_configuration_defaults_and_validation() -> None:
    assert BurstConfig().max_queue_size is None
    assert BurstConfig(max_queue_size=10).max_queue_size == 10
    assert BurstConfig(max_queue_size=None).max_queue_size is None
    for value in (0, -1, 1.5, 2.0, "10", True):
        with pytest.raises(
            ValueError, match="max_queue_size must be a positive integer or None"
        ):
            BurstConfig(max_queue_size=value)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="max_queue_size must be a positive integer or None"):
        run_burst(max_queue_size=0)
    with pytest.raises(ValueError, match="max_queue_size must be a positive integer or None"):
        run_burst_probe(max_queue_size=-3)


def test_run_saturation_scenarios_covers_all_four_presets() -> None:
    expected_names = [
        "default_non_saturating",
        "measured_pick_saturation",
        "tight_headway_saturation",
        "bounded_queue_overflow",
    ]
    assert [scenario.name for scenario in SATURATION_SCENARIOS] == expected_names
    assert all(isinstance(scenario, SaturationScenario) for scenario in SATURATION_SCENARIOS)

    scenarios = run_saturation_scenarios()
    assert list(scenarios) == expected_names

    default = scenarios["default_non_saturating"]
    assert default.completed_count == 100
    assert default.dropped_count == 0
    assert default.rejected_count == 0
    assert default.dropped_overflow_count == 0
    assert default.verdict == BURST_VERDICT_PASS

    measured = scenarios["measured_pick_saturation"]
    assert measured.completed_count < 100
    assert measured.rejected_count > 0

    tight = scenarios["tight_headway_saturation"]
    assert tight.completed_count < 100
    assert tight.rejected_count > 0

    bounded = scenarios["bounded_queue_overflow"]
    assert bounded.completed_count < 100
    assert bounded.dropped_overflow_count > 0

    for name, result in scenarios.items():
        assert result.item_count == DEFAULT_BURST_ITEM_COUNT, name
        assert result.deadlock_detected is False, name
        assert (
            result.completed_count + result.rejected_count + result.dropped_overflow_count
            == result.item_count
        ), name
        assert result.to_dict()["dropped_overflow_count"] == result.dropped_overflow_count
        assert result.verdict == (
            BURST_VERDICT_PASS if name == "default_non_saturating" else BURST_VERDICT_FAIL
        ), name








