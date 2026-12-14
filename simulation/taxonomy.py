"""Map detector labels into the five operational streams in the v3.4 roadmap.

``simulation.obb_converter.TACO_CATEGORY_TO_STREAM`` is the single source of
truth for the 60 raw TACO category names. The 18 target classes from D11 are
projected from that mapping using ``dataset_split.CATEGORY_TO_TARGET``; when a
target class spans several materials, the majority stream wins and ties are
resolved by the recyclable-first priority below.
"""

from __future__ import annotations

from collections import Counter

from simulation.dataset_split import CATEGORY_TO_TARGET, TARGET_CLASSES
from simulation.obb_converter import TACO_CATEGORY_TO_STREAM
from simulation.streams import OperationalStream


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

_STREAM_PRIORITY = {
    OperationalStream.RIGID_PLASTICS: 0,
    OperationalStream.SOFT_PLASTICS: 1,
    OperationalStream.CARDBOARD_PAPER: 2,
    OperationalStream.METALS: 3,
    OperationalStream.RESIDUE: 4,
}

_TACO_LABEL_TO_STREAM: dict[str, OperationalStream] = {
    name.casefold(): stream for name, stream in TACO_CATEGORY_TO_STREAM.items()
}

_TARGET_MEMBERS: dict[str, list[OperationalStream]] = {}
for _category, _target in CATEGORY_TO_TARGET.items():
    _TARGET_MEMBERS.setdefault(_target, []).append(
        _TACO_LABEL_TO_STREAM[_category.casefold()]
    )


def _dominant_stream(streams: list[OperationalStream]) -> OperationalStream:
    counts = Counter(streams)
    return max(
        counts,
        key=lambda stream: (counts[stream], -_STREAM_PRIORITY[stream]),
    )


TARGET_CLASS_TO_STREAM: dict[str, OperationalStream] = {
    target: _dominant_stream(members)
    for target, members in sorted(_TARGET_MEMBERS.items())
}

if set(TARGET_CLASS_TO_STREAM) != set(TARGET_CLASSES):
    raise RuntimeError("D11 target classes and stream projection diverged")

# Historical detector labels that are not exact TACO or D11 target names.
_LEGACY_LABEL_TO_STREAM: dict[str, OperationalStream] = {
    "bottle": OperationalStream.RIGID_PLASTICS,
    "bottle cap": OperationalStream.RIGID_PLASTICS,
    "lid": OperationalStream.RIGID_PLASTICS,
    "plastic bag": OperationalStream.SOFT_PLASTICS,
    "plastic bag - wrapper": OperationalStream.SOFT_PLASTICS,
    "other litter": OperationalStream.RESIDUE,
}

# All 60 raw TACO categories + all 18 target classes + legacy aliases.
LABEL_TO_STREAM: dict[str, OperationalStream] = {
    **_LEGACY_LABEL_TO_STREAM,
    **{target.casefold(): stream for target, stream in TARGET_CLASS_TO_STREAM.items()},
    **_TACO_LABEL_TO_STREAM,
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
    All known TACO categories and D11 target classes resolve through the OBB
    converter's canonical stream mapping.
    """
    if not 0.0 <= confidence <= 1.0:
        raise ValueError("confidence must be between zero and one")
    if confidence < MIN_PICK_CONFIDENCE:
        return None
    return LABEL_TO_STREAM.get(label.strip().casefold(), OperationalStream.RESIDUE)
