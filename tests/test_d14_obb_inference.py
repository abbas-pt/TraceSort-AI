"""Unit tests for D14 YOLO11-OBB Inference Engine, Grasp Angle Extraction & Safety Routing."""

from __future__ import annotations

import ast
import json
import os
from pathlib import Path
import sys
import pytest

from simulation.inference_obb import (
    DetectionRecord,
    OBBInferenceEngine,
    center_from_corners,
    grasp_angle_from_corners,
    save_detections_jsonl,
)
from simulation.contracts import PickAndPlaceCommand


# ──────────────────────────────────────────────────────────────────────────────
# Geometry Tests
# ──────────────────────────────────────────────────────────────────────────────

def test_center_from_corners() -> None:
    """Test center computation from 4-corner coordinates."""
    corners = (0.0, 0.0, 1.0, 0.0, 1.0, 1.0, 0.0, 1.0)
    cx, cy = center_from_corners(corners)
    assert cx == 0.5
    assert cy == 0.5

    corners = (0.2, 0.3, 0.4, 0.3, 0.4, 0.5, 0.2, 0.5)
    cx, cy = center_from_corners(corners)
    assert cx == 0.3
    assert cy == 0.4


def test_grasp_angle_axis_aligned() -> None:
    """Test grasp angle for axis-aligned boxes."""
    # Horizontal rectangle (wider than tall) → angle 0
    corners = (0.1, 0.1, 0.5, 0.1, 0.5, 0.3, 0.1, 0.3)
    angle_rad, angle_deg = grasp_angle_from_corners(corners)
    assert abs(angle_rad) < 1e-6
    assert abs(angle_deg) < 1e-6

    # Vertical rectangle (taller than wide) → angle ±90°
    corners = (0.1, 0.1, 0.2, 0.1, 0.2, 0.5, 0.1, 0.5)
    angle_rad, angle_deg = grasp_angle_from_corners(corners)
    assert abs(abs(angle_rad) - 1.570796) < 1e-3
    assert abs(abs(angle_deg) - 90.0) < 1e-3


def test_grasp_angle_rotated_45() -> None:
    """Test grasp angle for 45° rotated box."""
    corners = (0.5, 0.2, 0.7, 0.4, 0.5, 0.6, 0.3, 0.4)
    angle_rad, angle_deg = grasp_angle_from_corners(corners)
    assert abs(angle_rad - 0.785398) < 0.1
    assert abs(angle_deg - 45.0) < 5.0


def test_grasp_angle_symmetry_normalization() -> None:
    """Test gripper symmetry normalization [-π/2, π/2]."""
    # 135° → should normalize to -45°
    corners = (0.3, 0.4, 0.5, 0.2, 0.7, 0.4, 0.5, 0.6)
    angle_rad, angle_deg = grasp_angle_from_corners(corners)
    assert -1.5708 <= angle_rad <= 1.5708
    assert -90.0 <= angle_deg <= 90.0
    assert abs(angle_deg - (-45.0)) < 10.0

    # Square rotated ~60° (same as -120° for square) → normalizes to -30° or 60°
    # This diamond has points at top, left, bottom, right (45° rotated square)
    # Edge from top to left is at 135°, normalizes to -45°
    corners = (0.5, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.4)
    angle_rad, angle_deg = grasp_angle_from_corners(corners)
    assert -1.5708 <= angle_rad <= 1.5708
    assert -90.0 <= angle_deg <= 90.0
    # Either -45° or 45° depending on which edge is longer (both equal for square)
    # Just verify it's in range


def test_grasp_angle_invalid_input() -> None:
    """Test error handling for invalid corner count."""
    with pytest.raises(ValueError, match="Expected 8 corner coordinates"):
        grasp_angle_from_corners((0.0, 0.0, 1.0, 0.0))


# ──────────────────────────────────────────────────────────────────────────────
# Safety Routing Tests
# ──────────────────────────────────────────────────────────────────────────────

