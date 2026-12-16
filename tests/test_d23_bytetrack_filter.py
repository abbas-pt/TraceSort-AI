"""D23 verification: ByteTrack two-stage association on the metric conveyor.

The tests use a synthetic 1 px == 1 mm planar homography (the same convention as
the D21 identity-scale fixtures) so a belt speed of ``0.25 m/s`` is exactly
``250 px/s`` and metric expectations can be asserted in closed form.
"""

from __future__ import annotations

import json
import time

import pytest

from simulation.bytetrack_filter import (
    ByteTrackConveyorTracker,
    TrackedObjectState,
)
from simulation.rgbd_calibration import HomographyAudit, PlanarHomographyCalibration

BELT_SPEED_MPS = 0.25
FRAME_PERIOD_MS = 33.3
PX_PER_M = 1000.0


def _make_calibration() -> PlanarHomographyCalibration:
    """Identity-scale homography: 1 pixel == 1 mm on the belt plane."""
    audit = HomographyAudit(
        errors_mm=(0.2, 0.3, 0.1, 0.2),
        mean_error_mm=0.2,
        max_error_mm=0.3,
        rms_pixel_error=0.1,
        accepted=True,
        reason="accepted",
    )
    return PlanarHomographyCalibration(
        homography=((0.001, 0.0, 0.0), (0.0, 0.001, 0.0), (0.0, 0.0, 1.0)),
        belt_corners=((0.0, 0.0), (1.8, 0.0), (1.8, 0.5), (0.0, 0.5)),
        audit=audit,
        correspondence_count=4,
    )


def _detection(
    x_px: float,
    y_px: float = 250.0,
    confidence: float = 0.85,
    class_id: int = 1,
    stream_id: int = 1,
    theta: float = 0.2,
    width_px: float = 80.0,
    height_px: float = 60.0,
    **extra: object,
) -> dict[str, object]:
    corners = [
        [x_px - width_px / 2.0, y_px - height_px / 2.0],
        [x_px + width_px / 2.0, y_px - height_px / 2.0],
        [x_px + width_px / 2.0, y_px + height_px / 2.0],
        [x_px - width_px / 2.0, y_px + height_px / 2.0],
    ]
    detection: dict[str, object] = {
        "corners": corners,
        "confidence": confidence,
        "class_id": class_id,
        "stream_id": stream_id,
        "obb_theta_rad": theta,
    }
    detection.update(extra)
    return detection


def _frame_time(index: int) -> float:
    return FRAME_PERIOD_MS * float(index)


def _belt_x_px(x_b_m: float) -> float:
    return x_b_m * PX_PER_M


def test_d23_persistent_track_ids_with_zero_id_switches() -> None:
    tracker = ByteTrackConveyorTracker(_make_calibration())
    start_a_m = 0.30
    start_b_m = 0.55
    seen_ids: set[int] = set()
    first_ids: list[int] = []
    states: list[TrackedObjectState] = []

    for frame in range(20):
        elapsed_s = frame * FRAME_PERIOD_MS / 1000.0
        detection_a = _detection(_belt_x_px(start_a_m) + BELT_SPEED_MPS * elapsed_s * PX_PER_M)
        detection_b = _detection(_belt_x_px(start_b_m) + BELT_SPEED_MPS * elapsed_s * PX_PER_M, y_px=260.0)
        states = tracker.update([detection_a, detection_b], _frame_time(frame))
        assert len(states) == 2
        ids = sorted(state.track_id for state in states)
        if frame == 0:
            first_ids = ids
        else:
            assert ids == first_ids, f"ID switch detected at frame {frame}: {ids} != {first_ids}"
        seen_ids.update(ids)

    assert len(seen_ids) == 2
    assert tracker.track_count == 2

    for state in states:
        assert state.class_id == 1
        assert state.operational_stream == 1
        assert state.state == "TRACKED"
        assert state.hits == 20
        assert abs(state.velocity_mps["vx"] - BELT_SPEED_MPS) < 0.03
        assert abs(state.velocity_mps["vy"]) < 0.02


