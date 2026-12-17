"""D24 verification: velocity-based deadlines and deterministic priority queue.

The analytic expectations use the documented defaults: ``T_exec_min = 250 ms``,
``T_margin = 100 ms``, ``X_exit = 0.90 m`` on the belt centreline and the
nominal belt speed ``v_b = 0.25 m/s``.
"""

from __future__ import annotations

import gc
import json
import math
import time
from typing import Any, cast

import pytest

from simulation.bytetrack_filter import TrackedObjectState
from simulation.deadline_scheduler import (
    D24_SCHEMA_VERSION,
    DeadlineScheduler,
    DeadlineSchedulerConfig,
    ScheduleRejectionReason,
    schedule_deadlines,
)
from simulation.moving_frame import MovingFramePredictor
from simulation.pca_grasp import GraspPoseDescriptor

EXEC_MIN_MS = 250.0
MARGIN_MS = 100.0
EXIT_X_M = 0.90


def _grasp_descriptor(
    x_mm: float,
    y_mm: float = 0.0,
    z_mm: float = 140.0,
    grasp_score: float = 0.90,
    depth_confidence: float = 0.80,
) -> dict[str, object]:
    return {
        "grasp_score": grasp_score,
        "depth_confidence": depth_confidence,
        "grasp_position_mm": {"x": x_mm, "y": y_mm, "z": z_mm},
        "grasp_normal": {"nx": 0.0, "ny": 0.0, "nz": 1.0},
    }


def _state(
    track_id: int,
    x_m: float,
    *,
    y_m: float = 0.0,
    z_m: float = 0.04,
    v_x: float = 0.25,
    stream: int = 1,
    class_id: int = 1,
    confidence: float = 0.90,
    grasp_score: float = 0.90,
    depth_confidence: float = 0.80,
    descriptor: bool = True,
) -> TrackedObjectState:
    grasp_descriptor = (
        _grasp_descriptor(
            x_m * 1000.0,
            y_m * 1000.0,
            z_mm=140.0,
            grasp_score=grasp_score,
            depth_confidence=depth_confidence,
        )
        if descriptor
        else None
    )
    return TrackedObjectState(
        track_id=track_id,
        class_id=class_id,
        operational_stream=stream,
        confidence=confidence,
        position_mm={"x": x_m * 1000.0, "y": y_m * 1000.0, "z": z_m * 1000.0},
        velocity_mps={"vx": v_x, "vy": 0.0},
        obb_theta_rad=0.1,
        track_age_frames=5,
        hits=5,
        time_since_update_frames=0,
        state="TRACKED",
        grasp_descriptor=grasp_descriptor,
    )


def test_d24_analytic_ttg_and_slack_across_belt_speeds() -> None:
    scheduler = DeadlineScheduler()
    ttg_values: list[float] = []

    for v_x in (0.15, 0.20, 0.25, 0.30, 0.35):
        deadline = scheduler.compute_deadline(_state(1, 0.20, v_x=v_x))
        assert deadline.x_exit_m == pytest.approx(EXIT_X_M, abs=1e-12)
        assert deadline.delta_x_rem_m == pytest.approx(EXIT_X_M - 0.20, abs=1e-12)
        expected_ttg_ms = 1000.0 * (EXIT_X_M - 0.20) / v_x
        assert deadline.ttg_ms == pytest.approx(expected_ttg_ms, abs=1e-6)
        assert deadline.slack_ms == pytest.approx(
            expected_ttg_ms - EXEC_MIN_MS - MARGIN_MS, abs=1e-6
        )
        assert deadline.time_to_grasp_ms == deadline.ttg_ms
        assert deadline.measured_velocity_x_mps == pytest.approx(v_x)
        assert deadline.effective_velocity_mps == pytest.approx(v_x)
        ttg_values.append(deadline.ttg_ms)

    assert all(
        later < earlier for earlier, later in zip(ttg_values, ttg_values[1:])
    ), "a faster belt must strictly tighten ttg_ms"


def test_d24_stalled_or_reversed_velocity_uses_nominal_safeguard() -> None:
    scheduler = DeadlineScheduler()
    nominal = scheduler.compute_deadline(_state(1, 0.20, v_x=0.25))
    assert nominal.ttg_ms == pytest.approx(2800.0, abs=1e-6)

    for v_x in (0.0, -0.12, 1e-6):
        deadline = scheduler.compute_deadline(_state(1, 0.20, v_x=v_x))
        assert math.isfinite(deadline.ttg_ms)
        assert deadline.effective_velocity_mps == pytest.approx(0.25)
        assert deadline.ttg_ms == pytest.approx(nominal.ttg_ms, abs=1e-6)

    over_speed = scheduler.compute_deadline(_state(1, 0.20, v_x=0.90))
    assert over_speed.effective_velocity_mps == pytest.approx(0.50)
    assert over_speed.ttg_ms == pytest.approx(1000.0 * 0.70 / 0.50, abs=1e-6)


