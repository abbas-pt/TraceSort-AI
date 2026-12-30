"""Week 6 / W-1 read-only YOLO11-OBB pre-retraining diagnostic.

Step ``W-1`` separates **localization** error from **classification** error on
the ``taco_v34`` oriented-bounding-box validation split before Week 6 retrains
the detector. The harness is strictly read-only:

* it never writes into the configured data volume (``TRACESORT_DATA_DIR``);
* it never overwrites the ``models/yolo11n_obb_v34/best.pt`` checkpoint;
* it never touches any ``D01-D25`` simulation module - the Gate 4 metric
  definitions are *imported* from :mod:`simulation.eval_obb_final` so the numbers
  below stay directly comparable with the 20.50% ``mAP@0.5`` recorded in
  ``simulation/reports/d20_gate4_report.md``.

Reported evidence
-----------------

1. ``artifacts`` - whether ``results.csv`` / ``args.yaml`` /
   ``confusion_matrix*.png`` exist under the search root, plus the training
   arguments, early-stopping state and final validation metrics embedded inside
   ``best.pt`` itself.
2. ``class_agnostic`` - OBB ``AP@0.5`` with all five streams collapsed into one
   class. This isolates *localization* quality from *classification* quality.
3. ``per_class`` - per-stream ``AP@0.5``, ground-truth / prediction counts,
   true positives, false positives, false-positive rate and the stream that
   absorbs each stream's false positives.
4. ``confusion`` - exact 5x5 GT-vs-prediction matrix (greedy ``IoU >= 0.5``
   matching) plus the background row/column so missed and spurious detections
   stay visible.

Usage (from the repository root)::

    python scripts\\diag_w1_obb.py

The JSON evidence defaults to ``simulation/reports/w6_d1_obb_diagnostic.json``;
pass ``--json-out`` to redirect it or ``--skip-artifacts`` to skip the recursive
artifact scan. The console summary is intentionally terse - the human-readable
conclusions live in ``simulation/reports/w6_d1_obb_diagnostic.md``.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import fnmatch
import json
import os
from pathlib import Path
import sys
import time
from typing import Any, Final, Sequence, cast

REPO_ROOT: Final[Path] = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from simulation.eval_obb_final import (  # noqa: E402  (sys.path bootstrap first)
    DEFAULT_OBB_DATASET,
    DEFAULT_OBB_WEIGHTS,
    OBB_CLASS_NAMES,
    ObbBox,
    ObbEvaluationSample,
    _boxes_from_result,
    evaluate_obb_samples,
    load_obb_label_file,
    rotated_iou,
)
from simulation.paths import data_root  # noqa: E402

#: Diagnostic payload schema version.
DIAG_SCHEMA_VERSION: Final[str] = "w6.d1"

#: Gate 4 / COCO matching threshold reused by every metric in this report.
IOU_THRESHOLD: Final[float] = 0.5

#: Low confidence floor so the precision/recall curve is not truncated.
DEFAULT_CONF: Final[float] = 0.01

#: NMS IoU used by the D14/D20 evaluation path.
DEFAULT_NMS_IOU: Final[float] = 0.45

#: Image suffixes accepted by the OBB split loader.
IMAGE_SUFFIXES: Final[frozenset[str]] = frozenset(
    {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
)

#: Heavy / irrelevant trees skipped by the recursive artifact scan.
PRUNED_DIRECTORIES: Final[frozenset[str]] = frozenset(
    {".venv", "venv", "__pycache__", ".git", "node_modules", "reference_prev_repo"}
)

#: Files the D13 pipeline was expected to persist next to the weights.
ARTIFACT_PATTERNS: Final[tuple[str, ...]] = (
    "results.csv",
    "args.yaml",
    "confusion_matrix*.png",
    "results.png",
)

#: ``train_args`` keys that explain the D13 training recipe.
TRAIN_ARG_KEYS: Final[tuple[str, ...]] = (
    "model",
    "data",
    "epochs",
    "patience",
    "imgsz",
    "batch",
    "device",
    "optimizer",
    "lr0",
    "lrf",
    "cos_lr",
    "warmup_epochs",
    "box",
    "cls",
    "dfl",
    "degrees",
    "mosaic",
    "mixup",
    "close_mosaic",
    "save_period",
    "project",
    "name",
    "seed",
    "pretrained",
)


def _round(value: float, digits: int = 6) -> float:
    """Return ``value`` rounded for stable JSON evidence."""

    return round(float(value), digits)


def _percent(value: float | None) -> str:
    """Format a ``[0, 1]`` ratio as a percentage."""

    return "n/a" if value is None else f"{value * 100.0:.2f}%"


# ---------------------------------------------------------------------------
# 1. Existing training artifacts (read-only scan)
# ---------------------------------------------------------------------------


def find_training_artifacts(
    search_root: Path,
    patterns: Sequence[str] = ARTIFACT_PATTERNS,
) -> dict[str, object]:
    """Recursively locate training artefacts under ``search_root`` (read only)."""

    payload: dict[str, object] = {
        "search_root": str(search_root),
        "exists": search_root.exists(),
        "matches": {},
        "runs": [],
    }
    if not search_root.exists():
        return payload

    matches: dict[str, list[str]] = {pattern: [] for pattern in patterns}
    for directory, subdirectories, filenames in os.walk(search_root):
        subdirectories[:] = sorted(
            name for name in subdirectories if name not in PRUNED_DIRECTORIES
        )
        for filename in filenames:
            lowered = filename.lower()
            for pattern in patterns:
                if fnmatch.fnmatch(lowered, pattern.lower()):
                    matches[pattern].append(str(Path(directory) / filename))

    payload["matches"] = {pattern: sorted(paths) for pattern, paths in matches.items()}
    runs_root = search_root / "runs"
    if runs_root.is_dir():
        payload["runs"] = sorted(str(path) for path in runs_root.iterdir())
    return payload


def read_checkpoint_metadata(weights: Path) -> dict[str, object]:
    """Read the training arguments / final validation metrics inside ``weights``."""

    if not weights.is_file():
        return {"path": str(weights), "error": "weights not found"}

    stat = weights.stat()
    payload: dict[str, object] = {
        "path": str(weights),
        "bytes": stat.st_size,
        "modified_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(stat.st_mtime)),
    }
    try:
        import torch
    except ImportError as error:  # pragma: no cover - environment dependent
        payload["error"] = f"torch is required to read the checkpoint: {error}"
        return payload
    try:
        checkpoint = torch.load(str(weights), map_location="cpu", weights_only=False)
    except Exception as error:  # noqa: BLE001 - corrupt / non-Ultralytics checkpoint
        payload["error"] = f"cannot load checkpoint: {error!r}"
        return payload
    if not isinstance(checkpoint, dict):
        payload["error"] = "checkpoint is not a mapping"
        return payload

    train_args = checkpoint.get("train_args") or {}
    payload["train_args"] = {
        str(key): str(value)
        for key, value in dict(train_args).items()
        if str(key) in TRAIN_ARG_KEYS
    }
    train_metrics = checkpoint.get("train_metrics") or {}
    payload["train_metrics"] = {
        str(key): _round(float(value))
        for key, value in dict(train_metrics).items()
        if isinstance(value, (int, float)) and not isinstance(value, bool)
    }
    payload["epoch"] = checkpoint.get("epoch")
    payload["best_fitness"] = checkpoint.get("best_fitness")
    payload["date"] = str(checkpoint.get("date"))
    payload["ultralytics_version"] = str(checkpoint.get("version"))
    payload["checkpoint_keys"] = sorted(str(key) for key in checkpoint)

    stopper = checkpoint.get("stopper")
    if stopper is not None:
        payload["early_stopping"] = {
            "patience": getattr(stopper, "patience", None),
            "possible_stop": getattr(stopper, "possible_stop", None),
            "counter": getattr(stopper, "counter", None),
            "best_fitness": getattr(stopper, "best_fitness", None),
        }

    model = checkpoint.get("model")
    payload["nc"] = getattr(model, "nc", None)
    names = getattr(model, "names", None)
    if isinstance(names, dict):
        payload["names"] = {str(key): str(value) for key, value in names.items()}
    return payload


# ---------------------------------------------------------------------------
# 2. Split indexing and OBB inference (read only, no weights are written)
# ---------------------------------------------------------------------------


def index_split(
    dataset_root: Path,
    split: str,
    *,
    max_images: int | None = None,
) -> list[tuple[Path, Path]]:
    """Return ``(image, label)`` pairs for one OBB split, ordered by filename."""

    images_dir = dataset_root / "images" / split
    labels_dir = dataset_root / "labels" / split
    if not images_dir.is_dir():
        raise FileNotFoundError(f"OBB image split not found: {images_dir}")
    images = sorted(
        path
        for path in images_dir.iterdir()
        if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES
    )
    if max_images is not None:
        images = images[:max_images]
    if not images:
        raise FileNotFoundError(f"no images found in {images_dir}")
    return [(path, labels_dir / f"{path.stem}.txt") for path in images]


def load_ground_truths(
    entries: Sequence[tuple[Path, Path]],
    *,
    class_names: Sequence[str] = OBB_CLASS_NAMES,
) -> dict[str, tuple[ObbBox, ...]]:
    """Load the YOLO-OBB label file of every indexed image."""

    return {
        image.name: (
            load_obb_label_file(label, class_names=class_names) if label.is_file() else ()
        )
        for image, label in entries
    }


def run_predictions(
    entries: Sequence[tuple[Path, Path]],
    *,
    weights: Path = DEFAULT_OBB_WEIGHTS,
    conf: float = DEFAULT_CONF,
    iou: float = DEFAULT_NMS_IOU,
    imgsz: int = 640,
    device: str = "cpu",
) -> dict[str, tuple[ObbBox, ...]]:
    """Run the existing ``best.pt`` over the split and return normalized OBBs."""

    try:
        from ultralytics import YOLO
    except ImportError as error:  # pragma: no cover - environment dependent
        raise RuntimeError(
            "ultralytics is required for the W-1 diagnostic; install it or point "
            "--weights at a checkpoint produced by the D13 pipeline"
        ) from error
    if not weights.is_file():
        raise FileNotFoundError(f"trained OBB weights not found: {weights}")

    model = YOLO(str(weights))
    model_names = getattr(model, "names", None)
    if isinstance(model_names, dict) and len(model_names) != len(OBB_CLASS_NAMES):
        raise RuntimeError(
            f"checkpoint has {len(model_names)} classes but the 5-stream taxonomy "
            f"expects {len(OBB_CLASS_NAMES)}"
        )

    predictions: dict[str, tuple[ObbBox, ...]] = {}
    total = len(entries)
    for index, (image_path, _label) in enumerate(entries, start=1):
        results = model.predict(
            source=str(image_path),
            conf=conf,
            iou=iou,
            imgsz=imgsz,
            device=device,
            verbose=False,
            stream=False,
        )
        boxes: list[ObbBox] = []
        for result in results:
            boxes.extend(_boxes_from_result(result, conf))
        predictions[image_path.name] = tuple(boxes)
        if index % 25 == 0 or index == total:
            print(f"  inference {index}/{total} images", flush=True)
    return predictions


def build_samples(
    entries: Sequence[tuple[Path, Path]],
    ground_truths: dict[str, tuple[ObbBox, ...]],
    predictions: dict[str, tuple[ObbBox, ...]],
) -> list[ObbEvaluationSample]:
    """Pair ground truth and predictions into evaluation samples."""

    return [
        ObbEvaluationSample(
            image=image.name,
            ground_truths=tuple(ground_truths.get(image.name, ())),
            predictions=tuple(predictions.get(image.name, ())),
        )
        for image, _label in entries
    ]


def collapse_to_single_class(
    samples: Sequence[ObbEvaluationSample],
) -> list[ObbEvaluationSample]:
    """Merge every stream into class ``0`` to measure pure localization."""

    return [
        ObbEvaluationSample(
            image=sample.image,
            ground_truths=tuple(
                ObbBox(0, box.corners, box.confidence) for box in sample.ground_truths
            ),
            predictions=tuple(
                ObbBox(0, box.corners, box.confidence) for box in sample.predictions
            ),
        )
        for sample in samples
    ]


# ---------------------------------------------------------------------------
# 3. Localization vs. classification: matching and the 5x5 confusion matrix
# ---------------------------------------------------------------------------


def match_sample(
    sample: ObbEvaluationSample,
    *,
    iou_threshold: float = IOU_THRESHOLD,
) -> tuple[list[tuple[int, int]], list[int], list[int]]:
    """Class-agnostic greedy matching of one image's predictions to its boxes.

    Predictions are consumed in descending confidence order and each one is
    snapped to the still-unmatched ground truth with the largest rotated IoU.
    The class labels do **not** participate, so a correct box with the wrong
    label still matches - that is exactly the split W-1 needs.
    """

    order = sorted(
        range(len(sample.predictions)),
        key=lambda index: -sample.predictions[index].confidence,
    )
    matched_gt: set[int] = set()
    pairs: list[tuple[int, int]] = []
    unmatched_predictions: list[int] = []
    for prediction_index in order:
        prediction = sample.predictions[prediction_index]
        best_index = -1
        best_iou = 0.0
        for ground_truth_index, ground_truth in enumerate(sample.ground_truths):
            if ground_truth_index in matched_gt:
                continue
            overlap = rotated_iou(prediction, ground_truth)
            if overlap > best_iou:
                best_iou = overlap
                best_index = ground_truth_index
        if best_index >= 0 and best_iou >= iou_threshold:
            matched_gt.add(best_index)
            pairs.append((best_index, prediction_index))
        else:
            unmatched_predictions.append(prediction_index)
    unmatched_ground_truths = [
        index for index in range(len(sample.ground_truths)) if index not in matched_gt
    ]
    return pairs, unmatched_ground_truths, unmatched_predictions


@dataclass(frozen=True)
class ConfusionMatrix:
    """``(n + 1) x (n + 1)`` detection confusion matrix with a background axis."""

    class_names: tuple[str, ...]
    counts: tuple[tuple[int, ...], ...]
    matched: int
    ground_truths: int
    predictions: int

    @property
    def background_index(self) -> int:
        """Index of the synthetic ``background`` row/column."""

        return len(self.class_names)

    @property
    def labels(self) -> tuple[str, ...]:
        """Row/column labels, background last."""

        return self.class_names + ("background",)

    def to_dict(self) -> dict[str, object]:
        """Return a JSON-serializable snapshot."""

        return {
            "labels": list(self.labels),
            "counts": [list(row) for row in self.counts],
            "matched": self.matched,
            "ground_truths": self.ground_truths,
            "predictions": self.predictions,
            "localization_recall": _round(self.matched / self.ground_truths)
            if self.ground_truths
            else None,
            "localization_precision": _round(self.matched / self.predictions)
            if self.predictions
            else None,
        }


def build_confusion_matrix(
    samples: Sequence[ObbEvaluationSample],
    *,
    class_names: Sequence[str] = OBB_CLASS_NAMES,
    iou_threshold: float = IOU_THRESHOLD,
) -> ConfusionMatrix:
    """Build the exact GT x prediction confusion matrix at ``IoU >= 0.5``."""

    names = tuple(class_names)
    size = len(names)
    counts = [[0] * (size + 1) for _ in range(size + 1)]
    matched = 0
    ground_truths = 0
    predictions = 0
    for sample in samples:
        pairs, unmatched_ground_truths, unmatched_predictions = match_sample(
            sample, iou_threshold=iou_threshold
        )
        ground_truths += len(sample.ground_truths)
        predictions += len(sample.predictions)
        matched += len(pairs)
        for ground_truth_index, prediction_index in pairs:
            counts[sample.ground_truths[ground_truth_index].class_id][
                sample.predictions[prediction_index].class_id
            ] += 1
        for ground_truth_index in unmatched_ground_truths:
            counts[sample.ground_truths[ground_truth_index].class_id][size] += 1
        for prediction_index in unmatched_predictions:
            counts[size][sample.predictions[prediction_index].class_id] += 1
    return ConfusionMatrix(
        class_names=names,
        counts=tuple(tuple(row) for row in counts),
        matched=matched,
        ground_truths=ground_truths,
        predictions=predictions,
    )


def per_class_statistics(confusion: ConfusionMatrix) -> list[dict[str, object]]:
    """Decompose every stream's error into localization vs. classification."""

    background = confusion.background_index
    statistics: list[dict[str, object]] = []
    for class_id, class_name in enumerate(confusion.class_names):
        row = confusion.counts[class_id]
        ground_truth = sum(row)
        predictions = sum(
            confusion.counts[row_index][class_id] for row_index in range(background + 1)
        )
        true_positives = row[class_id]
        missed = row[background]
        false_positives = predictions - true_positives
        background_fp = confusion.counts[background][class_id]
        false_positive_sources: dict[str, int] = {}
        for other_id, other_name in enumerate(confusion.class_names):
            if other_id == class_id:
                continue
            absorbed = confusion.counts[other_id][class_id]
            if absorbed:
                false_positive_sources[other_name] = absorbed
        if background_fp:
            false_positive_sources["background"] = background_fp
        misread_as: dict[str, int] = {
            other_name: row[other_id]
            for other_id, other_name in enumerate(confusion.class_names)
            if other_id != class_id and row[other_id]
        }
        dominant_source = (
            max(false_positive_sources, key=lambda name: false_positive_sources[name])
            if false_positive_sources
            else None
        )
        statistics.append(
            {
                "class_id": class_id,
                "class_name": class_name,
                "ground_truths": ground_truth,
                "predictions": predictions,
                "true_positives": true_positives,
                "false_positives": false_positives,
                "false_negatives": missed,
                "background_false_positives": background_fp,
                "cross_class_false_positives": false_positives - background_fp,
                "precision": _round(true_positives / predictions) if predictions else None,
                "recall": _round(true_positives / ground_truth) if ground_truth else None,
                "false_positive_rate": _round(false_positives / predictions)
                if predictions
                else None,
                "false_positive_sources": false_positive_sources,
                "dominant_false_positive_source": dominant_source,
                "ground_truth_misread_as": misread_as,
            }
        )
    return statistics