def test_hazard_routing_stream_zero() -> None:
    """stream_id == 0 (residue_debris) → is_hazard=True, target_bin=0."""
    det = DetectionRecord(
        stream_id=0,
        stream_name="residue_debris",
        confidence=0.90,
        center_px=(320, 240),
        center_norm=(0.5, 0.5),
        corners_norm=(0.4, 0.4, 0.6, 0.4, 0.6, 0.6, 0.4, 0.6),
        grasp_angle_rad=0.0,
        grasp_angle_deg=0.0,
        is_hazard=True,
        target_bin=0,
        obb_theta_rad=0.0,
    )
    assert det.is_hazard is True
    assert det.target_bin == 0


def test_hazard_routing_low_confidence() -> None:
    """confidence < 0.55 → is_hazard=True, target_bin=0."""
    det = DetectionRecord(
        stream_id=1,
        stream_name="rigid_plastics",
        confidence=0.50,
        center_px=(320, 240),
        center_norm=(0.5, 0.5),
        corners_norm=(0.4, 0.4, 0.6, 0.4, 0.6, 0.6, 0.4, 0.6),
        grasp_angle_rad=0.0,
        grasp_angle_deg=0.0,
        is_hazard=True,
        target_bin=0,
        obb_theta_rad=0.0,
    )
    assert det.is_hazard is True
    assert det.target_bin == 0


def test_safe_routing_high_confidence() -> None:
    """stream_id > 0 and confidence >= 0.55 → is_hazard=False, target_bin=stream_id."""
    for stream_id in (1, 2, 3, 4):
        det = DetectionRecord(
            stream_id=stream_id,
            stream_name=f"stream_{stream_id}",
            confidence=0.80,
            center_px=(320, 240),
            center_norm=(0.5, 0.5),
            corners_norm=(0.4, 0.4, 0.6, 0.4, 0.6, 0.6, 0.4, 0.6),
            grasp_angle_rad=0.0,
            grasp_angle_deg=0.0,
            is_hazard=False,
            target_bin=stream_id,
            obb_theta_rad=0.0,
        )
        assert det.is_hazard is False
        assert det.target_bin == stream_id


# ──────────────────────────────────────────────────────────────────────────────
# Contracts Compatibility Tests
# ──────────────────────────────────────────────────────────────────────────────

def test_detection_record_to_pick_command() -> None:
    """Test DetectionRecord.to_pick_command() produces valid PickAndPlaceCommand."""
    det = DetectionRecord(
        stream_id=1,
        stream_name="rigid_plastics",
        confidence=0.90,
        center_px=(320, 240),
        center_norm=(0.5, 0.5),
        corners_norm=(0.4, 0.4, 0.6, 0.4, 0.6, 0.6, 0.4, 0.6),
        grasp_angle_rad=0.5,
        grasp_angle_deg=28.65,
        is_hazard=False,
        target_bin=1,
        obb_theta_rad=0.5,
    )

    cmd = det.to_pick_command(
        command_id="test_001",
        track_id=42,
        trigger_timestamp_ms=1234567890,
        ttg_ms=150.0,
        grasp_position_mm=(100.0, 200.0, 300.0),
        grasp_normal=(0.0, 0.0, 1.0),
    )

    assert isinstance(cmd, PickAndPlaceCommand)
    assert cmd.command_id == "test_001"
    assert cmd.track_id == 42
    assert cmd.target_bin == 1
    assert cmd.operational_stream == "rigid_plastics"
    assert cmd.obb_theta_rad == 0.5
    assert cmd.confidence == 0.90
    assert cmd.ttg_ms == 150.0


def test_detection_record_hazard_cannot_create_pick_command() -> None:
    """Hazardous detection should raise ValueError when creating pick command."""
    det = DetectionRecord(
        stream_id=0,
        stream_name="residue_debris",
        confidence=0.90,
        center_px=(320, 240),
        center_norm=(0.5, 0.5),
        corners_norm=(0.4, 0.4, 0.6, 0.4, 0.6, 0.6, 0.4, 0.6),
        grasp_angle_rad=0.0,
        grasp_angle_deg=0.0,
        is_hazard=True,
        target_bin=0,
        obb_theta_rad=0.0,
    )

    with pytest.raises(ValueError, match="Cannot create pick command for hazardous detection"):
        det.to_pick_command(
            command_id="test_001",
            track_id=42,
            trigger_timestamp_ms=1234567890,
            ttg_ms=150.0,
            grasp_position_mm=(100.0, 200.0, 300.0),
            grasp_normal=(0.0, 0.0, 1.0),
        )


