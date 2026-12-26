# API Contract: Task D32 - Waste-Item Catalog & URDF Assets (`simulation/waste_items.py`)

**Feature**: `024-d32-waste-item-urdfs` | **Date**: 2026-12-26 | **Schema**: `1.0` | **Consumer**: Reza (D32 metadata catalog), D33-D35 clutter/exclusion/evacuation

All names below are public through `simulation.waste_items.__all__`. The module imports only the standard library plus `simulation.streams`; PyBullet is imported lazily inside `load_waste_item()` and `run_waste_item_probe()`, and the D08 `simulation.sim_gripper` classes are imported lazily inside the suction-hint helper.

## 1. Vocabulary

| Name | Values |
|---|---|
| `CONDITIONS` | `("rigid", "crushed", "deformed")` |
| `SHAPES` | `("box", "cylinder", "sphere")` |
| `STREAM_NAMES` | `{0: "Residue / Debris", 1: "Rigid Plastics", 2: "Soft Plastics", 3: "Cardboard & Paper", 4: "Metals"}` |
| `SUCTION_GATE_REASONS` | `("ACCEPTED", "FLATNESS_BELOW_MIN", "TILT_ABOVE_MAX")` |
| `ITEM_FIELD_ORDER` | the 20 record keys of `data-model.md` section 2.6, in that order |
| `PAYLOAD_FIELD_ORDER` | `schema_version`, `item_count`, `stream_summary`, `condition_summary`, `items`, `catalog_sha256` |

## 2. Signatures

```python
@dataclass(frozen=True)
class WasteItemSpec:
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

    @property
    def stream_name(self) -> str: ...
    @property
    def urdf_path(self) -> str: ...              # posix, repository-relative
    @property
    def smallest_dimension_m(self) -> float: ...
    @property
    def suction_gate_reason(self) -> str: ...
    @property
    def suction_attachment_probability(self) -> float: ...
    @property
    def suction_compatible(self) -> bool: ...
    def to_record(self) -> dict[str, Any]: ...   # keys == ITEM_FIELD_ORDER

WASTE_ITEM_SPECS: tuple[WasteItemSpec, ...]      # exactly 10, ordered by item_id

def get_waste_item(item_id: str) -> WasteItemSpec: ...
def items_by_stream(stream_id: int) -> tuple[WasteItemSpec, ...]: ...
def items_by_condition(condition: str) -> tuple[WasteItemSpec, ...]: ...
def urdf_relative_path(item_id: str) -> str: ...
def urdf_path(item_id: str) -> Path: ...         # absolute path under the repository root

def primitive_inertia(
    shape: str,
    dimensions_m: Sequence[float],
    mass_kg: float,
) -> tuple[float, float, float]: ...

def render_waste_item_urdf(spec: WasteItemSpec) -> str: ...
def write_waste_item_urdfs(directory: str | Path | None = None) -> tuple[Path, ...]: ...

def load_waste_item(
    item_id: str,
    client_id: int,
    *,
    base_position: tuple[float, float, float] = (0.0, 0.0, 0.0),
    base_orientation: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 1.0),
    use_urdf_inertia: bool = True,
) -> int: ...

def suction_hint(spec: WasteItemSpec) -> dict[str, Any]: ...

def catalog_payload() -> dict[str, Any]: ...
def catalog_digest(items: Iterable[WasteItemSpec]) -> str: ...

def run_waste_item_probe(*, client_id: int | None = None) -> WasteItemProbeResult: ...

def write_waste_items_json(
    path: str | Path = WASTE_ITEMS_JSON_PATH,
    *,
    result: WasteItemProbeResult | dict[str, Any] | None = None,
) -> Path: ...

def write_waste_items_report(
    path: str | Path = WASTE_ITEMS_REPORT_PATH,
    *,
    result: WasteItemProbeResult | None = None,
    json_path: str | Path | None = None,
    pytest_pass_count: int | None = None,
    pytest_total: int | None = None,
) -> Path: ...
```

## 3. Behaviour

- `load_waste_item` calls `pybullet.loadURDF` once with `flags=bullet.URDF_USE_INERTIA_FROM_FILE` when `use_urdf_inertia` is `True` (default) and `flags=0` otherwise, and returns the body id. It never calls `changeDynamics`: mass, inertia, friction and restitution come from the URDF.
- `write_waste_item_urdfs()` writes `simulation/assets/waste_items/<urdf_file>` for all ten specs and returns the ten absolute `Path`s. The bytes are exactly `render_waste_item_urdf(spec)`.
- `render_waste_item_urdf` output is deterministic (no timestamps, no randomness, `\n` line endings): an XML declaration, a `<robot name="tracesort_waste_<item_id lowercase>_<name>">` root and one `<link>` containing `<inertial>`, `<visual>`, `<collision>` and `<contact>` in that order. Primitive geometry only; no `<mesh>`, no URL, no absolute path, no `<joint>`, no `<sensor>`, no `<actuator>`.
- `suction_hint` returns `{C_flat, C_tilt_rad, suction_gate_reason, suction_attachment_probability, suction_compatible}` in that key order. The probability is `SuctionGripper.attachment_probability(SurfaceQualityInput(C_flat, C_tilt_rad), GripperConfig())`; the reason is `FLATNESS_BELOW_MIN` when `C_flat <= min_flatness`, else `TILT_ABOVE_MAX` when `C_tilt_rad >= max_tilt_rad`, else `ACCEPTED`.
- `catalog_payload()` returns the schema `1.0` payload of `data-model.md` section 2.6; `catalog_digest(items)` is the SHA-256 of the compact JSON of the records.
- The probe loads every URDF in a `bullet.DIRECT` client, measures it, and disconnects only a client it opened itself.

## 4. Error contract

| Call | Condition | Raises |
|---|---|---|
| `WasteItemSpec(...)` | unknown condition, unknown shape, stream id outside `0..4`, non-positive/non-finite mass or dimension, dimension below `MIN_DIMENSION_M`, cylinder with unequal diameters, sphere with unequal dimensions, negative friction, restitution outside `[0, 1]`, `C_flat` outside `[0, 1]`, `C_tilt_rad` outside `[0, pi]`, malformed item id, empty name/display name/notes, bad `urdf_file` | `ValueError` |
| Catalog assembly | duplicate `item_id`, `name` or `urdf_file` | `ValueError` |
| `get_waste_item`, `urdf_relative_path`, `urdf_path`, `load_waste_item` | unknown item id | `KeyError` naming the id |
| `items_by_stream`, `items_by_condition` | invalid stream id / unknown condition | `ValueError` |
| `primitive_inertia` | unknown shape or non-positive values | `ValueError` |
| `write_waste_items_json`, `write_waste_items_report` | destination outside the repository root | `ValueError` |
| `write_waste_items_report` | non-`WasteItemProbeResult` `result`, negative count, `pass_count > total` | `ValueError` |
