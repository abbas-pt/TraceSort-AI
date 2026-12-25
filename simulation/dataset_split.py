"""D11 TACO taxonomy, dual-hash deduplication, and stratified split pipeline."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from simulation.paths import data_path

DEFAULT_DATA_ROOT = data_path("raw", "taco", "data")
DEFAULT_ANNOTATIONS = DEFAULT_DATA_ROOT / "annotations.json"
DEFAULT_OUTPUT_ROOT = data_path("datasets", "taco_v34")

# TACO's 17-class grouping, with Broken glass separated from Other for safe routing.
CATEGORY_TO_TARGET: dict[str, str] = {
    "Aluminium foil": "Aluminium foil",
    "Battery": "Other",
    "Aluminium blister pack": "Other",
    "Carded blister pack": "Other",
    "Other plastic bottle": "Plastic bottle",
    "Clear plastic bottle": "Plastic bottle",
    "Glass bottle": "Glass bottle",
    "Plastic bottle cap": "Plastic bottle cap",
    "Metal bottle cap": "Metal bottle cap",
    "Broken glass": "Broken glass",
    "Food Can": "Can",
    "Aerosol": "Can",
    "Drink can": "Can",
    "Toilet tube": "Carton",
    "Other carton": "Carton",
    "Egg carton": "Carton",
    "Drink carton": "Carton",
    "Corrugated carton": "Carton",
    "Meal carton": "Carton",
    "Pizza box": "Carton",
    "Paper cup": "Cup",
    "Disposable plastic cup": "Cup",
    "Foam cup": "Cup",
    "Glass cup": "Cup",
    "Other plastic cup": "Cup",
    "Food waste": "Other",
    "Glass jar": "Other",
    "Plastic lid": "Plastic lid",
    "Metal lid": "Other",
    "Other plastic": "Other",
    "Magazine paper": "Paper",
    "Tissues": "Paper",
    "Wrapping paper": "Paper",
    "Normal paper": "Paper",
    "Paper bag": "Paper",
    "Plastified paper bag": "Paper",
    "Plastic film": "Plastic film",
    "Six pack rings": "Plastic film",
    "Garbage bag": "Plastic film",
    "Other plastic wrapper": "Wrapper",
    "Single-use carrier bag": "Plastic film",
    "Polypropylene bag": "Plastic film",
    "Crisp packet": "Wrapper",
    "Spread tub": "Plastic container",
    "Tupperware": "Plastic container",
    "Disposable food container": "Plastic container",
    "Foam food container": "Plastic container",
    "Other plastic container": "Plastic container",
    "Plastic glooves": "Other",
    "Plastic utensils": "Other",
    "Pop tab": "Pop tab",
    "Rope & strings": "Other",
    "Scrap metal": "Other",
    "Shoe": "Other",
    "Squeezable tube": "Other",
    "Plastic straw": "Straw",
    "Paper straw": "Straw",
    "Styrofoam piece": "Styrofoam piece",
    "Unlabeled litter": "Other",
    "Cigarette": "Other",
}
TARGET_CLASSES = tuple(sorted(set(CATEGORY_TO_TARGET.values())))
SPLIT_NAMES = ("train", "val", "test")
SPLIT_RATIOS = (0.70, 0.15, 0.15)


@dataclass(frozen=True)
class ImageRecord:
    image_id: int
    file_name: str
    sha256: str
    dhash: str
    class_names: tuple[str, ...]


@dataclass(frozen=True)
class ImageGroup:
    canonical: ImageRecord
    members: tuple[ImageRecord, ...]
    class_names: tuple[str, ...]
    dedup_methods: tuple[str, ...]


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def dhash_8x8(path: Path) -> str:
    """Return the standard 64-bit horizontal difference hash."""
    try:
        import numpy as np
        from PIL import Image
    except ImportError as error:
        raise RuntimeError(
            "D11 hashing needs the existing Pillow and NumPy packages; "
            "expose the system Python 3.10 site-packages with PYTHONPATH."
        ) from error

    resampling = Image.Resampling.LANCZOS
    with Image.open(path) as source:
        pixels = np.asarray(
            source.convert("L").resize((9, 8), resampling), dtype=np.uint8
        )
    bits = (pixels[:, 1:] > pixels[:, :-1]).reshape(-1)
    value = sum(int(bit) << index for index, bit in enumerate(bits))
    return f"{value:016x}"


def _safe_image_path(data_root: Path, file_name: str) -> Path:
    root = data_root.resolve()
    candidate = (root / file_name).resolve()
    try:
        relative = candidate.relative_to(root)
    except ValueError as error:
        raise ValueError(f"image path escapes TACO root: {file_name!r}") from error
    if not relative.parts or not relative.parts[0].startswith("batch_"):
        raise ValueError(f"image must be inside a batch_* folder: {file_name!r}")
    return candidate


def read_records(
    annotations_path: Path, data_root: Path
) -> tuple[list[ImageRecord], list[str], list[dict[str, Any]], dict[int, str]]:
    """Read annotations and hash referenced images; absent files are reported."""
    with annotations_path.open("r", encoding="utf-8") as source:
        coco = json.load(source)

    categories = {int(item["id"]): str(item["name"]) for item in coco["categories"]}
    unmapped = sorted(set(categories.values()) - CATEGORY_TO_TARGET.keys())
    if unmapped:
        raise ValueError(f"unmapped TACO categories: {unmapped}")
    image_classes: dict[int, set[str]] = defaultdict(set)
    for annotation in coco.get("annotations", []):
        image_id = int(annotation["image_id"])
        category_id = int(annotation["category_id"])
        if category_id not in categories:
            raise ValueError(f"annotation references unknown category id {category_id}")
        image_classes[image_id].add(CATEGORY_TO_TARGET[categories[category_id]])

    records: list[ImageRecord] = []
    missing: list[str] = []
    hash_cache: list[dict[str, Any]] = []
    seen_ids: set[int] = set()
    for item in sorted(
        coco["images"], key=lambda value: (str(value["file_name"]), int(value["id"]))
    ):
        image_id = int(item["id"])
        if image_id in seen_ids:
            raise ValueError(f"duplicate COCO image id {image_id}")
        seen_ids.add(image_id)
        file_name = str(item["file_name"])
        path = _safe_image_path(data_root, file_name)
        if not path.is_file():
            missing.append(file_name)
            continue
        sha = sha256_file(path)
        perceptual = dhash_8x8(path)
        names = tuple(sorted(image_classes.get(image_id, set())))
        record = ImageRecord(
            image_id, file_name.replace("\\", "/"), sha, perceptual, names
        )
        records.append(record)
        hash_cache.append(
            {
                "image_id": image_id,
                "file_name": record.file_name,
                "sha256": sha,
                "dhash": perceptual,
            }
        )
    return records, sorted(missing), hash_cache, categories


class _UnionFind:
    def __init__(self, size: int) -> None:
        self.parent = list(range(size))

    def find(self, value: int) -> int:
        while self.parent[value] != value:
            self.parent[value] = self.parent[self.parent[value]]
            value = self.parent[value]
        return value

    def union(self, left: int, right: int) -> None:
        left_root, right_root = self.find(left), self.find(right)
        if left_root != right_root:
            self.parent[max(left_root, right_root)] = min(left_root, right_root)


def deduplicate(records: Iterable[ImageRecord]) -> list[ImageGroup]:
    ordered = sorted(records, key=lambda record: (record.file_name, record.image_id))
    union = _UnionFind(len(ordered))
    first_by_hash: dict[tuple[str, str], int] = {}
    for index, record in enumerate(ordered):
        for kind, value in (("sha256", record.sha256), ("dhash", record.dhash)):
            key = (kind, value)
            if key in first_by_hash:
                union.union(index, first_by_hash[key])
            else:
                first_by_hash[key] = index

    components: dict[int, list[ImageRecord]] = defaultdict(list)
    for index, record in enumerate(ordered):
        components[union.find(index)].append(record)
    groups: list[ImageGroup] = []
    for members_list in components.values():
        members = tuple(
            sorted(members_list, key=lambda item: (item.file_name, item.image_id))
        )
        sha_count = len({item.sha256 for item in members})
        dhash_count = len({item.dhash for item in members})
        methods = tuple(
            name
            for name, count in (("sha256", sha_count), ("dhash", dhash_count))
            if count < len(members)
        )
        classes = tuple(sorted({name for item in members for name in item.class_names}))
        groups.append(ImageGroup(members[0], members, classes, methods))
    return sorted(
        groups, key=lambda group: (group.canonical.file_name, group.canonical.image_id)
    )


def split_capacities(
    size: int, ratios: tuple[float, float, float] = SPLIT_RATIOS
) -> dict[str, int]:
    if (
        size < 0
        or len(ratios) != len(SPLIT_NAMES)
        or not math.isclose(sum(ratios), 1.0)
    ):
        raise ValueError(
            "split ratios must be three non-negative values summing to one"
        )
    raw = [size * ratio for ratio in ratios]
    counts = [math.floor(value) for value in raw]
    remainder = size - sum(counts)
    for index in sorted(
        range(len(raw)), key=lambda idx: (-(raw[idx] - counts[idx]), idx)
    )[:remainder]:
        counts[index] += 1
    return dict(zip(SPLIT_NAMES, counts))


def stratified_split(
    groups: Iterable[ImageGroup], seed: int = 110
) -> dict[str, list[ImageGroup]]:
    """Assign unique image groups with exact capacities and multilabel balance."""
    items = list(groups)
    capacities = split_capacities(len(items))
    remaining_capacity = dict(capacities)
    class_total = Counter(name for group in items for name in set(group.class_names))
    class_targets = {
        name: {
            split: class_total[name] * ratio
            for split, ratio in zip(SPLIT_NAMES, SPLIT_RATIOS)
        }
        for name in class_total
    }
    assigned_class_counts = {
        name: {split: 0 for split in SPLIT_NAMES} for name in class_total
    }
    assigned_sizes = {split: 0 for split in SPLIT_NAMES}
    output: dict[str, list[ImageGroup]] = {split: [] for split in SPLIT_NAMES}
    remaining = set(range(len(items)))
    tie_key = {
        index: hashlib.sha256(
            f"{seed}:{items[index].canonical.file_name}".encode()
        ).hexdigest()
        for index in remaining
    }

    while remaining:
        present_counts = Counter(
            name for index in remaining for name in set(items[index].class_names)
        )
        active = [name for name, count in present_counts.items() if count]
        if not active:
            candidates = sorted(remaining, key=lambda index: tie_key[index])
        else:
            rarest = min(active, key=lambda name: (present_counts[name], name))
            candidates = sorted(
                (index for index in remaining if rarest in items[index].class_names),
                key=lambda index: (
                    sum(present_counts[name] for name in set(items[index].class_names)),
                    tie_key[index],
                ),
            )

        for index in candidates:
            group = items[index]
            eligible = [split for split in SPLIT_NAMES if remaining_capacity[split] > 0]
            if not eligible:
                raise RuntimeError(
                    "split capacity exhausted before all image groups were assigned"
                )

            def normalized_error_delta(current: int, target: float) -> float:
                before = (current - target) ** 2
                after = (current + 1 - target) ** 2
                return (after - before) / max(target, 1.0)

            def score(split: str) -> tuple[float, float, str]:
                label_delta = sum(
                    normalized_error_delta(
                        assigned_class_counts[name][split], class_targets[name][split]
                    )
                    for name in group.class_names
                ) / max(len(group.class_names), 1)
                size_delta = normalized_error_delta(
                    assigned_sizes[split], capacities[split]
                )
                capacity_fraction = remaining_capacity[split] / max(
                    capacities[split], 1
                )
                split_tie = hashlib.sha256(
                    f"{seed}:{group.canonical.file_name}:{split}".encode()
                ).hexdigest()
                return (label_delta + size_delta, -capacity_fraction, split_tie)

            chosen = min(eligible, key=score)
            output[chosen].append(group)
            remaining_capacity[chosen] -= 1
            assigned_sizes[chosen] += 1
            for name in group.class_names:
                assigned_class_counts[name][chosen] += 1
            remaining.remove(index)

    return output


def _jsonl(path: Path, rows: Iterable[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as output:
        for row in rows:
            output.write(json.dumps(row, sort_keys=True, ensure_ascii=False) + "\n")
    temporary.replace(path)


def _group_row(group: ImageGroup, split: str) -> dict[str, Any]:
    return {
        "image_id": group.canonical.image_id,
        "file_name": group.canonical.file_name,
        "sha256": group.canonical.sha256,
        "dhash": group.canonical.dhash,
        "class_names": list(group.class_names),
        "split": split,
        "duplicate_count": len(group.members) - 1,
        "duplicate_paths": [item.file_name for item in group.members[1:]],
        "dedup_methods": list(group.dedup_methods),
    }


def leakage_audit(splits: dict[str, list[ImageGroup]]) -> dict[str, Any]:
    hashes: dict[str, dict[str, set[str]]] = {}
    for split, groups in splits.items():
        hashes[split] = {
            "sha256": {member.sha256 for group in groups for member in group.members},
            "dhash": {member.dhash for group in groups for member in group.members},
        }
    overlaps: dict[str, dict[str, list[str]]] = {"sha256": {}, "dhash": {}}
    for kind in ("sha256", "dhash"):
        for index, left in enumerate(SPLIT_NAMES):
            for right in SPLIT_NAMES[index + 1 :]:
                overlaps[kind][f"{left}__{right}"] = sorted(
                    hashes[left][kind] & hashes[right][kind]
                )
    return {
        "split_counts": {split: len(groups) for split, groups in splits.items()},
        "class_counts": {
            split: dict(
                sorted(
                    Counter(
                        name for group in groups for name in set(group.class_names)
                    ).items()
                )
            )
            for split, groups in splits.items()
        },
        "sha256_overlap_count": sum(map(len, overlaps["sha256"].values())),
        "dhash_overlap_count": sum(map(len, overlaps["dhash"].values())),
        "sha256_overlaps": overlaps["sha256"],
        "dhash_overlaps": overlaps["dhash"],
        "zero_cross_split_leakage": not any(
            overlaps[kind][pair] for kind in overlaps for pair in overlaps[kind]
        ),
    }


def run_pipeline(
    annotations_path: Path = DEFAULT_ANNOTATIONS,
    data_root: Path = DEFAULT_DATA_ROOT,
    output_root: Path = DEFAULT_OUTPUT_ROOT,
    seed: int = 110,
) -> dict[str, Any]:
    """Build all D11 artifacts. Production defaults stay on the data volume."""
    annotations_path, data_root, output_root = map(
        Path, (annotations_path, data_root, output_root)
    )
    if (
        annotations_path.resolve() == DEFAULT_ANNOTATIONS.resolve()
        and output_root.resolve() != DEFAULT_OUTPUT_ROOT.resolve()
    ):
        raise ValueError(
            f"TACO production artifacts must be written under {DEFAULT_OUTPUT_ROOT}"
        )

    records, missing, cache, source_categories = read_records(
        annotations_path, data_root
    )
    groups = deduplicate(records)
    splits = stratified_split(groups, seed=seed)
    audit = leakage_audit(splits)
    if not audit["zero_cross_split_leakage"]:
        raise RuntimeError(
            "dual-hash leakage detected; refusing to publish split artifacts"
        )

    output_root.mkdir(parents=True, exist_ok=True)
    all_rows = [
        _group_row(group, split) for split in SPLIT_NAMES for group in splits[split]
    ]
    _jsonl(output_root / "manifests" / "dataset_manifest.jsonl", all_rows)
    for split in SPLIT_NAMES:
        _jsonl(
            output_root / "splits" / f"{split}.jsonl",
            (_group_row(group, split) for group in splits[split]),
        )
    _jsonl(
        output_root / "manifests" / "duplicates.jsonl",
        (
            {
                "canonical": group.canonical.file_name,
                "duplicate_paths": [item.file_name for item in group.members[1:]],
                "dedup_methods": list(group.dedup_methods),
                "sha256": group.canonical.sha256,
                "dhash": group.canonical.dhash,
            }
            for group in groups
            if len(group.members) > 1
        ),
    )
    _jsonl(output_root / "cache" / "image_hashes.jsonl", cache)

    report = {
        "schema_version": "1.0",
        "seed": seed,
        "source_annotations": str(annotations_path),
        "source_category_count": len(source_categories),
        "target_classes": list(TARGET_CLASSES),
        "target_class_count": len(TARGET_CLASSES),
        "source_image_count": len(cache) + len(missing),
        "missing_image_count": len(missing),
        "missing_images": missing,
        "duplicate_image_count": len(records) - len(groups),
        "unique_image_count": len(groups),
        **audit,
    }
    (output_root / "class_map.json").write_text(
        json.dumps(
            {
                "source_categories": source_categories,
                "category_to_target": CATEGORY_TO_TARGET,
                "target_classes": list(TARGET_CLASSES),
            },
            indent=2,
            sort_keys=True,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    (output_root / "split_leakage_report.json").write_text(
        json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--annotations", type=Path, default=DEFAULT_ANNOTATIONS)
    parser.add_argument("--data-root", type=Path, default=DEFAULT_DATA_ROOT)
    parser.add_argument("--output-root", type=Path, default=DEFAULT_OUTPUT_ROOT)
    parser.add_argument("--seed", type=int, default=110)
    args = parser.parse_args(argv)
    report = run_pipeline(args.annotations, args.data_root, args.output_root, args.seed)
    print(
        json.dumps(
            {
                key: report[key]
                for key in (
                    "source_category_count",
                    "target_class_count",
                    "source_image_count",
                    "missing_image_count",
                    "duplicate_image_count",
                    "unique_image_count",
                    "split_counts",
                    "sha256_overlap_count",
                    "dhash_overlap_count",
                    "zero_cross_split_leakage",
                )
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
