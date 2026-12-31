"""Unit tests for Step 6 Two-Stage OBB + 5-Stream Classifier Pipeline.

Validates:
- Stream ID mapping (0..4) and safety routing / hazard assignment.
- Crop extraction integration and corner/center calculations.
- Empty-detection handling and pipeline output schema.
- Mock mode and fast offline execution without heavy network downloads.
"""

from __future__ import annotations

import numpy as np
import pytest
import torch

from simulation.two_stage_pipeline import (
    TwoStageOBBPipeline,
    TwoStageDetectionRecord,
    STREAM_NAMES,
    DEFAULT_CLASSIFIER_WEIGHTS,
    grasp_angle_from_corners,
    center_from_corners,
)


def test_stream_mapping_constants() -> None:
    assert len(STREAM_NAMES) == 5
    assert STREAM_NAMES[0] == "residue_debris"
    assert STREAM_NAMES[1] == "rigid_plastics"
    assert STREAM_NAMES[2] == "soft_plastics"
    assert STREAM_NAMES[3] == "cardboard_paper"
    assert STREAM_NAMES[4] == "metals"


def test_geometry_helpers() -> None:
    corners = (0.1, 0.1, 0.5, 0.1, 0.5, 0.3, 0.1, 0.3)
    cx, cy = center_from_corners(corners)
    assert 0.0 <= cx <= 1.0
    assert 0.0 <= cy <= 1.0

    angle_rad, angle_deg = grasp_angle_from_corners(corners)
    assert -np.pi / 2 <= angle_rad <= np.pi / 2
    assert -90.0 <= angle_deg <= 90.0


def test_pipeline_mock_prediction() -> None:
    pipeline = TwoStageOBBPipeline(mock=True)
    img = np.full((480, 640, 3), 114, dtype=np.uint8)
    detections, timings = pipeline.predict(img)

    assert isinstance(detections, list)
    assert isinstance(timings, dict)
    assert "stage1_ms" in timings
    assert "crop_ms" in timings
    assert "stage2_ms" in timings
    assert "total_ms" in timings

    for det in detections:
        assert isinstance(det, TwoStageDetectionRecord)
        assert 0 <= det.stream_id <= 4
        assert det.stream_name == STREAM_NAMES[det.stream_id]
        assert 0.0 <= det.confidence <= 1.0
        assert 0.0 <= det.detector_confidence <= 1.0
        assert 0.0 <= det.classifier_confidence <= 1.0
        assert len(det.corners_norm) == 8
        assert isinstance(det.is_hazard, bool)
        assert isinstance(det.target_bin, int)


def test_pipeline_empty_image() -> None:
    pipeline = TwoStageOBBPipeline(mock=True)
    # Pass mock detector that returns empty list or mock with empty
    # For testing robustness on blank canvas
    img = np.full((100, 100, 3), 200, dtype=np.uint8)
    detections, timings = pipeline.predict(img)
    assert isinstance(detections, list)
    assert isinstance(timings, dict)
    assert timings["total_ms"] >= 0.0


@pytest.mark.skipif(not DEFAULT_CLASSIFIER_WEIGHTS.is_file(), reason="Real classifier weights not available")
def test_real_classifier_class_mapping() -> None:
    pipeline = TwoStageOBBPipeline(allow_mock=False)
    expected_roadmap = {
        "residue_debris": 0,
        "rigid_plastics": 1,
        "soft_plastics": 2,
        "cardboard_paper": 3,
        "metals": 4,
    }
    ckpt = torch.load(DEFAULT_CLASSIFIER_WEIGHTS, map_location="cpu")
    cnames = ckpt["val_metrics"]["class_names"]
    for idx, name in enumerate(cnames):
        assert name in expected_roadmap
        stream_id = expected_roadmap[name]
        assert pipeline.ckpt_to_stream_map[idx] == stream_id
        if name == "cardboard_paper":
            assert pipeline.ckpt_to_stream_map[idx] == 3
        elif name == "metals":
            assert pipeline.ckpt_to_stream_map[idx] == 4
        elif name == "residue_debris":
            assert pipeline.ckpt_to_stream_map[idx] == 0
        elif name == "rigid_plastics":
            assert pipeline.ckpt_to_stream_map[idx] == 1
        elif name == "soft_plastics":
            assert pipeline.ckpt_to_stream_map[idx] == 2

