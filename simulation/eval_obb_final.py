"""D20 - Final YOLO11n-OBB evaluation (`mAP@0.5`) and Gate 4 reporting.

The harness evaluates oriented bounding boxes with the roadmap's final accuracy
gate, ``mAP@0.5 >= 82%``:

1. ground truth comes from YOLO OBB label files (``class x1 y1 ... x4 y4`` in
   normalized image coordinates) and predictions come from the D14
   :class:`~simulation.inference_obb.OBBInferenceEngine` running the trained
   YOLO11n-OBB weights;
2. every prediction is matched greedily (by confidence) to an unused ground
   truth of the same class with rotated ``IoU >= 0.5``; rotated IoU is computed
   with Sutherland-Hodgman convex clipping and the shoelace area;
3. per-class precision/recall is integrated with 101-point interpolation and
   ``mAP@0.5`` is the mean AP over classes that carry ground truth;
4. :func:`verify_gate` passes only when ``mAP@0.5 >= 0.82`` **and** the report
   comes from the real weights. When the weights/dataset are missing or the
   machine is offline, :func:`build_deterministic_evaluation` runs the harness on
   a fixed synthetic set and reports ``is_mock = True`` with an explicit
   provenance string - no model metric is ever fabricated;
5. :func:`write_gate4_report` and :func:`write_week4_summary` render the Gate 4
   evidence deterministically.

Public API (handoff for Reza's Gate 4 review):

- :data:`OBB_SCHEMA_VERSION`, :data:`GATE_MAP50_THRESHOLD`,
  :data:`IOU_THRESHOLD`, :data:`AP_INTERPOLATION_POINTS`, :data:`OBB_CLASS_NAMES`,
  :data:`DEFAULT_OBB_WEIGHTS`, :data:`DEFAULT_OBB_DATASET`
- :class:`ObbBox`, :class:`ObbEvaluationSample`, :class:`ClassAveragePrecision`,
  :class:`ObbEvaluationReport`, :class:`GateCheck`, :class:`PytestEvidence`
- :func:`rotated_iou`, :func:`evaluate_obb_samples`,
  :func:`evaluate_obb_predictions`, :func:`verify_gate`,
  :func:`load_obb_label_file`, :func:`run_real_evaluation`,
  :func:`build_deterministic_evaluation`, :func:`run_final_evaluation`,
  :func:`write_gate4_report`, :func:`write_week4_summary`

The module writes Markdown/JSON evidence only and never creates a database.
"""

from __future__ import annotations

import argparse
import json
import math
import random
from collections.abc import Iterable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Final, Sequence, cast

from simulation.paths import data_path

__all__ = [
    "AP_INTERPOLATION_POINTS",
    "DEFAULT_OBB_DATASET",
    "DEFAULT_OBB_WEIGHTS",
    "GATE_MAP50_THRESHOLD",
    "IOU_THRESHOLD",
    "OBB_CLASS_NAMES",
    "OBB_SCHEMA_VERSION",
    "ClassAveragePrecision",
    "GateCheck",
    "ObbBox",
    "ObbEvaluationReport",
    "ObbEvaluationSample",
    "PytestEvidence",
    "build_deterministic_evaluation",
    "evaluate_obb_predictions",
    "evaluate_obb_samples",
    "load_obb_label_file",
    "rotated_iou",
    "run_final_evaluation",
    "run_real_evaluation",
    "verify_gate",
    "write_gate4_report",
    "write_week4_summary",
]

# ---------------------------------------------------------------------------
# Roadmap constants
# ---------------------------------------------------------------------------

#: D20 evaluation/report schema version.
OBB_SCHEMA_VERSION: Final[str] = "d20.1"

#: Gate 4 final OBB accuracy requirement.
GATE_MAP50_THRESHOLD: Final[float] = 0.82

#: COCO-style IoU threshold for ``mAP@0.5``.
IOU_THRESHOLD: Final[float] = 0.5

#: Interpolation points used by the average-precision integral.
AP_INTERPOLATION_POINTS: Final[int] = 101

#: Five operational streams in class-id order.
OBB_CLASS_NAMES: Final[tuple[str, ...]] = (
    "residue_debris",
    "rigid_plastics",
    "soft_plastics",
    "cardboard_paper",
    "metals",
)

#: Trained YOLO11n-OBB weights (``TRACESORT_DATA_DIR`` or repo fallback).
DEFAULT_OBB_WEIGHTS: Final[Path] = data_path("models", "yolo11n_obb_v34", "best.pt")

#: OBB dataset root (``images/<split>`` and ``labels/<split>``).
DEFAULT_OBB_DATASET: Final[Path] = data_path("datasets", "taco_v34", "obb")

