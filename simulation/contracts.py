"""Version 3.1 command contract shared by perception and the robot daemon."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True)
class Point3:
    x: float
    y: float
    z: float


@dataclass(frozen=True)
class GraspNormal:
    nx: float
    ny: float
    nz: float


@dataclass(frozen=True)
class PickAndPlaceCommand:
    command_id: str
    track_id: int
    target_bin: int
    operational_stream: str
    grasp_position_mm: Point3
    grasp_normal: GraspNormal
    obb_theta_rad: float
    grasp_score: float
    contact_coverage: float
    surface_flatness: float
    edge_distance_mm: float
    depth_confidence: float
    trigger_timestamp_ms: int
    ttg_ms: float
    confidence: float
    schema_version: str = "3.1"
    action: str = "PICK_AND_PLACE"

    def validate(self) -> None:
        if self.schema_version != "3.1" or self.action != "PICK_AND_PLACE":
            raise ValueError("unsupported command schema or action")
        if self.target_bin not in range(1, 5):
            raise ValueError("target_bin must be between 1 and 4")
        for name in (
            "grasp_score",
            "contact_coverage",
            "surface_flatness",
            "depth_confidence",
            "confidence",
        ):
            value = getattr(self, name)
            if not 0 <= value <= 1:
                raise ValueError(f"{name} must be between zero and one")
        if self.ttg_ms < 0 or self.edge_distance_mm < 0:
            raise ValueError("time-to-go and edge distance must be non-negative")

    def to_payload(self) -> dict[str, Any]:
        self.validate()
        return asdict(self)


def validate_empty_bin(payload: dict[str, Any]) -> None:
    if payload.get("schema_version") != "3.1" or payload.get("action") != "EMPTY_BIN":
        raise ValueError("unsupported empty-bin command")
    required_fields = (
        "command_id",
        "target_bin",
        "capacity_count",
        "trigger_timestamp_ms",
    )
    missing_fields = [field for field in required_fields if field not in payload]
    if missing_fields:
        raise ValueError(f"missing empty-bin fields: {', '.join(missing_fields)}")
    if payload.get("target_bin") not in range(1, 5):
        raise ValueError("target_bin must be between 1 and 4")
    if payload.get("capacity_count", 0) < 0:
        raise ValueError("capacity_count must be non-negative")