def residue_analysis(confusion: ConfusionMatrix) -> dict[str, object]:
    """Explain the ``residue_debris`` false-positive surplus in one payload."""

    residue_id = 0
    background = confusion.background_index
    row = confusion.counts[residue_id]
    predictions = sum(
        confusion.counts[row_index][residue_id] for row_index in range(background + 1)
    )
    ground_truth = sum(row)
    true_positives = row[residue_id]
    absorbed = {
        confusion.class_names[other_id]: row[other_id]
        for other_id in range(len(confusion.class_names))
        if other_id != residue_id and row[other_id]
    }
    return {
        "ground_truths": ground_truth,
        "predictions": predictions,
        "true_positives": true_positives,
        "spurious_predictions": confusion.counts[background][residue_id],
        "false_positives_on_other_streams": sum(
            confusion.counts[other_id][residue_id]
            for other_id in range(len(confusion.class_names))
            if other_id != residue_id
        ),
        "ground_truth_captured_by_other_streams": absorbed,
        "missed_ground_truths": row[background],
        "prediction_inflation": _round(predictions / ground_truth) if ground_truth else None,
        "precision": _round(true_positives / predictions) if predictions else None,
        "recall": _round(true_positives / ground_truth) if ground_truth else None,
    }


# ---------------------------------------------------------------------------
# 4. Average precision (Gate 4 harness) and payload assembly
# ---------------------------------------------------------------------------