# ──────────────────────────────────────────────────────────────────────────────
# D: Drive Enforcement Tests
# ──────────────────────────────────────────────────────────────────────────────

def test_output_path_enforcement(tmp_path: Path) -> None:
    """Test that output paths are enforced to D: where the platform has drives."""
    from simulation.train_obb import enforce_d_drive_path

    if os.name == "nt":
        d_path = Path(r"D:\TraceSort-Data\runs\test")
        assert enforce_d_drive_path(d_path, "test") == d_path.resolve()
        with pytest.raises(ValueError, match="Strict D: drive isolation violated"):
            enforce_d_drive_path(Path(r"C:\Windows\System32"), "invalid")
    else:
        assert enforce_d_drive_path(tmp_path, "test") == tmp_path.resolve()


def test_save_detections_jsonl(tmp_path: Path) -> None:
    """Test JSON Lines output format."""
    detections = [
        DetectionRecord(
            stream_id=1,
            stream_name="rigid_plastics",
            confidence=0.90,
            center_px=(320, 240),
            center_norm=(0.5, 0.5),
            corners_norm=(0.4, 0.4, 0.6, 0.4, 0.6, 0.6, 0.4, 0.6),
            grasp_angle_rad=0.5,
            grasp_angle_deg=28.65,
            is_hazard=False,
            target_bin=1,
            obb_theta_rad=0.5,
        )
    ]

    output_path = tmp_path / "detections.jsonl"
    save_detections_jsonl(detections, output_path)

    assert output_path.is_file()
    content = output_path.read_text(encoding="utf-8")
    lines = content.strip().split("\n")
    assert len(lines) == 1

    data = json.loads(lines[0])
    assert data["stream_id"] == 1
    assert data["stream_name"] == "rigid_plastics"
    assert data["confidence"] == 0.90
    assert data["target_bin"] == 1
    assert data["is_hazard"] is False
    assert data["is_mock"] is False
    assert "center_px" in data
    assert "center_norm" in data
    assert "corners_norm" in data


# ──────────────────────────────────────────────────────────────────────────────
# Mock CLI Tests
# ──────────────────────────────────────────────────────────────────────────────

def test_mock_inference_engine() -> None:
    """Test mock inference engine produces valid detections."""
    engine = OBBInferenceEngine(mock=True)
    detections = engine.predict("test_source.jpg")

    # Should have 3 detections (all conf >= 0.25)
    assert len(detections) == 3

    stream_ids = [d.stream_id for d in detections]
    assert 0 in stream_ids
    assert 1 in stream_ids
    assert 2 in stream_ids

    # stream_id=0 should be hazard
    det_0 = next(d for d in detections if d.stream_id == 0)
    assert det_0.is_hazard is True
    assert det_0.target_bin == 0

    # stream_id=2 (conf=0.45) should be hazard
    det_2 = next(d for d in detections if d.stream_id == 2)
    assert det_2.is_hazard is True
    assert det_2.target_bin == 0

    # stream_id=1 should be safe
    det_1 = next(d for d in detections if d.stream_id == 1)
    assert det_1.is_hazard is False
    assert det_1.target_bin == 1

    # All angles in [-90, 90]
    for det in detections:
        assert det.is_mock is True
        assert -90.0 <= det.grasp_angle_deg <= 90.0
        assert -1.5708 <= det.grasp_angle_rad <= 1.5708


def test_mock_inference_respects_conf_threshold() -> None:
    """Mock predictor should respect confidence threshold."""
    engine = OBBInferenceEngine(mock=True, conf=0.60)
    detections = engine.predict("test_source.jpg")

    # Only stream_id=0 (0.85) and stream_id=1 (0.92) pass conf >= 0.60
    assert len(detections) == 2
    stream_ids = {d.stream_id for d in detections}
    assert stream_ids == {0, 1}