def test_d24_deadline_gating_and_residue_bypass() -> None:
    scheduler = DeadlineScheduler()
    states = [
        _state(10, 0.20, stream=0),                       # residue -> bypass
        _state(11, 0.88),                                  # ttg 80 ms -> missed
        _state(12, 0.95, stream=2),                        # beyond discharge
        _state(13, 0.20, y_m=0.30, stream=3),              # out of workspace
        _state(14, 0.20, stream=4, descriptor=False),      # no D22 descriptor
        _state(15, 0.20, stream=1),                        # feasible
    ]
    frame = scheduler.schedule_frame("frame_0001", 0.0, states)

    assert frame.queue_length == 1
    assert frame.ordered_queue[0].track_id == 15
    assert frame.ordered_queue[0].operational_stream == 1
    assert frame.bypassed_count == 1
    assert [item.track_id for item in frame.bypassed_tracks] == [10]

    reasons = {item.track_id: item.reason for item in frame.rejected_tracks}
    assert reasons == {
        10: ScheduleRejectionReason.BYPASS_RESIDUE,
        11: ScheduleRejectionReason.DEADLINE_MISSED,
        12: ScheduleRejectionReason.BEYOND_DISCHARGE,
        13: ScheduleRejectionReason.OUT_OF_WORKSPACE,
        14: ScheduleRejectionReason.NO_VALID_GRASP,
    }
    missed = next(item for item in frame.rejected_tracks if item.track_id == 11)
    assert missed.slack_ms is not None and missed.slack_ms < 0.0

def test_d24_duplicate_track_id_and_invalid_configuration_raise() -> None:
    scheduler = DeadlineScheduler()
    with pytest.raises(ValueError):
        scheduler.schedule_frame(
            "dup", 0.0, [_state(1, 0.20), _state(1, 0.25)]
        )
    with pytest.raises(ValueError):
        scheduler.schedule_frame("", 0.0, [])
    with pytest.raises(ValueError):
        scheduler.schedule_frame("neg_time", -1.0, [])

    for factory in (
        lambda: DeadlineSchedulerConfig(execution_time_min_ms=-1.0),
        lambda: DeadlineSchedulerConfig(safety_margin_ms=-1.0),
        lambda: DeadlineSchedulerConfig(urgency_horizon_ms=0.0),
        lambda: DeadlineSchedulerConfig(deadline_weight=-0.1),
        lambda: DeadlineSchedulerConfig(
            deadline_weight=0.0, grasp_weight=0.0, depth_weight=0.0
        ),
        lambda: DeadlineSchedulerConfig(
            min_effective_velocity_mps=0.4, max_effective_velocity_mps=0.2
        ),
        lambda: DeadlineSchedulerConfig(nominal_belt_speed_mps=0.9),
    ):
        with pytest.raises(ValueError):
            factory()


def test_d24_priority_queue_orders_by_deadline_across_speeds() -> None:
    scheduler = DeadlineScheduler()
    states = [
        _state(1, 0.75, v_x=0.35),
        _state(2, 0.65, v_x=0.30),
        _state(3, 0.55, v_x=0.25),
        _state(4, 0.35, v_x=0.25),
        _state(5, 0.05, v_x=0.20),
    ]
    frame = scheduler.schedule_frame("frame_order", 1.0, states)

    assert frame.queue_length == 5
    assert [candidate.track_id for candidate in frame.ordered_queue] == [1, 2, 3, 4, 5]
    assert [candidate.rank for candidate in frame.ordered_queue] == [1, 2, 3, 4, 5]
    ttgs = [candidate.ttg_ms for candidate in frame.ordered_queue]
    assert all(later > earlier for earlier, later in zip(ttgs, ttgs[1:]))
    urgencies = [candidate.urgency_score for candidate in frame.ordered_queue]
    assert all(later <= earlier for earlier, later in zip(urgencies, urgencies[1:]))
    assert all(0.0 <= value <= 1.0 for value in urgencies)
    assert all(candidate.slack_ms >= 0.0 for candidate in frame.ordered_queue)


def test_d24_deterministic_tie_breaking_is_repeatable() -> None:
    scheduler = DeadlineScheduler()
    states = [_state(21, 0.20), _state(7, 0.20)]
    first = scheduler.schedule_frame("tie", 0.5, states)
    second = scheduler.schedule_frame("tie", 0.5, states)

    assert [candidate.track_id for candidate in first.ordered_queue] == [7, 21]
    assert first.to_json() == second.to_json()
    assert first.ordered_queue[0].ttg_ms == pytest.approx(
        first.ordered_queue[1].ttg_ms
    )
    assert first.ordered_queue[0].urgency_score == pytest.approx(
        first.ordered_queue[1].urgency_score
    )