def evaluate_ap(
    samples: Sequence[ObbEvaluationSample],
    *,
    class_names: Sequence[str] = OBB_CLASS_NAMES,
    iou_threshold: float = IOU_THRESHOLD,
) -> dict[str, object]:
    """Return the Gate 4 ``mAP@0.5`` payload for ``samples``."""

    report = evaluate_obb_samples(
        list(samples), class_names=class_names, iou_threshold=iou_threshold
    )
    payload = report.to_dict()
    payload["overall_map"] = _round(report.overall_map)
    return payload


def build_diagnostic_payload(
    *,
    weights: Path = DEFAULT_OBB_WEIGHTS,
    dataset_root: Path = DEFAULT_OBB_DATASET,
    split: str = "val",
    conf: float = DEFAULT_CONF,
    iou: float = DEFAULT_NMS_IOU,
    imgsz: int = 640,
    device: str = "cpu",
    max_images: int | None = None,
    search_root: Path = data_root(),
    skip_artifacts: bool = False,
) -> dict[str, object]:
    """Run the full W-1 diagnostic and return the JSON payload."""

    payload: dict[str, object] = {
        "schema_version": DIAG_SCHEMA_VERSION,
        "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "readonly": True,
        "config": {
            "weights": str(weights),
            "dataset_root": str(dataset_root),
            "split": split,
            "conf": conf,
            "nms_iou": iou,
            "imgsz": imgsz,
            "device": device,
            "max_images": max_images,
            "iou_threshold": IOU_THRESHOLD,
            "class_names": list(OBB_CLASS_NAMES),
        },
    }

    print("[1/4] scanning existing training artifacts", flush=True)
    if skip_artifacts:
        payload["artifacts"] = {"skipped": True}
    else:
        payload["artifacts"] = find_training_artifacts(search_root)
    payload["checkpoint"] = read_checkpoint_metadata(weights)

    print("[2/4] index + ground truth", flush=True)
    entries = index_split(dataset_root, split, max_images=max_images)
    ground_truths = load_ground_truths(entries)
    payload["dataset"] = {
        "images": len(entries),
        "ground_truths": sum(len(boxes) for boxes in ground_truths.values()),
        "ground_truth_class_counts": {
            name: sum(
                1
                for boxes in ground_truths.values()
                for box in boxes
                if box.class_id == class_id
            )
            for class_id, name in enumerate(OBB_CLASS_NAMES)
        },
    }

    print("[3/4] running best.pt inference (read only)", flush=True)
    started = time.perf_counter()
    predictions = run_predictions(
        entries,
        weights=weights,
        conf=conf,
        iou=iou,
        imgsz=imgsz,
        device=device,
    )
    elapsed = time.perf_counter() - started
    payload["inference"] = {
        "seconds": _round(elapsed, 3),
        "seconds_per_image": _round(elapsed / len(entries), 4),
        "predictions": sum(len(boxes) for boxes in predictions.values()),
    }

    print("[4/4] scoring AP / confusion matrix", flush=True)
    samples = build_samples(entries, ground_truths, predictions)
    payload["per_class_ap"] = evaluate_ap(samples)
    payload["class_agnostic"] = evaluate_ap(
        collapse_to_single_class(samples), class_names=("all_streams",)
    )
    confusion = build_confusion_matrix(samples)
    payload["confusion"] = confusion.to_dict()
    payload["per_class"] = per_class_statistics(confusion)
    payload["residue_debris"] = residue_analysis(confusion)

    diagonal = sum(
        confusion.counts[index][index] for index in range(len(confusion.class_names))
    )
    payload["summary"] = {
        "class_agnostic_ap50": payload["class_agnostic"]["overall_map"],  # type: ignore[index]
        "classwise_map50": payload["per_class_ap"]["overall_map"],  # type: ignore[index]
        "localization_recall": _round(confusion.matched / confusion.ground_truths)
        if confusion.ground_truths
        else None,
        "localization_precision": _round(confusion.matched / confusion.predictions)
        if confusion.predictions
        else None,
        "classification_accuracy_when_localized": _round(diagonal / confusion.matched)
        if confusion.matched
        else None,
        "matched_boxes": confusion.matched,
        "ground_truths": confusion.ground_truths,
        "predictions": confusion.predictions,
    }
    return payload


