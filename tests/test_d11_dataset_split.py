"""Focused D11 dual-hash, stratification, leakage, and missing-file tests."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
from PIL import Image

from simulation.dataset_split import (
    CATEGORY_TO_TARGET,
    SPLIT_NAMES,
    TARGET_CLASSES,
    ImageRecord,
    deduplicate,
    hamming_distance,
    leakage_audit,
    read_records,
    scene_disjoint_split,
    scene_group_key_from_path,
    split_capacities,
    stratified_split,
    write_split_manifest_json,
)


def _write_ramp(path: Path, offset: int, step: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    row = offset + step * np.arange(9, dtype=np.uint8)
    pixels = np.tile(row, (8, 1))
    Image.fromarray(pixels).save(path)


def _coded_dhash(index: int, flip_bits: int = 0) -> str:
    """Deterministic 64-bit dHash whose distinct bases are at least 10 bits apart."""
    value = 0
    for bit in range(6):
        if index & (1 << bit):
            value |= 0x3FF << (10 * bit)
    return f"{value ^ flip_bits:016x}"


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


def test_hamming_distance_measures_dhash_bit_differences() -> None:
    assert hamming_distance("0000000000000000", "0000000000000000") == 0
    assert hamming_distance("0000000000000000", "000000000000000f") == 4
    assert hamming_distance("ff", "00") == 8
    assert hamming_distance(_coded_dhash(3), _coded_dhash(3, 0b11)) == 2


def test_scene_group_key_groups_video_frames_by_sequence_prefix() -> None:
    assert scene_group_key_from_path("video_1/frame_000001.jpg") == "video_1"
    assert scene_group_key_from_path("video_1/frame_000002.jpg") == "video_1"
    assert scene_group_key_from_path("video_2/frame_000001.jpg") == "video_2"
    assert scene_group_key_from_path("video_1\\frame_000001.jpg") == "video_1"
    assert (
        scene_group_key_from_path("zerowaste/video_3/frame_7.jpg", prefix_parts=2)
        == "zerowaste/video_3"
    )
    assert scene_group_key_from_path("solo.jpg") == "solo.jpg"


def test_scene_grouping_keeps_video_frames_in_a_single_split() -> None:
    scenes = [f"video_{index}" for index in range(8)]
    records = [
        ImageRecord(
            image_id=scene_index * 10 + frame,
            file_name=f"{scene}/frame_{frame:03d}.jpg",
            sha256=hashlib.sha256(f"{scene}-{frame}".encode()).hexdigest(),
            dhash=_coded_dhash(scene_index, frame),
            class_names=("Can" if scene_index % 2 == 0 else "Paper",),
        )
        for scene_index, scene in enumerate(scenes)
        for frame in range(5)
    ]

    groups = deduplicate(
        records, scene_group_key=lambda record: scene_group_key_from_path(record.file_name)
    )

    assert len(groups) == 8
    assert all(len(group.members) == 5 for group in groups)
    assert all("scene_group" in group.dedup_methods for group in groups)

    splits = stratified_split(groups, seed=7)
    for scene in scenes:
        holders = [
            split
            for split in SPLIT_NAMES
            if any(
                member.file_name.startswith(f"{scene}/")
                for group in splits[split]
                for member in group.members
            )
        ]
        assert len(holders) == 1, f"{scene} leaked across splits: {holders}"


def test_hamming_clustering_keeps_near_duplicate_frames_in_one_split() -> None:
    records = [
        ImageRecord(
            image_id=index * 2 + pair_index,
            file_name=f"video_{index // 5}/frame_{index:03d}_{pair_index}.jpg",
            sha256=hashlib.sha256(f"sha-{index}-{pair_index}".encode()).hexdigest(),
            dhash=_coded_dhash(index, 0b11 if pair_index else 0b00),
            class_names=("Can" if index % 2 == 0 else "Paper",),
        )
        for index in range(20)
        for pair_index in range(2)
    ]

    # Default threshold 0 keeps the original dual-hash behaviour: near duplicates stay apart.
    assert len(deduplicate(records)) == 40

    groups = deduplicate(records, hamming_threshold=6)
    assert len(groups) == 20
    assert all(len(group.members) == 2 for group in groups)
    assert all("dhash_hamming" in group.dedup_methods for group in groups)

    splits = scene_disjoint_split(records, seed=3, hamming_threshold=6)
    audit = leakage_audit(splits, hamming_threshold=6)

    assert audit["dhash_hamming_overlap_count"] == 0
    assert audit["zero_cross_split_leakage"] is True
    owners = {
        member.image_id: split
        for split in SPLIT_NAMES
        for group in splits[split]
        for member in group.members
    }
    assert len(owners) == 40
    for index in range(20):
        assert owners[index * 2] == owners[index * 2 + 1]
    assert {split: len(groups) for split, groups in splits.items()} == {
        "train": 14,
        "val": 3,
        "test": 3,
    }


def test_split_manifest_json_exports_hashes_histogram_and_audit(tmp_path: Path) -> None:
    records = [
        ImageRecord(
            image_id=index,
            file_name=f"video_{index // 10}/frame_{index:03d}.jpg",
            sha256=hashlib.sha256(f"record-{index}".encode()).hexdigest(),
            dhash=_coded_dhash(index // 2),
            class_names=("Can" if index % 2 == 0 else "Paper",),
        )
        for index in range(40)
    ]
    splits = scene_disjoint_split(
        records,
        seed=11,
        hamming_threshold=6,
        scene_group_key=lambda record: scene_group_key_from_path(record.file_name),
    )
    manifest_path = tmp_path / "split_manifest.json"

    manifest = write_split_manifest_json(
        splits,
        manifest_path,
        seed=11,
        hamming_threshold=6,
        scene_grouping=True,
        extra={"sources": ["taco", "zerowaste"]},
    )

    loaded = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert loaded == manifest
    assert loaded["schema_version"] == "1.0"
    assert loaded["seed"] == 11
    assert loaded["hamming_threshold"] == 6
    assert loaded["scene_grouping"] is True
    assert loaded["split_counts"] == {"train": 3, "val": 1, "test": 0}
    assert loaded["image_counts"] == {"train": 30, "val": 10, "test": 0}
    assert loaded["class_histogram"]["train"] == {"Can": 3, "Paper": 3}
    assert loaded["class_totals"] == {"Can": 4, "Paper": 4}
    assert loaded["sha256_summary"]["train"]["count"] == 30
    assert loaded["sha256_summary"]["train"]["unique"] == 30
    assert len(loaded["sha256_summary"]["train"]["digest"]) == 64
    assert loaded["dhash_summary"]["train"]["unique"] == 15
    assert loaded["dhash_summary"]["val"]["unique"] == 5
    assert len(loaded["dhash_summary"]["val"]["digest"]) == 64
    assert loaded["leakage_audit"]["sha256_overlap_count"] == 0
    assert loaded["leakage_audit"]["dhash_overlap_count"] == 0
    assert loaded["leakage_audit"]["dhash_hamming_overlap_count"] == 0
    assert loaded["leakage_audit"]["zero_cross_split_leakage"] is True
    assert loaded["extra"] == {"sources": ["taco", "zerowaste"]}

