"""Waste classification taxonomy and stream routing models (Section 6.2)."""

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field


class OperationalStream(str, Enum):
    """Target sorting stream for segregated waste categories per Section 6.2."""

    RIGID_PLASTICS = "RIGID_PLASTICS"
    SOFT_PLASTICS = "SOFT_PLASTICS"
    CARDBOARD_PAPER = "CARDBOARD_PAPER"
    METALS = "METALS"
    RESIDUE = "RESIDUE"


# Mapping from raw detection labels (e.g. TACO dataset) to target streams
RAW_TO_STREAM_MAPPING: dict[str, OperationalStream] = {
    # Rigid Plastics -> Stream 1 -> Bin 1
    "plastic_bottle": OperationalStream.RIGID_PLASTICS,
    "clear_plastic_bottle": OperationalStream.RIGID_PLASTICS,
    "pp_tub": OperationalStream.RIGID_PLASTICS,
    "hdpe_jug": OperationalStream.RIGID_PLASTICS,
    # Soft Plastics -> Stream 2 -> Bin 2
    "plastic_bag": OperationalStream.SOFT_PLASTICS,
    "ldpe_film": OperationalStream.SOFT_PLASTICS,
    "stretch_wrap": OperationalStream.SOFT_PLASTICS,
    "grocery_bag": OperationalStream.SOFT_PLASTICS,
    # Cardboard & Paper -> Stream 3 -> Bin 3
    "cardboard": OperationalStream.CARDBOARD_PAPER,
    "paper": OperationalStream.CARDBOARD_PAPER,
    "boxboard": OperationalStream.CARDBOARD_PAPER,
    "corrugated_carton": OperationalStream.CARDBOARD_PAPER,
    # Metals -> Stream 4 -> Bin 4
    "drink_can": OperationalStream.METALS,
    "food_tin": OperationalStream.METALS,
    "aluminum_can": OperationalStream.METALS,
    "aerosol_container": OperationalStream.METALS,
    # Residue/Debris -> Stream 0 -> bypass
    "broken_glass": OperationalStream.RESIDUE,
    "cigarette": OperationalStream.RESIDUE,
    "pop_tab": OperationalStream.RESIDUE,
}


class WasteItemClassification(BaseModel):
    """Pydantic v2 payload model for routed waste classification."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    detection_id: str = Field(description="UUID of detection record")
    raw_class_name: str = Field(description="Raw object class from inference")
    operational_class: OperationalStream = Field(
        description="Assigned production stream"
    )
    confidence: float = Field(ge=0.0, le=1.0, description="Inference score")
    target_bin: int = Field(
        ge=0, le=4, description="Physical sorting bin (0=bypass, 1-4)"
    )


def route_classification(
    detection_id: str, raw_class_name: str, confidence: float
) -> WasteItemClassification:
    """Route raw label into operational stream and target bin per Section 6.2.

    Stream 0 (Residue) or confidence < 0.55 -> bypass, no actuation (target_bin=0).
    """
    # Confidence threshold check first (Section 6.2: τ < 0.55 -> Stream 0)
    if confidence < 0.55:
        return WasteItemClassification(
            detection_id=detection_id,
            raw_class_name=raw_class_name,
            operational_class=OperationalStream.RESIDUE,
            confidence=confidence,
            target_bin=0,  # bypass, no actuation
        )

    stream = RAW_TO_STREAM_MAPPING.get(
        raw_class_name.lower(), OperationalStream.RESIDUE
    )

    # Bin allocation per Section 6.2:
    # Stream 1 (Rigid Plastics) -> Bin 1
    # Stream 2 (Soft Plastics) -> Bin 2
    # Stream 3 (Cardboard & Paper) -> Bin 3
    # Stream 4 (Metals) -> Bin 4
    # Stream 0 (Residue) -> bypass (Bin 0)
    bin_map: dict[OperationalStream, int] = {
        OperationalStream.RIGID_PLASTICS: 1,
        OperationalStream.SOFT_PLASTICS: 2,
        OperationalStream.CARDBOARD_PAPER: 3,
        OperationalStream.METALS: 4,
        OperationalStream.RESIDUE: 0,
    }

    return WasteItemClassification(
        detection_id=detection_id,
        raw_class_name=raw_class_name,
        operational_class=stream,
        confidence=confidence,
        target_bin=bin_map[stream],
    )