# ---------------------------------------------------------------------------
# 5. CLI
# ---------------------------------------------------------------------------


def print_summary(payload: dict[str, object]) -> None:
    """Print the terse console summary (details live in the Markdown report)."""

    summary = cast(dict[str, Any], payload.get("summary") or {})
    confusion = cast(dict[str, Any], payload.get("confusion") or {})
    per_class = cast(list[dict[str, Any]], payload.get("per_class") or [])
    print("")
    print("W-1 diagnostic summary")
    print(f"  class-agnostic AP@0.5 : {_percent(summary.get('class_agnostic_ap50'))}")
    print(f"  5-stream mAP@0.5      : {_percent(summary.get('classwise_map50'))}")
    print(f"  localization recall   : {_percent(summary.get('localization_recall'))}")
    print(f"  localization precision: {_percent(summary.get('localization_precision'))}")
    print(
        "  class accuracy (IoU)  : "
        f"{_percent(summary.get('classification_accuracy_when_localized'))}"
    )
    print("")
    print(f"  {'stream':<17}{'prec':>9}{'GT':>6}{'pred':>7}{'TP':>6}{'FP':>7}{'FPR':>8}")
    for row in per_class:
        print(
            f"  {row['class_name']:<17}{_percent(row['precision']):>9}"
            f"{row['ground_truths']:>6}{row['predictions']:>7}"
            f"{row['true_positives']:>6}{row['false_positives']:>7}"
            f"{_percent(row['false_positive_rate']):>8}"
        )
    print("")
    labels = cast(list[str], confusion.get("labels") or [])
    if labels:
        counts = cast(list[list[int]], confusion["counts"])
        print(f"  confusion (gt rows x pred cols): {', '.join(labels)}")
        for label, row in zip(labels, counts):
            print(f"    {label:<17}{' '.join(f'{value:>6}' for value in row)}")


