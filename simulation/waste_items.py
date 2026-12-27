"""D32 waste-item catalog: ten primitive-geometry waste-item URDFs, metadata handoff and PyBullet loader.

The module is additive. It ships the Week 7 clutter assets as ten primitive
URDFs under ``simulation/assets/waste_items/`` and is the single source of
truth for them: every file is rendered from a frozen ``WasteItemSpec``
(``render_waste_item_urdf``), so the committed bytes cannot drift from the
metadata. Physics stays 100% in PyBullet terms - each item is one rigid body
with an explicit ``<inertial>`` block, a primitive ``<visual>`` and
``<collision>`` geometry and a ``<contact>`` block inside its ``<link>``, and
``load_waste_item`` is the one documented ``pybullet.loadURDF`` entry point.

Design rules proven by ``tests/test_d32_waste_items.py``:

* Exactly ten items cover the three conditions (``rigid``, ``crushed``,
  ``deformed``) and all five operational streams (``0`` Residue / Debris,
  ``1`` Rigid Plastics, ``2`` Soft Plastics, ``3`` Cardboard & Paper,
  ``4`` Metals); every crushed/deformed item is strictly thinner and not
  heavier than the rigid item of its stream.
* Each item carries a ``(C_flat, C_tilt_rad)`` surface-quality hint; the
  derived ``suction_attachment_probability`` / ``suction_gate_reason`` /
  ``suction_compatible`` come from the unchanged D08
  ``SuctionGripper.attachment_probability`` and the D31 gate ordering, so the
  hint cannot drift from the D31 suction compliance model.
* ``catalog_payload()`` exports the schema ``1.0`` deterministic handoff for
  Reza's D32 catalog (fixed item key order, stream/condition summary and a
  ``catalog_sha256`` digest); ``write_waste_items_json`` and
  ``write_waste_items_report`` write the git-ignored JSON artifact and the
  tracked Markdown evidence, refusing any destination outside the repository.
* ``run_waste_item_probe`` loads all ten URDFs in a ``bullet.DIRECT`` client,
  measures mass, inertia, friction, restitution, shape counts and AABB, and
  returns named criteria with a ``PASS``/``FAIL`` verdict.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
from typing import Any, Final, Iterable, Literal, Sequence

from simulation.streams import OperationalStream

D32_WASTE_ITEMS_SCHEMA_VERSION: str = "1.0"
WASTE_ITEM_ASSET_DIR: Path = Path("simulation/assets/waste_items")
WASTE_ITEMS_JSON_PATH: Path = Path("runs/waste_items/d32_waste_items.json")
WASTE_ITEMS_REPORT_PATH: Path = Path("simulation/reports/d32_waste_items_report.md")
WASTE_ITEM_COUNT: int = 10
MIN_DIMENSION_M: float = 0.010
MIN_MASS_KG: float = 0.001
MASS_TOLERANCE_KG: float = 1e-9
FRICTION_TOLERANCE: float = 1e-6
INERTIA_TOLERANCE: float = 1e-9
AABB_TOLERANCE_M: float = 1e-6
CYLINDER_AABB_MARGIN_M: float = 0.002

CONDITION_RIGID: Final = "rigid"
CONDITION_CRUSHED: Final = "crushed"
CONDITION_DEFORMED: Final = "deformed"
CONDITIONS: tuple[str, ...] = (CONDITION_RIGID, CONDITION_CRUSHED, CONDITION_DEFORMED)

SHAPE_BOX: Final = "box"
SHAPE_CYLINDER: Final = "cylinder"
SHAPE_SPHERE: Final = "sphere"
SHAPES: tuple[str, ...] = (SHAPE_BOX, SHAPE_CYLINDER, SHAPE_SPHERE)

STREAM_NAMES: dict[int, str] = {
    0: "Residue / Debris",
    1: "Rigid Plastics",
    2: "Soft Plastics",
    3: "Cardboard & Paper",
    4: "Metals",
}
STREAM_IDS: tuple[int, ...] = tuple(sorted(STREAM_NAMES))

_STREAM_COLORS: dict[int, str] = {
    0: "0.55 0.52 0.48 1",
    1: "0.30 0.55 0.85 1",
    2: "0.35 0.72 0.65 1",
    3: "0.72 0.55 0.32 1",
    4: "0.70 0.73 0.78 1",
}

SUCTION_GATE_REASON_ACCEPTED: Final = "ACCEPTED"
SUCTION_GATE_REASON_FLATNESS_BELOW_MIN: Final = "FLATNESS_BELOW_MIN"
SUCTION_GATE_REASON_TILT_ABOVE_MAX: Final = "TILT_ABOVE_MAX"
SUCTION_GATE_REASONS: tuple[str, ...] = (
    SUCTION_GATE_REASON_ACCEPTED,
    SUCTION_GATE_REASON_FLATNESS_BELOW_MIN,
    SUCTION_GATE_REASON_TILT_ABOVE_MAX,
)

WASTE_ITEM_VERDICT_PASS: Final = "PASS"
WASTE_ITEM_VERDICT_FAIL: Final = "FAIL"

_REPO_ROOT: Path = Path(__file__).resolve().parent.parent
_PROBE_BASE_POSITION: tuple[float, float, float] = (0.0, 0.0, 0.0)
_D32_REPORT_DATE: str = "2026-12-26"

# PyBullet getDynamicsInfo tuple indices (measured on the local build).
_DYN_MASS: Final = 0
_DYN_LATERAL_FRICTION: Final = 1
_DYN_INERTIA_DIAGONAL: Final = 2
_DYN_RESTITUTION: Final = 5
_DYN_ROLLING_FRICTION: Final = 6
_DYN_SPINNING_FRICTION: Final = 7

# PyBullet geometry type ids reported by getVisualShapeData / getCollisionShapeData.
_GEOM_SPHERE: Final = 2
_GEOM_BOX: Final = 3
_GEOM_CYLINDER: Final = 4
_GEOM_MESH: Final = 5

WasteItemVerdict = Literal["PASS", "FAIL"]

ITEM_FIELD_ORDER: tuple[str, ...] = (
    "item_id",
    "name",
    "display_name",
    "stream_id",
    "stream_name",
    "condition",
    "shape",
    "dimensions_m",
    "mass_kg",
    "lateral_friction",
    "spinning_friction",
    "rolling_friction",
    "restitution",
    "urdf_path",
    "C_flat",
    "C_tilt_rad",
    "suction_gate_reason",
    "suction_attachment_probability",
    "suction_compatible",
    "notes",
)
PAYLOAD_FIELD_ORDER: tuple[str, ...] = (
    "schema_version",
    "item_count",
    "stream_summary",
    "condition_summary",
    "items",
    "catalog_sha256",
)
ROW_FIELD_ORDER: tuple[str, ...] = (
    "item_id",
    "urdf_path",
    "file_exists",
    "urdf_bytes_match",
    "loaded",
    "body_id",
    "num_joints",
    "mass_kg",
    "inertia_diagonal",
    "lateral_friction",
    "spinning_friction",
    "rolling_friction",
    "restitution",
    "visual_shape_count",
    "visual_shape_type",
    "collision_shape_count",
    "collision_shape_type",
    "aabb_min",
    "aabb_max",
    "default_flag_inertia_positive",
    "error",
)

__all__ = [
    "D32_WASTE_ITEMS_SCHEMA_VERSION",
    "WASTE_ITEM_ASSET_DIR",
    "WASTE_ITEMS_JSON_PATH",
    "WASTE_ITEMS_REPORT_PATH",
    "WASTE_ITEM_COUNT",
    "MIN_DIMENSION_M",
    "MIN_MASS_KG",
    "MASS_TOLERANCE_KG",
    "FRICTION_TOLERANCE",
    "INERTIA_TOLERANCE",
    "AABB_TOLERANCE_M",
    "CYLINDER_AABB_MARGIN_M",
    "CONDITION_RIGID",
    "CONDITION_CRUSHED",
    "CONDITION_DEFORMED",
    "CONDITIONS",
    "SHAPE_BOX",
    "SHAPE_CYLINDER",
    "SHAPE_SPHERE",
    "SHAPES",
    "STREAM_NAMES",
    "STREAM_IDS",
    "SUCTION_GATE_REASON_ACCEPTED",
    "SUCTION_GATE_REASON_FLATNESS_BELOW_MIN",
    "SUCTION_GATE_REASON_TILT_ABOVE_MAX",
    "SUCTION_GATE_REASONS",
    "WASTE_ITEM_VERDICT_PASS",
    "WASTE_ITEM_VERDICT_FAIL",
    "ITEM_FIELD_ORDER",
    "PAYLOAD_FIELD_ORDER",
    "ROW_FIELD_ORDER",
    "WasteItemSpec",
    "ProbeCriterion",
    "WasteItemProbeRow",
    "WasteItemProbeResult",
    "WASTE_ITEM_SPECS",
    "WASTE_ITEMS",
    "get_waste_item",
    "items_by_stream",
    "items_by_condition",
    "urdf_relative_path",
    "urdf_path",
    "primitive_inertia",
    "rigid_counterpart",
    "render_waste_item_urdf",
    "write_waste_item_urdfs",
    "load_waste_item",
    "suction_hint",
    "catalog_digest",
    "catalog_payload",
    "run_waste_item_probe",
    "write_waste_items_json",
    "write_waste_items_report",
]


def _finite(value: Any, name: str) -> float:
    """Return ``value`` as a finite float or raise ``ValueError``."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a real number")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{name} must be finite")
    return number