_IMAGE_SUFFIXES: Final[frozenset[str]] = frozenset(
    {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
)
_GEOMETRY_EPSILON: Final[float] = 1e-12


def _as_float(value: object, name: str) -> float:
    """Return ``value`` as a finite float, else raise ``ValueError``."""

    if isinstance(value, bool):
        raise ValueError(f"{name} must be a finite number")
    try:
        number = float(cast(float, value))
    except (TypeError, ValueError) as error:
        raise ValueError(f"{name} must be a finite number") from error
    if not math.isfinite(number):
        raise ValueError(f"{name} must be a finite number")
    return number


def _as_int(value: object, name: str, *, minimum: int = 0) -> int:
    """Return ``value`` as an integer ``>= minimum``, else raise ``ValueError``."""

    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer")
    if value < minimum:
        raise ValueError(f"{name} must be >= {minimum}")
    return value


def _as_corners(values: object, name: str = "corners") -> tuple[float, ...]:
    """Validate eight normalized corner coordinates."""

    try:
        items = tuple(cast(Iterable[object], values))
    except TypeError as error:
        raise ValueError(f"{name} must be an 8-element sequence") from error
    if len(items) != 8:
        raise ValueError(f"{name} must contain exactly 8 values")
    corners = tuple(_as_float(item, name) for item in items)
    if any(value < -0.05 or value > 1.05 for value in corners):
        raise ValueError(f"{name} must be normalized image coordinates")
    return corners


# ---------------------------------------------------------------------------
# Oriented boxes and rotated IoU
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ObbBox:
    """One oriented box in normalized image coordinates."""

    class_id: int
    corners: tuple[float, ...]
    confidence: float = 1.0

    def __post_init__(self) -> None:
        object.__setattr__(self, "class_id", _as_int(self.class_id, "class_id"))
        if self.class_id >= len(OBB_CLASS_NAMES):
            raise ValueError(f"class_id must be in 0..{len(OBB_CLASS_NAMES) - 1}")
        object.__setattr__(self, "corners", _as_corners(self.corners))
        confidence = _as_float(self.confidence, "confidence")
        if confidence <= 0.0 or confidence > 1.0:
            raise ValueError("confidence must be in (0, 1]")
        object.__setattr__(self, "confidence", confidence)

    def polygon(self) -> tuple[tuple[float, float], ...]:
        """Return the four ``(x, y)`` corners in order."""

        return tuple(
            (self.corners[index], self.corners[index + 1]) for index in range(0, 8, 2)
        )

    def to_dict(self) -> dict[str, object]:
        """Return a JSON-serializable snapshot."""

        return {
            "class_id": self.class_id,
            "corners": list(self.corners),
            "confidence": self.confidence,
        }


def _polygon_area(polygon: Sequence[tuple[float, float]]) -> float:
    """Return the absolute shoelace area of a simple polygon."""

    if len(polygon) < 3:
        return 0.0
    total = 0.0
    for index, (x_curr, y_curr) in enumerate(polygon):
        x_next, y_next = polygon[(index + 1) % len(polygon)]
        total += x_curr * y_next - x_next * y_curr
    return abs(total) * 0.5


def _cross(
    origin: tuple[float, float], first: tuple[float, float], second: tuple[float, float]
) -> float:
    """Return ``(first - origin) x (second - origin)``."""

    return (first[0] - origin[0]) * (second[1] - origin[1]) - (first[1] - origin[1]) * (
        second[0] - origin[0]
    )


def _clip_polygon(
    subject: Sequence[tuple[float, float]],
    clip: Sequence[tuple[float, float]],
) -> list[tuple[float, float]]:
    """Sutherland-Hodgman clipping of ``subject`` by the convex ``clip`` polygon."""

    if len(subject) < 3 or len(clip) < 3:
        return []
    signed_area = 0.0
    for index, (x_curr, y_curr) in enumerate(clip):
        x_next, y_next = clip[(index + 1) % len(clip)]
        signed_area += x_curr * y_next - x_next * y_curr
    orientation = 1.0 if signed_area >= 0.0 else -1.0

    output: list[tuple[float, float]] = list(subject)
    for edge_index in range(len(clip)):
        if not output:
            break
        start = clip[edge_index]
        end = clip[(edge_index + 1) % len(clip)]

        def inside(point: tuple[float, float]) -> bool:
            return orientation * _cross(start, end, point) >= -_GEOMETRY_EPSILON

        def intersection(
            first: tuple[float, float], second: tuple[float, float]
        ) -> tuple[float, float]:
            d_first = _cross(start, end, first)
            d_second = _cross(start, end, second)
            denominator = d_first - d_second
            if abs(denominator) < _GEOMETRY_EPSILON:
                return second
            t = d_first / denominator
            return (
                first[0] + t * (second[0] - first[0]),
                first[1] + t * (second[1] - first[1]),
            )

        input_list = output
        output = []
        previous = input_list[-1]
        for current in input_list:
            if inside(current):
                if not inside(previous):
                    output.append(intersection(previous, current))
                output.append(current)
            elif inside(previous):
                output.append(intersection(previous, current))
            previous = current
    return output


def rotated_iou(first: ObbBox, second: ObbBox) -> float:
    """Return the rotated intersection-over-union of two oriented boxes."""

    if not isinstance(first, ObbBox) or not isinstance(second, ObbBox):
        raise ValueError("rotated_iou expects two ObbBox records")
    first_polygon = first.polygon()
    second_polygon = second.polygon()
    area_first = _polygon_area(first_polygon)
    area_second = _polygon_area(second_polygon)
    if area_first <= 0.0 or area_second <= 0.0:
        return 0.0
    intersection = _polygon_area(_clip_polygon(first_polygon, second_polygon))
    union = area_first + area_second - intersection
    if union <= 0.0:
        return 0.0
    return max(0.0, min(1.0, intersection / union))


# ---------------------------------------------------------------------------
# Evaluation records
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ObbEvaluationSample:
    """One image's ground-truth and predicted oriented boxes."""

    image: str
    ground_truths: tuple[ObbBox, ...] = ()
    predictions: tuple[ObbBox, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.image, str) or not self.image:
            raise ValueError("image must be a non-empty string")
        for name in ("ground_truths", "predictions"):
            values = tuple(getattr(self, name))
            if not all(isinstance(box, ObbBox) for box in values):
                raise ValueError(f"{name} must contain ObbBox records")
            object.__setattr__(self, name, values)

    def to_dict(self) -> dict[str, object]:
        """Return a JSON-serializable snapshot."""

        return {
            "image": self.image,
            "ground_truths": [box.to_dict() for box in self.ground_truths],
            "predictions": [box.to_dict() for box in self.predictions],
        }


@dataclass(frozen=True)
class ClassAveragePrecision:
    """Per-class average precision at the configured IoU threshold."""

    class_id: int
    class_name: str
    average_precision: float | None
    ground_truth_count: int
    prediction_count: int
    true_positives: int
    false_positives: int

    def __post_init__(self) -> None:
        object.__setattr__(self, "class_id", _as_int(self.class_id, "class_id"))
        if not isinstance(self.class_name, str):
            raise ValueError("class_name must be a string")
        if self.average_precision is not None:
            precision = _as_float(self.average_precision, "average_precision")
            if not 0.0 <= precision <= 1.0:
                raise ValueError("average_precision must be in [0, 1]")
            object.__setattr__(self, "average_precision", precision)
        for name in (
            "ground_truth_count",
            "prediction_count",
            "true_positives",
            "false_positives",
        ):
            object.__setattr__(self, name, _as_int(getattr(self, name), name))

    def to_dict(self) -> dict[str, object]:
        """Return a JSON-serializable snapshot."""

        return {
            "class_id": self.class_id,
            "class_name": self.class_name,
            "average_precision": self.average_precision,
            "ground_truth_count": self.ground_truth_count,
            "prediction_count": self.prediction_count,
            "true_positives": self.true_positives,
            "false_positives": self.false_positives,
        }


@dataclass(frozen=True)
class ObbEvaluationReport:
    """Frozen final-OBB evaluation report (``mAP@0.5`` and provenance)."""

    schema_version: str
    iou_threshold: float
    class_names: tuple[str, ...]
    per_class: tuple[ClassAveragePrecision, ...]
    overall_map: float
    sample_count: int
    ground_truth_count: int
    prediction_count: int
    is_mock: bool
    provenance: str
    weights_path: str | None = None
    dataset_path: str | None = None

    def __post_init__(self) -> None:
        if self.schema_version != OBB_SCHEMA_VERSION:
            raise ValueError(f"schema_version must be {OBB_SCHEMA_VERSION!r}")
        threshold = _as_float(self.iou_threshold, "iou_threshold")
        if not 0.0 < threshold <= 1.0:
            raise ValueError("iou_threshold must be in (0, 1]")
        object.__setattr__(self, "iou_threshold", threshold)
        names = tuple(self.class_names)
        if not names or not all(isinstance(name, str) for name in names):
            raise ValueError("class_names must be a non-empty tuple of strings")
        object.__setattr__(self, "class_names", names)
        per_class = tuple(self.per_class)
        if not all(isinstance(item, ClassAveragePrecision) for item in per_class):
            raise ValueError("per_class must contain ClassAveragePrecision records")
        object.__setattr__(self, "per_class", per_class)
        overall = _as_float(self.overall_map, "overall_map")
        if not 0.0 <= overall <= 1.0:
            raise ValueError("overall_map must be in [0, 1]")
        object.__setattr__(self, "overall_map", overall)
        for name in ("sample_count", "ground_truth_count", "prediction_count"):
            object.__setattr__(self, name, _as_int(getattr(self, name), name))
        if not isinstance(self.is_mock, bool):
            raise ValueError("is_mock must be a bool")
        if not isinstance(self.provenance, str) or not self.provenance:
            raise ValueError("provenance must be a non-empty string")
        for name in ("weights_path", "dataset_path"):
            value = getattr(self, name)
            if value is not None and not isinstance(value, str):
                raise ValueError(f"{name} must be a string or None")

    def to_dict(self) -> dict[str, object]:
        """Return a JSON-safe report payload."""

        return {
            "schema_version": self.schema_version,
            "iou_threshold": self.iou_threshold,
            "class_names": list(self.class_names),
            "per_class": [item.to_dict() for item in self.per_class],
            "overall_map": self.overall_map,
            "sample_count": self.sample_count,
            "ground_truth_count": self.ground_truth_count,
            "prediction_count": self.prediction_count,
            "is_mock": self.is_mock,
            "provenance": self.provenance,
            "weights_path": self.weights_path,
            "dataset_path": self.dataset_path,
        }


@dataclass(frozen=True)
class GateCheck:
    """Frozen Gate 4 decision for one evaluation report."""

    threshold: float
    measured_map: float
    accuracy_passed: bool
    provenance_passed: bool
    passed: bool
    detail: str

    def __post_init__(self) -> None:
        threshold = _as_float(self.threshold, "threshold")
        measured = _as_float(self.measured_map, "measured_map")
        if not 0.0 <= measured <= 1.0:
            raise ValueError("measured_map must be in [0, 1]")
        object.__setattr__(self, "threshold", threshold)
        object.__setattr__(self, "measured_map", measured)
        for name in ("accuracy_passed", "provenance_passed", "passed"):
            if not isinstance(getattr(self, name), bool):
                raise ValueError(f"{name} must be a bool")
        if not isinstance(self.detail, str):
            raise ValueError("detail must be a string")

    def to_dict(self) -> dict[str, object]:
        """Return a JSON-serializable snapshot."""

        return {
            "threshold": self.threshold,
            "measured_map": self.measured_map,
            "accuracy_passed": self.accuracy_passed,
            "provenance_passed": self.provenance_passed,
            "passed": self.passed,
            "detail": self.detail,
        }


@dataclass(frozen=True)
class PytestEvidence:
    """Exact pytest outcome attached to the Gate 4 report."""

    passed: int
    failed: int = 0
    skipped: int = 0
    command: str = "python -m pytest -q"

    def __post_init__(self) -> None:
        for name in ("passed", "failed", "skipped"):
            object.__setattr__(self, name, _as_int(getattr(self, name), name))
        if not isinstance(self.command, str) or not self.command:
            raise ValueError("command must be a non-empty string")

    def to_dict(self) -> dict[str, object]:
        """Return a JSON-serializable snapshot."""

        return {
            "passed": self.passed,
            "failed": self.failed,
            "skipped": self.skipped,
            "command": self.command,
        }


# ---------------------------------------------------------------------------
# Average precision
# ---------------------------------------------------------------------------


def _average_precision(
    records: Sequence[tuple[float, bool]], ground_truth_count: int
) -> float | None:
    """Return 101-point interpolated AP for one class, or ``None`` without GT."""

    if ground_truth_count <= 0:
        return None
    if not records:
        return 0.0
    ordered = sorted(records, key=lambda record: -record[0])
    true_positives = 0
    false_positives = 0
    recalls: list[float] = []
    precisions: list[float] = []
    for _confidence, is_true_positive in ordered:
        if is_true_positive:
            true_positives += 1
        else:
            false_positives += 1
        recalls.append(true_positives / float(ground_truth_count))
        precisions.append(true_positives / float(true_positives + false_positives))
    for index in range(len(precisions) - 2, -1, -1):
        precisions[index] = max(precisions[index], precisions[index + 1])
    total = 0.0
    for step in range(AP_INTERPOLATION_POINTS):
        recall_level = step / float(AP_INTERPOLATION_POINTS - 1)
        best = 0.0
        for recall, precision in zip(recalls, precisions):
            if recall >= recall_level and precision > best:
                best = precision
        total += best
    return total / float(AP_INTERPOLATION_POINTS)


def evaluate_obb_samples(
    samples: Sequence[ObbEvaluationSample],
    *,
    class_names: Sequence[str] = OBB_CLASS_NAMES,
    iou_threshold: float = IOU_THRESHOLD,
) -> ObbEvaluationReport:
    """Evaluate oriented-box samples and return the class-wise ``mAP@0.5``."""

    names = tuple(class_names)
    if not names or not all(isinstance(name, str) for name in names):
        raise ValueError("class_names must be a non-empty tuple of strings")
    threshold = _as_float(iou_threshold, "iou_threshold")
    if not 0.0 < threshold <= 1.0:
        raise ValueError("iou_threshold must be in (0, 1]")
    records = tuple(samples)
    if not records:
        raise ValueError("at least one evaluation sample is required")
    if not all(isinstance(sample, ObbEvaluationSample) for sample in records):
        raise ValueError("samples must contain ObbEvaluationSample records")

    per_class: list[ClassAveragePrecision] = []
    total_ground_truths = 0
    total_predictions = 0
    for class_id, class_name in enumerate(names):
        ground_truth_count = 0
        prediction_count = 0
        true_positives = 0
        false_positives = 0
        class_records: list[tuple[float, bool]] = []
        for sample in records:
            ground_truths = [
                box for box in sample.ground_truths if box.class_id == class_id
            ]
            predictions = sorted(
                (box for box in sample.predictions if box.class_id == class_id),
                key=lambda box: -box.confidence,
            )
            ground_truth_count += len(ground_truths)
            prediction_count += len(predictions)
            matched = [False] * len(ground_truths)
            for prediction in predictions:
                best_index = -1
                best_iou = 0.0
                for index, ground_truth in enumerate(ground_truths):
                    if matched[index]:
                        continue
                    iou = rotated_iou(prediction, ground_truth)
                    if iou > best_iou:
                        best_iou = iou
                        best_index = index
                if best_index >= 0 and best_iou >= threshold:
                    matched[best_index] = True
                    true_positives += 1
                    class_records.append((prediction.confidence, True))
                else:
                    false_positives += 1
                    class_records.append((prediction.confidence, False))
        total_ground_truths += ground_truth_count
        total_predictions += prediction_count
        per_class.append(
            ClassAveragePrecision(
                class_id=class_id,
                class_name=class_name,
                average_precision=_average_precision(class_records, ground_truth_count),
                ground_truth_count=ground_truth_count,
                prediction_count=prediction_count,
                true_positives=true_positives,
                false_positives=false_positives,
            )
        )

    measured = [
        item.average_precision
        for item in per_class
        if item.average_precision is not None
    ]
    overall = sum(measured) / len(measured) if measured else 0.0
    return ObbEvaluationReport(
        schema_version=OBB_SCHEMA_VERSION,
        iou_threshold=threshold,
        class_names=names,
        per_class=tuple(per_class),
        overall_map=overall,
        sample_count=len(records),
        ground_truth_count=total_ground_truths,
        prediction_count=total_predictions,
        is_mock=False,
        provenance="provided_obb_samples",
    )


def evaluate_obb_predictions(
    ground_truths: dict[str, Sequence[ObbBox]],
    predictions: dict[str, Sequence[ObbBox]],
    *,
    class_names: Sequence[str] = OBB_CLASS_NAMES,
    iou_threshold: float = IOU_THRESHOLD,
) -> ObbEvaluationReport:
    """Evaluate per-image ground-truth/prediction dictionaries."""

    if not isinstance(ground_truths, dict) or not isinstance(predictions, dict):
        raise ValueError("ground_truths and predictions must be dictionaries")
    images = sorted(set(ground_truths) | set(predictions))
    samples = [
        ObbEvaluationSample(
            image=image,
            ground_truths=tuple(ground_truths.get(image, ())),
            predictions=tuple(predictions.get(image, ())),
        )
        for image in images
    ]
    return evaluate_obb_samples(
        samples, class_names=class_names, iou_threshold=iou_threshold
    )


def verify_gate(
    report: ObbEvaluationReport,
    *,
    threshold: float = GATE_MAP50_THRESHOLD,
    require_real_weights: bool = True,
) -> GateCheck:
    """Verify the Gate 4 ``mAP@0.5`` requirement and provenance."""

    if not isinstance(report, ObbEvaluationReport):
        raise ValueError("report must be an ObbEvaluationReport")
    limit = _as_float(threshold, "threshold")
    accuracy_passed = report.overall_map >= limit
    provenance_passed = True if not require_real_weights else not report.is_mock
    passed = accuracy_passed and provenance_passed
    parts = [
        f"measured mAP@0.5 = {report.overall_map * 100.0:.2f}% "
        f"(threshold {limit * 100.0:.2f}%)"
    ]
    if accuracy_passed:
        parts.append("accuracy gate passed")
    else:
        parts.append(
            f"accuracy shortfall {max(0.0, limit - report.overall_map) * 100.0:.2f}%"
        )
    if require_real_weights:
        if provenance_passed:
            parts.append(f"provenance verified ({report.provenance})")
        else:
            parts.append(
                f"provenance rejected: report is_mock={report.is_mock} "
                f"({report.provenance})"
            )
    else:
        parts.append("provenance not required")
    return GateCheck(
        threshold=limit,
        measured_map=report.overall_map,
        accuracy_passed=accuracy_passed,
        provenance_passed=provenance_passed,
        passed=passed,
        detail="; ".join(parts),
    )


# ---------------------------------------------------------------------------
# Dataset loading and real-weights evaluation
# ---------------------------------------------------------------------------


def load_obb_label_file(
    path: Path | str,
    *,
    class_names: Sequence[str] = OBB_CLASS_NAMES,
) -> tuple[ObbBox, ...]:
    """Read one YOLO OBB label file as ground-truth ``ObbBox`` records."""

    source = path if isinstance(path, Path) else Path(path)
    names = tuple(class_names)
    boxes: list[ObbBox] = []
    for line_number, line in enumerate(
        source.read_text(encoding="utf-8").splitlines(), start=1
    ):
        stripped = line.strip()
        if not stripped:
            continue
        parts = stripped.split()
        if len(parts) != 9:
            raise ValueError(
                f"{source.name}:{line_number} must contain 9 fields "
                f"(class + 8 normalized corners)"
            )
        try:
            class_id = int(parts[0])
        except ValueError as error:
            raise ValueError(
                f"{source.name}:{line_number} has a non-integer class"
            ) from error
        if class_id < 0 or class_id >= len(names):
            raise ValueError(
                f"{source.name}:{line_number} class {class_id} is outside 0..{len(names) - 1}"
            )
        try:
            corners = _as_corners(tuple(float(value) for value in parts[1:]))
        except ValueError as error:
            raise ValueError(f"{source.name}:{line_number}: {error}") from error
        boxes.append(ObbBox(class_id, corners, 1.0))
    return tuple(boxes)


def _boxes_from_result(result: object, conf_threshold: float) -> list[ObbBox]:
    """Extract normalized oriented boxes from one Ultralytics OBB result."""

    obb = getattr(result, "obb", None)
    if obb is None:
        return []
    confidences = getattr(obb, "conf", None)
    classes = getattr(obb, "cls", None)
    if confidences is None or classes is None:
        return []
    confidence_array = confidences.cpu().numpy().astype(float).reshape(-1)
    class_array = classes.cpu().numpy().astype(int).reshape(-1)
    normalized = getattr(obb, "xyxyxyxn", None)
    if normalized is not None:
        corner_array = normalized.cpu().numpy().astype(float).reshape(-1, 8)
    else:
        pixels = getattr(obb, "xyxyxyxy", None)
        if pixels is None:
            return []
        corner_array = pixels.cpu().numpy().astype(float).reshape(-1, 8).copy()
        height, width = getattr(result, "orig_shape", (1, 1))
        corner_array[:, 0::2] /= max(1.0, float(width))
        corner_array[:, 1::2] /= max(1.0, float(height))
    boxes: list[ObbBox] = []
    for corners, confidence, class_id in zip(
        corner_array, confidence_array, class_array
    ):
        if confidence < conf_threshold:
            continue
        if class_id < 0 or class_id >= len(OBB_CLASS_NAMES):
            continue
        clipped = tuple(min(1.0, max(0.0, float(value))) for value in corners)
        boxes.append(ObbBox(int(class_id), clipped, float(confidence)))
    return boxes


def _predict_with_engine(
    engine: object,
    image_path: Path,
    *,
    conf: float,
    iou: float,
    imgsz: int,
    device: str,
) -> list[ObbBox]:
    """Run the loaded D14 model at the requested image size and return OBB boxes."""

    model = getattr(engine, "_model", None)
    if model is None:
        raise RuntimeError("the OBB inference engine is not loaded with real weights")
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
    return boxes


def run_real_evaluation(
    weights_path: Path | str = DEFAULT_OBB_WEIGHTS,
    dataset_root: Path | str = DEFAULT_OBB_DATASET,
    *,
    split: str = "val",
    conf: float = 0.01,
    iou: float = 0.45,
    imgsz: int = 640,
    device: str = "cpu",
    max_images: int | None = None,
    iou_threshold: float = IOU_THRESHOLD,
) -> ObbEvaluationReport:
    """Evaluate the trained YOLO11n-OBB weights against the on-disk OBB split."""

    weights = weights_path if isinstance(weights_path, Path) else Path(weights_path)
    root = dataset_root if isinstance(dataset_root, Path) else Path(dataset_root)
    if not weights.is_file():
        raise FileNotFoundError(f"trained OBB weights not found: {weights}")
    images_dir = root / "images" / split
    labels_dir = root / "labels" / split
    if not images_dir.is_dir():
        raise FileNotFoundError(f"OBB image split not found: {images_dir}")
    image_paths = sorted(
        path
        for path in images_dir.iterdir()
        if path.is_file() and path.suffix.lower() in _IMAGE_SUFFIXES
    )
    if max_images is not None:
        limit = _as_int(max_images, "max_images", minimum=1)
        image_paths = image_paths[:limit]
    if not image_paths:
        raise FileNotFoundError(f"no images found in {images_dir}")

    from .inference_obb import OBBInferenceEngine

    engine = OBBInferenceEngine(weights_path=weights, conf=conf, iou=iou, device=device)
    if bool(getattr(engine, "mock", False)):
        raise RuntimeError(
            "OBBInferenceEngine fell back to mock mode; real weights are required"
        )

    samples: list[ObbEvaluationSample] = []
    for image_path in image_paths:
        label_path = labels_dir / f"{image_path.stem}.txt"
        ground_truths: tuple[ObbBox, ...] = (
            load_obb_label_file(label_path) if label_path.is_file() else ()
        )
        predictions = tuple(
            _predict_with_engine(
                engine, image_path, conf=conf, iou=iou, imgsz=imgsz, device=device
            )
        )
        samples.append(
            ObbEvaluationSample(
                image=image_path.name,
                ground_truths=ground_truths,
                predictions=predictions,
            )
        )

    report = evaluate_obb_samples(samples, iou_threshold=iou_threshold)
    return replace(
        report,
        is_mock=False,
        provenance="yolo11n_obb_v34_weights",
        weights_path=str(weights),
        dataset_path=str(root),
    )


# ---------------------------------------------------------------------------
# Deterministic fallback harness
# ---------------------------------------------------------------------------


def _rectangle_corners(
    center_x: float,
    center_y: float,
    width: float,
    height: float,
    angle_rad: float,
) -> tuple[float, ...]:
    """Return the 8 normalized coordinates of a rotated rectangle."""

    cos_angle = math.cos(angle_rad)
    sin_angle = math.sin(angle_rad)
    half_width = width / 2.0
    half_height = height / 2.0
    local = (
        (-half_width, -half_height),
        (half_width, -half_height),
        (half_width, half_height),
        (-half_width, half_height),
    )
    values: list[float] = []
    for local_x, local_y in local:
        values.append(center_x + cos_angle * local_x - sin_angle * local_y)
        values.append(center_y + sin_angle * local_x + cos_angle * local_y)
    return tuple(values)


#: Fixed synthetic scene layout: two classes per image, 8 images.
_SYNTHETIC_LAYOUT: Final[tuple[tuple[int, int], ...]] = (
    (1, 2),
    (0, 3),
    (1, 4),
    (2, 3),
    (0, 1),
    (4, 2),
    (3, 1),
    (0, 4),
)

#: Deliberately improbable boxes so the synthetic AP is not a perfect 1.0.
_SYNTHETIC_MISSES: Final[frozenset[tuple[int, int]]] = frozenset({(2, 0), (5, 1)})


def build_deterministic_evaluation(*, seed: int = 0) -> ObbEvaluationReport:
    """Run the OBB harness on a fixed synthetic set and label it as mock data.

    The metric is computed honestly from these synthetic boxes: it is **not** a
    trained-model result and the report therefore carries ``is_mock = True`` and
    the ``deterministic_harness_fallback`` provenance. ``seed`` only perturbs the
    sub-millimetre prediction offsets, keeping the run reproducible.
    """

    rng = random.Random(seed)
    samples: list[ObbEvaluationSample] = []
    for image_index, layout in enumerate(_SYNTHETIC_LAYOUT):
        ground_truths: list[ObbBox] = []
        predictions: list[ObbBox] = []
        for slot, class_id in enumerate(layout):
            center_x = 0.18 + 0.28 * slot + 0.015 * (image_index % 2)
            center_y = 0.22 + 0.18 * (image_index % 4) + 0.10 * slot
            width = 0.12 + 0.010 * class_id
            height = 0.09
            angle = 0.10 * class_id
            corners = _rectangle_corners(center_x, center_y, width, height, angle)
            ground_truths.append(ObbBox(class_id, corners, 1.0))
            if (image_index, slot) in _SYNTHETIC_MISSES:
                continue
            offset_x = rng.uniform(-0.004, 0.004)
            offset_y = rng.uniform(-0.004, 0.004)
            predicted = _rectangle_corners(
                center_x + offset_x,
                center_y + offset_y,
                width * 0.95,
                height * 0.96,
                angle + 0.01,
            )
            confidence = max(0.05, 0.92 - 0.03 * slot - 0.01 * (image_index % 3))
            predictions.append(ObbBox(class_id, predicted, confidence))
        samples.append(
            ObbEvaluationSample(
                image=f"synthetic_{image_index:02d}.jpg",
                ground_truths=tuple(ground_truths),
                predictions=tuple(predictions),
            )
        )
    # Two low-confidence false positives keep the PR curve honest.
    samples[1] = ObbEvaluationSample(
        image=samples[1].image,
        ground_truths=samples[1].ground_truths,
        predictions=samples[1].predictions
        + (ObbBox(2, _rectangle_corners(0.85, 0.80, 0.06, 0.05, 0.3), 0.35),),
    )
    samples[4] = ObbEvaluationSample(
        image=samples[4].image,
        ground_truths=samples[4].ground_truths,
        predictions=samples[4].predictions
        + (ObbBox(4, _rectangle_corners(0.90, 0.10, 0.05, 0.06, -0.2), 0.28),),
    )
    report = evaluate_obb_samples(samples)
    return replace(
        report,
        is_mock=True,
        provenance="deterministic_harness_fallback",
        weights_path=None,
        dataset_path=None,
    )


def run_final_evaluation(
    *,
    weights_path: Path | str = DEFAULT_OBB_WEIGHTS,
    dataset_root: Path | str = DEFAULT_OBB_DATASET,
    split: str = "val",
    conf: float = 0.01,
    iou: float = 0.45,
    imgsz: int = 640,
    device: str = "cpu",
    max_images: int | None = None,
    allow_mock_fallback: bool = True,
    mock_seed: int = 0,
) -> ObbEvaluationReport:
    """Run the real evaluation when weights/data exist, else the labelled fallback."""

    weights = weights_path if isinstance(weights_path, Path) else Path(weights_path)
    root = dataset_root if isinstance(dataset_root, Path) else Path(dataset_root)
    real_ready = weights.is_file() and (root / "images" / split).is_dir()
    if real_ready:
        try:
            return run_real_evaluation(
                weights,
                root,
                split=split,
                conf=conf,
                iou=iou,
                imgsz=imgsz,
                device=device,
                max_images=max_images,
            )
        except (ImportError, RuntimeError, FileNotFoundError, OSError) as error:
            if not allow_mock_fallback:
                raise RuntimeError(f"real OBB evaluation failed: {error}") from error
    elif not allow_mock_fallback:
        raise FileNotFoundError(
            f"real OBB evaluation unavailable: weights={weights}, dataset={root}"
        )
    return build_deterministic_evaluation(seed=mock_seed)


# ---------------------------------------------------------------------------
# Gate 4 report writers
# ---------------------------------------------------------------------------


def _format_percent(value: float) -> str:
    """Format a ``[0, 1]`` metric as a percentage with two decimals."""

    return f"{value * 100.0:.2f}%"


def _interception_payload(interception: object | None) -> dict[str, object]:
    """Normalize a trial result (or its JSON payload) into a summary dict."""

    if interception is None:
        return {}
    if isinstance(interception, dict):
        payload = cast(dict[str, object], dict(interception))
    else:
        converter = getattr(interception, "to_dict", None)
        if not callable(converter):
            raise ValueError("interception must be a result record or a dict")
        payload = dict(cast(dict[str, object], converter()))
    summary = payload.get("summary")
    if isinstance(summary, dict):
        payload = cast(dict[str, object], dict(summary))  # unwrap the JSONL envelope
    return payload


def write_gate4_report(
    path: Path | str,
    *,
    report: ObbEvaluationReport,
    gate: GateCheck,
    interception: object | None = None,
    pytest_evidence: PytestEvidence | None = None,
    notes: Sequence[str] = (),
) -> Path:
    """Write the deterministic Gate 4 evidence report."""

    if not isinstance(report, ObbEvaluationReport):
        raise ValueError("report must be an ObbEvaluationReport")
    if not isinstance(gate, GateCheck):
        raise ValueError("gate must be a GateCheck")
    trial = _interception_payload(interception)
    evidence = pytest_evidence if pytest_evidence is not None else PytestEvidence(0)

    def trial_value(name: str) -> str:
        value = trial.get(name)
        return "n/a" if value is None else str(value)

    success = bool(trial.get("success"))
    lines: list[str] = [
        "# D20 Gate 4 Report - Dynamic Interception & Final OBB Evaluation",
        "",
        "**Task**: D20 - dynamic interception in headless PyBullet + final "
        "`mAP@0.5 >= 82%` evaluation",
        "**Modules**: `simulation/dynamic_interception.py`, `simulation/eval_obb_final.py`",
        "**Tests**: `tests/test_d20_dynamic_interception.py`",
        "",
        "## Gate 4 criteria",
        "",
        "| Criterion | Requirement | Evidence | Status |",
        "|---|---|---|---|",
        "| D16 numerical DLS IK | `<= 1 ms` per solve | `simulation/ik_dls.py` + `tests/test_d16_dls_ik.py` | COMPLETE |",
        "| D17 workspace envelope | `R = 0.85 m`, obstacles, unreachable reject | `simulation/workspace.py` + `tests/test_d17_workspace.py` | COMPLETE |",
        "| D18 moving-frame kinematics | moving target tracking + belt jitter | `simulation/moving_frame.py` + `tests/test_d18_moving_frame.py` | COMPLETE |",
        "| D19 quintic planner | Jacobian-mapped `v_b` terminal velocity | `simulation/quintic_planner.py` + `tests/test_d19_quintic_planner.py` | COMPLETE |",
        "| D20 dynamic interception | robot touches a moving box in PyBullet | `simulation/dynamic_interception.py` + nominal/jitter trials | "
        + ("COMPLETE" if success else "SEE TRIAL EVIDENCE")
        + " |",
        "| Final OBB accuracy | `mAP@0.5 >= "
        + _format_percent(gate.threshold)
        + "` | "
        + _format_percent(report.overall_map)
        + " measured | "
        + ("PASS" if gate.accuracy_passed else "FAIL")
        + " |",
        "| Provenance | trained weights, not a mock run | `"
        + report.provenance
        + "` (`is_mock="
        + str(report.is_mock).lower()
        + "`) | "
        + ("PASS" if gate.provenance_passed else "FAIL")
        + " |",
        "| Project regression suite | zero failures | "
        + f"{evidence.passed} passed / {evidence.failed} failed"
        + " | "
        + ("PASS" if evidence.failed == 0 and evidence.passed > 0 else "FAIL")
        + " |",
        "",
        "## Final OBB `mAP@0.5` evaluation",
        "",
        f"- Overall `mAP@0.5`: **{_format_percent(report.overall_map)}** "
        f"(threshold {_format_percent(gate.threshold)})",
        f"- IoU threshold: {report.iou_threshold:.2f}",
        f"- Provenance: `{report.provenance}` (`is_mock = {str(report.is_mock).lower()}`)",
        f"- Weights: `{report.weights_path or 'n/a'}`",
        f"- Dataset: `{report.dataset_path or 'n/a'}`",
        f"- Samples: {report.sample_count} | ground truths: {report.ground_truth_count} | "
        f"predictions: {report.prediction_count}",
        "",
        "| Class | AP@0.5 | GT | Predictions | TP | FP |",
        "|---|---|---|---|---|---|",
    ]
    for item in report.per_class:
        ap_text = (
            "n/a"
            if item.average_precision is None
            else _format_percent(item.average_precision)
        )
        lines.append(
            f"| {item.class_id}: {item.class_name} | {ap_text} | "
            f"{item.ground_truth_count} | {item.prediction_count} | "
            f"{item.true_positives} | {item.false_positives} |"
        )
    lines.extend(
        [
            "",
            "## Moving-box interception evidence",
            "",
            "| Measurement | Value |",
            "|---|---|",
            f"| Trial success | {trial_value('success')} |",
            f"| Outcome phase | {trial_value('phase')} |",
            f"| Contact time | {trial_value('contact_time_s')} s |",
            f"| Minimum EE-to-grasp distance | {trial_value('min_distance_m')} m |",
            f"| Contact belt position | {trial_value('contact_x_m')} m |",
            f"| Suction-pad contact points | {trial_value('pad_contact_points')} |",
            f"| Suction grasp acquired | {trial_value('grasp_acquired')} |",
            f"| Deposit verified | {trial_value('deposited')} |",
            f"| Target bin | {trial_value('target_bin')} |",
            f"| Belt command range | {trial_value('belt_command_min_mps')} .. "
            f"{trial_value('belt_command_max_mps')} m/s |",
            f"| Jitter trial success | {trial_value('jitter_success')} |",
            f"| Jitter minimum distance | {trial_value('jitter_min_distance_m')} m |",
            f"| Jitter belt range | {trial_value('jitter_belt_min_mps')} .. "
            f"{trial_value('jitter_belt_max_mps')} m/s |",
            f"| Telemetry JSONL | {trial_value('telemetry_path')} |",
            "",
            "## Gate 4 decision",
            "",
            f"**{'PASS' if gate.passed else 'FAIL'}** - {gate.detail}",
            "",
            "## Pytest evidence",
            "",
            f"- `{evidence.command}`: **{evidence.passed} passed**, "
            f"{evidence.failed} failed, {evidence.skipped} skipped",
            "",
            "## Handoff to Reza",
            "",
            "- `simulation/dynamic_interception.py`: closed-loop D18 -> D17 -> D16 -> D19 "
            "interception controller, structured rejections and JSONL telemetry.",
            "- `simulation/eval_obb_final.py`: rotated-IoU OBB evaluator, Gate 4 gate "
            "logic, report writers and the real/fallback provenance contract.",
            "- `tests/test_d20_dynamic_interception.py`: D20 acceptance suite.",
            "- `simulation/reports/week_04_summary.md`: Week 4 Gate summary.",
        ]
    )
    if notes:
        lines.extend(["", "## Notes", ""])
        lines.extend(f"- {note}" for note in notes)
    destination = path if isinstance(path, Path) else Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return destination


def write_week4_summary(
    path: Path | str,
    *,
    report: ObbEvaluationReport,
    gate: GateCheck,
    interception: object | None = None,
    pytest_evidence: PytestEvidence | None = None,
) -> Path:
    """Write the mandatory Week 4 Gate summary (four sections)."""

    if not isinstance(report, ObbEvaluationReport):
        raise ValueError("report must be an ObbEvaluationReport")
    if not isinstance(gate, GateCheck):
        raise ValueError("gate must be a GateCheck")
    trial = _interception_payload(interception)
    evidence = pytest_evidence if pytest_evidence is not None else PytestEvidence(0)
    touch_verified = bool(trial.get("success"))
    lines: list[str] = [
        "# Week 4 Summary (Sprint D16-D20 / Gate 4 Deliverable)",
        "",
        "## 1. Completed Deliverables (Sprint D16-D20)",
        "- **D16:** UR5 numerical DLS IK solver (`simulation/ik_dls.py`) with forward "
        "kinematics and the geometric Jacobian; the `<= 1 ms` query budget is covered "
        "by `tests/test_d16_dls_ik.py`.",
        "- **D17:** `R = 0.85 m` operational workspace envelope with base dead zone, "
        "belt clearance, keep-out volumes and unreachable-target rejection "
        "(`simulation/workspace.py`).",
        "- **D18:** Moving-frame kinematics with analytic belt-velocity integration, "
        "sinusoidal/sampled jitter and the reachable interception window "
        "(`simulation/moving_frame.py`).",
        "- **D19:** Jacobian-mapped quintic spline planner with exact bound validation "
        "and duration auto-scaling (`simulation/quintic_planner.py`).",
        "- **D20:** Closed-loop dynamic interception in headless PyBullet at 240 Hz "
        "(`simulation/dynamic_interception.py`), including the D18 -> D17 -> D16 -> D19 "
        "planning chain, structured rejections, structured JSONL telemetry, suction "
        "grasp and bin deposit.",
        f"- **D20 final OBB evaluation:** `mAP@0.5 = {_format_percent(report.overall_map)}` "
        f"on {report.sample_count} samples with provenance `{report.provenance}` "
        f"(`simulation/eval_obb_final.py`).",
        "",
        "## 2. Exact pytest Pass Count",
        f"- **{evidence.passed} tests passing** with **{evidence.failed} failures** and "
        f"{evidence.skipped} skipped.",
        f"- Verification command: `{evidence.command}`.",
        "",
        "## 3. Contracts & Artifacts Ready for Handoff to Reza",
        "- `simulation/dynamic_interception.py`: public `InterceptionConfig`, "
        "`InterceptionPlan`, `InterceptionTelemetryRecord`, `InterceptionResult`, "
        "`DynamicInterceptionController`, `make_predictor`, "
        "`plan_dynamic_interception`, `write_telemetry_jsonl` (contract: "
        "`specs/012-dynamic-interception-gate4/contracts/dynamic_interception_api.md`).",
        "- `simulation/eval_obb_final.py`: `ObbBox`, `ObbEvaluationReport`, `GateCheck`, "
        "`PytestEvidence`, `rotated_iou`, `evaluate_obb_samples`, "
        "`evaluate_obb_predictions`, `verify_gate`, `run_real_evaluation`, "
        "`build_deterministic_evaluation`, `run_final_evaluation`, "
        "`write_gate4_report`, `write_week4_summary`.",
        "- `simulation/reports/d20_gate4_report.md`: Gate 4 evidence, class-wise and "
        "overall `mAP@0.5`, interception measurements and the gate decision.",
        f"- Moving-box touch evidence: success={trial.get('success')}, "
        f"min distance={trial.get('min_distance_m')} m, "
        f"pad contact points={trial.get('pad_contact_points')}, "
        f"grasp={trial.get('grasp_acquired')}, deposit={trial.get('deposited')}.",
        f"- Belt-jitter trial: success={trial.get('jitter_success')}, "
        f"min distance={trial.get('jitter_min_distance_m')} m, "
        f"belt range={trial.get('jitter_belt_min_mps')}..{trial.get('jitter_belt_max_mps')} m/s.",
        f"- Gate 4 accuracy: `mAP@0.5 >= {_format_percent(gate.threshold)}` -> "
        f"{'PASS' if gate.accuracy_passed else 'FAIL'}; provenance -> "
        f"{'PASS' if gate.provenance_passed else 'FAIL'}.",
        "- JSONL telemetry schema `d20.1` (one record per 240 Hz step plus a `result` "
        "record); no SQLite database is created.",
        "",
        "## 4. Open Boundaries Deferred to Subsequent Weeks",
        "- Week 5 (D21-D25): ArUco + RGB-D calibration, the 8-stage RGB-D/PCA grasp "
        "pipeline (Open Item #3 weights), ByteTrack state filtering, interception "
        "deadline equations and the mid-point milestone.",
        "- Week 6 (D26-D30): localhost socket hardening, safe pause hook, memory "
        "profiling and the 100-item ingestion burst.",
        "- Week 7 (D31-D40): suction compliance model, 10 waste-item URDFs, clutter "
        "spawner, IoU rejection and the 6-DoF bin-emptying arm (Open Item #2).",
        f"- The {'verified' if touch_verified else 'unverified'} moving-box contact "
        "is a single-item trial; the 300-cycle Gate 9 trials (D41-D45) remain open.",
    ]
    destination = path if isinstance(path, Path) else Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return destination


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    """Parse the D20 evaluation CLI arguments."""

    parser = argparse.ArgumentParser(
        description="D20 final YOLO11n-OBB mAP@0.5 evaluation and Gate 4 reports"
    )
    parser.add_argument("--weights", type=str, default=str(DEFAULT_OBB_WEIGHTS))
    parser.add_argument("--dataset", type=str, default=str(DEFAULT_OBB_DATASET))
    parser.add_argument("--split", type=str, default="val")
    parser.add_argument("--conf", type=float, default=0.01)
    parser.add_argument("--iou", type=float, default=0.45)
    parser.add_argument("--imgsz", type=int, default=640)
    parser.add_argument("--device", type=str, default="cpu")
    parser.add_argument("--max-images", type=int, default=None)
    parser.add_argument("--mock", action="store_true")
    parser.add_argument("--mock-seed", type=int, default=0)
    parser.add_argument("--strict", action="store_true")
    parser.add_argument("--json", type=str, default=None)
    parser.add_argument("--write-reports", action="store_true")
    parser.add_argument("--reports-dir", type=str, default="simulation/reports")
    parser.add_argument("--interception-json", type=str, default=None)
    parser.add_argument("--jitter-json", type=str, default=None)
    parser.add_argument("--note", action="append", default=None)
    parser.add_argument("--pytest-passed", type=int, default=0)
    parser.add_argument("--pytest-failed", type=int, default=0)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Run the final evaluation, print JSON and optionally write Gate 4 reports."""

    args = _parse_args(argv)
    if args.mock:
        report = build_deterministic_evaluation(seed=args.mock_seed)
    else:
        report = run_final_evaluation(
            weights_path=args.weights,
            dataset_root=args.dataset,
            split=args.split,
            conf=args.conf,
            iou=args.iou,
            imgsz=args.imgsz,
            device=args.device,
            max_images=args.max_images,
            allow_mock_fallback=not args.strict,
            mock_seed=args.mock_seed,
        )
    gate = verify_gate(report)
    payload = {"report": report.to_dict(), "gate": gate.to_dict()}
    if args.json is not None:
        json_path = Path(args.json)
        json_path.parent.mkdir(parents=True, exist_ok=True)
        json_path.write_text(
            json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8"
        )
    print(json.dumps(payload, indent=2, sort_keys=True))

    if args.write_reports:
        interception: object | None = None
        if args.interception_json is not None:
            interception = json.loads(
                Path(args.interception_json).read_text(encoding="utf-8")
            )
        trial_payload: dict[str, object] | None = None
        if isinstance(interception, dict):
            trial_payload = cast(dict[str, object], interception)
        if args.jitter_json is not None and trial_payload is not None:
            jitter_payload = json.loads(
                Path(args.jitter_json).read_text(encoding="utf-8")
            )
            if isinstance(jitter_payload, dict):
                summary_value = jitter_payload.get("summary", jitter_payload)
                jitter_summary = cast(dict[str, object], summary_value)
            else:
                jitter_summary = {}
            trial_payload["jitter_success"] = jitter_summary.get("success")
            trial_payload["jitter_min_distance_m"] = jitter_summary.get(
                "min_distance_m"
            )
            trial_payload["jitter_belt_min_mps"] = jitter_summary.get(
                "belt_command_min_mps"
            )
            trial_payload["jitter_belt_max_mps"] = jitter_summary.get(
                "belt_command_max_mps"
            )
            interception = trial_payload
        evidence = PytestEvidence(
            passed=args.pytest_passed,
            failed=args.pytest_failed,
            command="python -m pytest -q",
        )
        reports_dir = Path(args.reports_dir)
        write_gate4_report(
            reports_dir / "d20_gate4_report.md",
            report=report,
            gate=gate,
            interception=interception,
            pytest_evidence=evidence,
            notes=tuple(args.note or ()),
        )
        write_week4_summary(
            reports_dir / "week_04_summary.md",
            report=report,
            gate=gate,
            interception=interception,
            pytest_evidence=evidence,
        )
    return 0 if gate.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
