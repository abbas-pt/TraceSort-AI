"""D12 polygon conversion, bounds, stream mapping, fallback, and YAML tests."""

from __future__ import annotations

import pytest

from simulation.obb_converter import (
    OBB_STREAM_NAMES,
    TACO_CATEGORY_TO_STREAM,
    ZEROWASTE_CLASS_ID_TO_STREAM,
    ZEROWASTE_CLASS_NAMES,
    ZEROWASTE_CLASS_TO_STREAM,
    annotation_to_obb_line,
    map_category_to_stream,
    map_zerowaste_class,
    write_data_yaml,
)
from simulation.taxonomy import OperationalStream


def test_polygon_is_converted_to_normalized_four_corner_obb() -> None:
    annotation = {
        "segmentation": [[20, 30, 80, 20, 90, 70, 30, 80]],
        "bbox": [20, 20, 70, 60],
    }

    line, source = annotation_to_obb_line(
        annotation, "Clear plastic bottle", image_width=100, image_height=100
    )

    assert source == "polygon"
    assert line is not None
    values = [float(value) for value in line.split()]
    assert int(values[0]) == int(OperationalStream.RIGID_PLASTICS)
    assert len(values) == 9
    assert all(0.0 <= value <= 1.0 for value in values[1:])


def test_polygon_corners_are_normalized_and_clamped_to_unit_interval() -> None:
    annotation = {"segmentation": [[-10, 5, 120, 10, 110, 110, -5, 100]]}

    line, source = annotation_to_obb_line(
        annotation, "Normal paper", image_width=100, image_height=100
    )

    assert source == "polygon"
    assert line is not None
    coords = [float(value) for value in line.split()[1:]]
    assert min(coords) == 0.0
    assert max(coords) == 1.0
    assert all(0.0 <= value <= 1.0 for value in coords)


def test_all_60_taco_categories_map_to_five_streams_and_broken_glass_is_residue() -> None:
    assert len(TACO_CATEGORY_TO_STREAM) == 60
    assert {int(stream) for stream in TACO_CATEGORY_TO_STREAM.values()} == set(range(5))
    assert map_category_to_stream("Broken glass") == OperationalStream.RESIDUE
    assert int(map_category_to_stream("Broken glass")) == 0


def test_degenerate_polygon_uses_bbox_fallback() -> None:
    annotation = {
        "segmentation": [[10, 10, 20, 20]],
        "bbox": [10, 20, 30, 40],
    }

    line, source = annotation_to_obb_line(
        annotation, "Food Can", image_width=100, image_height=200
    )

    assert source == "bbox_fallback"
    assert line is not None
    assert int(line.split()[0]) == int(OperationalStream.METALS)
    assert len(line.split()) == 9
    assert all(0 <= float(value) <= 1 for value in line.split()[1:])


def test_data_yaml_has_the_five_named_streams_and_split_paths(tmp_path) -> None:
    yaml_path = write_data_yaml(tmp_path)
    content = yaml_path.read_text(encoding="utf-8")

    assert "train: images/train" in content
    assert "val: images/val" in content
    assert "test: images/test" in content
    assert "nc: 5" in content
    for stream_id, name in OBB_STREAM_NAMES.items():
        assert f"  {stream_id}: {name}" in content


def test_zerowaste_classes_map_onto_the_existing_five_operational_streams() -> None:
    assert len(ZEROWASTE_CLASS_TO_STREAM) == 7
    assert set(ZEROWASTE_CLASS_TO_STREAM) == set(ZEROWASTE_CLASS_NAMES)
    assert {int(stream) for stream in ZEROWASTE_CLASS_TO_STREAM.values()} <= set(range(5))
    assert set(ZEROWASTE_CLASS_ID_TO_STREAM) == set(range(1, len(ZEROWASTE_CLASS_NAMES) + 1))

    assert map_zerowaste_class("rigid_plastic") == int(OperationalStream.RIGID_PLASTICS)
    assert map_zerowaste_class("Rigid Plastic") == 1
    assert map_zerowaste_class("Soft Plastic") == 2
    assert map_zerowaste_class("Paper/Cardboard") == 3
    assert map_zerowaste_class("paper_cardboard") == 3
    assert map_zerowaste_class("metal") == 4
    assert map_zerowaste_class("METALS") == 4
    assert map_zerowaste_class("glass") == int(OperationalStream.RESIDUE)
    assert map_zerowaste_class("Organic") == 0
    assert map_zerowaste_class("other") == 0


def test_zerowaste_ids_and_aliases_resolve_to_the_same_streams() -> None:
    assert map_zerowaste_class(1) == map_zerowaste_class("rigid_plastic") == 1
    assert map_zerowaste_class(2) == map_zerowaste_class("soft_plastic") == 2
    assert map_zerowaste_class(3) == map_zerowaste_class("paper_cardboard") == 3
    assert map_zerowaste_class(4) == map_zerowaste_class("metal") == 4
    assert map_zerowaste_class(5) == map_zerowaste_class("glass") == 0
    assert map_zerowaste_class(6) == map_zerowaste_class("organic") == 0
    assert map_zerowaste_class(7) == map_zerowaste_class("other") == 0
    assert map_zerowaste_class("food_waste") == 0
    assert map_zerowaste_class("paper") == 3


def test_zerowaste_unknown_class_or_id_fails_loudly() -> None:
    with pytest.raises(ValueError, match="unknown ZeroWaste class"):
        map_zerowaste_class("mystery sludge")
    with pytest.raises(ValueError, match="unknown ZeroWaste class"):
        map_zerowaste_class("")
    with pytest.raises(ValueError, match="unknown ZeroWaste class id"):
        map_zerowaste_class(0)
    with pytest.raises(ValueError, match="unknown ZeroWaste class id"):
        map_zerowaste_class(99)
    with pytest.raises(TypeError, match="ZeroWaste class must be a class name or category id"):
        map_zerowaste_class(None)  # type: ignore[arg-type]