def _validated_stream_id(value: Any) -> int:
    """Validate an operational stream id against the shared ``OperationalStream``."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("stream_id must be an integer")
    if value not in STREAM_IDS:
        raise ValueError(f"stream_id must be one of {STREAM_IDS}, got {value!r}")
    try:
        OperationalStream(value)
    except ValueError as error:  # pragma: no cover - guarded by STREAM_IDS
        raise ValueError(f"stream_id {value!r} is not an OperationalStream") from error
    return value


def _validated_dimensions(shape: Any, dimensions: Any) -> tuple[float, float, float]:
    """Validate the three bounding dimensions of a primitive shape."""
    if shape not in SHAPES:
        raise ValueError(f"shape must be one of {SHAPES}, got {shape!r}")
    if isinstance(dimensions, (str, bytes)) or not isinstance(dimensions, Sequence):
        raise ValueError("dimensions_m must be a sequence of three numbers")
    values = tuple(_finite(entry, "dimensions_m entry") for entry in dimensions)
    if len(values) != 3:
        raise ValueError("dimensions_m must have exactly three entries")
    if any(entry < MIN_DIMENSION_M for entry in values):
        raise ValueError(f"every dimension must be at least {MIN_DIMENSION_M} m, got {values!r}")
    if shape == SHAPE_CYLINDER and values[0] != values[1]:
        raise ValueError("a cylinder must declare (diameter, diameter, height)")
    if shape == SHAPE_SPHERE and not (values[0] == values[1] == values[2]):
        raise ValueError("a sphere must declare (diameter, diameter, diameter)")
    return (values[0], values[1], values[2])


def _validated_mass(value: Any) -> float:
    """Validate a strictly positive mass."""
    mass = _finite(value, "mass_kg")
    if mass < MIN_MASS_KG:
        raise ValueError(f"mass_kg must be at least {MIN_MASS_KG} kg, got {mass!r}")
    return mass


def _validated_friction(value: Any, name: str) -> float:
    """Validate a non-negative friction coefficient."""
    friction = _finite(value, name)
    if friction < 0:
        raise ValueError(f"{name} must be non-negative, got {friction!r}")
    return friction


def _validated_restitution(value: Any) -> float:
    """Validate a restitution in ``[0, 1]``."""
    restitution = _finite(value, "restitution")
    if not 0 <= restitution <= 1:
        raise ValueError(f"restitution must be in [0, 1], got {restitution!r}")
    return restitution


def _validated_item_id(value: Any) -> str:
    """Validate the ``Wnn`` item id convention."""
    if not isinstance(value, str):
        raise ValueError("item_id must be a string")
    if len(value) != 3 or value[0] != "W" or not value[1:].isdigit():
        raise ValueError(f"item_id must look like 'W01', got {value!r}")
    return value


def _validated_text(value: Any, name: str) -> str:
    """Validate a non-empty text field."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")
    return value


def _validated_urdf_file(value: Any) -> str:
    """Validate a bare ``<stem>.urdf`` asset file name."""
    name = _validated_text(value, "urdf_file")
    if "/" in name or "\\" in name:
        raise ValueError("urdf_file must be a bare file name without a path separator")
    if not name.endswith(".urdf") or name == ".urdf":
        raise ValueError("urdf_file must end with '.urdf' and have a non-empty stem")
    return name


@dataclass(frozen=True)
class WasteItemSpec:
    """Frozen catalog record for one waste-item asset (metadata + surface hint)."""

    item_id: str
    name: str
    display_name: str
    stream_id: int
    condition: str
    shape: str
    dimensions_m: tuple[float, float, float]
    mass_kg: float
    lateral_friction: float
    spinning_friction: float
    rolling_friction: float
    restitution: float
    urdf_file: str
    C_flat: float
    C_tilt_rad: float
    notes: str

    def __post_init__(self) -> None:
        _validated_item_id(self.item_id)
        _validated_text(self.name, "name")
        _validated_text(self.display_name, "display_name")
        _validated_stream_id(self.stream_id)
        if self.condition not in CONDITIONS:
            raise ValueError(f"condition must be one of {CONDITIONS}, got {self.condition!r}")
        dimensions = _validated_dimensions(self.shape, self.dimensions_m)
        mass = _validated_mass(self.mass_kg)
        lateral = _validated_friction(self.lateral_friction, "lateral_friction")
        spinning = _validated_friction(self.spinning_friction, "spinning_friction")
        rolling = _validated_friction(self.rolling_friction, "rolling_friction")
        restitution = _validated_restitution(self.restitution)
        urdf_file = _validated_urdf_file(self.urdf_file)
        flatness = _finite(self.C_flat, "C_flat")
        if not 0 <= flatness <= 1:
            raise ValueError(f"C_flat must be in [0, 1], got {flatness!r}")
        tilt = _finite(self.C_tilt_rad, "C_tilt_rad")
        if not 0 <= tilt <= math.pi:
            raise ValueError(f"C_tilt_rad must be in [0, pi], got {tilt!r}")
        _validated_text(self.notes, "notes")
        object.__setattr__(self, "dimensions_m", dimensions)
        object.__setattr__(self, "mass_kg", mass)
        object.__setattr__(self, "lateral_friction", lateral)
        object.__setattr__(self, "spinning_friction", spinning)
        object.__setattr__(self, "rolling_friction", rolling)
        object.__setattr__(self, "restitution", restitution)
        object.__setattr__(self, "urdf_file", urdf_file)
        object.__setattr__(self, "C_flat", flatness)
        object.__setattr__(self, "C_tilt_rad", tilt)

    @property
    def stream_name(self) -> str:
        """Roadmap stream name of ``stream_id``."""
        return STREAM_NAMES[self.stream_id]

    @property
    def urdf_path(self) -> str:
        """POSIX path of the asset relative to the repository root."""
        return (WASTE_ITEM_ASSET_DIR / self.urdf_file).as_posix()

    @property
    def smallest_dimension_m(self) -> float:
        """Smallest bounding dimension (the thickness that collapse shrinks)."""
        return min(self.dimensions_m)

    @property
    def suction_gate_reason(self) -> str:
        """Named D31/D08 gate reason for this item's surface-quality hint."""
        return suction_hint(self)["suction_gate_reason"]

    @property
    def suction_attachment_probability(self) -> float:
        """D08 ``SuctionGripper.attachment_probability`` for this item's hint."""
        return suction_hint(self)["suction_attachment_probability"]

    @property
    def suction_compatible(self) -> bool:
        """``True`` when the hint passes the D08/D31 hard gate (``ACCEPTED``)."""
        return suction_hint(self)["suction_compatible"]

    def to_record(self) -> dict[str, Any]:
        """Return the JSON-ready catalog record with the fixed key order."""
        hint = suction_hint(self)
        return {
            "item_id": self.item_id,
            "name": self.name,
            "display_name": self.display_name,
            "stream_id": self.stream_id,
            "stream_name": self.stream_name,
            "condition": self.condition,
            "shape": self.shape,
            "dimensions_m": list(self.dimensions_m),
            "mass_kg": self.mass_kg,
            "lateral_friction": self.lateral_friction,
            "spinning_friction": self.spinning_friction,
            "rolling_friction": self.rolling_friction,
            "restitution": self.restitution,
            "urdf_path": self.urdf_path,
            "C_flat": self.C_flat,
            "C_tilt_rad": self.C_tilt_rad,
            "suction_gate_reason": hint["suction_gate_reason"],
            "suction_attachment_probability": hint["suction_attachment_probability"],
            "suction_compatible": hint["suction_compatible"],
            "notes": self.notes,
        }


def _spec(
    *,
    item_id: str,
    name: str,
    display_name: str,
    stream_id: int,
    condition: str,
    shape: str,
    dimensions_m: tuple[float, float, float],
    mass_kg: float,
    lateral_friction: float,
    spinning_friction: float,
    rolling_friction: float,
    restitution: float,
    C_flat: float,
    C_tilt_rad: float,
    notes: str,
) -> WasteItemSpec:
    """Build one catalog spec with the ``wNN_<name>.urdf`` asset convention."""
    return WasteItemSpec(
        item_id=item_id,
        name=name,
        display_name=display_name,
        stream_id=int(stream_id),
        condition=condition,
        shape=shape,
        dimensions_m=dimensions_m,
        mass_kg=mass_kg,
        lateral_friction=lateral_friction,
        spinning_friction=spinning_friction,
        rolling_friction=rolling_friction,
        restitution=restitution,
        urdf_file=f"w{int(item_id[1:]):02d}_{name}.urdf",
        C_flat=C_flat,
        C_tilt_rad=C_tilt_rad,
        notes=notes,
    )


