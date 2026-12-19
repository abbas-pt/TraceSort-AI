"""D05 Gate 1 mock pipeline unit tests (Task D05)."""

from __future__ import annotations

import json
from pathlib import Path
import pytest

from simulation.integration import run_synthetic_pipeline, route_detection
from simulation.taxonomy import OperationalStream, STREAM_NAMES


def test_d05_synthetic_pipeline_mock_persistence(tmp_path: Path) -> None:
    """Verify D05 Gate 1 mock pipeline routes a synthetic bottle and persists valid v3.1 payload."""
    output_path = tmp_path / "d05_synthetic_pipeline.json"
    payload = run_synthetic_pipeline(output_path)

    assert payload is not None
    assert payload["target_bin"] == 1
    assert payload["operational_stream"] == STREAM_NAMES[OperationalStream.RIGID_PLASTICS]
    assert output_path.is_file()

    artifact = json.loads(output_path.read_text(encoding="utf-8"))
    assert artifact["schema_version"] == "3.1"
    assert len(artifact["sort_events"]) == 1
    event = artifact["sort_events"][0]
    assert event["command_id"] == payload["command_id"]
    assert event["target_bin"] == payload["target_bin"]
    assert event["command"] == payload


def test_d05_route_detection_edge_cases() -> None:
    """Verify routing logic for synthetic validation and low confidence bypasses."""
    route = route_detection("Bottle", 0.91)
    assert route is not None
    stream, target_bin = route
    assert stream == OperationalStream.RIGID_PLASTICS
    assert target_bin == 1

    assert route_detection("Bottle", 0.40) is None
    assert route_detection("Hazard", 0.99) is None
