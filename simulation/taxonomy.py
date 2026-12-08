"""Dashboard-compatible 18-label to five-class operational mapping."""

from __future__ import annotations

from enum import Enum


class OperationalClass(str, Enum):
    GLASS = "Glass"
    METAL = "Metal"
    PAPER = "Paper"
    PLASTIC = "Plastic"
    WASTE = "Waste"


DASHBOARD_CLASSES = (
    OperationalClass.GLASS,
    OperationalClass.METAL,
    OperationalClass.PAPER,
    OperationalClass.PLASTIC,
    OperationalClass.WASTE,
)

DASHBOARD_LABEL_MAP = {
    "Aluminium foil": OperationalClass.METAL,
    "Bottle cap": OperationalClass.PLASTIC,
    "Bottle": OperationalClass.PLASTIC,
    "Broken glass": OperationalClass.GLASS,
    "Can": OperationalClass.METAL,
    "Carton": OperationalClass.PAPER,
    "Cigarette": OperationalClass.WASTE,
    "Cup": OperationalClass.PAPER,
    "Lid": OperationalClass.PLASTIC,
    "Other litter": OperationalClass.WASTE,
    "Other plastic": OperationalClass.PLASTIC,
    "Paper": OperationalClass.PAPER,
    "Plastic bag - wrapper": OperationalClass.PLASTIC,
    "Plastic container": OperationalClass.PLASTIC,
    "Pop tab": OperationalClass.METAL,
    "Straw": OperationalClass.PLASTIC,
    "Styrofoam piece": OperationalClass.WASTE,
    "Unlabeled litter": OperationalClass.WASTE,
}

CLASS_PRIORITY = {
    OperationalClass.METAL: 1,
    OperationalClass.PLASTIC: 2,
    OperationalClass.GLASS: 3,
    OperationalClass.PAPER: 4,
    OperationalClass.WASTE: 5,
}

GRIP_FORCE_NEWTONS = {
    OperationalClass.METAL: 70,
    OperationalClass.PLASTIC: 50,
    OperationalClass.GLASS: 20,
    OperationalClass.PAPER: 85,
    OperationalClass.WASTE: 60,
}

# The roadmap has four physical bins. Waste is retained as a dashboard class
# and bypasses actuation, so its physical target is intentionally absent.
TARGET_BINS = {
    OperationalClass.METAL: 1,
    OperationalClass.PLASTIC: 2,
    OperationalClass.GLASS: 3,
    OperationalClass.PAPER: 4,
    OperationalClass.WASTE: None,
}


def classify_label(label: str, confidence: float) -> OperationalClass:
    if not 0.0 <= confidence <= 1.0:
        raise ValueError("confidence must be between zero and one")
    return DASHBOARD_LABEL_MAP.get(label.strip(), OperationalClass.WASTE)