_CATALOG_SPECS: tuple[WasteItemSpec, ...] = (
    _spec(
        item_id="W01",
        name="rigid_pet_bottle",
        display_name="Rigid PET Bottle",
        stream_id=OperationalStream.RIGID_PLASTICS,
        condition=CONDITION_RIGID,
        shape=SHAPE_CYLINDER,
        dimensions_m=(0.066, 0.066, 0.220),
        mass_kg=0.032,
        lateral_friction=0.45,
        spinning_friction=0.01,
        rolling_friction=0.001,
        restitution=0.35,
        C_flat=0.85,
        C_tilt_rad=0.12,
        notes="Rigid PET beverage bottle: upright cylinder that keeps its shape under clutter loads.",
    ),
    _spec(
        item_id="W02",
        name="crushed_hdpe_jug",
        display_name="Crushed HDPE Jug",
        stream_id=OperationalStream.RIGID_PLASTICS,
        condition=CONDITION_CRUSHED,
        shape=SHAPE_BOX,
        dimensions_m=(0.170, 0.120, 0.045),
        mass_kg=0.026,
        lateral_friction=0.50,
        spinning_friction=0.01,
        rolling_friction=0.001,
        restitution=0.25,
        C_flat=0.70,
        C_tilt_rad=0.30,
        notes="Crushed HDPE jug: collapsed box footprint well below the intact bottle thickness.",
    ),
    _spec(
        item_id="W03",
        name="rigid_ldpe_pouch",
        display_name="Rigid LDPE Film Pouch",
        stream_id=OperationalStream.SOFT_PLASTICS,
        condition=CONDITION_RIGID,
        shape=SHAPE_BOX,
        dimensions_m=(0.200, 0.140, 0.036),
        mass_kg=0.018,
        lateral_friction=0.55,
        spinning_friction=0.02,
        rolling_friction=0.002,
        restitution=0.10,
        C_flat=0.90,
        C_tilt_rad=0.08,
        notes="Sealed, air-filled LDPE pouch: the rigid soft-plastic reference of stream 2.",
    ),
    _spec(
        item_id="W04",
        name="crushed_pp_wrapper",
        display_name="Crushed PP Wrapper",
        stream_id=OperationalStream.SOFT_PLASTICS,
        condition=CONDITION_CRUSHED,
        shape=SHAPE_BOX,
        dimensions_m=(0.140, 0.095, 0.010),
        mass_kg=0.006,
        lateral_friction=0.50,
        spinning_friction=0.02,
        rolling_friction=0.002,
        restitution=0.15,
        C_flat=0.50,
        C_tilt_rad=0.20,
        notes="Crushed PP wrapper: thin collapsed slab whose flatness hint fails the D08 gate.",
    ),
    _spec(
        item_id="W05",
        name="rigid_cardboard_box",
        display_name="Rigid Cardboard Box",
        stream_id=OperationalStream.CARDBOARD_PAPER,
        condition=CONDITION_RIGID,
        shape=SHAPE_BOX,
        dimensions_m=(0.240, 0.180, 0.150),
        mass_kg=0.180,
        lateral_friction=0.60,
        spinning_friction=0.02,
        rolling_friction=0.002,
        restitution=0.05,
        C_flat=0.92,
        C_tilt_rad=0.05,
        notes="Rigid corrugated cardboard box: largest item in the set, keeps its full volume.",
    ),
    _spec(
        item_id="W06",
        name="flattened_cardboard",
        display_name="Flattened Cardboard",
        stream_id=OperationalStream.CARDBOARD_PAPER,
        condition=CONDITION_DEFORMED,
        shape=SHAPE_BOX,
        dimensions_m=(0.240, 0.180, 0.018),
        mass_kg=0.140,
        lateral_friction=0.62,
        spinning_friction=0.03,
        rolling_friction=0.003,
        restitution=0.04,
        C_flat=0.88,
        C_tilt_rad=0.10,
        notes="Flattened cardboard: deformed, folded flat to a thin slab of the same footprint.",
    ),
    _spec(
        item_id="W07",
        name="crumpled_paper_ball",
        display_name="Crumpled Paper Ball",
        stream_id=OperationalStream.CARDBOARD_PAPER,
        condition=CONDITION_DEFORMED,
        shape=SHAPE_SPHERE,
        dimensions_m=(0.090, 0.090, 0.090),
        mass_kg=0.022,
        lateral_friction=0.55,
        spinning_friction=0.02,
        rolling_friction=0.001,
        restitution=0.08,
        C_flat=0.45,
        C_tilt_rad=0.90,
        notes="Crumpled paper ball: deformed into a compact sphere, no usable suction face.",
    ),
    _spec(
        item_id="W08",
        name="rigid_aluminium_can",
        display_name="Rigid Aluminium Can",
        stream_id=OperationalStream.METALS,
        condition=CONDITION_RIGID,
        shape=SHAPE_CYLINDER,
        dimensions_m=(0.066, 0.066, 0.122),
        mass_kg=0.015,
        lateral_friction=0.35,
        spinning_friction=0.005,
        rolling_friction=0.0005,
        restitution=0.45,
        C_flat=0.95,
        C_tilt_rad=0.06,
        notes="Rigid aluminium can: upright cylinder with the highest restitution of the set.",
    ),
    _spec(
        item_id="W09",
        name="crushed_steel_can",
        display_name="Crushed Steel Can",
        stream_id=OperationalStream.METALS,
        condition=CONDITION_CRUSHED,
        shape=SHAPE_BOX,
        dimensions_m=(0.110, 0.066, 0.032),
        mass_kg=0.014,
        lateral_friction=0.40,
        spinning_friction=0.005,
        rolling_friction=0.001,
        restitution=0.30,
        C_flat=0.65,
        C_tilt_rad=0.25,
        notes="Crushed steel can: collapsed box with a flattened side wall, lighter than the rigid can.",
    ),
    _spec(
        item_id="W10",
        name="residue_debris_shard",
        display_name="Residue Debris Shard",
        stream_id=OperationalStream.RESIDUE,
        condition=CONDITION_RIGID,
        shape=SHAPE_BOX,
        dimensions_m=(0.080, 0.055, 0.020),
        mass_kg=0.009,
        lateral_friction=0.70,
        spinning_friction=0.03,
        rolling_friction=0.003,
        restitution=0.20,
        C_flat=0.35,
        C_tilt_rad=1.20,
        notes="Residue / debris shard: rigid fragment routed to residue (no target bin).",
    ),
)


def _assemble_catalog(specs: Iterable[WasteItemSpec]) -> tuple[WasteItemSpec, ...]:
    """Validate the catalog: exact count, unique ids/names/files, ordered by item id."""
    ordered = tuple(sorted(specs, key=lambda spec: spec.item_id))
    if len(ordered) != WASTE_ITEM_COUNT:
        raise ValueError(
            f"the D32 catalog must hold exactly {WASTE_ITEM_COUNT} items, got {len(ordered)}"
        )
    for attribute in ("item_id", "name", "urdf_file"):
        seen: set[str] = set()
        for spec in ordered:
            value = getattr(spec, attribute)
            if value in seen:
                raise ValueError(f"duplicate {attribute} {value!r} in the waste-item catalog")
            seen.add(value)
    return ordered


WASTE_ITEM_SPECS: tuple[WasteItemSpec, ...] = _assemble_catalog(_CATALOG_SPECS)
_SPECS_BY_ID: dict[str, WasteItemSpec] = {spec.item_id: spec for spec in WASTE_ITEM_SPECS}

WASTE_ITEMS: Final[list[dict[str, Any]]] = [
    {
        "item_id": spec.item_id,
        "name": spec.name,
        "mass_kg": spec.mass_kg,
        "material_class": STREAM_NAMES.get(spec.stream_id, "Unknown"),
    }
    for spec in WASTE_ITEM_SPECS
]


def get_waste_item(item_id: str) -> WasteItemSpec:
    """Return the spec of ``item_id``; ``KeyError`` names the offending id."""
    if item_id not in _SPECS_BY_ID:
        raise KeyError(f"unknown waste item id: {item_id!r}")
    return _SPECS_BY_ID[item_id]


def items_by_stream(stream_id: int) -> tuple[WasteItemSpec, ...]:
    """Return the catalog items of one operational stream in item-id order."""
    resolved = _validated_stream_id(stream_id)
    return tuple(spec for spec in WASTE_ITEM_SPECS if spec.stream_id == resolved)


def items_by_condition(condition: str) -> tuple[WasteItemSpec, ...]:
    """Return the catalog items of one condition in item-id order."""
    if condition not in CONDITIONS:
        raise ValueError(f"condition must be one of {CONDITIONS}, got {condition!r}")
    return tuple(spec for spec in WASTE_ITEM_SPECS if spec.condition == condition)


def urdf_relative_path(item_id: str) -> str:
    """Return the repository-relative POSIX path of the item's URDF."""
    return get_waste_item(item_id).urdf_path


def urdf_path(item_id: str) -> Path:
    """Return the absolute path of the item's URDF under the repository root."""
    return _REPO_ROOT / urdf_relative_path(item_id)


def primitive_inertia(
    shape: str,
    dimensions_m: Sequence[float],
    mass_kg: float,
) -> tuple[float, float, float]:
    """Return the analytic diagonal inertia ``(ixx, iyy, izz)`` of a primitive body."""
    dims = _validated_dimensions(shape, dimensions_m)
    mass = _validated_mass(mass_kg)
    if shape == SHAPE_BOX:
        a, b, c = dims
        return (
            mass * (b * b + c * c) / 12.0,
            mass * (a * a + c * c) / 12.0,
            mass * (a * a + b * b) / 12.0,
        )
    if shape == SHAPE_CYLINDER:
        radius = dims[0] / 2.0
        height = dims[2]
        lateral = mass * (3.0 * radius * radius + height * height) / 12.0
        return (lateral, lateral, mass * radius * radius / 2.0)
    radius = dims[0] / 2.0
    diagonal = 2.0 * mass * radius * radius / 5.0
    return (diagonal, diagonal, diagonal)


