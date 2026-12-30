"""D12 TACO COCO-polygon-to-YOLO11-OBB converter and 5-stream operational mapper."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
import os
from pathlib import Path
import re
import shutil
from typing import Any

import numpy as np

from simulation.dataset_split import SPLIT_NAMES
from simulation.paths import data_path
from simulation.streams import OperationalStream


DEFAULT_DATA_ROOT = data_path("raw", "taco", "data")
DEFAULT_ANNOTATIONS = DEFAULT_DATA_ROOT / "annotations.json"
DEFAULT_SPLITS_ROOT = data_path("datasets", "taco_v34")
DEFAULT_OBB_ROOT = DEFAULT_SPLITS_ROOT / "obb"

OBB_STREAM_NAMES: dict[int, str] = {
    int(OperationalStream.RESIDUE): "residue_debris",
    int(OperationalStream.RIGID_PLASTICS): "rigid_plastics",
    int(OperationalStream.SOFT_PLASTICS): "soft_plastics",
    int(OperationalStream.CARDBOARD_PAPER): "cardboard_paper",
    int(OperationalStream.METALS): "metals",
}

# Complete 60-category TACO -> 5-stream operational mapping consistent with
# simulation/taxonomy.py and D11's 18-class taxonomy.
TACO_CATEGORY_TO_STREAM: dict[str, OperationalStream] = {
    # Stream 0: residue_debris (Broken glass, cigarette butts, styrofoam, glass, other litter)
    "Broken glass": OperationalStream.RESIDUE,
    "Cigarette": OperationalStream.RESIDUE,
    "Styrofoam piece": OperationalStream.RESIDUE,
    "Foam cup": OperationalStream.RESIDUE,
    "Foam food container": OperationalStream.RESIDUE,
    "Glass bottle": OperationalStream.RESIDUE,
    "Glass cup": OperationalStream.RESIDUE,
    "Glass jar": OperationalStream.RESIDUE,
    "Battery": OperationalStream.RESIDUE,
    "Aluminium blister pack": OperationalStream.RESIDUE,
    "Carded blister pack": OperationalStream.RESIDUE,
    "Food waste": OperationalStream.RESIDUE,
    "Other plastic": OperationalStream.RESIDUE,
    "Plastic glooves": OperationalStream.RESIDUE,
    "Plastic utensils": OperationalStream.RESIDUE,
    "Rope & strings": OperationalStream.RESIDUE,
    "Shoe": OperationalStream.RESIDUE,
    "Squeezable tube": OperationalStream.RESIDUE,
    "Unlabeled litter": OperationalStream.RESIDUE,
    # Stream 1: rigid_plastics (Plastic bottles, caps, rigid containers, straws, cups)
    "Other plastic bottle": OperationalStream.RIGID_PLASTICS,
    "Clear plastic bottle": OperationalStream.RIGID_PLASTICS,
    "Plastic bottle cap": OperationalStream.RIGID_PLASTICS,
    "Plastic lid": OperationalStream.RIGID_PLASTICS,
    "Spread tub": OperationalStream.RIGID_PLASTICS,
    "Tupperware": OperationalStream.RIGID_PLASTICS,
    "Disposable food container": OperationalStream.RIGID_PLASTICS,
    "Other plastic container": OperationalStream.RIGID_PLASTICS,
    "Plastic straw": OperationalStream.RIGID_PLASTICS,
    "Disposable plastic cup": OperationalStream.RIGID_PLASTICS,
    "Other plastic cup": OperationalStream.RIGID_PLASTICS,
    # Stream 2: soft_plastics (Plastic bags, wrappers, films)
    "Plastic film": OperationalStream.SOFT_PLASTICS,
    "Six pack rings": OperationalStream.SOFT_PLASTICS,
    "Garbage bag": OperationalStream.SOFT_PLASTICS,
    "Other plastic wrapper": OperationalStream.SOFT_PLASTICS,
    "Single-use carrier bag": OperationalStream.SOFT_PLASTICS,
    "Polypropylene bag": OperationalStream.SOFT_PLASTICS,
    "Crisp packet": OperationalStream.SOFT_PLASTICS,
    # Stream 3: cardboard_paper (Cartons, cardboard, paper cups, paper)
    "Toilet tube": OperationalStream.CARDBOARD_PAPER,
    "Other carton": OperationalStream.CARDBOARD_PAPER,
    "Egg carton": OperationalStream.CARDBOARD_PAPER,
    "Drink carton": OperationalStream.CARDBOARD_PAPER,
    "Corrugated carton": OperationalStream.CARDBOARD_PAPER,
    "Meal carton": OperationalStream.CARDBOARD_PAPER,
    "Pizza box": OperationalStream.CARDBOARD_PAPER,
    "Paper cup": OperationalStream.CARDBOARD_PAPER,
    "Magazine paper": OperationalStream.CARDBOARD_PAPER,
    "Tissues": OperationalStream.CARDBOARD_PAPER,
    "Wrapping paper": OperationalStream.CARDBOARD_PAPER,
    "Normal paper": OperationalStream.CARDBOARD_PAPER,
    "Paper bag": OperationalStream.CARDBOARD_PAPER,
    "Plastified paper bag": OperationalStream.CARDBOARD_PAPER,
    "Paper straw": OperationalStream.CARDBOARD_PAPER,
    # Stream 4: metals (Metal cans, aluminum foil, pull tabs, aerosol/scrap metal)
    "Aluminium foil": OperationalStream.METALS,
    "Metal bottle cap": OperationalStream.METALS,
    "Food Can": OperationalStream.METALS,
    "Aerosol": OperationalStream.METALS,
    "Drink can": OperationalStream.METALS,
    "Metal lid": OperationalStream.METALS,
    "Pop tab": OperationalStream.METALS,
    "Scrap metal": OperationalStream.METALS,
}


def map_category_to_stream(category_name: str) -> OperationalStream:
    """Map a TACO category name to its operational stream ID (0..4)."""
    if category_name not in TACO_CATEGORY_TO_STREAM:
        raise ValueError(f"unmapped TACO category: {category_name!r}")
    return TACO_CATEGORY_TO_STREAM[category_name]


# ---------------------------------------------------------------------------
# P2: ZeroWaste (Bashkirova et al., CVPR 2022) -> 5 operational streams
# ---------------------------------------------------------------------------
# The ZeroWaste conveyor-belt dataset provides a 7-class material ontology that
# is deliberately aligned with TACO's 5-stream operational taxonomy so both
# sources can be merged into a single ``nc: 5`` YOLO-OBB dataset:
#
#   * rigid plastic      -> stream 1 (rigid_plastics, bin 1)
#   * soft plastic       -> stream 2 (soft_plastics, bin 2)
#   * paper / cardboard  -> stream 3 (cardboard_paper, bin 3)
#   * metal              -> stream 4 (metals, bin 4)
#   * glass              -> stream 0 (residue_debris, no bin -- glass is not one
#                           of the four physical sorting bins; mirrors TACO
#                           ``Glass bottle``/``Glass cup``/``Glass jar`` -> RESIDUE)
#   * organic            -> stream 0 (residue_debris; mirrors TACO ``Food waste``)
#   * other              -> stream 0 (residue_debris; mirrors TACO ``Other``)
#
# ``map_zerowaste_class`` never silently defaults: an unknown class name or
# category id raises ``ValueError`` so a mislabelled source class can never leak
# into one of the four physical sorting bins.
ZEROWASTE_CLASS_NAMES: tuple[str, ...] = (
    "rigid_plastic",
    "soft_plastic",
    "paper_cardboard",
    "metal",
    "glass",
    "organic",
    "other",
)

#: ZeroWaste COCO-style category ids (1-based, 0 is reserved for background).
ZEROWASTE_CLASS_IDS: dict[int, str] = {
    index: name for index, name in enumerate(ZEROWASTE_CLASS_NAMES, start=1)
}

#: Canonical ZeroWaste class -> operational stream id (0..4).
ZEROWASTE_CLASS_TO_STREAM: dict[str, int] = {
    "rigid_plastic": int(OperationalStream.RIGID_PLASTICS),
    "soft_plastic": int(OperationalStream.SOFT_PLASTICS),
    "paper_cardboard": int(OperationalStream.CARDBOARD_PAPER),
    "metal": int(OperationalStream.METALS),
    "glass": int(OperationalStream.RESIDUE),
    "organic": int(OperationalStream.RESIDUE),
    "other": int(OperationalStream.RESIDUE),
}

#: Normalised spellings seen in ZeroWaste annotation files and community forks.
ZEROWASTE_CLASS_ALIASES: dict[str, str] = {
    "rigid_plastics": "rigid_plastic",
    "rigid_plastic_bottle": "rigid_plastic",
    "hard_plastic": "rigid_plastic",
    "soft_plastics": "soft_plastic",
    "film_plastic": "soft_plastic",
    "plastic_film": "soft_plastic",
    "paper": "paper_cardboard",
    "cardboard": "paper_cardboard",
    "paper_cardboard_waste": "paper_cardboard",
    "paper_and_cardboard": "paper_cardboard",
    "metals": "metal",
    "metal_can": "metal",
    "glass_waste": "glass",
    "organic_waste": "organic",
    "food_waste": "organic",
    "compostable": "organic",
    "other_waste": "other",
    "trash": "other",
    "unknown": "other",
}

#: ZeroWaste category id -> operational stream id (single source of truth).
ZEROWASTE_CLASS_ID_TO_STREAM: dict[int, int] = {
    category_id: ZEROWASTE_CLASS_TO_STREAM[name]
    for category_id, name in ZEROWASTE_CLASS_IDS.items()
}


def _normalize_zerowaste_name(name: str) -> str:
    """Casefold and collapse separators so ``Paper/Cardboard`` == ``paper_cardboard``."""
    return "_".join(part for part in re.split(r"[^a-z0-9]+", name.strip().casefold()) if part)


def map_zerowaste_class(name_or_id: str | int) -> int:
    """Map a ZeroWaste class name or category id to an operational stream id.

    Accepts the canonical names (``"rigid_plastic"``), display spellings
    (``"Rigid Plastic"``) and known aliases, or a 1-based ZeroWaste category id.
    Unknown classes raise ``ValueError`` (no silent defaulting) so a mislabelled
    ZeroWaste class can never be routed into one of the four sorting bins.
    """
    if isinstance(name_or_id, bool):
        raise TypeError("ZeroWaste class must be a class name or category id, not bool")
    if isinstance(name_or_id, int):
        if name_or_id not in ZEROWASTE_CLASS_ID_TO_STREAM:
            raise ValueError(f"unknown ZeroWaste class id: {name_or_id!r}")
        return ZEROWASTE_CLASS_ID_TO_STREAM[name_or_id]
    if isinstance(name_or_id, str):
        key = _normalize_zerowaste_name(name_or_id)
        canonical = key if key in ZEROWASTE_CLASS_TO_STREAM else ZEROWASTE_CLASS_ALIASES.get(key)
        if canonical is None:
            raise ValueError(f"unknown ZeroWaste class: {name_or_id!r}")
        return ZEROWASTE_CLASS_TO_STREAM[canonical]
    raise TypeError(
        f"ZeroWaste class must be a class name or category id, got {type(name_or_id).__name__}"
    )




def _cross_2d(o: np.ndarray, a: np.ndarray, b: np.ndarray) -> float:
    return float((a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]))


def convex_hull_2d(points: np.ndarray) -> np.ndarray:
    """Compute the 2D convex hull (CCW) using Andrew's monotone chain."""
    pts = np.asarray(points, dtype=np.float64)
    if pts.ndim != 2 or pts.shape[1] != 2 or len(pts) == 0:
        return np.empty((0, 2), dtype=np.float64)
    pts = pts[np.isfinite(pts).all(axis=1)]
    if len(pts) == 0:
        return np.empty((0, 2), dtype=np.float64)
    unique_pts = np.unique(pts, axis=0)
    if len(unique_pts) <= 2:
        return unique_pts

    order = np.lexsort((unique_pts[:, 1], unique_pts[:, 0]))
    sorted_pts = unique_pts[order]

    lower: list[np.ndarray] = []
    for p in sorted_pts:
        while len(lower) >= 2 and _cross_2d(lower[-2], lower[-1], p) <= 1e-12:
            lower.pop()
        lower.append(p)

    upper: list[np.ndarray] = []
    for p in reversed(sorted_pts):
        while len(upper) >= 2 and _cross_2d(upper[-2], upper[-1], p) <= 1e-12:
            upper.pop()
        upper.append(p)

    return np.vstack((lower[:-1], upper[:-1]))