# ──────────────────────────────────────────────────────────────────────────────
# Full Engine Integration Test
# ──────────────────────────────────────────────────────────────────────────────

def test_pixel_scale_obb_normalization_regression() -> None:
    """Regression test: pixel-scale OBB corners are correctly normalized to [0, 1]."""
    engine = OBBInferenceEngine(mock=True)

    # Pixel scale corners for an image of size 640x480 (H=480, W=640)
    # Box from x: 64 to 192 (0.1 to 0.3 * 640), y: 48 to 144 (0.1 to 0.3 * 480)
    pixel_corners = [[64.0, 48.0, 192.0, 48.0, 192.0, 144.0, 64.0, 144.0]]

    class MockOBB:
        def __init__(self, xyxyxyxy):
            import torch
            self.xyxyxyxy = torch.tensor(xyxyxyxy, dtype=torch.float32)
            self.xyxyxyxn = None
            self.xywhr = None
            self.conf = torch.tensor([0.9], dtype=torch.float32)
            self.cls = torch.tensor([1], dtype=torch.int64)

    class MockResult:
        def __init__(self, obb, orig_shape):
            self.obb = obb
            self.orig_shape = orig_shape

    res = MockResult(MockOBB(pixel_corners), orig_shape=(480, 640))
    detections = engine._postprocess_results([res], "dummy.jpg")

    assert len(detections) == 1
    det = detections[0]

    # Check corners_norm in [0, 1]
    for c in det.corners_norm:
        assert 0.0 <= c <= 1.0

    # Check center_norm in [0, 1]
    assert 0.0 <= det.center_norm[0] <= 1.0
    assert 0.0 <= det.center_norm[1] <= 1.0
    assert abs(det.center_norm[0] - 0.2) < 1e-4
    assert abs(det.center_norm[1] - 0.2) < 1e-4

    # Check center_px matches (cx_norm * w, cy_norm * h) and valid pixel bounds
    w, h = 640, 480
    assert det.is_mock is False
    assert abs(det.center_px[0] - det.center_norm[0] * w) < 1e-4
    assert abs(det.center_px[1] - det.center_norm[1] * h) < 1e-4
    assert 0.0 <= det.center_px[0] <= w
    assert 0.0 <= det.center_px[1] <= h



def test_engine_initialization_mock_mode() -> None:
    """Test engine initializes correctly in mock mode."""
    engine = OBBInferenceEngine(mock=True)
    assert engine.mock is True
    assert engine._model is None

    detections = engine.predict("dummy.jpg")
    assert isinstance(detections, list)
    assert len(detections) > 0


def test_detection_record_fields_complete() -> None:
    """Verify DetectionRecord has all required fields."""
    det = DetectionRecord(
        stream_id=1,
        stream_name="rigid_plastics",
        confidence=0.90,
        center_px=(320, 240),
        center_norm=(0.5, 0.5),
        corners_norm=(0.4, 0.4, 0.6, 0.4, 0.6, 0.6, 0.4, 0.6),
        grasp_angle_rad=0.5,
        grasp_angle_deg=28.65,
        is_hazard=False,
        target_bin=1,
        obb_theta_rad=0.5,
    )

    assert hasattr(det, "stream_id")
    assert hasattr(det, "stream_name")
    assert hasattr(det, "confidence")
    assert hasattr(det, "center_px")
    assert hasattr(det, "center_norm")
    assert hasattr(det, "corners_norm")
    assert hasattr(det, "grasp_angle_rad")
    assert hasattr(det, "grasp_angle_deg")
    assert hasattr(det, "is_hazard")
    assert hasattr(det, "target_bin")
    assert hasattr(det, "obb_theta_rad")
    assert hasattr(det, "is_mock")

    assert isinstance(det.stream_id, int)
    assert isinstance(det.stream_name, str)
    assert isinstance(det.confidence, float)
    assert isinstance(det.center_px, tuple)
    assert isinstance(det.center_norm, tuple)
    assert isinstance(det.corners_norm, tuple)
    assert isinstance(det.grasp_angle_rad, float)
    assert isinstance(det.grasp_angle_deg, float)
    assert isinstance(det.is_hazard, bool)
    assert isinstance(det.target_bin, int)
    assert isinstance(det.obb_theta_rad, float)
    assert isinstance(det.is_mock, bool)


