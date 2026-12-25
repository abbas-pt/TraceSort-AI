"""Active learning candidate cache with confidence and entropy staging."""

from dataclasses import dataclass
from typing import Sequence


@dataclass(frozen=True)
class CandidateScores:
    confidence: float
    entropy: float


def stage_candidates(scores: Sequence[CandidateScores]) -> tuple[list, list]:
    """Split detections into low-confidence and high-entropy candidate pools."""
    low_confidence = [s for s in scores if s.confidence < 0.5]
    high_entropy = [s for s in scores if s.entropy > 1.0]
    return low_confidence, high_entropy