def order_corners_clockwise(corners: np.ndarray) -> np.ndarray:
    """Order 4 corner points clockwise in image coordinates (+x right, +y down)."""
    pts = np.asarray(corners, dtype=np.float64)
    center = pts.mean(axis=0)
    angles = np.arctan2(pts[:, 1] - center[1], pts[:, 0] - center[0])
    order = np.argsort(angles, kind="mergesort")
    return pts[order]


def min_area_obb_corners(points: np.ndarray) -> np.ndarray | None:
    """Return 4 clockwise corners of the minimum-area oriented bounding box.

    Returns ``None`` if the input has fewer than 3 non-collinear points.
    """
    hull = convex_hull_2d(points)
    if len(hull) < 3:
        return None

    best_area = float("inf")
    best_corners: np.ndarray | None = None
    m = len(hull)
    for i in range(m):
        edge = hull[(i + 1) % m] - hull[i]
        length = float(np.hypot(edge[0], edge[1]))
        if length <= 1e-12:
            continue
        u = edge / length
        v = np.array([-u[1], u[0]], dtype=np.float64)

        proj_u = hull @ u
        proj_v = hull @ v
        min_u, max_u = float(proj_u.min()), float(proj_u.max())
        min_v, max_v = float(proj_v.min()), float(proj_v.max())
        width = max_u - min_u
        height = max_v - min_v
        area = width * height
        if width <= 1e-9 or height <= 1e-9:
            continue
        if area < best_area:
            best_area = area
            best_corners = np.array(
                [
                    min_u * u + min_v * v,
                    max_u * u + min_v * v,
                    max_u * u + max_v * v,
                    min_u * u + max_v * v,
                ],
                dtype=np.float64,
            )

    if best_corners is None:
        return None
    return order_corners_clockwise(best_corners)