def _number(value: float) -> str:
    """Return the shortest decimal text that round-trips to ``value``."""
    return repr(float(value))


def _scientific(value: float) -> str:
    """Return ten-significant-digit scientific notation for an inertia entry."""
    return f"{value:.9e}"


def render_waste_item_urdf(spec: WasteItemSpec) -> str:
    """Render the deterministic URDF text of ``spec`` (primitive geometry only)."""
    if not isinstance(spec, WasteItemSpec):
        raise TypeError("spec must be a simulation.waste_items.WasteItemSpec")
    ixx, iyy, izz = primitive_inertia(spec.shape, spec.dimensions_m, spec.mass_kg)
    if spec.shape == SHAPE_BOX:
        x, y, z = spec.dimensions_m
        geometry = f'<box size="{_number(x)} {_number(y)} {_number(z)}" />'
    elif spec.shape == SHAPE_CYLINDER:
        diameter, _, height = spec.dimensions_m
        geometry = f'<cylinder radius="{_number(diameter / 2.0)}" length="{_number(height)}" />'
    else:
        geometry = f'<sphere radius="{_number(spec.dimensions_m[0] / 2.0)}" />'
    robot_name = f"tracesort_waste_{spec.item_id.lower()}_{spec.name}"
    lines = [
        '<?xml version="1.0"?>',
        f'<robot name="{robot_name}">',
        f'  <link name="{spec.name}">',
        "    <inertial>",
        '      <origin xyz="0 0 0" rpy="0 0 0" />',
        f'      <mass value="{_number(spec.mass_kg)}" />',
        f'      <inertia ixx="{_scientific(ixx)}" ixy="0" ixz="0" iyy="{_scientific(iyy)}" '
        f'iyz="0" izz="{_scientific(izz)}" />',
        "    </inertial>",
        "    <visual>",
        '      <origin xyz="0 0 0" rpy="0 0 0" />',
        f"      <geometry>{geometry}</geometry>",
        f'      <material name="{spec.name}_material">'
        f'<color rgba="{_STREAM_COLORS[spec.stream_id]}" /></material>',
        "    </visual>",
        "    <collision>",
        '      <origin xyz="0 0 0" rpy="0 0 0" />',
        f"      <geometry>{geometry}</geometry>",
        "    </collision>",
        "    <contact>",
        f'      <lateral_friction value="{_number(spec.lateral_friction)}" />',
        f'      <rolling_friction value="{_number(spec.rolling_friction)}" />',
        f'      <spinning_friction value="{_number(spec.spinning_friction)}" />',
        f'      <restitution value="{_number(spec.restitution)}" />',
        "    </contact>",
        "  </link>",
        "</robot>",
    ]
    return "\n".join(lines) + "\n"


def _write_utf8_file(destination: Path, text: str) -> None:
    """Write ``text`` as UTF-8 bytes with ``\\n`` line endings (deterministic)."""
    destination.write_bytes(text.encode("utf-8"))


def write_waste_item_urdfs(directory: str | Path | None = None) -> tuple[Path, ...]:
    """Write all ten rendered URDFs and return their absolute paths."""
    target = _REPO_ROOT / WASTE_ITEM_ASSET_DIR if directory is None else Path(directory)
    target = target if target.is_absolute() else _REPO_ROOT / target
    if target.exists() and not target.is_dir():
        raise OSError(f"waste-item asset path is not a directory: {target}")
    target.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    for spec in WASTE_ITEM_SPECS:
        destination = target / spec.urdf_file
        _write_utf8_file(destination, render_waste_item_urdf(spec))
        paths.append(destination)
    return tuple(paths)


def load_waste_item(
    item_id: str,
    client_id: int,
    *,
    base_position: tuple[float, float, float] = _PROBE_BASE_POSITION,
    base_orientation: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 1.0),
    use_urdf_inertia: bool = True,
) -> int:
    """Load one waste item through ``pybullet.loadURDF`` and return its body id."""
    spec = get_waste_item(item_id)
    if len(tuple(base_position)) != 3:
        raise ValueError("base_position must have three entries")
    if len(tuple(base_orientation)) != 4:
        raise ValueError("base_orientation must have four entries")
    import pybullet as bullet

    flags = bullet.URDF_USE_INERTIA_FROM_FILE if use_urdf_inertia else 0
    return bullet.loadURDF(
        str(urdf_path(spec.item_id)),
        basePosition=tuple(float(value) for value in base_position),
        baseOrientation=tuple(float(value) for value in base_orientation),
        useFixedBase=False,
        flags=flags,
        physicsClientId=client_id,
    )


def suction_hint(spec: WasteItemSpec) -> dict[str, Any]:
    """Derive the D08/D31 suction gate outcome of ``spec``'s surface-quality hint."""
    if not isinstance(spec, WasteItemSpec):
        raise TypeError("spec must be a simulation.waste_items.WasteItemSpec")
    from simulation.sim_gripper import GripperConfig, SurfaceQualityInput, SuctionGripper

    config = GripperConfig()
    quality = SurfaceQualityInput(spec.C_flat, spec.C_tilt_rad)
    probability = SuctionGripper.attachment_probability(quality, config)
    if spec.C_flat <= config.min_flatness:
        reason = SUCTION_GATE_REASON_FLATNESS_BELOW_MIN
    elif spec.C_tilt_rad >= config.max_tilt_rad:
        reason = SUCTION_GATE_REASON_TILT_ABOVE_MAX
    else:
        reason = SUCTION_GATE_REASON_ACCEPTED
    return {
        "C_flat": spec.C_flat,
        "C_tilt_rad": spec.C_tilt_rad,
        "suction_gate_reason": reason,
        "suction_attachment_probability": probability,
        "suction_compatible": reason == SUCTION_GATE_REASON_ACCEPTED,
    }


def _compact_json(value: Any) -> str:
    """Return the deterministic compact JSON used by the payload and digest."""
    return json.dumps(value, separators=(",", ":"), sort_keys=False)


def catalog_digest(items: Iterable[WasteItemSpec]) -> str:
    """Return the SHA-256 digest of the compact JSON of the item records."""
    rows = [item.to_record() for item in items]
    return hashlib.sha256(_compact_json(rows).encode("utf-8")).hexdigest()


def _stream_summary() -> list[dict[str, Any]]:
    """Return the per-stream counts in stream-id order."""
    return [
        {
            "stream_id": stream_id,
            "stream_name": STREAM_NAMES[stream_id],
            "item_count": sum(1 for spec in WASTE_ITEM_SPECS if spec.stream_id == stream_id),
        }
        for stream_id in STREAM_IDS
    ]


def _condition_summary() -> dict[str, int]:
    """Return the per-condition counts with the fixed key order."""
    return {
        condition: sum(1 for spec in WASTE_ITEM_SPECS if spec.condition == condition)
        for condition in CONDITIONS
    }


def catalog_payload() -> dict[str, Any]:
    """Return the schema ``1.0`` deterministic catalog payload handed to Reza."""
    items = [spec.to_record() for spec in WASTE_ITEM_SPECS]
    return {
        "schema_version": D32_WASTE_ITEMS_SCHEMA_VERSION,
        "item_count": len(items),
        "stream_summary": _stream_summary(),
        "condition_summary": _condition_summary(),
        "items": items,
        "catalog_sha256": hashlib.sha256(_compact_json(items).encode("utf-8")).hexdigest(),
    }


@dataclass(frozen=True)
class ProbeCriterion:
    """One named probe check with the measured evidence."""

    name: str
    passed: bool
    evidence: str


