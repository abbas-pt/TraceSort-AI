"""Focused D11 dual-hash, stratification, leakage, and missing-file tests."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
from PIL import Image

from simulation.dataset_split import (
    CATEGORY_TO_TARGET,
    TARGET_CLASSES,
    ImageRecord,
    deduplicate,
    leakage_audit,
    read_records,
    split_capacities,
    stratified_split,
)


def _write_ramp(path: Path, offset: int, step: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    row = offset + step * np.arange(9, dtype=np.uint8)
    pixels = np.tile(row, (8, 1))
    Image.fromarray(pixels).save(path)


def _coco_fixture(root: Path, rows: list[tuple[int, str, int]]) -> Path:
    categories = [
        {"id": 0, "name": "Plastic film"},
        {"id": 1, "name": "Paper straw"},
        {"id": 2, "name": "Broken glass"},
    ]
    images = []
    annotations = []
    for image_id, file_name, category_id in rows:
        image_path = root / file_name
        image_path.parent.mkdir(parents=True, exist_ok=True)
        images.append({"id": image_id, "file_name": file_name})
        annotations.append(
            {"id": image_id, "image_id": image_id, "category_id": category_id}
        )
    annotation_path = root / "annotations.json"
    annotation_path.write_text(
        json.dumps({"images": images, "annotations": annotations, "categories": categories}),
        encoding="utf-8",
    )
    return annotation_path


def test_taco_mapping_has_60_source_categories_and_18_targets() -> None:
    assert len(CATEGORY_TO_TARGET) == 60
    assert len(TARGET_CLASSES) == 18
    assert CATEGORY_TO_TARGET["Broken glass"] == "Broken glass"


def test_sha256_and_dhash_duplicates_are_unioned_before_split(tmp_path: Path) -> None:
    root = tmp_path / "taco"
    exact = root / "batch_1" / "a.png"
    perceptual = root / "batch_2" / "b.png"
    exact_copy = root / "batch_2" / "c.png"
    _write_ramp(exact, 40, 10)
    _write_ramp(perceptual, 80, 15)
    exact_copy.write_bytes(exact.read_bytes())
    annotations = _coco_fixture(
        root,
        [
            (1, "batch_1/a.png", 0),
            (2, "batch_2/b.png", 1),
            (3, "batch_2/c.png", 2),
        ],
    )

    records, missing, _cache, _categories = read_records(annotations, root)
    groups = deduplicate(records)

    assert not missing
    assert len(groups) == 1
    assert len(groups[0].members) == 3
    assert set(groups[0].dedup_methods) == {"sha256", "dhash"}
    assert set(groups[0].class_names) == {"Plastic film", "Straw", "Broken glass"}


def test_split_has_exact_ratios_and_stratifies_class_presence() -> None:
    records = [
        ImageRecord(
            image_id=index,
            file_name=f"batch_1/{index}.jpg",
            sha256=hashlib.sha256(str(index).encode()).hexdigest(),
            dhash=f"{index:016x}",
            class_names=("Can" if index % 2 == 0 else "Paper",),
        )
        for index in range(40)
    ]
    splits = stratified_split(deduplicate(records), seed=11)

    assert {name: len(rows) for name, rows in splits.items()} == {
        "train": 28,
        "val": 6,
        "test": 6,
    }
    for split in splits.values():
        assert {name for row in split for name in row.class_names} == {"Can", "Paper"}
    for class_name in ("Can", "Paper"):
        counts = {
            split: sum(class_name in row.class_names for row in rows)
            for split, rows in splits.items()
        }
        assert counts["train"] == 14
        assert abs(counts["val"] - counts["test"]) <= 1


def test_hash_leakage_report_is_zero_after_dual_hash_deduplication() -> None:
    records = [
        ImageRecord(index, f"batch_1/{index}.jpg", f"sha-{index // 2}", f"dh-{index // 3}", ("Can",))
        for index in range(30)
    ]
    splits = stratified_split(deduplicate(records), seed=4)
    audit = leakage_audit(splits)

    assert audit["sha256_overlap_count"] == 0
    assert audit["dhash_overlap_count"] == 0
    assert audit["zero_cross_split_leakage"] is True


def test_missing_images_are_reported_and_excluded(tmp_path: Path) -> None:
    root = tmp_path / "taco"
    valid = root / "batch_1" / "present.png"
    _write_ramp(valid, 40, 10)
    annotations = _coco_fixture(
        root,
        [(1, "batch_1/present.png", 0), (2, "batch_1/missing.png", 1)],
    )

    records, missing, cache, _categories = read_records(annotations, root)

    assert len(records) == 1
    assert len(cache) == 1
    assert missing == ["batch_1/missing.png"]