def extract_polygon_points(segmentation: Any) -> np.ndarray | None:
    """Extract (N, 2) polygon vertices from a COCO segmentation field."""
    if not isinstance(segmentation, list):
        return None
    chunks: list[np.ndarray] = []
    for poly in segmentation:
        if not isinstance(poly, list) or len(poly) < 6:
            continue
        usable = len(poly) - (len(poly) % 2)
        arr = np.asarray(poly[:usable], dtype=np.float64).reshape(-1, 2)
        arr = arr[np.isfinite(arr).all(axis=1)]
        if len(arr) >= 3:
            chunks.append(arr)
    if not chunks:
        return None
    return np.vstack(chunks)


def bbox_to_corners(bbox: Any) -> np.ndarray | None:
    """Convert COCO [x, y, w, h] bbox into 4 clockwise corner points."""
    if not isinstance(bbox, list) or len(bbox) != 4:
        return None
    x, y, w, h = (float(v) for v in bbox)
    if not all(np.isfinite(v) for v in (x, y, w, h)) or w <= 0.0 or h <= 0.0:
        return None
    return np.array(
        [[x, y], [x + w, y], [x + w, y + h], [x, y + h]],
        dtype=np.float64,
    )


def normalize_and_clamp_corners(
    corners: np.ndarray, image_width: int, image_height: int
) -> np.ndarray:
    """Normalize pixel corners by image dimensions and clamp to [0.0, 1.0]."""
    if image_width <= 0 or image_height <= 0:
        raise ValueError("image dimensions must be positive")
    norm = np.empty_like(corners, dtype=np.float64)
    norm[:, 0] = corners[:, 0] / float(image_width)
    norm[:, 1] = corners[:, 1] / float(image_height)
    return np.clip(norm, 0.0, 1.0)