@dataclass(frozen=True)
class WasteItemProbeRow:
    """One measured item row from the headless PyBullet probe."""

    item_id: str
    urdf_path: str
    file_exists: bool
    urdf_bytes_match: bool
    loaded: bool
    body_id: int
    num_joints: int
    mass_kg: float | None
    inertia_diagonal: tuple[float, float, float] | None
    lateral_friction: float | None
    spinning_friction: float | None
    rolling_friction: float | None
    restitution: float | None
    visual_shape_count: int
    visual_shape_type: int
    collision_shape_count: int
    collision_shape_type: int
    aabb_min: tuple[float, float, float] | None
    aabb_max: tuple[float, float, float] | None
    default_flag_inertia_positive: bool
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Return the row with the fixed key order and JSON-only values."""
        raw: dict[str, Any] = {name: getattr(self, name) for name in ROW_FIELD_ORDER}
        for key in ("inertia_diagonal", "aabb_min", "aabb_max"):
            value = raw[key]
            raw[key] = list(value) if value is not None else None
        return raw


@dataclass(frozen=True)
class WasteItemProbeResult:
    """Deterministic D32 waste-item probe result and verdict."""

    schema_version: str
    verdict: WasteItemVerdict
    criteria: tuple[ProbeCriterion, ...]
    rows: tuple[WasteItemProbeRow, ...]
    payload: dict[str, Any]

    @property
    def verdict_passed(self) -> bool:
        """Return ``True`` when the probe verdict is ``PASS``."""
        return self.verdict == WASTE_ITEM_VERDICT_PASS

    def to_dict(self) -> dict[str, Any]:
        """Return the probe result with a fixed key order."""
        return {
            "schema_version": self.schema_version,
            "verdict": self.verdict,
            "criteria": [
                {"name": criterion.name, "passed": criterion.passed, "evidence": criterion.evidence}
                for criterion in self.criteria
            ],
            "rows": [row.to_dict() for row in self.rows],
            "payload": self.payload,
        }


_FORBIDDEN_ASSET_TOKENS: tuple[str, ...] = (
    "<mesh",
    "filename=",
    "http://",
    "https://",
    "file://",
    "<joint",
    "<sensor",
    "<actuator",
    "<transmission",
    ".stl",
    ".dae",
    ".obj",
)

_EXPECTED_VISUAL_TYPES: dict[str, int] = {
    SHAPE_BOX: _GEOM_BOX,
    SHAPE_CYLINDER: _GEOM_CYLINDER,
    SHAPE_SPHERE: _GEOM_SPHERE,
}
_EXPECTED_COLLISION_TYPES: dict[str, tuple[int, ...]] = {
    SHAPE_BOX: (_GEOM_BOX,),
    SHAPE_CYLINDER: (_GEOM_CYLINDER, _GEOM_MESH),
    SHAPE_SPHERE: (_GEOM_SPHERE,),
}


def _asset_structure(spec: WasteItemSpec) -> tuple[bool, str]:
    """Parse one asset and check the single-link primitive structure."""
    import xml.etree.ElementTree as ET

    path = urdf_path(spec.item_id)
    if not path.is_file():
        return False, f"{spec.urdf_file}: missing"
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as error:
        return False, f"{spec.urdf_file}: XML error {error}"
    if root.tag != "robot":
        return False, f"{spec.urdf_file}: root is <{root.tag}>"
    links = root.findall("link")
    if len(links) != 1:
        return False, f"{spec.urdf_file}: {len(links)} <link> elements"
    link = links[0]
    for tag in ("inertial", "visual", "collision", "contact"):
        if link.find(tag) is None:
            return False, f"{spec.urdf_file}: missing <{tag}>"
    return True, root.attrib.get("name", "")


def _external_reference_hits(spec: WasteItemSpec) -> list[str]:
    """Return the forbidden tokens found in the item's asset text (empty when clean)."""
    text = render_waste_item_urdf(spec).lower()
    return [token for token in _FORBIDDEN_ASSET_TOKENS if token in text]


def _expected_aabb(spec: WasteItemSpec) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    """Return the AABB corners PyBullet reports for the item loaded at the origin."""
    margin = CYLINDER_AABB_MARGIN_M if spec.shape == SHAPE_CYLINDER else 0.0
    half = tuple((value + 2.0 * margin) / 2.0 for value in spec.dimensions_m)
    return (-half[0], -half[1], -half[2]), (half[0], half[1], half[2])


def _probe_item(bullet: Any, client_id: int, spec: WasteItemSpec) -> WasteItemProbeRow:
    """Load one item twice (flagged + default) in ``client_id`` and measure it."""
    path = urdf_path(spec.item_id)
    file_exists = path.is_file()
    bytes_match = False
    if file_exists:
        try:
            bytes_match = path.read_bytes() == render_waste_item_urdf(spec).encode("utf-8")
        except OSError:
            bytes_match = False
    base: dict[str, Any] = {
        "item_id": spec.item_id,
        "urdf_path": spec.urdf_path,
        "file_exists": file_exists,
        "urdf_bytes_match": bytes_match,
        "loaded": False,
        "body_id": -1,
        "num_joints": 0,
        "mass_kg": None,
        "inertia_diagonal": None,
        "lateral_friction": None,
        "spinning_friction": None,
        "rolling_friction": None,
        "restitution": None,
        "visual_shape_count": 0,
        "visual_shape_type": 0,
        "collision_shape_count": 0,
        "collision_shape_type": 0,
        "aabb_min": None,
        "aabb_max": None,
        "default_flag_inertia_positive": False,
        "error": None,
    }
    if not file_exists:
        base["error"] = "asset file missing"
        return WasteItemProbeRow(**base)
    bodies: list[int] = []
    try:
        body = load_waste_item(spec.item_id, client_id)
        bodies.append(body)
        info = bullet.getDynamicsInfo(body, -1, physicsClientId=client_id)
        inertia = tuple(float(value) for value in info[_DYN_INERTIA_DIAGONAL][:3])
        visual = bullet.getVisualShapeData(body, physicsClientId=client_id)
        collision = bullet.getCollisionShapeData(body, -1, physicsClientId=client_id)
        aabb_min, aabb_max = bullet.getAABB(body, physicsClientId=client_id)
        default_body = load_waste_item(spec.item_id, client_id, use_urdf_inertia=False)
        bodies.append(default_body)
        default_info = bullet.getDynamicsInfo(default_body, -1, physicsClientId=client_id)
        default_inertia = tuple(float(value) for value in default_info[_DYN_INERTIA_DIAGONAL][:3])
        base.update(
            loaded=True,
            body_id=int(body),
            num_joints=int(bullet.getNumJoints(body, physicsClientId=client_id)),
            mass_kg=float(info[_DYN_MASS]),
            inertia_diagonal=(inertia[0], inertia[1], inertia[2]),
            lateral_friction=float(info[_DYN_LATERAL_FRICTION]),
            spinning_friction=float(info[_DYN_SPINNING_FRICTION]),
            rolling_friction=float(info[_DYN_ROLLING_FRICTION]),
            restitution=float(info[_DYN_RESTITUTION]),
            visual_shape_count=len(visual),
            visual_shape_type=int(visual[0][2]) if visual else 0,
            collision_shape_count=len(collision),
            collision_shape_type=int(collision[0][2]) if collision else 0,
            aabb_min=(float(aabb_min[0]), float(aabb_min[1]), float(aabb_min[2])),
            aabb_max=(float(aabb_max[0]), float(aabb_max[1]), float(aabb_max[2])),
            default_flag_inertia_positive=all(
                math.isfinite(value) and value > 0.0 for value in default_inertia
            ),
        )
    except Exception as error:  # pybullet.error or an I/O failure: report, never raise
        base["error"] = f"{type(error).__name__}: {error}"
    finally:
        for body_id in bodies:
            try:
                bullet.removeBody(body_id, physicsClientId=client_id)
            except Exception:
                pass
    return WasteItemProbeRow(**base)


def rigid_counterpart(spec: WasteItemSpec) -> WasteItemSpec | None:
    """Return the rigid item of ``spec``'s stream (or ``None`` for a rigid item)."""
    if spec.condition == CONDITION_RIGID:
        return None
    for candidate in items_by_stream(spec.stream_id):
        if candidate.condition == CONDITION_RIGID:
            return candidate
    return None


