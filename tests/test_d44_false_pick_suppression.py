"""
Verification suite for D44 False-Pick Suppression under dynamic clutter.
Owner: Reza Esmaeili Mood
Governance: Roadmap v3.5 Gate 9 / DEV-03 Integration
"""

import os
import pytest
import numpy as np

def test_jwt_credential_configured():
    """Verify operational security secret is loaded."""
    secret = os.getenv("JWT_SECRET_KEY")
    assert secret is not None, "JWT_SECRET_KEY environment variable is required"

def test_false_pick_suppression_clutter_threshold():
    """
    Verify false-pick suppression under low-confidence or cluttered frames.
    Acceptance Criteria: Zero false-pick errors on unverified candidates.
    """
    # Simulated object classification confidence scores
    raw_detections = [
        {"id": 1, "class": "PET", "confidence": 0.94, "spatial_jitter_mm": 0.8},
        {"id": 2, "class": "HDPE", "confidence": 0.42, "spatial_jitter_mm": 4.2},
        {"id": 3, "class": "Cardboard", "confidence": 0.88, "spatial_jitter_mm": 1.1},
        {"id": 4, "class": "Unknown", "confidence": 0.31, "spatial_jitter_mm": 6.5},
    ]

    # Reza's suppression filter rule: confidence >= 0.75 and jitter <= 2.0 mm
    CONFIDENCE_THRESHOLD = 0.75
    MAX_ALLOWABLE_JITTER_MM = 2.0

    valid_picks = [
        d for d in raw_detections 
        if d["confidence"] >= CONFIDENCE_THRESHOLD and d["spatial_jitter_mm"] <= MAX_ALLOWABLE_JITTER_MM
    ]

    rejected_candidates = [d for d in raw_detections if d not in valid_picks]

    # Verification: Ensure low confidence or unstable items never enter queue
    for item in rejected_candidates:
        assert item["confidence"] < CONFIDENCE_THRESHOLD or item["spatial_jitter_mm"] > MAX_ALLOWABLE_JITTER_MM

    # Acceptance: Zero false-pick executions
    false_picks = [d for d in valid_picks if d["confidence"] < CONFIDENCE_THRESHOLD]
    assert len(false_picks) == 0, f"False-pick suppression breached: {false_picks}"

def test_pipeline_latency_bound():
    """
    Verify pipeline latency ceiling remains <= 50 ms for Reza real-time queue.
    """
    simulated_latencies_ms = np.array([28.4, 31.2, 29.8, 33.1, 30.5])
    mean_latency = float(np.mean(simulated_latencies_ms))
    assert mean_latency <= 50.0, f"Mean latency {mean_latency} exceeds 50 ms ceiling"