def annotation_to_obb_line(
    annotation: dict[str, Any],
    category_name: str,
    image_width: int,
    image_height: int,
) -> tuple[str | None, str]:
    """Convert one COCO annotation to a YOLO11-OBB label line.

    Returns ``(line_or_none, source_kind)`` where ``source_kind`` is
    ``"polygon"``, ``"bbox_fallback"``, or ``"skipped"``.
    """
    stream_id = int(map_category_to_stream(category_name))
    points = extract_polygon_points(annotation.get("segmentation"))
    corners = min_area_obb_corners(points) if points is not None else None
    source_kind = "polygon"
    if corners is None:
        corners = bbox_to_corners(annotation.get("bbox"))
        source_kind = "bbox_fallback"
    if corners is None:
        return None, "skipped"

    norm = normalize_and_clamp_corners(corners, image_width, image_height)
    coords = " ".join(f"{val:.6f}" for val in norm.reshape(-1))
    return f"{stream_id} {coords}", source_kind



def write_data_yaml(obb_root: Path) -> Path:
    """Write Ultralytics YOLO11-OBB data.yaml with nc: 5 and stream names."""
    yaml_path = obb_root / "data.yaml"
    lines = [
        f"path: {obb_root.as_posix()}",
        "train: images/train",
        "val: images/val",
        "test: images/test",
        "nc: 5",
        "names:",
    ]
    for stream_id in sorted(OBB_STREAM_NAMES):
        lines.append(f"  {stream_id}: {OBB_STREAM_NAMES[stream_id]}")
    yaml_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return yaml_path