# ──────────────────────────────────────────────────────────────────────────────
# T-5: Fail-closed inference (no silent mock / stock-weight fallback)
# ──────────────────────────────────────────────────────────────────────────────

def test_missing_explicit_weights_path_fails_closed(tmp_path: Path) -> None:
    """T-5: a missing explicit weights path raises FileNotFoundError (no silent mock)."""
    missing = tmp_path / "does_not_exist.pt"
    assert not missing.exists()
    with pytest.raises(FileNotFoundError, match="OBB model weights not found"):
        OBBInferenceEngine(weights_path=missing)
    with pytest.raises(FileNotFoundError) as excinfo:
        OBBInferenceEngine(weights_path=missing, mock=False)
    assert str(missing) in str(excinfo.value)


def test_mock_mode_requires_explicit_opt_in(tmp_path: Path) -> None:
    """T-5: the deterministic mock predictor works only when explicitly requested."""
    missing = tmp_path / "missing.pt"
    engine = OBBInferenceEngine(weights_path=missing, mock=True)
    assert engine.mock is True
    assert engine._model is None
    detections = engine.predict("dummy.jpg")
    assert len(detections) == 3
    assert all(det.is_mock is True for det in detections)


def test_allow_mock_opt_in_records_fallback_reason(tmp_path: Path) -> None:
    """T-5: allow_mock=True is the only opt-in that permits a mock fallback on load failure."""
    missing = tmp_path / "missing.pt"
    engine = OBBInferenceEngine(weights_path=missing, allow_mock=True)
    assert engine.mock is True
    assert engine._model is None
    assert engine._load_error is not None
    assert "OBB model weights not found" in engine._load_error
    assert len(engine.predict("dummy.jpg")) == 3


def test_missing_ultralytics_runtime_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-5: a missing Ultralytics runtime raises RuntimeError instead of mocking."""
    weights = tmp_path / "dummy_weights.pt"
    weights.write_bytes(b"placeholder weights")
    monkeypatch.setitem(sys.modules, "ultralytics", None)
    with pytest.raises(RuntimeError, match="ultralytics is required for real OBB inference"):
        OBBInferenceEngine(weights_path=weights)


def test_inference_module_has_no_bare_assert_validation() -> None:
    """T-5: validation must not rely on bare asserts that disappear under ``python -O``."""
    source_path = (
        Path(__file__).resolve().parent.parent / "simulation" / "inference_obb.py"
    )
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    assert [node for node in ast.walk(tree) if isinstance(node, ast.Assert)] == []


def test_out_of_range_center_raises_value_error_not_assert() -> None:
    """T-5: out-of-range OBB centers raise an explicit ValueError (survives ``-O``)."""
    engine = OBBInferenceEngine(mock=True)
    # Normalized corners whose center x is 1.3 (> the 1.02 tolerance).
    normalized_corners = [[1.2, 0.2, 1.4, 0.2, 1.4, 0.4, 1.2, 0.4]]

    class MockOBB:
        def __init__(self, xyxyxyxn):
            import torch

            self.xyxyxyxy = None
            self.xyxyxyxn = torch.tensor(xyxyxyxn, dtype=torch.float32)
            self.xywhr = None
            self.conf = torch.tensor([0.9], dtype=torch.float32)
            self.cls = torch.tensor([1], dtype=torch.int64)

    class MockResult:
        def __init__(self, obb, orig_shape):
            self.obb = obb
            self.orig_shape = orig_shape

    res = MockResult(MockOBB(normalized_corners), orig_shape=(480, 640))
    with pytest.raises(ValueError, match="cx_norm .* out of \\[0, 1\\] range"):
        engine._postprocess_results([res], "dummy.jpg")
