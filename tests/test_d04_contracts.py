import json

import pytest

from simulation.contracts import (
    GraspNormal,
    PickAndPlaceCommand,
    Point3,
    validate_empty_bin,
)
from simulation.integration import route_detection, run_synthetic_pipeline
from simulation.taxonomy import OperationalStream, STREAM_NAMES


def _pick_command(**overrides: object) -> PickAndPlaceCommand:
    values: dict[str, object] = {
        "command_id": "pick-001",
        "track_id": 7,
        "target_bin": 1,
        "operational_stream": "Rigid Plastic",
        "grasp_position_mm": Point3(420.5, 180.2, 45.0),
        "grasp_normal": GraspNormal(0.02, -0.04, 0.999),
        "obb_theta_rad": 0.42,
        "grasp_score": 0.91,
        "contact_coverage": 0.88,
        "surface_flatness": 0.94,
        "edge_distance_mm": 18.5,
        "depth_confidence": 0.96,
        "trigger_timestamp_ms": 1733050000250,
        "ttg_ms": 380.0,
        "confidence": 0.91,
    }
    values.update(overrides)
    return PickAndPlaceCommand(**values)  # type: ignore[arg-type]


def test_pick_and_empty_bin_contracts_validate_v31_payloads() -> None:
    payload = _pick_command().to_payload()
    assert payload["schema_version"] == "3.1"
    assert payload["action"] == "PICK_AND_PLACE"
    assert payload["target_bin"] in (1, 2, 3, 4)
    assert {
        "schema_version",
        "command_id",
        "track_id",
        "target_bin",
        "grasp_position_mm",
        "grasp_normal",
        "grasp_score",
        "trigger_timestamp_ms",
        "ttg_ms",
    } <= set(payload)

    validate_empty_bin(
        {
            "schema_version": "3.1",
            "command_id": "empty-001",
            "action": "EMPTY_BIN",
            "target_bin": 4,
            "capacity_count": 25,
            "trigger_timestamp_ms": 1733050000250,
        }
    )


@pytest.mark.parametrize("target_bin", [0, 5, -1])
def test_pick_contract_rejects_bins_outside_the_four_physical_bins(
    target_bin: int,
) -> None:
    with pytest.raises(ValueError, match="target_bin"):
        _pick_command(target_bin=target_bin).to_payload()


def test_contracts_reject_invalid_scores_and_empty_bin_payloads() -> None:
    with pytest.raises(ValueError, match="grasp_score"):
        _pick_command(grasp_score=1.1).to_payload()
    with pytest.raises(ValueError, match="unsupported empty-bin"):
        validate_empty_bin({"schema_version": "3.0", "action": "EMPTY_BIN"})
    with pytest.raises(ValueError, match="missing empty-bin fields"):
        validate_empty_bin(
            {"schema_version": "3.1", "action": "EMPTY_BIN", "target_bin": 1}
        )
    with pytest.raises(ValueError, match="capacity_count"):
        validate_empty_bin(
            {
                "schema_version": "3.1",
                "command_id": "empty-invalid",
                "action": "EMPTY_BIN",
                "target_bin": 1,
                "capacity_count": -1,
                "trigger_timestamp_ms": 1733050000250,
            }
        )


def test_d05_local_mock_pipeline_routes_and_persists_without_error(tmp_path) -> None:
    artifact_path = tmp_path / "synthetic_pipeline.json"
    payload = run_synthetic_pipeline(artifact_path)

    assert payload["target_bin"] == 1
    assert payload["operational_stream"] == STREAM_NAMES[OperationalStream.RIGID_PLASTICS]
    assert artifact_path.is_file()
    artifact = json.loads(artifact_path.read_text(encoding="utf-8"))
    assert artifact["schema_version"] == "3.1"
    assert len(artifact["sort_events"]) == 1
    event = artifact["sort_events"][0]
    assert event["command_id"] == payload["command_id"]
    assert event["target_bin"] == payload["target_bin"]
    assert event["command"] == payload
    assert artifact["detections"][0]["operational_class"] == STREAM_NAMES[
        OperationalStream.RIGID_PLASTICS
    ]
    assert artifact["bin_status"] == [{"bin_id": 1, "item_count": 0}]


def test_pipeline_router_bypasses_low_confidence_and_residue() -> None:
    assert route_detection("Bottle", 0.54) is None
    assert route_detection("Broken glass", 0.99) is None