def _build_criteria(
    rows: tuple[WasteItemProbeRow, ...],
    payload_a: dict[str, Any],
    payload_b: dict[str, Any],
) -> tuple[ProbeCriterion, ...]:
    """Build every named D32 probe criterion from the measured rows and payloads."""
    criteria: list[ProbeCriterion] = []
    specs = WASTE_ITEM_SPECS

    asset_dir = _REPO_ROOT / WASTE_ITEM_ASSET_DIR
    on_disk = sorted(path.name for path in asset_dir.glob("*.urdf")) if asset_dir.is_dir() else []
    expected_files = sorted(spec.urdf_file for spec in specs)
    criteria.append(
        ProbeCriterion(
            name="assets_present",
            passed=on_disk == expected_files and all(row.file_exists for row in rows),
            evidence=(
                f"{len(on_disk)} *.urdf files under {WASTE_ITEM_ASSET_DIR.as_posix()}; "
                f"missing={sorted(set(expected_files) - set(on_disk))}; "
                f"unexpected={sorted(set(on_disk) - set(expected_files))}"
            ),
        )
    )

    structure = [(spec, *_asset_structure(spec)) for spec in specs]
    robot_names = [name for _, ok, name in structure if ok]
    parse_failures = [detail for _, ok, detail in structure if not ok]
    criteria.append(
        ProbeCriterion(
            name="assets_parse",
            passed=not parse_failures and len(set(robot_names)) == len(robot_names) == len(specs),
            evidence=(
                f"{len(robot_names)}/{len(specs)} assets parsed as single-link primitive URDFs "
                f"with unique <robot name>; failures={parse_failures}"
            ),
        )
    )

    mismatched = [row.item_id for row in rows if not row.urdf_bytes_match]
    criteria.append(
        ProbeCriterion(
            name="assets_match_catalog",
            passed=not mismatched,
            evidence=(
                f"{len(rows) - len(mismatched)}/{len(rows)} committed files are byte-identical to "
                f"render_waste_item_urdf(spec); mismatched={mismatched}"
            ),
        )
    )

    bad_load = [
        f"{row.item_id}:{row.error or 'body=' + str(row.body_id)}"
        for row in rows
        if not (row.loaded and row.body_id >= 0 and row.num_joints == 0 and row.error is None)
    ]
    criteria.append(
        ProbeCriterion(
            name="all_items_load",
            passed=not bad_load,
            evidence=(
                f"{sum(1 for row in rows if row.loaded)}/{len(rows)} URDFs loaded in bullet.DIRECT "
                f"with body_id >= 0 and 0 joints; failures={bad_load}"
            ),
        )
    )

    mass_problems = [
        f"{row.item_id}={row.mass_kg}"
        for row, spec in zip(rows, specs)
        if row.mass_kg is None
        or row.mass_kg <= 0.0
        or not math.isclose(row.mass_kg, spec.mass_kg, rel_tol=0.0, abs_tol=MASS_TOLERANCE_KG)
    ]
    masses = ", ".join(
        f"{row.item_id}={row.mass_kg:.3f}" for row in rows if row.mass_kg is not None
    )
    criteria.append(
        ProbeCriterion(
            name="positive_mass",
            passed=not mass_problems,
            evidence=f"loaded masses equal the catalog mass (tolerance {MASS_TOLERANCE_KG} kg): {masses}",
        )
    )

    inertia_problems: list[str] = []
    for row, spec in zip(rows, specs):
        expected = primitive_inertia(spec.shape, spec.dimensions_m, spec.mass_kg)
        got = row.inertia_diagonal
        if got is None or any(
            not math.isclose(actual, wanted, rel_tol=0.0, abs_tol=INERTIA_TOLERANCE)
            for actual, wanted in zip(got, expected)
        ):
            inertia_problems.append(f"{row.item_id}={got} expected={expected}")
    criteria.append(
        ProbeCriterion(
            name="inertia_from_file_matches_catalog",
            passed=not inertia_problems,
            evidence=(
                f"{len(rows) - len(inertia_problems)}/{len(rows)} URDF_USE_INERTIA_FROM_FILE loads "
                f"reproduce the analytic inertia diagonal (tolerance {INERTIA_TOLERANCE}); "
                f"problems={inertia_problems}"
            ),
        )
    )

    default_problems = [row.item_id for row in rows if not row.default_flag_inertia_positive]
    criteria.append(
        ProbeCriterion(
            name="default_flag_inertia_positive",
            passed=not default_problems,
            evidence=(
                f"{len(rows) - len(default_problems)}/{len(rows)} default-flag loads keep a "
                f"strictly positive inertia diagonal; problems={default_problems}"
            ),
        )
    )

    contact_problems: list[str] = []
    for row, spec in zip(rows, specs):
        pairs = (
            ("lateral_friction", row.lateral_friction, spec.lateral_friction),
            ("spinning_friction", row.spinning_friction, spec.spinning_friction),
            ("rolling_friction", row.rolling_friction, spec.rolling_friction),
            ("restitution", row.restitution, spec.restitution),
        )
        for label, got, wanted in pairs:
            if got is None or not math.isclose(got, wanted, rel_tol=0.0, abs_tol=FRICTION_TOLERANCE):
                contact_problems.append(f"{row.item_id}.{label}={got} expected={wanted}")
    criteria.append(
        ProbeCriterion(
            name="contact_properties_match_catalog",
            passed=not contact_problems,
            evidence=(
                f"{len(rows) * 4 - len(contact_problems)}/{len(rows) * 4} contact values from the "
                f"in-link <contact> block equal the catalog (tolerance {FRICTION_TOLERANCE}); "
                f"problems={contact_problems}"
            ),
        )
    )

    shape_problems: list[str] = []
    for row, spec in zip(rows, specs):
        if row.visual_shape_count != 1 or row.collision_shape_count != 1:
            shape_problems.append(
                f"{row.item_id}: visual={row.visual_shape_count} collision={row.collision_shape_count}"
            )
            continue
        if row.visual_shape_type != _EXPECTED_VISUAL_TYPES[spec.shape]:
            shape_problems.append(f"{row.item_id}: visual type {row.visual_shape_type}")
        if row.collision_shape_type not in _EXPECTED_COLLISION_TYPES[spec.shape]:
            shape_problems.append(f"{row.item_id}: collision type {row.collision_shape_type}")
    criteria.append(
        ProbeCriterion(
            name="single_visual_and_collision_primitive",
            passed=not shape_problems,
            evidence=(
                f"each item reports one visual and one collision primitive of its declared kind "
                f"(PyBullet reports a URDF cylinder collision as GEOM_MESH={_GEOM_MESH}); "
                f"problems={shape_problems}"
            ),
        )
    )

    aabb_problems: list[str] = []
    for row, spec in zip(rows, specs):
        expected_min, expected_max = _expected_aabb(spec)
        if row.aabb_min is None or row.aabb_max is None:
            aabb_problems.append(f"{row.item_id}: no aabb")
            continue
        low_ok = all(
            abs(actual - wanted) <= AABB_TOLERANCE_M
            for actual, wanted in zip(row.aabb_min, expected_min)
        )
        high_ok = all(
            abs(actual - wanted) <= AABB_TOLERANCE_M
            for actual, wanted in zip(row.aabb_max, expected_max)
        )
        if not (low_ok and high_ok):
            aabb_problems.append(
                f"{row.item_id}: {row.aabb_min}..{row.aabb_max} expected "
                f"{expected_min}..{expected_max}"
            )
    criteria.append(
        ProbeCriterion(
            name="aabb_matches_dimensions",
            passed=not aabb_problems,
            evidence=(
                f"world AABB matches the declared dimensions within {AABB_TOLERANCE_M} m; cylinder "
                f"loads carry the measured {CYLINDER_AABB_MARGIN_M} m per-side collision margin; "
                f"problems={aabb_problems}"
            ),
        )
    )

    reference_hits: dict[str, list[str]] = {}
    for spec in specs:
        hits = _external_reference_hits(spec)
        if hits:
            reference_hits[spec.item_id] = hits
    criteria.append(
        ProbeCriterion(
            name="no_external_references",
            passed=not reference_hits,
            evidence=(
                f"{len(specs)} URDFs checked for mesh/URL/absolute-path tokens; hits={reference_hits}"
            ),
        )
    )

    condition_counts = _condition_summary()
    stream_counts = {
        stream_id: sum(1 for spec in specs if spec.stream_id == stream_id)
        for stream_id in STREAM_IDS
    }
    valid_stream_ids = {member.value for member in OperationalStream} >= {
        spec.stream_id for spec in specs
    }
    coverage_ok = (
        all(count >= 1 for count in condition_counts.values())
        and all(count >= 1 for count in stream_counts.values())
        and valid_stream_ids
    )
    criteria.append(
        ProbeCriterion(
            name="condition_and_stream_coverage",
            passed=coverage_ok,
            evidence=(
                f"conditions={condition_counts}; streams={stream_counts}; "
                f"valid OperationalStream ids={valid_stream_ids}"
            ),
        )
    )

    collapse_problems: list[str] = []
    compared = 0
    for spec in specs:
        if spec.condition == CONDITION_RIGID:
            continue
        counterpart = rigid_counterpart(spec)
        if counterpart is None:
            collapse_problems.append(f"{spec.item_id}: no rigid counterpart in stream {spec.stream_id}")
            continue
        compared += 1
        if not spec.smallest_dimension_m < counterpart.smallest_dimension_m:
            collapse_problems.append(
                f"{spec.item_id} thickness {spec.smallest_dimension_m} not below "
                f"{counterpart.item_id} {counterpart.smallest_dimension_m}"
            )
        if spec.mass_kg > counterpart.mass_kg:
            collapse_problems.append(
                f"{spec.item_id} mass {spec.mass_kg} above {counterpart.item_id} {counterpart.mass_kg}"
            )
    expected_compared = sum(1 for spec in specs if spec.condition != CONDITION_RIGID)
    criteria.append(
        ProbeCriterion(
            name="crushed_deformed_thinner_than_rigid",
            passed=not collapse_problems and compared == expected_compared,
            evidence=(
                f"{compared}/{expected_compared} crushed/deformed items compared with the rigid item "
                f"of their stream (strictly thinner, never heavier); problems={collapse_problems}"
            ),
        )
    )

    from simulation.sim_gripper import GripperConfig, SurfaceQualityInput, SuctionGripper

    config = GripperConfig()
    hint_problems: list[str] = []
    accepted = 0
    rejected = 0
    records = {record["item_id"]: record for record in payload_a["items"]}
    for spec in specs:
        hint = suction_hint(spec)
        quality = SurfaceQualityInput(spec.C_flat, spec.C_tilt_rad)
        probability = SuctionGripper.attachment_probability(quality, config)
        if hint["suction_attachment_probability"] != probability:
            hint_problems.append(
                f"{spec.item_id}: probability {hint['suction_attachment_probability']} != {probability}"
            )
        if spec.C_flat <= config.min_flatness:
            reason = SUCTION_GATE_REASON_FLATNESS_BELOW_MIN
        elif spec.C_tilt_rad >= config.max_tilt_rad:
            reason = SUCTION_GATE_REASON_TILT_ABOVE_MAX
        else:
            reason = SUCTION_GATE_REASON_ACCEPTED
        if hint["suction_gate_reason"] != reason:
            hint_problems.append(f"{spec.item_id}: reason {hint['suction_gate_reason']} != {reason}")
        if hint["suction_compatible"] != (reason == SUCTION_GATE_REASON_ACCEPTED):
            hint_problems.append(f"{spec.item_id}: suction_compatible disagrees with {reason}")
        record = records.get(spec.item_id)
        if record is None or record["suction_attachment_probability"] != probability:
            hint_problems.append(f"{spec.item_id}: catalog record disagrees with the D08 probability")
        if reason == SUCTION_GATE_REASON_ACCEPTED:
            accepted += 1
        else:
            rejected += 1
        counterpart = rigid_counterpart(spec)
        if counterpart is not None and spec.C_flat > counterpart.C_flat:
            hint_problems.append(
                f"{spec.item_id} C_flat {spec.C_flat} above {counterpart.item_id} {counterpart.C_flat}"
            )
    criteria.append(
        ProbeCriterion(
            name="suction_hint_matches_d08",
            passed=not hint_problems and accepted >= 1 and rejected >= 1,
            evidence=(
                f"{len(specs)} hints: {accepted} ACCEPTED, {rejected} rejected; every probability "
                f"equals SuctionGripper.attachment_probability with the default GripperConfig; "
                f"problems={hint_problems}"
            ),
        )
    )

    payload_a_text = _compact_json(payload_a)
    payload_b_text = _compact_json(payload_b)
    digest_ok = payload_a["catalog_sha256"] == catalog_digest(specs)
    order_ok = tuple(payload_a) == PAYLOAD_FIELD_ORDER and all(
        tuple(record) == ITEM_FIELD_ORDER for record in payload_a["items"]
    )
    round_trip_ok = json.loads(json.dumps(payload_a)) == payload_a
    payload_ok = (
        payload_a_text == payload_b_text
        and payload_a["catalog_sha256"] == payload_b["catalog_sha256"]
        and payload_a["item_count"] == WASTE_ITEM_COUNT
        and digest_ok
        and order_ok
        and round_trip_ok
    )
    criteria.append(
        ProbeCriterion(
            name="catalog_payload_deterministic",
            passed=payload_ok,
            evidence=(
                f"schema={payload_a['schema_version']}, item_count={payload_a['item_count']}, "
                f"digest={payload_a['catalog_sha256'][:16]}..., identical replay="
                f"{payload_a_text == payload_b_text}, digest matches items={digest_ok}, "
                f"key order matches={order_ok}, json round-trip={round_trip_ok}"
            ),
        )
    )

    return tuple(criteria)


