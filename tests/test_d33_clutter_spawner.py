"""D33 clutter and tangle spawner tests: determinism, bounds, overlap pairs, JSON serialization and PyBullet load."""

from __future__ import annotations

import json
import pathlib
import pybullet as bullet
import pytest

from simulation.clutter_spawner import (
    ClutterSpawnerConfig,
    spawn_clutter,
    write_clutter_spawner_json,
    write_clutter_spawner_report,
)


@pytest.fixture
def direct_client():
    client = bullet.connect(bullet.DIRECT)
    try:
        yield client
    finally:
        bullet.disconnect(client)


def test_deterministic_seeded_spawning():
    config1 = ClutterSpawnerConfig(seed=123, item_count=5, overlap_pair_count=1)
    config2 = ClutterSpawnerConfig(seed=123, item_count=5, overlap_pair_count=1)

    result1 = spawn_clutter(config1)
    result2 = spawn_clutter(config2)

    assert result1.spawn_sha256 == result2.spawn_sha256
    assert len(result1.items) == len(result2.items)
    for item1, item2 in zip(result1.items, result2.items):
        assert item1.waste_item_id == item2.waste_item_id
        assert item1.position == item2.position
        assert item1.orientation == item2.orientation



def test_isolated_vs_overlapping_pairs(direct_client):
    config = ClutterSpawnerConfig(seed=456, item_count=6, overlap_pair_count=2)
    result = spawn_clutter(config, client_id=direct_client)

    paired_items = [item for item in result.items if item.is_overlapping_pair]
    isolated_items = [item for item in result.items if not item.is_overlapping_pair]

    assert len(paired_items) == 4
    assert len(isolated_items) == 2

    # Check pair group IDs
    group_ids = {item.pair_group_id for item in paired_items}
    assert len(group_ids) == 2


def test_valid_conveyor_bounds(direct_client):
    config = ClutterSpawnerConfig(seed=789, item_count=10, overlap_pair_count=2)
    result = spawn_clutter(config, client_id=direct_client)

    assert result.verdict == "PASS"
    for item in result.items:
        x, y, z = item.position
        assert config.conveyor_x_range[0] <= x <= config.conveyor_x_range[1]
        assert config.conveyor_y_range[0] - 0.05 <= y <= config.conveyor_y_range[1] + 0.05
        assert z > 0.0


def test_json_serialization_and_writers(direct_client, tmp_path):
    config = ClutterSpawnerConfig(seed=999, item_count=4, overlap_pair_count=1)
    result = spawn_clutter(config, client_id=direct_client)

    json_path = tmp_path / "d33_clutter.json"
    report_path = tmp_path / "d33_report.md"

    written_json = write_clutter_spawner_json(result, json_path)
    written_report = write_clutter_spawner_report(result, report_path)

    assert written_json.exists()
    assert written_report.exists()

    data = json.loads(written_json.read_text(encoding="utf-8"))
    assert data["schema_version"] == "1.0"
    assert data["item_count"] == 4
    assert data["spawn_sha256"] == result.spawn_sha256


def test_config_edge_cases():
    with pytest.raises(ValueError):
        ClutterSpawnerConfig(item_count=0)

    with pytest.raises(ValueError):
        ClutterSpawnerConfig(overlap_pair_count=-1)

    with pytest.raises(ValueError):
        ClutterSpawnerConfig(item_count=2, overlap_pair_count=2)
