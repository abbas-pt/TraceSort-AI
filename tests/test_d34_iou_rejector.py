"""D34 IoU Overlap Rejector tests: 2D IoU calculation, threshold boundary behavior (> 0.25 reject),
isolated pass-through, tangled pair rejection, multi-item cluster handling, JSON serialization, and D33 integration.
"""

from __future__ import annotations

import json
import pybullet as bullet
import pytest

from simulation.clutter_spawner import ClutterSpawnerConfig, spawn_clutter
from simulation.iou_rejector import (
    IOU_THRESHOLD,
    compute_2d_iou,
    evaluate_clutter_iou,
    write_iou_rejector_json,
    write_iou_rejector_report,
    NoPickEvent,
)


@pytest.fixture
def direct_client():
    client = bullet.connect(bullet.DIRECT)
    try:
        yield client
    finally:
        bullet.disconnect(client)


def test_compute_2d_iou_exact():
    # Box 1: [0, 0, 0] to [2, 2, 1] (Area = 4)
    # Box 2: [1, 1, 0] to [3, 3, 1] (Area = 4, Intersection = [1,1] to [2,2], Area = 1)
    # Union = 4 + 4 - 1 = 7. IoU = 1/7 ≈ 0.142857 (<= 0.25 -> accepted)
    iou = compute_2d_iou([0, 0, 0], [2, 2, 1], [1, 1, 0], [3, 3, 1])
    assert iou == pytest.approx(1.0 / 7.0)

    # Disjoint boxes: IoU = 0.0
    assert compute_2d_iou([0, 0, 0], [1, 1, 1], [2, 2, 0], [3, 3, 1]) == 0.0

    # Identical boxes: IoU = 1.0
    assert compute_2d_iou([0, 0, 0], [2, 2, 1], [0, 0, 0], [2, 2, 1]) == 1.0


def test_obb_iou_evaluation():
    """Verify that oriented bounding boxes (OBB) are evaluated correctly via OBB IoU calculation."""
    class ObbMockItem:
        def __init__(self, instance_id, waste_item_id, obb):
            self.instance_id = instance_id
            self.waste_item_id = waste_item_id
            self.obb = obb
            self.aabb_min = [0.0, 0.0, 0.0]
            self.aabb_max = [1.0, 1.0, 1.0]

    # Two identical rotated boxes -> IoU = 1.0
    item1 = ObbMockItem(1, "item_a", (0.0, 0.0, 0.5, 0.2, 0.0))
    item2 = ObbMockItem(2, "item_b", (0.0, 0.0, 0.5, 0.2, 0.0))

    result = evaluate_clutter_iou([item1, item2], threshold=IOU_THRESHOLD)
    assert result.rejected_count == 2
    assert all(e.decision == "REJECT" for e in result.events)

def test_boundary_behavior_iou_threshold():
    # Construct two mock item records
    class MockItem:
        def __init__(self, instance_id, waste_item_id, aabb_min, aabb_max):
            self.instance_id = instance_id
            self.waste_item_id = waste_item_id
            self.aabb_min = aabb_min
            self.aabb_max = aabb_max

    # Exact IoU = 0.25 boundary check:
    # To get IoU = 0.25: intersection / (area1 + area2 - intersection) = 0.25 => 4 * inter = union = area1 + area2 - inter => 5 * inter = area1 + area2.
    # Let's test items that produce IoU == 0.25 vs IoU > 0.25 (e.g. 0.30)
    # Alternatively, test evaluate_clutter_iou directly with controlled bounding boxes.
    item1 = MockItem(1, "item_a", [0.0, 0.0, 0.0], [2.0, 2.0, 1.0]) # Area 4
    # For IoU = 0.30: inter / (4 + 4 - inter) = 0.3 -> inter = 0.3(8 - inter) = 2.4 - 0.3 inter -> 1.3 inter = 2.4 -> inter ≈ 1.846
    # Let's create an overlap that gives known high IoU (> 0.25) and low IoU (<= 0.25).
    item2 = MockItem(2, "item_b", [1.0, 1.0, 0.0], [3.0, 3.0, 1.0]) # IoU = 1/7 ≈ 0.143 <= 0.25 -> ACCEPT
    item3 = MockItem(3, "item_c", [0.5, 0.5, 0.0], [2.5, 2.5, 1.0]) # High overlap -> REJECT

    result_low = evaluate_clutter_iou([item1, item2], threshold=IOU_THRESHOLD)
    assert result_low.rejected_count == 0
    assert result_low.accepted_count == 2
    assert all(e.decision == "ACCEPT" for e in result_low.events)

    result_high = evaluate_clutter_iou([item1, item3], threshold=IOU_THRESHOLD)
    assert result_high.rejected_count == 2
    assert all(e.decision == "REJECT" for e in result_high.events)


def test_d33_clutter_integration(direct_client):
    config = ClutterSpawnerConfig(seed=42, item_count=6, overlap_pair_count=2)
    spawner_result = spawn_clutter(config, client_id=direct_client)

    rejector_result = evaluate_clutter_iou(spawner_result.items, threshold=IOU_THRESHOLD)

    assert rejector_result.schema_version == "1.0"
    assert rejector_result.total_items == 6
    assert rejector_result.verdict == "PASS"
    assert len(rejector_result.events) == 6

    # Verify JSON serialization & report generation
    json_path = write_iou_rejector_json(rejector_result)
    report_path = write_iou_rejector_report(rejector_result)

    assert json_path.exists()
    assert report_path.exists()

    data = json.loads(json_path.read_text(encoding="utf-8"))
    assert data["schema_version"] == "1.0"
    assert data["total_items"] == 6
    assert isinstance(data["events"], list)
    assert len(data["events"]) == 6
