"""D11 TACO taxonomy, dual-hash deduplication, and stratified split pipeline."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import random
from typing import Any, Callable, Iterable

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


def _dhash_to_int(value: str | int) -> int:
    """Convert a 64-bit dHash hex string (or int) into a Python integer."""
    if isinstance(value, bool):
        raise TypeError("dHash must be a hex string or int, not bool")
    if isinstance(value, int):
        if value < 0:
            raise ValueError(f"dHash int must be non-negative: {value!r}")
        return value
    if isinstance(value, str):
        text = value.strip().lower()
        if text.startswith("0x"):
            text = text[2:]
        try:
            return int(text, 16)
        except ValueError as error:
            raise ValueError(f"invalid dHash hex value: {value!r}") from error
    raise TypeError(f"dHash must be a hex string or int, got {type(value).__name__}")


def hamming_distance(left: str | int, right: str | int) -> int:
    """Hamming distance between two perceptual (dHash) values."""
    return (_dhash_to_int(left) ^ _dhash_to_int(right)).bit_count()


def scene_group_key_from_path(file_name: str, prefix_parts: int = 1) -> str:
    """Derive a scene/sequence group key from a relative image path (T-4).

    Video-derived datasets such as ZeroWaste store frames as
    ``<sequence>/frame_000123.jpg``. Grouping by the first ``prefix_parts``
    directory components keeps every frame of a recording inside the same
    split so adjacent frames can never straddle train/val/test.
    """
    if prefix_parts < 1:
        raise ValueError("prefix_parts must be >= 1")
    normalized = str(file_name).replace("\\", "/")
    parts = [part for part in Path(normalized).parts if part not in ("", ".", "/")]
    if not parts:
        raise ValueError(f"cannot derive a scene group from empty path: {file_name!r}")
    directories = parts[:-1]
    if not directories:
        # Flat layout: the file itself is its own scene group.
        return parts[0]
    return "/".join(directories[: min(prefix_parts, len(directories))])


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
    for item in sorted(coco["images"], key=lambda value: (str(value["file_name"]), int(value["id"]))):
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
        record = ImageRecord(image_id, file_name.replace("\\", "/"), sha, perceptual, names)
        records.append(record)
        hash_cache.append(
            {"image_id": image_id, "file_name": record.file_name, "sha256": sha, "dhash": perceptual}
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

    def union(self, left: int, right: int) -> bool:
        left_root, right_root = self.find(left), self.find(right)
        if left_root == right_root:
            return False
        self.parent[max(left_root, right_root)] = min(left_root, right_root)
        return True


def _near_duplicate_pairs(dhash_values: list[int], threshold: int) -> list[tuple[int, int]]:
    """Return ``(left, right)`` index pairs whose 64-bit dHash Hamming distance is ``<= threshold``."""
    count = len(dhash_values)
    if count < 2 or threshold <= 0:
        return []
    if threshold > 64:
        raise ValueError("hamming_threshold must be <= 64 for 64-bit dHash values")
    try:
        import numpy as np
    except ImportError:
        np = None  # type: ignore[assignment]

    pairs: list[tuple[int, int]] = []
    if np is None:
        for left in range(count):
            left_value = dhash_values[left]
            for right in range(left + 1, count):
                if (left_value ^ dhash_values[right]).bit_count() <= threshold:
                    pairs.append((left, right))
        return pairs

    popcount = np.array([bin(value).count("1") for value in range(65536)], dtype=np.uint8)
    values = np.asarray(dhash_values, dtype=np.uint64)
    columns = np.arange(count)
    block_size = 512
    for start in range(0, count, block_size):
        stop = min(start + block_size, count)
        xor = np.bitwise_xor(values[start:stop, None], values[None, :])
        distance = np.zeros(xor.shape, dtype=np.uint8)
        for shift in (0, 16, 32, 48):
            distance += popcount[((xor >> np.uint64(shift)) & np.uint64(0xFFFF)).astype(np.uint16)]
        rows = np.arange(start, stop)
        mask = (distance <= threshold) & (columns[None, :] > rows[:, None])
        for row_offset, column in np.argwhere(mask):
            pairs.append((int(rows[row_offset]), int(column)))
    return pairs


def deduplicate(
    records: Iterable[ImageRecord],
    *,
    hamming_threshold: int = 0,
    scene_group_key: Callable[[ImageRecord], str] | None = None,
) -> list[ImageGroup]:
    """Union exact and perceptual duplicates before the split (T-4 aware).

    ``hamming_threshold=0`` (default) keeps the original dual-hash behaviour:
    only identical SHA-256 or identical dHash values are unioned.
    ``hamming_threshold`` in the ``6..8`` range additionally clusters
    near-duplicate frames (video-derived data such as ZeroWaste) by dHash
    Hamming distance so adjacent frames cannot leak across splits.
    ``scene_group_key`` unions every record that maps to the same scene or
    video sequence so a recording stays in exactly one split.
    """
    if hamming_threshold < 0:
        raise ValueError("hamming_threshold must be >= 0")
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

    hamming_linked = [False] * len(ordered)
    if hamming_threshold > 0:
        dhash_values = [_dhash_to_int(record.dhash) for record in ordered]
        for left, right in _near_duplicate_pairs(dhash_values, hamming_threshold):
            if union.union(left, right):
                hamming_linked[left] = hamming_linked[right] = True

    scene_linked = [False] * len(ordered)
    if scene_group_key is not None:
        first_by_scene: dict[str, int] = {}
        for index, record in enumerate(ordered):
            key = scene_group_key(record)
            if not isinstance(key, str) or not key:
                raise ValueError(
                    f"scene_group_key must return a non-empty string for {record.file_name!r}"
                )
            if key in first_by_scene:
                if union.union(index, first_by_scene[key]):
                    scene_linked[index] = scene_linked[first_by_scene[key]] = True
            else:
                first_by_scene[key] = index

    components: dict[int, list[int]] = defaultdict(list)
    for index in range(len(ordered)):
        components[union.find(index)].append(index)
    groups: list[ImageGroup] = []
    for member_indices in components.values():
        members = tuple(
            sorted(
                (ordered[index] for index in member_indices),
                key=lambda item: (item.file_name, item.image_id),
            )
        )
        sha_count = len({item.sha256 for item in members})
        dhash_count = len({item.dhash for item in members})
        methods = list(
            name
            for name, count in (("sha256", sha_count), ("dhash", dhash_count))
            if count < len(members)
        )
        if any(hamming_linked[index] for index in member_indices):
            methods.append("dhash_hamming")
        if any(scene_linked[index] for index in member_indices):
            methods.append("scene_group")
        classes = tuple(sorted({name for item in members for name in item.class_names}))
        groups.append(ImageGroup(members[0], members, classes, tuple(methods)))
    return sorted(groups, key=lambda group: (group.canonical.file_name, group.canonical.image_id))


def split_capacities(size: int, ratios: tuple[float, float, float] = SPLIT_RATIOS) -> dict[str, int]:
    if size < 0 or len(ratios) != len(SPLIT_NAMES) or not math.isclose(sum(ratios), 1.0):
        raise ValueError("split ratios must be three non-negative values summing to one")
    raw = [size * ratio for ratio in ratios]
    counts = [math.floor(value) for value in raw]
    remainder = size - sum(counts)
    for index in sorted(range(len(raw)), key=lambda idx: (-(raw[idx] - counts[idx]), idx))[:remainder]:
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
        name: {split: class_total[name] * ratio for split, ratio in zip(SPLIT_NAMES, SPLIT_RATIOS)}
        for name in class_total
    }
    assigned_class_counts = {
        name: {split: 0 for split in SPLIT_NAMES} for name in class_total
    }
    assigned_sizes = {split: 0 for split in SPLIT_NAMES}
    output: dict[str, list[ImageGroup]] = {split: [] for split in SPLIT_NAMES}
    remaining = set(range(len(items)))
    tie_key = {
        index: hashlib.sha256(f"{seed}:{items[index].canonical.file_name}".encode()).hexdigest()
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
                raise RuntimeError("split capacity exhausted before all image groups were assigned")

            def normalized_error_delta(current: int, target: float) -> float:
                before = (current - target) ** 2
                after = (current + 1 - target) ** 2
                return (after - before) / max(target, 1.0)

            def score(split: str) -> tuple[float, float, str]:
                label_delta = sum(
                    normalized_error_delta(assigned_class_counts[name][split], class_targets[name][split])
                    for name in group.class_names
                ) / max(len(group.class_names), 1)
                size_delta = normalized_error_delta(assigned_sizes[split], capacities[split])
                capacity_fraction = remaining_capacity[split] / max(capacities[split], 1)
                split_tie = hashlib.sha256(f"{seed}:{group.canonical.file_name}:{split}".encode()).hexdigest()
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


def leakage_audit(
    splits: dict[str, list[ImageGroup]], *, hamming_threshold: int = 0
) -> dict[str, Any]:
    """Report exact SHA-256 / dHash and optional near-duplicate cross-split leakage."""
    if hamming_threshold < 0:
        raise ValueError("hamming_threshold must be >= 0")
    hashes: dict[str, dict[str, set[str]]] = {}
    members_by_split: dict[str, list[ImageRecord]] = {}
    for split, groups in splits.items():
        members = [member for group in groups for member in group.members]
        members_by_split[split] = members
        hashes[split] = {
            "sha256": {member.sha256 for member in members},
            "dhash": {member.dhash for member in members},
        }
    overlaps: dict[str, dict[str, list[str]]] = {"sha256": {}, "dhash": {}}
    for kind in ("sha256", "dhash"):
        for index, left in enumerate(SPLIT_NAMES):
            for right in SPLIT_NAMES[index + 1 :]:
                overlaps[kind][f"{left}__{right}"] = sorted(hashes[left][kind] & hashes[right][kind])

    near_pairs: dict[str, int] = {}
    if hamming_threshold > 0:
        for index, left in enumerate(SPLIT_NAMES):
            for right in SPLIT_NAMES[index + 1 :]:
                left_values = [_dhash_to_int(item.dhash) for item in members_by_split.get(left, [])]
                right_values = [_dhash_to_int(item.dhash) for item in members_by_split.get(right, [])]
                combined = left_values + right_values
                count = 0
                for first, second in _near_duplicate_pairs(combined, hamming_threshold):
                    if (first < len(left_values)) != (second < len(left_values)):
                        count += 1
                near_pairs[f"{left}__{right}"] = count

    near_total = sum(near_pairs.values())
    return {
        "split_counts": {split: len(groups) for split, groups in splits.items()},
        "image_counts": {split: len(members) for split, members in members_by_split.items()},
        "class_counts": {
            split: dict(sorted(Counter(name for group in groups for name in set(group.class_names)).items()))
            for split, groups in splits.items()
        },
        "sha256_overlap_count": sum(map(len, overlaps["sha256"].values())),
        "dhash_overlap_count": sum(map(len, overlaps["dhash"].values())),
        "sha256_overlaps": overlaps["sha256"],
        "dhash_overlaps": overlaps["dhash"],
        "dhash_hamming_threshold": hamming_threshold,
        "dhash_hamming_overlap_count": near_total,
        "dhash_hamming_overlaps": near_pairs,
        "zero_cross_split_leakage": not any(
            overlaps[kind][pair] for kind in overlaps for pair in overlaps[kind]
        )
        and near_total == 0,
    }


def scene_disjoint_split(
    records: Iterable[ImageRecord],
    *,
    seed: int = 110,
    hamming_threshold: int = 0,
    scene_group_key: Callable[[ImageRecord], str] | None = None,
) -> dict[str, list[ImageGroup]]:
    """Deduplicate (dual-hash + Hamming + scene) then run the stratified split."""
    groups = deduplicate(
        records, hamming_threshold=hamming_threshold, scene_group_key=scene_group_key
    )
    splits = stratified_split(groups, seed=seed)
    audit = leakage_audit(splits, hamming_threshold=hamming_threshold)
    if not audit["zero_cross_split_leakage"]:
        raise RuntimeError("dual-hash or near-duplicate leakage detected; refusing to publish split")
    return splits


def _hash_digest(values: Iterable[str]) -> str:
    """Deterministic SHA-256 digest over the sorted unique hash values."""
    digest = hashlib.sha256()
    for value in sorted(set(values)):
        digest.update(value.encode("utf-8"))
        digest.update(b"\n")
    return digest.hexdigest()


def _hash_summary(members: list[ImageRecord], attribute: str) -> dict[str, Any]:
    values = [str(getattr(member, attribute)) for member in members]
    unique = sorted(set(values))
    return {
        "count": len(values),
        "unique": len(unique),
        "digest": _hash_digest(values),
        "sample": unique[:3],
    }


def build_split_manifest(
    splits: dict[str, list[ImageGroup]],
    *,
    seed: int = 110,
    hamming_threshold: int = 0,
    scene_grouping: bool = False,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compact split summary ready for Reza's zero-leakage certificate.

    Captures split counts, SHA-256 + dHash summaries (count / unique / digest),
    the class histogram and the leakage-audit verdict.
    """
    audit = leakage_audit(splits, hamming_threshold=hamming_threshold)
    manifest: dict[str, Any] = {
        "schema_version": "1.0",
        "seed": seed,
        "split_ratios": {name: ratio for name, ratio in zip(SPLIT_NAMES, SPLIT_RATIOS)},
        "hamming_threshold": hamming_threshold,
        "scene_grouping": bool(scene_grouping),
        "split_counts": audit["split_counts"],
        "image_counts": audit["image_counts"],
        "class_histogram": audit["class_counts"],
        "class_totals": dict(
            sorted(
                Counter(
                    name
                    for groups in splits.values()
                    for group in groups
                    for name in set(group.class_names)
                ).items()
            )
        ),
        "sha256_summary": {
            split: _hash_summary(
                [member for group in splits[split] for member in group.members], "sha256"
            )
            for split in SPLIT_NAMES
            if split in splits
        },
        "dhash_summary": {
            split: _hash_summary(
                [member for group in splits[split] for member in group.members], "dhash"
            )
            for split in SPLIT_NAMES
            if split in splits
        },
        "leakage_audit": {
            "sha256_overlap_count": audit["sha256_overlap_count"],
            "dhash_overlap_count": audit["dhash_overlap_count"],
            "dhash_hamming_overlap_count": audit["dhash_hamming_overlap_count"],
            "dhash_hamming_threshold": audit["dhash_hamming_threshold"],
            "zero_cross_split_leakage": audit["zero_cross_split_leakage"],
        },
    }
    if extra:
        manifest["extra"] = extra
    return manifest