def test_d23_stage_two_recovers_low_confidence_detections() -> None:
    tracker = ByteTrackConveyorTracker(_make_calibration())
    start_m = 0.20
    original_id: int | None = None

    for frame in range(3):
        elapsed_s = frame * FRAME_PERIOD_MS / 1000.0
        x_px = _belt_x_px(start_m) + BELT_SPEED_MPS * elapsed_s * PX_PER_M
        states = tracker.update([_detection(x_px, confidence=0.90)], _frame_time(frame))
        assert len(states) == 1
        if original_id is None:
            original_id = states[0].track_id
        else:
            assert states[0].track_id == original_id

    # Motion blur / partial occlusion: confidence drops below tau_high for 5 frames.
    for frame in range(3, 8):
        elapsed_s = frame * FRAME_PERIOD_MS / 1000.0
        x_px = _belt_x_px(start_m) + BELT_SPEED_MPS * elapsed_s * PX_PER_M
        states = tracker.update([_detection(x_px, confidence=0.28)], _frame_time(frame))
        assert len(states) == 1, "low-confidence detection must recover the existing track"
        assert states[0].track_id == original_id
        assert states[0].state == "TRACKED"
        assert states[0].confidence == pytest.approx(0.28)
        assert states[0].time_since_update_frames == 0

    # Confidence recovers: the same persistent id must survive, no duplicate spawned.
    states: list[TrackedObjectState] = []
    for frame in range(8, 12):
        elapsed_s = frame * FRAME_PERIOD_MS / 1000.0
        x_px = _belt_x_px(start_m) + BELT_SPEED_MPS * elapsed_s * PX_PER_M
        states = tracker.update([_detection(x_px, confidence=0.88)], _frame_time(frame))
        assert len(states) == 1
        assert states[0].track_id == original_id
        assert states[0].confidence == pytest.approx(0.88)

    assert tracker.track_count == 1
    assert states[0].hits == 12



def test_d23_metric_position_velocity_and_discharge_retirement() -> None:
    tracker = ByteTrackConveyorTracker(_make_calibration())
    start_m = 0.60

    # 15 frames at v_b: position must track the constant-velocity ground truth.
    states = []
    for frame in range(15):
        elapsed_s = frame * FRAME_PERIOD_MS / 1000.0
        x_px = _belt_x_px(start_m) + BELT_SPEED_MPS * elapsed_s * PX_PER_M
        states = tracker.update([_detection(x_px, y_px=230.0, z_m=0.04)], _frame_time(frame))
        assert len(states) == 1
        expected_x_mm = (start_m + BELT_SPEED_MPS * elapsed_s) * 1000.0
        assert states[0].position_mm["x"] == pytest.approx(expected_x_mm, abs=5.0)

    state = states[0]
    assert state.position_mm["y"] == pytest.approx(230.0, abs=5.0)
    assert state.position_mm["z"] == pytest.approx(40.0, abs=1e-6)
    assert state.velocity_mps["vx"] == pytest.approx(BELT_SPEED_MPS, abs=0.03)
    assert state.obb_theta_rad == pytest.approx(0.2)
    assert state.track_age_frames == 15

    # Item crosses the discharge boundary X_B > 0.90 m and leaves the belt.
    for frame in range(15, 40):
        elapsed_s = frame * FRAME_PERIOD_MS / 1000.0
        x_px = _belt_x_px(start_m) + BELT_SPEED_MPS * elapsed_s * PX_PER_M
        states = tracker.update([_detection(x_px, y_px=230.0)], _frame_time(frame))

    assert states == [], "tracks beyond X_B > 0.90 m must be retired"
    assert tracker.track_count == 0