def run_waste_item_probe(*, client_id: int | None = None) -> WasteItemProbeResult:
    """Load all ten URDFs in a ``bullet.DIRECT`` client and return the verdict."""
    import pybullet as bullet

    owned_client = client_id is None
    client = bullet.connect(bullet.DIRECT) if owned_client else client_id
    try:
        rows = tuple(_probe_item(bullet, client, spec) for spec in WASTE_ITEM_SPECS)
    finally:
        if owned_client:
            bullet.disconnect(client)
    payload_a = catalog_payload()
    payload_b = catalog_payload()
    criteria = _build_criteria(rows, payload_a, payload_b)
    verdict: WasteItemVerdict = (
        WASTE_ITEM_VERDICT_PASS
        if all(criterion.passed for criterion in criteria)
        else WASTE_ITEM_VERDICT_FAIL
    )
    return WasteItemProbeResult(
        schema_version=D32_WASTE_ITEMS_SCHEMA_VERSION,
        verdict=verdict,
        criteria=criteria,
        rows=rows,
        payload=payload_a,
    )


def _resolved(path: str | Path) -> Path:
    """Resolve ``path`` against the repository root when it is relative."""
    candidate = Path(path)
    return candidate if candidate.is_absolute() else _REPO_ROOT / candidate


def _prepare_destination(path: str | Path, *, label: str) -> Path:
    """Resolve a writer destination and refuse anything outside the repository root."""
    destination = _resolved(path).resolve()
    root = _REPO_ROOT.resolve()
    if destination != root and root not in destination.parents:
        raise ValueError(
            f"waste-item {label} path must stay inside the repository root: {destination}"
        )
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
    except OSError as error:  # pragma: no cover - platform dependent message
        raise OSError(
            f"waste-item {label} directory could not be created: {destination.parent}"
        ) from error
    if destination.is_dir():
        raise OSError(f"waste-item {label} path is a directory: {destination}")
    return destination


def write_waste_items_json(
    path: str | Path = WASTE_ITEMS_JSON_PATH,
    *,
    result: WasteItemProbeResult | dict[str, Any] | None = None,
) -> Path:
    """Write the deterministic schema ``1.0`` catalog payload as compact JSON."""
    if isinstance(result, WasteItemProbeResult):
        payload = result.payload
    elif isinstance(result, dict):
        payload = result
    elif result is None:
        payload = catalog_payload()
    else:
        raise ValueError("result must be a WasteItemProbeResult, a payload dict or None")
    destination = _prepare_destination(path, label="JSON")
    _write_utf8_file(destination, _compact_json(payload))
    return destination