def main(argv: list[str] | None = None) -> int:
    """Run the W-1 diagnostic and persist the JSON evidence."""

    parser = argparse.ArgumentParser(
        description="Read-only Week 6 / W-1 YOLO11-OBB pre-retraining diagnostic.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--weights", type=Path, default=DEFAULT_OBB_WEIGHTS)
    parser.add_argument("--dataset", type=Path, default=DEFAULT_OBB_DATASET)
    parser.add_argument("--split", type=str, default="val")
    parser.add_argument("--conf", type=float, default=DEFAULT_CONF)
    parser.add_argument("--iou", type=float, default=DEFAULT_NMS_IOU)
    parser.add_argument("--imgsz", type=int, default=640)
    parser.add_argument("--device", type=str, default="cpu")
    parser.add_argument("--max-images", type=int, default=None)
    parser.add_argument("--search-root", type=Path, default=data_root())
    parser.add_argument("--skip-artifacts", action="store_true")
    parser.add_argument(
        "--json-out",
        type=Path,
        default=REPO_ROOT / "simulation" / "reports" / "w6_d1_obb_diagnostic.json",
    )
    args = parser.parse_args(argv)

    if args.json_out.suffix.lower() != ".json":
        raise SystemExit(f"--json-out must be a .json path, got {args.json_out}")

    payload = build_diagnostic_payload(
        weights=args.weights,
        dataset_root=args.dataset,
        split=args.split,
        conf=args.conf,
        iou=args.iou,
        imgsz=args.imgsz,
        device=args.device,
        max_images=args.max_images,
        search_root=args.search_root,
        skip_artifacts=args.skip_artifacts,
    )
    args.json_out.parent.mkdir(parents=True, exist_ok=True)
    args.json_out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print_summary(payload)
    print("")
    print(f"JSON evidence written to {args.json_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