def test_d23_lost_track_retirement_after_max_time_lost() -> None:
    tracker = ByteTrackConveyorTracker(_make_calibration(), max_time_lost=5)
    states = tracker.update([_detection(_belt_x_px(0.30))], _frame_time(0))
    assert len(states) == 1
    track_id = states[0].track_id

    for frame in range(1, 6):
        states = tracker.update([], _frame_time(frame))
        assert len(states) == 1, "track must survive up to max_time_lost frames"
        assert states[0].track_id == track_id
        assert states[0].state == "LOST"
        assert states[0].time_since_update_frames == frame

    states = tracker.update([], _frame_time(6))
    assert states == [], "track must be removed once max_time_lost is exceeded"
    assert tracker.track_count == 0


def test_d23_association_and_update_latency_under_2ms() -> None:
    tracker = ByteTrackConveyorTracker(_make_calibration())
    start_positions = [0.05 + 0.06 * index for index in range(10)]

    def build_frame(frame: int) -> list[dict[str, object]]:
        elapsed_s = frame * FRAME_PERIOD_MS / 1000.0
        return [
            _detection(
                _belt_x_px(start_m) + BELT_SPEED_MPS * elapsed_s * PX_PER_M,
                y_px=200.0 + 5.0 * index,
            )
            for index, start_m in enumerate(start_positions)
        ]

    tracker.update(build_frame(0), _frame_time(0))  # warm-up
    tracker.update(build_frame(1), _frame_time(1))

    measured_frames = 30
    states: list[TrackedObjectState] = []
    per_frame_samples_ms: list[float] = []
    for frame in range(2, 2 + measured_frames):
        frame_start = time.perf_counter()
        states = tracker.update(build_frame(frame), _frame_time(frame))
        per_frame_samples_ms.append((time.perf_counter() - frame_start) * 1000.0)

    assert len(states) == 10
    ordered = sorted(per_frame_samples_ms)
    per_frame_ms = ordered[len(ordered) // 2]
    assert per_frame_ms < 2.0, (
        f"median per-frame association latency {per_frame_ms:.3f} ms >= 2.0 ms "
        f"(max sample {ordered[-1]:.3f} ms)"
    )


def test_d23_tracked_object_state_contract_and_json_serialization() -> None:
    tracker = ByteTrackConveyorTracker(_make_calibration())
    states = tracker.update(
        [
            _detection(
                _belt_x_px(0.35),
                confidence=0.77,
                class_id=3,
                stream_id=0,
                theta=0.35,
                z_m=0.06,
                grasp_descriptor={"grasp_score": 0.91, "source": "interior"},
            )
        ],
        _frame_time(0),
    )
    assert len(states) == 1
    state = states[0]
    assert isinstance(state, TrackedObjectState)

    payload = state.to_dict()
    decoded = json.loads(json.dumps(payload))

    assert decoded["track_id"] == state.track_id
    assert decoded["class_id"] == 3
    assert decoded["operational_stream"] == 0  # residue stream
    assert decoded["position_mm"]["x"] == pytest.approx(350.0, abs=1.0)
    assert decoded["position_mm"]["z"] == pytest.approx(60.0)
    assert decoded["velocity_mps"]["vx"] == pytest.approx(BELT_SPEED_MPS)
    assert decoded["obb_theta_rad"] == pytest.approx(0.35)
    assert decoded["track_age_frames"] == 1
    assert decoded["hits"] == 1
    assert decoded["state"] == "NEW"
    assert decoded["grasp_descriptor"]["grasp_score"] == 0.91


def test_d23_threshold_validation() -> None:
    calibration = _make_calibration()
    with pytest.raises(ValueError):
        ByteTrackConveyorTracker(calibration, tau_high=0.3, tau_low=0.5)
    with pytest.raises(ValueError):
        ByteTrackConveyorTracker(calibration, max_time_lost=-1)
    with pytest.raises(ValueError):
        ByteTrackConveyorTracker(calibration, discharge_boundary_m=0.0)