def write_split_manifest_json(
    splits: dict[str, list[ImageGroup]],
    output_path: Path,
    *,
    seed: int = 110,
    hamming_threshold: int = 0,
    scene_grouping: bool = False,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Write :func:`build_split_manifest` to ``output_path`` as compact JSON."""
    manifest = build_split_manifest(
        splits,
        seed=seed,
        hamming_threshold=hamming_threshold,
        scene_grouping=scene_grouping,
        extra=extra,
    )
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return manifest


def run_pipeline(
    annotations_path: Path = DEFAULT_ANNOTATIONS,
    data_root: Path = DEFAULT_DATA_ROOT,
    output_root: Path = DEFAULT_OUTPUT_ROOT,
    seed: int = 110,
    *,
    hamming_threshold: int = 0,
    scene_prefix_parts: int | None = None,
) -> dict[str, Any]:
    """Build all D11 artifacts. Production defaults stay on the data volume.

    ``hamming_threshold`` (0 = off, 6..8 recommended for video-derived frames)
    clusters near-duplicate dHash values before splitting, and
    ``scene_prefix_parts`` groups images by their leading path prefix so a
    video sequence stays in one split (T-4).
    """
    annotations_path, data_root, output_root = map(Path, (annotations_path, data_root, output_root))
    if annotations_path.resolve() == DEFAULT_ANNOTATIONS.resolve() and output_root.resolve() != DEFAULT_OUTPUT_ROOT.resolve():
        raise ValueError(
            f"TACO production artifacts must be written under {DEFAULT_OUTPUT_ROOT}"
        )

    records, missing, cache, source_categories = read_records(annotations_path, data_root)
    scene_group_key = (
        (lambda record: scene_group_key_from_path(record.file_name, scene_prefix_parts))
        if scene_prefix_parts is not None
        else None
    )
    groups = deduplicate(
        records, hamming_threshold=hamming_threshold, scene_group_key=scene_group_key
    )
    splits = stratified_split(groups, seed=seed)
    audit = leakage_audit(splits, hamming_threshold=hamming_threshold)
    if not audit["zero_cross_split_leakage"]:
        raise RuntimeError("dual-hash leakage detected; refusing to publish split artifacts")

    output_root.mkdir(parents=True, exist_ok=True)
    all_rows = [_group_row(group, split) for split in SPLIT_NAMES for group in splits[split]]
    _jsonl(output_root / "manifests" / "dataset_manifest.jsonl", all_rows)
    for split in SPLIT_NAMES:
        _jsonl(output_root / "splits" / f"{split}.jsonl", (_group_row(group, split) for group in splits[split]))
    _jsonl(output_root / "manifests" / "duplicates.jsonl", (
        {
            "canonical": group.canonical.file_name,
            "duplicate_paths": [item.file_name for item in group.members[1:]],
            "dedup_methods": list(group.dedup_methods),
            "sha256": group.canonical.sha256,
            "dhash": group.canonical.dhash,
        }
        for group in groups if len(group.members) > 1
    ))
    _jsonl(output_root / "cache" / "image_hashes.jsonl", cache)

    manifest_path = output_root / "split_manifest.json"
    write_split_manifest_json(
        splits,
        manifest_path,
        seed=seed,
        hamming_threshold=hamming_threshold,
        scene_grouping=scene_prefix_parts is not None,
        extra={
            "source_annotations": str(annotations_path),
            "scene_prefix_parts": scene_prefix_parts,
        },
    )

    report = {
        "schema_version": "1.0",
        "seed": seed,
        "hamming_threshold": hamming_threshold,
        "scene_prefix_parts": scene_prefix_parts,
        "split_manifest": str(manifest_path),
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
    parser.add_argument(
        "--hamming-threshold",
        type=int,
        default=0,
        help="Cluster near-duplicate dHash frames (0 = off, 6-8 for video frames).",
    )
    parser.add_argument(
        "--scene-prefix-parts",
        type=int,
        default=None,
        help="Group images by the first N path directories so a video stays in one split.",
    )
    args = parser.parse_args(argv)
    report = run_pipeline(
        args.annotations,
        args.data_root,
        args.output_root,
        args.seed,
        hamming_threshold=args.hamming_threshold,
        scene_prefix_parts=args.scene_prefix_parts,
    )
    print(json.dumps({key: report[key] for key in (
        "source_category_count", "target_class_count", "source_image_count", "missing_image_count",
        "duplicate_image_count", "unique_image_count", "split_counts", "sha256_overlap_count",
        "dhash_overlap_count", "dhash_hamming_overlap_count", "zero_cross_split_leakage",
    )}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