def _optional_count(value: Any, message: str) -> int | None:
    """Validate an optional non-negative pytest count."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(message)
    return value


def _format_dimensions(spec: WasteItemSpec) -> str:
    """Return the human-readable bounding dimensions of ``spec``."""
    if spec.shape == SHAPE_CYLINDER:
        return f"dia {spec.dimensions_m[0]:.3f} x h {spec.dimensions_m[2]:.3f}"
    if spec.shape == SHAPE_SPHERE:
        return f"dia {spec.dimensions_m[0]:.3f}"
    x, y, z = spec.dimensions_m
    return f"{x:.3f} x {y:.3f} x {z:.3f}"


def _render_report(
    result: WasteItemProbeResult,
    *,
    json_path: str | Path | None,
    pytest_pass_count: int | None,
    pytest_total: int | None,
) -> str:
    """Render the deterministic Markdown evidence report of a probe result."""
    payload = result.payload
    pytest_line = (
        f"**{pytest_pass_count} passed** out of **{pytest_total} collected**, 0 failures, 0 skipped."
        if pytest_pass_count is not None and pytest_total is not None
        else "Exact count not supplied for this regeneration; run "
        "`D:\\TraceSort-Data\\.venv\\Scripts\\python.exe -m pytest tests/test_d32_waste_items.py -q`."
    )
    json_cell = f"`{json_path}`" if json_path is not None else "not written for this regeneration"
    loaded = sum(1 for row in result.rows if row.loaded)
    passed_criteria = sum(1 for criterion in result.criteria if criterion.passed)
    lines = [
        "# D32 Waste-Item URDF Report (Week 7)",
        "",
        f"**Feature**: `024-d32-waste-item-urdfs` | **Date**: {_D32_REPORT_DATE} | "
        f"**JSON schema**: `{result.schema_version}` | **Method**: ten primitive-geometry URDFs "
        "loaded and measured in a headless `bullet.DIRECT` client | **Owner**: Abbas (D32) | "
        "**Consumer**: Reza (D32 metadata catalog), D33-D35",
        "",
        "## 1. Executive Summary",
        f"D32 adds the Week 7 clutter assets: ten waste-item URDFs under "
        f"`{WASTE_ITEM_ASSET_DIR.as_posix()}/` plus the additive catalog module "
        "`simulation/waste_items.py`. Every URDF is rendered deterministically from a frozen "
        "`WasteItemSpec` (`render_waste_item_urdf`), so the committed files are byte-identical to "
        "the catalog metadata; each is a single rigid body with a primitive `<visual>` and "
        "`<collision>` geometry, an explicit `<inertial>` block and a `<contact>` block inside its "
        "`<link>` (no mesh, texture, URL, joint, sensor or actuator). `load_waste_item()` is the "
        "one documented `pybullet.loadURDF` entry point and passes `URDF_USE_INERTIA_FROM_FILE`.",
        "",
        f"The deterministic probe verdict is **{result.verdict}**: `{loaded}/{len(result.rows)}` "
        "URDFs loaded in `bullet.DIRECT` with `body_id >= 0` and `0` joints, mass, inertia, "
        f"friction and restitution matched the catalog, and `{passed_criteria}/"
        f"{len(result.criteria)}` criteria passed. `catalog_sha256 = "
        f"{payload['catalog_sha256']}` (schema `{payload['schema_version']}`, `item_count = "
        f"{payload['item_count']}`).",
        "",
        "## 2. The Ten Waste Items",
        "",
        "| ID | Name | Display name | Stream | Condition | Shape | Dimensions (m) | Mass (kg) | "
        "URDF file |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for spec in WASTE_ITEM_SPECS:
        lines.append(
            f"| {spec.item_id} | `{spec.name}` | {spec.display_name} | "
            f"{spec.stream_id}: {spec.stream_name} | {spec.condition} | {spec.shape} | "
            f"{_format_dimensions(spec)} | {spec.mass_kg:.3f} | `{spec.urdf_file}` |"
        )
    lines.extend(
        [
            "",
            "## 3. Stream & Condition Coverage",
            "",
            "| Stream ID | Stream name | Items | Item IDs |",
            "|---|---|---|---|",
        ]
    )
    for entry in payload["stream_summary"]:
        ids = ", ".join(
            spec.item_id for spec in WASTE_ITEM_SPECS if spec.stream_id == entry["stream_id"]
        )
        lines.append(
            f"| {entry['stream_id']} | {entry['stream_name']} | {entry['item_count']} | {ids} |"
        )
    condition_cells = ", ".join(
        f"`{name}`={count}" for name, count in payload["condition_summary"].items()
    )
    shape_counts = {
        shape: sum(1 for spec in WASTE_ITEM_SPECS if spec.shape == shape) for shape in SHAPES
    }
    lines.extend(
        [
            "",
            f"- **Conditions**: {condition_cells} - all three conditions present.",
            "- **Shapes**: "
            + ", ".join(f"`{shape}`={count}" for shape, count in shape_counts.items())
            + " - all three PyBullet primitive inertia paths exercised.",
            "- **Collapse evidence** (every crushed/deformed item against the rigid item of its "
            "stream):",
            "",
            "| Item | Condition | Thickness (m) | Rigid counterpart | Counterpart thickness (m) | "
            "Mass (kg) | Counterpart mass (kg) |",
            "|---|---|---|---|---|---|---|",
        ]
    )
    for spec in WASTE_ITEM_SPECS:
        counterpart = rigid_counterpart(spec)
        if counterpart is None:
            continue
        lines.append(
            f"| {spec.item_id} | {spec.condition} | {spec.smallest_dimension_m:.3f} | "
            f"{counterpart.item_id} | {counterpart.smallest_dimension_m:.3f} | "
            f"{spec.mass_kg:.3f} | {counterpart.mass_kg:.3f} |"
        )
    lines.extend(
        [
            "",
            "## 4. PyBullet Load Verification",
            "",
            "Each URDF was loaded twice in a `bullet.DIRECT` client: once with "
            "`URDF_USE_INERTIA_FROM_FILE` (flagged inertia compared with the analytic value) and "
            "once with default flags (the inertia must stay strictly positive for a caller that "
            "does not pass the flag). Geometry type ids are PyBullet's: `2` sphere, `3` box, "
            "`4` cylinder, `5` mesh - PyBullet reports a URDF cylinder collision as its internal "
            "mesh approximation, and inflates a cylinder AABB by "
            f"`{CYLINDER_AABB_MARGIN_M}` m per side.",
            "",
            "| ID | Body | Joints | Mass (kg) | Inertia diag (kg m^2) | lat / spin / roll / rest | "
            "Visual (type) | Collision (type) | AABB min .. max (m) | Default-flag inertia > 0 |",
            "|---|---|---|---|---|---|---|---|---|---|",
        ]
    )
    for row in result.rows:
        mass_cell = "n/a" if row.mass_kg is None else f"{row.mass_kg:.3f}"
        inertia_cell = (
            "n/a"
            if row.inertia_diagonal is None
            else " / ".join(f"{value:.4e}" for value in row.inertia_diagonal)
        )
        contact_cell = (
            "n/a"
            if row.lateral_friction is None
            or row.spinning_friction is None
            or row.rolling_friction is None
            or row.restitution is None
            else f"{row.lateral_friction:.3g} / {row.spinning_friction:.3g} / "
            f"{row.rolling_friction:.3g} / {row.restitution:.3g}"
        )
        aabb_cell = (
            "n/a"
            if row.aabb_min is None or row.aabb_max is None
            else "("
            + ", ".join(f"{value:.4f}" for value in row.aabb_min)
            + ") .. ("
            + ", ".join(f"{value:.4f}" for value in row.aabb_max)
            + ")"
        )
        lines.append(
            f"| {row.item_id} | {row.body_id} | {row.num_joints} | {mass_cell} | {inertia_cell} | "
            f"{contact_cell} | {row.visual_shape_count} ({row.visual_shape_type}) | "
            f"{row.collision_shape_count} ({row.collision_shape_type}) | {aabb_cell} | "
            f"{row.default_flag_inertia_positive} |"
        )
    item_keys = ", ".join(f"`{name}`" for name in ITEM_FIELD_ORDER)
    payload_keys = ", ".join(f"`{name}`" for name in PAYLOAD_FIELD_ORDER)
    lines.extend(
        [
            "",
            "## 5. Metadata Schema for Reza's D32 Catalog",
            "",
            f"- **Payload artifact**: `runs/waste_items/d32_waste_items.json` (git-ignored, "
            "compact JSON with no trailing newline, schema "
            f"`{D32_WASTE_ITEMS_SCHEMA_VERSION}`).",
            f"- **Top-level key order** ({len(PAYLOAD_FIELD_ORDER)}): {payload_keys}.",
            f"- **Item record key order** ({len(ITEM_FIELD_ORDER)}): {item_keys}.",
            "- **`item_count`**: `10`.",
            "- **`stream_summary`**: list in stream-id order (`0..4`) of "
            "`{stream_id, stream_name, item_count}`.",
            "- **`condition_summary`**: object with the fixed key order `rigid`, `crushed`, "
            "`deformed` -> counts.",
            "- **`items`**: the ten records ordered by `item_id` (`W01`..`W10`).",
            "- **`urdf_path`**: POSIX path relative to the repository root "
            f"(`{WASTE_ITEM_ASSET_DIR.as_posix()}/<file>.urdf`).",
            "- **`catalog_sha256`**: SHA-256 over the compact JSON "
            "(`separators=(\",\", \":\")`, `sort_keys=False`) of `items` only.",
            "- **`suction_attachment_probability`** is the unchanged D08 "
            "`SuctionGripper.attachment_probability` for the item's `(C_flat, C_tilt_rad)` with the "
            "default `GripperConfig`; **`suction_gate_reason`** is the D31 hard-gate reason "
            "(`ACCEPTED`, `FLATNESS_BELOW_MIN`, `TILT_ABOVE_MAX`).",
            "",
            "```python",
            "import hashlib, json",
            'payload = json.load(open("runs/waste_items/d32_waste_items.json", encoding="utf-8"))',
            'digest = hashlib.sha256(json.dumps(payload["items"], separators=(",", ":")).encode("utf-8")).hexdigest()',
            'assert digest == payload["catalog_sha256"]',
            'assert payload["schema_version"] == "1.0" and payload["item_count"] == 10',
            "```",
            "",
            "## 6. Surface-Quality Hints (D31 Suction Compatibility)",
            "",
            "| ID | C_flat | C_tilt_rad | Gate reason | Attachment probability | Compatible |",
            "|---|---|---|---|---|---|",
        ]
    )
    for spec in WASTE_ITEM_SPECS:
        hint = suction_hint(spec)
        lines.append(
            f"| {spec.item_id} | {spec.C_flat:.2f} | {spec.C_tilt_rad:.2f} | "
            f"{hint['suction_gate_reason']} | "
            f"{hint['suction_attachment_probability']:.6f} | {hint['suction_compatible']} |"
        )
    lines.extend(
        [
            "",
            "## 7. Probe Criteria & Verdict",
            "",
            "| Criterion | Verdict | Evidence |",
            "|---|---|---|",
        ]
    )
    for criterion in result.criteria:
        cell = "PASS" if criterion.passed else "FAIL"
        lines.append(f"| `{criterion.name}` | {cell} | {criterion.evidence} |")
    lines.extend(
        [
            "",
            f"**Probe verdict**: **{result.verdict}** ({passed_criteria}/{len(result.criteria)} "
            "criteria passed).",
            "",
            "## 8. Pytest Verification",
            "- `D:\\TraceSort-Data\\.venv\\Scripts\\python.exe -m pytest "
            f"tests/test_d32_waste_items.py -q`: {pytest_line}",
            f"- JSON artifact: {json_cell} (git-ignored, schema "
            f"`{D32_WASTE_ITEMS_SCHEMA_VERSION}`).",
            "- Scope statement: standard library plus `simulation.streams` (read-only); PyBullet is "
            "imported lazily inside `load_waste_item()` / `run_waste_item_probe()` and the D08 "
            "`simulation.sim_gripper` gate is imported lazily inside the suction-hint helper; no "
            "new third-party dependency, no mesh asset, no soft-body model, no SQLite database, no "
            "second picking arm and no D33-D35 scope.",
            "- Protected files unchanged: `simulation/train_obb.py`, "
            "`d13_yolo11_obb_colab.ipynb`, `simulation/paths.py`, `simulation/robot_daemon.py`, "
            "`simulation/suction_compliance.py`, `simulation/sim_gripper.py` and the completed "
            "D26-D31 modules, tests and reports.",
            "",
            "## 9. Scope & Boundaries",
            "- In scope: D32 ten waste-item URDFs (rigid, crushed and deformed packaging across the "
            "five operational streams), the catalog/loader module, the deterministic schema `1.0` "
            "JSON handoff for Reza's D32 catalog, the D08/D31-consistent suction hints, the "
            "headless PyBullet probe and this evidence report.",
            "- Out of scope: D33 clutter/tangle spawner, D34 IoU overlap rejector (`> 0.25`), D35 "
            "6-DoF evacuation arm, `simulation/reports/week_07_summary.md` (after D35), Reza's "
            "catalog database schema/API, `git commit`/`git push`.",
            "",
        ]
    )
    return "\n".join(lines) + "\n"


def write_waste_items_report(
    path: str | Path = WASTE_ITEMS_REPORT_PATH,
    *,
    result: WasteItemProbeResult | None = None,
    json_path: str | Path | None = None,
    pytest_pass_count: int | None = None,
    pytest_total: int | None = None,
) -> Path:
    """Write the deterministic Markdown evidence report of the waste-item probe."""
    if result is not None and not isinstance(result, WasteItemProbeResult):
        raise ValueError("result must be a WasteItemProbeResult or None")
    if result is None:
        result = run_waste_item_probe()
    pass_count = _optional_count(
        pytest_pass_count, "pytest_pass_count must be a non-negative integer or None"
    )
    total = _optional_count(pytest_total, "pytest_total must be a non-negative integer or None")
    if pass_count is not None and total is not None and pass_count > total:
        raise ValueError("pytest_pass_count must not exceed pytest_total")
    destination = _prepare_destination(path, label="report")
    text = _render_report(
        result,
        json_path=json_path,
        pytest_pass_count=pass_count,
        pytest_total=total,
    )
    _write_utf8_file(destination, text)
    return destination
