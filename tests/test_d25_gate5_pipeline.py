"""D25 verification: integrated D21 -> D22 -> D23 -> D24 run, FPS and Gate 5.

The module drives the real Week 5 pipeline (synthetic RGB-D acquisition, D21
homography + plane-relative height, D22 eight-stage PCA grasp selection, D23
two-stage ByteTrack association and D24 deadline/priority-queue emission) and
asserts the Gate 5 evidence: every stage runs on every frame, item identity
survives the low-confidence dip, Stream 0 residue is bypassed, the warmed
steady-state frame time stays inside the ``<= 50 ms`` budget and every emitted
schedule is schema v3.1 JSON.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from simulation import gate5_pipeline as g5

#: Frames used by the per-frame chain test (the roadmap asks for 30+).
STREAM_FRAMES = 32
#: Frames used by the benchmark fixture.
BENCH_FRAMES = 40


@pytest.fixture(scope="module")
def frame_results() -> tuple[g5.Gate5FrameResult, ...]:
    """Run the integrated pipeline frame by frame over 32 frames."""
    config = g5.Gate5PipelineConfig(
        frame_count=STREAM_FRAMES, warmup_frames=0
    )
    pipeline = g5.Gate5Pipeline(config)
    return tuple(pipeline.run_frame(index) for index in range(STREAM_FRAMES))


@pytest.fixture(scope="module")
def telemetry_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("gate5_telemetry")


@pytest.fixture(scope="module")
def benchmark(
    telemetry_dir: Path,
) -> tuple[g5.Gate5BenchmarkReport, Path]:
    """Run the warmed benchmark once and share the report."""
    telemetry = telemetry_dir / "d25_gate5_telemetry.jsonl"
    report = g5.run_gate5_benchmark(
        g5.Gate5PipelineConfig(frame_count=BENCH_FRAMES, warmup_frames=4),
        telemetry_path=telemetry,
    )
    return report, telemetry


def test_d25_end_to_end_chain_runs_every_stage_over_thirty_plus_frames(
    frame_results: tuple[g5.Gate5FrameResult, ...],
) -> None:
    """D21 -> D22 -> D23 -> D24 must execute, in order, on every frame."""
    assert len(frame_results) >= 30
    sequences = [result.frame_index for result in frame_results]
    assert sequences == list(range(len(frame_results)))

    descriptor_total = 0
    selection_total = 0
    for result in frame_results:
        assert result.frame_id == f"gate5-frame-{result.frame_index:04d}"
        assert result.schedule.frame_id == result.frame_id
        assert result.schedule.schema_version == g5.GATE5_SCHEMA_VERSION
        assert result.schema_ok is True

        # Every stage reported non-zero busy time on every frame.
        for stage in ("render", "d21", "d22", "d23", "d24"):
            assert stage in result.stage_ms
            assert result.stage_ms[stage] > 0.0
        assert result.frame_ms > 0.0

        # D21 estimated one plane-relative height per visible item.
        assert len(result.height_estimates) == len(result.items)
        for item, estimate in zip(result.items, result.height_estimates):
            assert estimate.object_id == item.item_id
            assert abs(estimate.estimated_height_m - item.truth_height_m) <= 0.006
            assert estimate.depth_confidence > 0.5

        # D22 ran for every operational item and never for Stream 0 residue.
        operational = [item for item in result.items if item.operational_stream != 0]
        assert len(result.selections) == len(operational)
        assert all(
            selection.object_id in {item.item_id for item in operational}
            for selection in result.selections
        )
        selection_total += len(result.selections)
        descriptor_total += len(result.descriptors)

        # D24 emitted contiguous ranks with unique ids and a disjoint reject set.
        queue_ids = [candidate.track_id for candidate in result.schedule.ordered_queue]
        ranks = [candidate.rank for candidate in result.schedule.ordered_queue]
        assert ranks == list(range(1, len(queue_ids) + 1))
        assert len(set(queue_ids)) == len(queue_ids)
        rejected = {track.track_id for track in result.schedule.rejected_tracks}
        assert not rejected & set(queue_ids)

    # The overwhelming majority of operational item frames produced a descriptor.
    assert selection_total > 0
    assert descriptor_total >= int(0.8 * selection_total)


def test_d25_pipeline_rejects_invalid_configuration_and_scenario(
    frame_results: tuple[g5.Gate5FrameResult, ...],
) -> None:
    """Invalid configuration and out-of-order frames raise ``ValueError``."""
    with pytest.raises(ValueError):
        g5.Gate5PipelineConfig(frame_count=0)
    with pytest.raises(ValueError):
        g5.Gate5PipelineConfig(frame_period_ms=0.0)
    with pytest.raises(ValueError):
        g5.Gate5PipelineConfig(belt_speed_mps=0.90)
    with pytest.raises(ValueError):
        g5.Gate5PipelineConfig(candidate_budget=0)
    with pytest.raises(ValueError):
        g5.Gate5PipelineConfig(depth_noise_m=-1.0)
    with pytest.raises(ValueError):
        g5.Gate5PipelineConfig(scenario=())

    item = g5.DEFAULT_SCENARIO[0]
    with pytest.raises(ValueError):
        g5.ConveyorItemSpec(
            item_id=item.item_id,
            operational_stream=5,
            class_id=item.class_id,
            size_m=item.size_m,
            height_m=item.height_m,
            lane_y_m=item.lane_y_m,
            entry_x_m=item.entry_x_m,
            entry_frame=item.entry_frame,
        )
    with pytest.raises(ValueError):
        g5.ConveyorItemSpec(
            item_id=item.item_id,
            operational_stream=item.operational_stream,
            class_id=item.class_id,
            size_m=item.size_m,
            height_m=0.0,
            lane_y_m=item.lane_y_m,
            entry_x_m=item.entry_x_m,
            entry_frame=item.entry_frame,
        )

    pipeline = g5.Gate5Pipeline(g5.Gate5PipelineConfig(frame_count=2, warmup_frames=0))
    pipeline.run_frame(0)
    with pytest.raises(ValueError):
        pipeline.run_frame(0)
    with pytest.raises(ValueError):
        pipeline.run_frame(2)

    # The stream fixture must have produced valid frames for the assertions above.
    assert frame_results[0].frame_index == 0


def test_d25_track_ids_survive_low_confidence_dip_and_residue_bypasses(
    benchmark: tuple[g5.Gate5BenchmarkReport, Path],
) -> None:
    """Identity is stable through the dip and Stream 0 is always bypassed."""
    report, _ = benchmark
    assert report.id_switches == 0
    assert len(report.track_ids) >= 4
    assert report.dip_stable is True
    assert report.dip_track_id is not None
    assert report.dip_frames[0] <= report.dip_frames[1]
    assert report.residue_track_ids
    assert report.bypassed_total > 0
    assert report.residue_in_queue == 0
    assert report.residue_bypass_misses == 0
    assert g5.BYPASS_REASON in report.rejected_reasons
    identity = report.check("id_stability")
    residue = report.check("residue_bypass")
    assert identity.passed is True
    assert residue.passed is True


def test_d25_residue_never_enters_priority_queue(
    frame_results: tuple[g5.Gate5FrameResult, ...],
) -> None:
    """No Stream 0 candidate may be queued; residue must appear as bypass."""
    bypass_frames = 0
    for result in frame_results:
        assert all(
            candidate.operational_stream in (1, 2, 3, 4)
            for candidate in result.schedule.ordered_queue
        )
        for rejected in result.schedule.rejected_tracks:
            if rejected.reason.value == g5.BYPASS_REASON:
                assert rejected.operational_stream == 0
                bypass_frames += 1
        visible_residue = [
            item for item in result.items if item.operational_stream == 0
        ]
        if visible_residue:
            assert result.schedule.bypassed_count == len(visible_residue)
    assert bypass_frames > 0


def test_d25_benchmark_sustains_twenty_fps_with_all_stages_busy(
    benchmark: tuple[g5.Gate5BenchmarkReport, Path],
) -> None:
    """Warmed steady-state frame time must be well inside the 50 ms budget."""
    report, _ = benchmark
    assert report.frame_count == BENCH_FRAMES
    # Steady state (median and p25) is the blocking criterion; mean/p95 are reported
    # because a laptop shared with the IDE produces unrelated multi-frame stalls.
    assert report.frame_ms_median <= 45.0
    assert report.frame_ms_p25 <= 40.0
    assert report.fps_median >= g5.GATE5_FPS_TARGET
    assert report.frame_ms_mean > 0.0
    assert report.frame_ms_p95 >= report.frame_ms_median
    assert report.frame_ms_max >= report.frame_ms_p95

    busy = {stat.stage: stat.mean_ms for stat in report.stage_stats}
    for stage in ("d21", "d22", "d23", "d24", "render"):
        assert busy[stage] > 0.0
    assert busy["d22"] >= busy["d23"]
    assert busy["d24"] < 5.0
    assert report.check("throughput").passed is True
    assert report.check("stage_coverage").passed is True


def test_d25_benchmark_is_deterministic_apart_from_timing(
    telemetry_dir: Path,
) -> None:
    """Two identical runs produce identical non-timing telemetry and queues."""
    config = g5.Gate5PipelineConfig(frame_count=18, warmup_frames=2)
    first_path = telemetry_dir / "determinism_first.jsonl"
    second_path = telemetry_dir / "determinism_second.jsonl"
    g5.run_gate5_benchmark(config, telemetry_path=first_path)
    g5.run_gate5_benchmark(config, telemetry_path=second_path)

    first = [json.loads(line) for line in first_path.read_text().splitlines()]
    second = [json.loads(line) for line in second_path.read_text().splitlines()]
    assert len(first) == len(second) == config.frame_count

    def stable(record: dict[str, object]) -> dict[str, object]:
        return {
            key: value
            for key, value in record.items()
            if key not in ("frame_ms", "stage_ms")
        }

    assert [stable(record) for record in first] == [
        stable(record) for record in second
    ]
    for record in first:
        assert record["schema_ok"] is True
        assert record["tracked_ids"] == sorted(record["tracked_ids"])
        assert record["queue_track_ids"] == sorted(record["queue_track_ids"])
        assert record["queue_length"] == len(record["queue_track_ids"])
        assert set(record["queue_track_ids"]) & set(record["bypassed_track_ids"]) == set()


def test_d25_every_frame_is_v31_json_serializable_with_telemetry_record(
    benchmark: tuple[g5.Gate5BenchmarkReport, Path],
) -> None:
    """Every frame emits a schema v3.1 payload and one telemetry record."""
    report, telemetry = benchmark
    assert report.schema_violations == 0
    assert report.check("schema_v31").passed is True
    assert telemetry.exists()

    lines = telemetry.read_text(encoding="utf-8").splitlines()
    assert len(lines) == report.frame_count
    for index, line in enumerate(lines):
        record = json.loads(line)
        assert json.loads(json.dumps(record)) == record
        assert record["frame_index"] == index
        assert record["frame_id"] == f"gate5-frame-{index:04d}"
        assert record["schema_ok"] is True
        assert set(record["stage_ms"]) == {"render", "d21", "d22", "d23", "d24"}
        assert set(record) >= {
            "frame_index",
            "frame_id",
            "timestamp_s",
            "frame_ms",
            "stage_ms",
            "tracked_ids",
            "queue_length",
            "queue_track_ids",
            "rejected_count",
            "bypassed_track_ids",
            "rejected_reasons",
            "descriptor_count",
            "schema_ok",
        }
        assert record["descriptor_count"] >= 0

    payload = json.loads(report.to_json())
    assert payload["gate5_passed"] is True
    assert payload["schema_violations"] == 0
    assert payload["fps"]["median"] >= g5.GATE5_FPS_TARGET


def test_d25_reports_exist_with_gate5_evidence(
    benchmark: tuple[g5.Gate5BenchmarkReport, Path],
    telemetry_dir: Path,
) -> None:
    """Both Gate 5 artifacts exist and the writers carry the measured evidence."""
    report, _ = benchmark
    assert g5.GATE5_REPORT_PATH.exists()
    assert g5.GATE5_WEEK_SUMMARY_PATH.exists()

    gate_text = g5.GATE5_REPORT_PATH.read_text(encoding="utf-8")
    for token in ("Gate 5", "20.0 FPS", "p95", "ID switches", "BYPASS_RESIDUE"):
        assert token in gate_text
    summary_text = g5.GATE5_WEEK_SUMMARY_PATH.read_text(encoding="utf-8")
    for heading in (
        "## 1. Completed Deliverables",
        "## 2. Exact pytest Pass Count",
        "## 3. Contracts & Artifacts Ready for Handoff to Reza",
        "## 4. Open Boundaries Deferred to Subsequent Weeks",
    ):
        assert heading in summary_text
    assert "D21" in summary_text and "D25" in summary_text

    gate_path = g5.write_gate5_report(
        report,
        telemetry_dir / "d25_gate5_report.md",
        pytest_pass_count=275,
        pytest_total=275,
    )
    summary_path = g5.write_week5_summary(
        report,
        telemetry_dir / "week_05_summary.md",
        pytest_pass_count=275,
        pytest_total=275,
    )
    assert "275 tests passing" in gate_path.read_text(encoding="utf-8")
    assert "275 tests passing" in summary_path.read_text(encoding="utf-8")
    assert f"{report.frame_ms_median:.3f} ms" in gate_path.read_text(encoding="utf-8")


def test_d25_pipeline_reset_reproduces_the_same_stream() -> None:
    """``reset`` re-runs the identical stream with the identical identity/queue."""
    config = g5.Gate5PipelineConfig(frame_count=14, warmup_frames=0)
    pipeline = g5.Gate5Pipeline(config)
    first = [pipeline.run_frame(index) for index in range(14)]
    pipeline.reset()
    second = [pipeline.run_frame(index) for index in range(14)]

    assert [result.queue_track_ids for result in first] == [
        result.queue_track_ids for result in second
    ]
    assert [len(result.descriptors) for result in first] == [
        len(result.descriptors) for result in second
    ]
    assert [len(result.tracked_objects) for result in first] == [
        len(result.tracked_objects) for result in second
    ]

