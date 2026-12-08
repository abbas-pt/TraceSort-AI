"""Map detector labels into the five operational streams in the v3.4 roadmap."""

from __future__ import annotations

from enum import IntEnum


class OperationalStream(IntEnum):
    """Numeric stream IDs shared with the sorting workcell."""

    RESIDUE = 0
    RIGID_PLASTICS = 1
    SOFT_PLASTICS = 2
    CARDBOARD_PAPER = 3
    METALS = 4


# Keep the prior symbol importable while exposing the roadmap's stream model.
OperationalClass = OperationalStream

STREAM_NAMES = {
    OperationalStream.RESIDUE: "Residue",
    OperationalStream.RIGID_PLASTICS: "Rigid Plastic",
    OperationalStream.SOFT_PLASTICS: "Soft Plastic",
    OperationalStream.CARDBOARD_PAPER: "Cardboard/Paper",
    OperationalStream.METALS: "Metal",
}

OPERATIONAL_STREAMS = tuple(OperationalStream)

LABEL_TO_STREAM = {
    "aluminium foil": OperationalStream.METALS,
    "bottle cap": OperationalStream.RIGID_PLASTICS,
    "bottle": OperationalStream.RIGID_PLASTICS,
    "broken glass": OperationalStream.RESIDUE,
    "can": OperationalStream.METALS,
    "carton": OperationalStream.CARDBOARD_PAPER,
    "cigarette": OperationalStream.RESIDUE,
    "cup": OperationalStream.CARDBOARD_PAPER,
    "lid": OperationalStream.RIGID_PLASTICS,
    "other litter": OperationalStream.RESIDUE,
    "other plastic": OperationalStream.SOFT_PLASTICS,
    "paper": OperationalStream.CARDBOARD_PAPER,
    "plastic bag - wrapper": OperationalStream.SOFT_PLASTICS,
    "plastic container": OperationalStream.RIGID_PLASTICS,
    "pop tab": OperationalStream.METALS,
    "straw": OperationalStream.RIGID_PLASTICS,
    "styrofoam piece": OperationalStream.RESIDUE,
    "unlabeled litter": OperationalStream.RESIDUE,
}

TARGET_BINS: dict[OperationalStream, int | None] = {
    OperationalStream.RESIDUE: None,
    OperationalStream.RIGID_PLASTICS: 1,
    OperationalStream.SOFT_PLASTICS: 2,
    OperationalStream.CARDBOARD_PAPER: 3,
    OperationalStream.METALS: 4,
}

MIN_PICK_CONFIDENCE = 0.55


def classify_label(label: str, confidence: float) -> OperationalStream | None:
    """Return a stream ID, or ``None`` when confidence requires a bypass.

    Unknown labels are routed to residue at sufficient confidence so they can
    never be assigned to one of the four physical sorting bins by accident.
    """
    if not 0.0 <= confidence <= 1.0:
        raise ValueError("confidence must be between zero and one")
    if confidence < MIN_PICK_CONFIDENCE:
        return None
    return LABEL_TO_STREAM.get(label.strip().casefold(), OperationalStream.RESIDUE)