def test_d24_payload_is_v31_json_serializable() -> None:
    scheduler = DeadlineScheduler()
    states = [
        _state(31, 0.20, stream=1),
        _state(32, 0.30, y_m=0.10, v_x=0.30, stream=2),
        _state(33, 0.10, stream=4, descriptor=False),
        _state(34, 0.20, stream=0),
    ]
    payload = scheduler.schedule_frame("frame_v31", 0.033, states).to_dict()
    decoded = json.loads(json.dumps(payload))

    assert decoded == payload
    assert decoded["schema_version"] == D24_SCHEMA_VERSION == "3.1"
    assert decoded["frame_id"] == "frame_v31"
    assert decoded["timestamp_s"] == pytest.approx(0.033)
    assert decoded["queue_length"] == 2

    required = {
        "track_id",
        "operational_stream",
        "ttg_ms",
        "slack_ms",
        "urgency_score",
        "grasp_position_mm",
        "grasp_normal",
    }
    for candidate in decoded["ordered_queue"]:
        assert required.issubset(candidate.keys())
        assert set(candidate["grasp_position_mm"].keys()) == {"x", "y", "z"}
        assert set(candidate["grasp_normal"].keys()) == {"nx", "ny", "nz"}
        assert 0.0 <= candidate["urgency_score"] <= 1.0
        assert candidate["ttg_ms"] >= 0.0

    rejected_reasons = {item["track_id"]: item["reason"] for item in decoded["rejected_tracks"]}
    assert rejected_reasons == {
        33: "NO_VALID_GRASP",
        34: "BYPASS_RESIDUE",
    }


def test_d24_d18_window_conversion_matches_deadline() -> None:
    predictor = MovingFramePredictor(
        initial_position_m=(0.20, 0.0, 0.15),
        nominal_velocity_mps=0.25,
        horizon_s=4.0,
    )
    window = predictor.find_interception_window(t_max_s=4.0, samples=5)
    assert window.feasible

    deadline = DeadlineScheduler().deadline_from_window(window, track_id=99)
    assert deadline.track_id == 99
    expected_ttg_ms = 1000.0 * max(item[1] for item in window.feasible_ranges_s)
    assert deadline.ttg_ms == pytest.approx(expected_ttg_ms, abs=1e-6)
    assert deadline.ttg_ms == pytest.approx(2800.0, abs=1e-2)
    assert deadline.slack_ms == pytest.approx(
        deadline.ttg_ms - EXEC_MIN_MS - MARGIN_MS, abs=1e-6
    )
    assert deadline.x_exit_m == pytest.approx(EXIT_X_M, abs=1e-12)
    assert deadline.delta_x_rem_m == pytest.approx(EXIT_X_M - 0.20, abs=1e-9)

def test_d24_accepts_d22_grasp_pose_descriptor() -> None:
    descriptor = GraspPoseDescriptor(
        object_id=77,
        grasp_position_mm=(200.0, 0.0, 140.0),
        grasp_normal=(0.0, 0.0, 1.0),
        grasp_score=0.85,
        contact_coverage=0.90,
        surface_flatness=0.80,
        edge_distance_mm=12.0,
        depth_confidence=0.75,
    )
    state = TrackedObjectState(
        track_id=77,
        class_id=1,
        operational_stream=2,
        confidence=0.90,
        position_mm={"x": 200.0, "y": 0.0, "z": 40.0},
        velocity_mps={"vx": 0.25, "vy": 0.0},
        obb_theta_rad=0.0,
        track_age_frames=3,
        hits=3,
        time_since_update_frames=0,
        state="TRACKED",
        grasp_descriptor=cast(Any, descriptor),
    )
    frame = DeadlineScheduler().schedule_frame("d22_descriptor", 0.0, [state])

    assert frame.queue_length == 1
    candidate = frame.ordered_queue[0]
    assert candidate.grasp_score == pytest.approx(0.85)
    assert candidate.depth_confidence == pytest.approx(0.75)
    assert candidate.grasp_position_mm == pytest.approx((200.0, 0.0, 140.0))
    assert candidate.grasp_normal == pytest.approx((0.0, 0.0, 1.0))


def test_d24_fifteen_object_scheduling_latency_under_one_ms() -> None:
    scheduler = DeadlineScheduler()
    states = [
        _state(
            100 + index,
            0.10 + 0.04 * index,
            v_x=0.20 + 0.01 * (index % 4),
            stream=1 + (index % 4),
        )
        for index in range(15)
    ]

    for warm in range(20):
        scheduler.schedule_frame(f"warm_{warm}", 0.033 * warm, states)

    samples_ms: list[float] = []
    frame = None
    gc.collect()
    gc.disable()  # exclude global GC pauses from the real-time hot-loop budget
    try:
        for index in range(50):
            started = time.perf_counter()
            frame = scheduler.schedule_frame(
                f"perf_{index}", 0.1 + 0.033 * index, states
            )
            samples_ms.append((time.perf_counter() - started) * 1000.0)
    finally:
        gc.enable()

    assert frame is not None
    assert frame.queue_length == 15
    ordered = sorted(samples_ms)
    median_ms = ordered[len(ordered) // 2]
    p25_ms = ordered[len(ordered) // 4]
    assert p25_ms < 1.0, (
        f"steady-state per-frame scheduling latency {p25_ms:.3f} ms >= 1.0 ms "
        f"(median {median_ms:.3f} ms, min {ordered[0]:.3f} ms, "
        f"max sample {ordered[-1]:.3f} ms)"
    )

    module_frame = schedule_deadlines(
        states, frame_id="module_helper", timestamp_s=2.0
    )
    assert module_frame.queue_length == 15
    assert module_frame.to_dict()["schema_version"] == "3.1"