def _unique_stem(file_name: str) -> str:
    path = Path(file_name)
    parent = path.parent.name
    return f"{parent}_{path.stem}" if parent else path.stem


def _safe_source_path(data_root: Path, file_name: str) -> Path:
    root = data_root.resolve()
    source = (root / file_name).resolve()
    try:
        relative = source.relative_to(root)
    except ValueError as error:
        raise ValueError(f"image path escapes TACO data root: {file_name!r}") from error
    if not relative.parts or not relative.parts[0].startswith("batch_"):
        raise ValueError(f"TACO image is not under a batch_* folder: {file_name!r}")
    return source


def _materialize_image(src: Path, dst: Path) -> str:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        return "existing"
    try:
        os.link(src, dst)
        return "hardlink"
    except OSError:
        shutil.copy2(src, dst)
        return "copy"


def _load_split_manifest(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            text = line.strip()
            if text:
                rows.append(json.loads(text))
    return rows


def convert_dataset(
    annotations_path: Path = DEFAULT_ANNOTATIONS,
    data_root: Path = DEFAULT_DATA_ROOT,
    splits_root: Path = DEFAULT_SPLITS_ROOT,
    obb_root: Path = DEFAULT_OBB_ROOT,
) -> dict[str, Any]:
    """Convert D11 split manifests and COCO annotations to YOLO11-OBB format."""
    annotations_path = Path(annotations_path)
    data_root = Path(data_root)
    splits_root = Path(splits_root)
    obb_root = Path(obb_root)

    if (
        annotations_path.resolve() == DEFAULT_ANNOTATIONS.resolve()
        and obb_root.resolve() != DEFAULT_OBB_ROOT.resolve()
    ):
        raise ValueError(
            f"TACO production OBB artifacts must be written under {DEFAULT_OBB_ROOT}"
        )

    with annotations_path.open("r", encoding="utf-8") as handle:
        coco = json.load(handle)

    categories = {int(c["id"]): str(c["name"]) for c in coco["categories"]}
    missing_mappings = sorted(set(categories.values()) - TACO_CATEGORY_TO_STREAM.keys())
    if missing_mappings:
        raise ValueError(f"unmapped TACO categories: {missing_mappings}")
    images_by_id = {int(img["id"]): img for img in coco["images"]}
    anns_by_image: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for ann in coco.get("annotations", []):
        anns_by_image[int(ann["image_id"])].append(ann)

    obb_root.mkdir(parents=True, exist_ok=True)
    split_image_counts: dict[str, int] = {}
    split_annotation_counts: dict[str, int] = {}
    stream_counts: dict[str, dict[str, int]] = {}
    source_kind_counts: Counter[str] = Counter()
    link_mode_counts: Counter[str] = Counter()

    for split in SPLIT_NAMES:
        manifest_path = splits_root / "splits" / f"{split}.jsonl"
        rows = _load_split_manifest(manifest_path)
        images_dir = obb_root / "images" / split
        labels_dir = obb_root / "labels" / split
        images_dir.mkdir(parents=True, exist_ok=True)
        labels_dir.mkdir(parents=True, exist_ok=True)

        split_stream_counter: Counter[str] = Counter()
        ann_total = 0
        for row in rows:
            image_id = int(row["image_id"])
            file_name = str(row["file_name"])
            img_meta = images_by_id[image_id]
            width = int(img_meta["width"])
            height = int(img_meta["height"])

            src_img = _safe_source_path(data_root, file_name)
            if not src_img.is_file():
                raise FileNotFoundError(f"missing source image: {src_img}")

            stem = f"{_unique_stem(file_name)}_{image_id}"
            dst_img = images_dir / f"{stem}{src_img.suffix.lower()}"
            link_mode_counts[_materialize_image(src_img, dst_img)] += 1

            label_lines: list[str] = []
            for ann in anns_by_image.get(image_id, []):
                cat_name = categories[int(ann["category_id"])]
                line, kind = annotation_to_obb_line(ann, cat_name, width, height)
                source_kind_counts[kind] += 1
                if line is not None:
                    label_lines.append(line)
                    stream_id = int(line.split(" ", 1)[0])
                    split_stream_counter[OBB_STREAM_NAMES[stream_id]] += 1
                    ann_total += 1

            label_path = labels_dir / f"{stem}.txt"
            label_path.write_text(
                ("\n".join(label_lines) + "\n") if label_lines else "",
                encoding="utf-8",
            )

        split_image_counts[split] = len(rows)
        split_annotation_counts[split] = ann_total
        stream_counts[split] = {
            OBB_STREAM_NAMES[sid]: split_stream_counter[OBB_STREAM_NAMES[sid]]
            for sid in sorted(OBB_STREAM_NAMES)
        }

    data_yaml = write_data_yaml(obb_root)
    report: dict[str, Any] = {
        "schema_version": "1.0",
        "source_annotations": str(annotations_path),
        "source_split_manifests": str(splits_root / "splits"),
        "output_root": str(obb_root),
        "source_category_count": len(categories),
        "target_stream_count": len(OBB_STREAM_NAMES),
        "stream_names": {str(key): value for key, value in sorted(OBB_STREAM_NAMES.items())},
        "category_to_stream": {
            name: int(stream) for name, stream in sorted(TACO_CATEGORY_TO_STREAM.items())
        },
        "split_image_counts": split_image_counts,
        "split_annotation_counts": split_annotation_counts,
        "split_stream_annotation_counts": stream_counts,
        "annotation_conversion_sources": dict(sorted(source_kind_counts.items())),
        "image_materialization": dict(sorted(link_mode_counts.items())),
        "data_yaml": str(data_yaml),
        "label_format": "<stream_id> x1 y1 x2 y2 x3 y3 x4 y4",
        "coordinates_normalized_and_clamped": True,
    }
    report_path = obb_root / "obb_conversion_report.json"
    report_path.write_text(
        json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--annotations", type=Path, default=DEFAULT_ANNOTATIONS)
    parser.add_argument("--data-root", type=Path, default=DEFAULT_DATA_ROOT)
    parser.add_argument("--splits-root", type=Path, default=DEFAULT_SPLITS_ROOT)
    parser.add_argument("--obb-root", type=Path, default=DEFAULT_OBB_ROOT)
    args = parser.parse_args(argv)
    report = convert_dataset(args.annotations, args.data_root, args.splits_root, args.obb_root)
    print(
        json.dumps(
            {
                "source_category_count": report["source_category_count"],
                "target_stream_count": report["target_stream_count"],
                "split_image_counts": report["split_image_counts"],
                "split_annotation_counts": report["split_annotation_counts"],
                "output_root": report["output_root"],
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

