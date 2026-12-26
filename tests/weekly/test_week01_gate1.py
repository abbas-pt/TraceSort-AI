"""Gate 1 acceptance tests (D01-D05), Reza workstream.

Every test reads a real deliverable from disk. No inline DDL, no inline schema.
A skip is not a pass.
"""

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

import jsonschema
import pytest

from backend.routers.classes import OperationalStream, route_classification
from tools.audit.leakage_check import find_image_files
from tools.simulator.mock_simulator import MockSimulator

PROJECT_ROOT = Path(__file__).resolve().parents[2]
MIGRATION_PATH = PROJECT_ROOT / "backend" / "migrations" / "003_detections.sql"
SCHEMA_PATH = PROJECT_ROOT / "contracts" / "pick_and_place_v3_1.schema.json"
EXAMPLE_PATH = PROJECT_ROOT / "contracts" / "examples" / "pick_101.json"

EXPECTED_COLUMNS: dict[str, set[str]] = {
    "detections": {
        "detection_id",
        "frame_id",
        "timestamp_ms",
        "raw_class_name",
        "operational_class",
        "confidence",
        "bbox_x",
        "bbox_y",
        "bbox_w",
        "bbox_h",
        "bbox_theta_rad",
        "estimated_height_mm",
        "grasp_score",
        "created_at",
    },
    "tracks": {
        "track_id",
        "operational_class",
        "first_seen_ms",
        "last_seen_ms",
        "conveyor_x_mm",
        "conveyor_y_mm",
        "velocity_mm_s",
        "orientation_rad",
        "status",
    },
    "sort_events": {
        "event_id",
        "command_id",
        "track_id",
        "target_bin",
        "trigger_timestamp_ms",
        "ttg_ms",
        "execution_latency_ms",
        "status",
        "failure_reason",
        "simulation_mode",
        "created_at",
    },
    "bin_status": {
        "bin_id",
        "operational_stream",
        "item_count",
        "max_capacity",
        "last_evacuated_ms",
        "evacuation_status",
    },
}


def _load_schema() -> dict[str, Any]:
    """Read the contract schema from disk, never from an inline fixture."""
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def _valid_command() -> dict[str, Any]:
    """Return a mutable copy of the authoritative Section 11.2 example."""
    return json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))


@pytest.mark.gate
def test_D02_migration_applies_with_all_columns() -> None:
    """Appendix A: four tables with the exact column sets, applied to :memory:."""
    sql = MIGRATION_PATH.read_text(encoding="utf-8")
    assert sql.strip(), "003_detections.sql must not be empty"
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.executescript(sql)
        for table, columns in EXPECTED_COLUMNS.items():
            actual = {
                row[1] for row in connection.execute(f"PRAGMA table_info({table})")
            }
            assert columns <= actual, f"{table}: missing {sorted(columns - actual)}"


@pytest.mark.gate
@pytest.mark.parametrize(
    ("label", "confidence", "stream", "target_bin"),
    [
        ("plastic_bottle", 0.92, OperationalStream.RIGID_PLASTICS, 1),
        ("plastic_bag", 0.90, OperationalStream.SOFT_PLASTICS, 2),
        ("cardboard", 0.90, OperationalStream.CARDBOARD_PAPER, 3),
        ("drink_can", 0.90, OperationalStream.METALS, 4),
        ("plastic_bottle", 0.54, OperationalStream.RESIDUE, 0),
        ("unrecognised_label", 0.90, OperationalStream.RESIDUE, 0),
    ],
)
def test_D03_taxonomy_routing(
    label: str, confidence: float, stream: OperationalStream, target_bin: int
) -> None:
    """Section 6.2: rigid/soft split, and tau < 0.55 or unknown label -> bypass."""
    result = route_classification("det-001", label, confidence)
    assert result.operational_class is stream
    assert result.target_bin == target_bin


@pytest.mark.gate
def test_D04_example_is_verbatim_section_11_2_and_validates() -> None:
    """The example must carry the authoritative values, not invented ones."""
    example = _valid_command()
    assert example["command_id"] == "cmd_pick_101"
    assert example["track_id"] == 42
    assert example["grasp_normal"]["nz"] == pytest.approx(0.999)
    jsonschema.Draft202012Validator(_load_schema()).validate(example)


@pytest.mark.gate
@pytest.mark.parametrize(
    ("field", "value"),
    [("target_bin", 5), ("grasp_score", 1.5), ("schema_version", "3.0")],
)
def test_D04_schema_rejects_invalid_values(field: str, value: Any) -> None:
    """Appendix B constraints must actually reject out-of-range payloads."""
    command = _valid_command()
    command[field] = value
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.Draft202012Validator(_load_schema()).validate(command)


@pytest.mark.gate
def test_D04_schema_rejects_missing_required_field() -> None:
    command = _valid_command()
    del command["grasp_score"]
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.Draft202012Validator(_load_schema()).validate(command)


@pytest.mark.gate
def test_D03_residue_cannot_become_a_pick_command() -> None:
    """target_bin 0 means bypass; Appendix B allows only 1-4, so no command exists."""
    routed = route_classification("det-002", "plastic_bottle", 0.40)
    assert routed.target_bin == 0
    command = _valid_command()
    command["target_bin"] = routed.target_bin
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.Draft202012Validator(_load_schema()).validate(command)


@pytest.mark.gate
def test_D05_mock_simulator_round_trip() -> None:
    """Real round trip: send a v3.1 command, assert a valid execution receipt."""
    command = _valid_command()
    receipt = MockSimulator().process_command(command)
    assert receipt["status"] == "EXECUTED"
    assert receipt["command_id"] == command["command_id"]
    assert receipt["simulation_mode"] is True


@pytest.mark.gate
def test_D05_mock_simulator_rejects_invalid_command() -> None:
    command = _valid_command()
    command["target_bin"] = 5
    receipt = MockSimulator().process_command(command)
    assert receipt["status"] == "REJECTED"


@pytest.mark.gate
def test_D01_image_scan_counts_each_file_once(tmp_path: Path) -> None:
    """Windows paths are case-insensitive; a double rglob would report 2 files."""
    (tmp_path / "frame_001.JPG").write_bytes(b"\xff\xd8\xff")
    assert len(find_image_files(tmp_path)) == 1
