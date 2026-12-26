"""D33 Clutter Annotation Parser for the backend.

Parses overlap/tangle annotations from Abbas's D33 clutter spawner output
and tags them for priority queue rejection. Annotations with IoU > 0.25
are considered tangled and their track_ids are flagged for queue rejection.

All comments and docstrings are in English.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ClutterAnnotation:
    """A single overlap/tangle annotation between two tracks.

    Attributes:
        track_id_a: First track identifier involved in the overlap.
        track_id_b: Second track identifier involved in the overlap.
        iou: Intersection-over-union value in range [0.0, 1.0].
        overlap_type: Qualitative description of the overlap
            (e.g. "partial", "full", "edge").
        timestamp_ms: Millisecond timestamp when the overlap was observed.
    """

    track_id_a: int
    track_id_b: int
    iou: float
    overlap_type: str
    timestamp_ms: float


def parse_clutter_annotations(data: list[dict[str, Any]]) -> list[ClutterAnnotation]:
    """Parse a list of raw annotation dicts into ClutterAnnotation objects.

    Each input dict is expected to contain the keys:
        - track_id_a (int)
        - track_id_b (int)
        - iou (float)
        - overlap_type (str)
        - timestamp_ms (float)

    Missing or malformed fields are replaced with safe defaults so that
    parsing never raises an unhandled exception.

    Args:
        data: List of raw annotation dictionaries.

    Returns:
        List of ClutterAnnotation objects, one per input dict.
    """
    annotations: list[ClutterAnnotation] = []
    for entry in data:
        try:
            annotation = ClutterAnnotation(
                track_id_a=int(entry.get("track_id_a", -1)),
                track_id_b=int(entry.get("track_id_b", -1)),
                iou=float(entry.get("iou", 0.0)),
                overlap_type=str(entry.get("overlap_type", "unknown")),
                timestamp_ms=float(entry.get("timestamp_ms", 0.0)),
            )
        except (TypeError, ValueError):
            # Fall back to fully default annotation on any conversion failure.
            annotation = ClutterAnnotation(
                track_id_a=-1,
                track_id_b=-1,
                iou=0.0,
                overlap_type="unknown",
                timestamp_ms=0.0,
            )
        annotations.append(annotation)
    return annotations


def is_tangled(annotation: ClutterAnnotation, threshold: float = 0.25) -> bool:
    """Return True if the annotation's IoU exceeds the tangle threshold.

    Args:
        annotation: The ClutterAnnotation to evaluate.
        threshold: IoU threshold above which the pair is considered tangled.
            Defaults to 0.25.

    Returns:
        True if annotation.iou > threshold, False otherwise.
    """
    return annotation.iou > threshold


def get_tangled_tracks(annotations: list[ClutterAnnotation]) -> set[int]:
    """Return the set of all track_ids involved in tangled annotations.

    Iterates over the provided annotations and collects every track_id_a
    and track_id_b where is_tangled() returns True.

    Args:
        annotations: List of ClutterAnnotation objects to evaluate.

    Returns:
        Set of track identifiers that are part of at least one tangle.
    """
    tangled: set[int] = set()
    for annotation in annotations:
        if is_tangled(annotation):
            tangled.add(annotation.track_id_a)
            tangled.add(annotation.track_id_b)
    return tangled


def filter_tangled_from_queue(
    queue_items: list[dict[str, Any]],
    tangled_tracks: set[int],
) -> list[dict[str, Any]]:
    """Filter out queue items whose track_id appears in tangled_tracks.

    Each queue item is expected to contain a ``track_id`` key. Items whose
    track_id is present in tangled_tracks are excluded from the result.

    Args:
        queue_items: List of queue item dictionaries.
        tangled_tracks: Set of track identifiers to filter out.

    Returns:
        List of queue items that are not tangled.
    """
    return [
        item
        for item in queue_items
        if int(item.get("track_id", -1)) not in tangled_tracks
    ]
