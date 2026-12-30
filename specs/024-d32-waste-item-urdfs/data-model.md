# Phase 1 Data Model: Task D32 - 10 Waste-Item URDFs

**Feature**: `024-d32-waste-item-urdfs` | **Date**: 2026-12-26 | **Spec**: [spec.md](./spec.md) | **Plan**: [plan.md](./plan.md) | **Research**: [research.md](./research.md)

The data model defines the D32 entities, their validation rules, the closed condition/shape/stream vocabulary, the ten-item catalog table, the fixed item key order, the deterministic catalog payload/digest contract and the two evidence artifacts. The item record keys are a **contract with Reza's D32 metadata catalog**: they may be appended to in a later schema version, but existing keys, their order and their meaning must not change inside schema `1.0`.

## 1. Constants

| Constant | Value | Meaning |
|---|---|---|
| `D32_WASTE_ITEMS_SCHEMA_VERSION` | `"1.0"` | Catalog payload schema version |
| `WASTE_ITEM_ASSET_DIR` | `Path("simulation/assets/waste_items")` | Asset folder relative to the repository root |
| `WASTE_ITEMS_JSON_PATH` | `Path("runs/waste_items/d32_waste_items.json")` | Git-ignored payload artifact |
| `WASTE_ITEMS_REPORT_PATH` | `Path("simulation/reports/d32_waste_items_report.md")` | Tracked Markdown evidence |
| `WASTE_ITEM_COUNT` | `10` | Exact number of items D32 ships |
| `CONDITIONS` | `("rigid", "crushed", "deformed")` | Closed condition vocabulary, in summary/report order |
| `SHAPES` | `("box", "cylinder", "sphere")` | Closed primitive-geometry vocabulary |
| `MIN_DIMENSION_M` | `0.010` | Every item is at least 10 mm thick so the inertia stays strictly positive |
| `MIN_MASS_KG` | `0.001` | Strictly positive mass floor |
| `FRICTION_TOLERANCE` | `1e-6` | Absolute tolerance when comparing `getDynamicsInfo` friction/restitution with the catalog |
| `INERTIA_TOLERANCE` | `1e-9` | Absolute tolerance when comparing the loaded inertia diagonal with the analytic value |
| `CYLINDER_AABB_MARGIN_M` | `0.002` | Per-side PyBullet collision-margin inflation tolerated on a cylinder AABB only |
| `SUCTION_GATE_REASON_ACCEPTED` | `"ACCEPTED"` | `C_flat > min_flatness` and `C_tilt_rad < max_tilt_rad` |
| `SUCTION_GATE_REASON_FLATNESS_BELOW_MIN` | `"FLATNESS_BELOW_MIN"` | `C_flat <= min_flatness` (checked first, matching D31) |
| `SUCTION_GATE_REASON_TILT_ABOVE_MAX` | `"TILT_ABOVE_MAX"` | `C_flat > min_flatness` and `C_tilt_rad >= max_tilt_rad` |
| `WASTE_ITEM_VERDICT_PASS` / `_FAIL` | `"PASS"` / `"FAIL"` | Probe verdict |


## 2. Entities

### 2.1 `WasteItemSpec` (frozen dataclass)

| Field | Type | Validation (`ValueError` at construction) |
|---|---|---|
| `item_id` | `str` | `W` + two digits (`W01`..`W10`); unique across the catalog |
| `name` | `str` | non-empty snake_case identifier; unique across the catalog |
| `display_name` | `str` | non-empty human label |
| `stream_id` | `int` | `0 <= stream_id <= 4` and a valid `simulation.streams.OperationalStream` value (`bool` rejected) |
| `stream_name` | derived property | `"Residue / Debris"`, `"Rigid Plastics"`, `"Soft Plastics"`, `"Cardboard & Paper"`, `"Metals"` |
| `condition` | `str` | one of `CONDITIONS` |
| `shape` | `str` | one of `SHAPES` |
| `dimensions_m` | `tuple[float, float, float]` | exactly three finite floats, each `>= MIN_DIMENSION_M`; box -> `(x, y, z)`; cylinder -> `(diameter, diameter, height)` (two diameters equal); sphere -> `(diameter, diameter, diameter)` (all three equal) |
| `mass_kg` | `float` | finite, `>= MIN_MASS_KG` |
| `lateral_friction` | `float` | finite, `>= 0` |
| `spinning_friction` | `float` | finite, `>= 0` |
| `rolling_friction` | `float` | finite, `>= 0` |
| `restitution` | `float` | finite, `0 <= restitution <= 1` |
| `urdf_file` | `str` | non-empty `<stem>.urdf`, no path separator; unique across the catalog; derived `urdf_path` is `simulation/assets/waste_items/<urdf_file>` |
| `C_flat` | `float` | finite, `0 <= C_flat <= 1` |
| `C_tilt_rad` | `float` | finite, `0 <= C_tilt_rad <= pi` |
| `notes` | `str` | non-empty engineering note (material, condition and hint rationale) |

Derived (never stored): `urdf_path` (POSIX, repository-relative), `smallest_dimension_m`, `suction_gate_reason`, `suction_attachment_probability`, `suction_compatible`, and `to_record()` (fixed key order, JSON-ready).

### 2.2 Ten-item catalog

| ID | `name` | Stream | Condition | Shape | `dimensions_m` | `mass_kg` | `C_flat` | `C_tilt_rad` | Gate reason |
|---|---|---|---|---|---|---|---|---|---|
| W01 | `rigid_pet_bottle` | 1 Rigid Plastics | rigid | cylinder | `(0.066, 0.066, 0.220)` | 0.032 | 0.85 | 0.12 | `ACCEPTED` |
| W02 | `crushed_hdpe_jug` | 1 Rigid Plastics | crushed | box | `(0.170, 0.120, 0.045)` | 0.026 | 0.70 | 0.30 | `ACCEPTED` |
| W03 | `rigid_ldpe_pouch` | 2 Soft Plastics | rigid | box | `(0.200, 0.140, 0.036)` | 0.018 | 0.90 | 0.08 | `ACCEPTED` |
| W04 | `crushed_pp_wrapper` | 2 Soft Plastics | crushed | box | `(0.140, 0.095, 0.010)` | 0.006 | 0.50 | 0.20 | `FLATNESS_BELOW_MIN` |
| W05 | `rigid_cardboard_box` | 3 Cardboard & Paper | rigid | box | `(0.240, 0.180, 0.150)` | 0.180 | 0.92 | 0.05 | `ACCEPTED` |
| W06 | `flattened_cardboard` | 3 Cardboard & Paper | deformed | box | `(0.240, 0.180, 0.018)` | 0.140 | 0.88 | 0.10 | `ACCEPTED` |
| W07 | `crumpled_paper_ball` | 3 Cardboard & Paper | deformed | sphere | `(0.090, 0.090, 0.090)` | 0.022 | 0.45 | 0.90 | `FLATNESS_BELOW_MIN` |
| W08 | `rigid_aluminium_can` | 4 Metals | rigid | cylinder | `(0.066, 0.066, 0.122)` | 0.015 | 0.95 | 0.06 | `ACCEPTED` |
| W09 | `crushed_steel_can` | 4 Metals | crushed | box | `(0.110, 0.066, 0.032)` | 0.014 | 0.65 | 0.25 | `ACCEPTED` |
| W10 | `residue_debris_shard` | 0 Residue / Debris | rigid | box | `(0.080, 0.055, 0.020)` | 0.009 | 0.35 | 1.20 | `FLATNESS_BELOW_MIN` |

Filenames follow the `wNN_<name>.urdf` convention (`w01_rigid_pet_bottle.urdf` .. `w10_residue_debris_shard.urdf`), i.e. `w<item_id digits>_<name>.urdf`.

**Coverage invariants** (enforced by the probe and the test module):

- Conditions: 5 rigid, 3 crushed, 2 deformed - all three present.
- Streams: `0` (1), `1` (2), `2` (2), `3` (3), `4` (2) - all five present, each a valid `OperationalStream`.
- Shapes: 7 box, 2 cylinder, 1 sphere - all three PyBullet primitive inertia paths exercised.
- Every crushed/deformed item has a rigid counterpart in the same stream with a strictly smaller `min(dimensions_m)`; its `mass_kg` is not greater and its `C_flat` is not greater than the counterpart's.
- Suction hints: 7 `ACCEPTED` (`suction_compatible is True`) and 3 rejected; every `C_flat in [0, 1]` and every `C_tilt_rad in [0, pi]`.
- Friction/restitution (documented engineering estimates, SI; lateral / spinning / rolling / restitution): W01 `0.45 / 0.01 / 0.001 / 0.35`, W02 `0.50 / 0.01 / 0.001 / 0.25`, W03 `0.55 / 0.02 / 0.002 / 0.10`, W04 `0.50 / 0.02 / 0.002 / 0.15`, W05 `0.60 / 0.02 / 0.002 / 0.05`, W06 `0.62 / 0.03 / 0.003 / 0.04`, W07 `0.55 / 0.02 / 0.001 / 0.08`, W08 `0.35 / 0.005 / 0.0005 / 0.45`, W09 `0.40 / 0.005 / 0.001 / 0.30`, W10 `0.70 / 0.03 / 0.003 / 0.20`.

### 2.3 Analytic inertia (`primitive_inertia(shape, dimensions_m, mass_kg)`)

| Shape | `ixx` | `iyy` | `izz` |
|---|---|---|---|
| box `(a, b, c)` | `m (b^2 + c^2) / 12` | `m (a^2 + c^2) / 12` | `m (a^2 + b^2) / 12` |
| cylinder `(d, d, h)` | `m (3 r^2 + h^2) / 12` | `m (3 r^2 + h^2) / 12` | `m r^2 / 2` |
| sphere `(d, d, d)` | `2 m r^2 / 5` | `2 m r^2 / 5` | `2 m r^2 / 5` |

`r = d / 2`; `ixy = ixz = iyz = 0`. The renderer emits six decimals in scientific notation and the probe compares the loaded diagonal with `INERTIA_TOLERANCE`.

### 2.4 `WasteItemProbeRow` (one measured item)

Fixed key order: `item_id`, `urdf_path`, `file_exists`, `urdf_bytes_match`, `loaded`, `body_id`, `num_joints`, `mass_kg`, `inertia_diagonal`, `lateral_friction`, `spinning_friction`, `rolling_friction`, `restitution`, `visual_shape_count`, `collision_shape_count`, `aabb_min`, `aabb_max`, `default_flag_inertia_positive`, `error`.

### 2.5 `WasteItemProbeResult`

Fixed key order: `schema_version`, `verdict`, `criteria` (`{name, passed, evidence}`), `rows`, `payload`. Criterion names (all boolean, all required for `PASS`):

1. `assets_present` - ten `*.urdf` files exist under `simulation/assets/waste_items/`.
2. `assets_parse` - every file is well-formed XML with a unique `<robot name>` and exactly one `<link>`.
3. `assets_match_catalog` - committed bytes equal `render_waste_item_urdf(spec)`.
4. `all_items_load` - every URDF loads in `bullet.DIRECT` with `body_id >= 0` and `getNumJoints == 0`.
5. `positive_mass` - loaded mass is strictly positive and equal to the catalog mass.
6. `inertia_from_file_matches_catalog` - flagged load inertia diagonal equals the analytic value.
7. `default_flag_inertia_positive` - a default-flag load still has a strictly positive diagonal.
8. `contact_properties_match_catalog` - `getDynamicsInfo` friction/restitution equal the catalog values.
9. `single_visual_and_collision_primitive` - one visual and one collision primitive per item, matching the shape kind.
10. `aabb_matches_dimensions` - world AABB matches `dimensions_m` (cylinder tolerance = collision margin).
11. `no_external_references` - no mesh/texture/URL/absolute path in any URDF.
12. `condition_and_stream_coverage` - all three conditions and all five streams present; valid `OperationalStream` ids.
13. `crushed_deformed_thinner_than_rigid` - per stream, every crushed/deformed item is strictly thinner and not heavier than its rigid counterpart.
14. `suction_hint_matches_d08` - every derived probability equals the D08 `SuctionGripper.attachment_probability`; reasons match the D31 ordering; accepted and rejected items both exist; crushed/deformed hints are not flatter than their rigid counterpart.
15. `catalog_payload_deterministic` - two builds give identical compact JSON and `catalog_sha256`; the payload round-trips through `json.dumps`/`json.loads`.

### 2.6 Catalog payload (schema `1.0`, Reza's D32 handoff)

Top-level key order: `schema_version`, `item_count`, `stream_summary`, `condition_summary`, `items`, `catalog_sha256`.

- `item_count == 10`.
- `stream_summary`: list in stream-id order (`0..4`) of `{stream_id, stream_name, item_count}`.
- `condition_summary`: object with the fixed key order `rigid`, `crushed`, `deformed` -> counts.
- `items`: the ten records in `item_id` order, each with the fixed key order:

  `item_id`, `name`, `display_name`, `stream_id`, `stream_name`, `condition`, `shape`, `dimensions_m`, `mass_kg`, `lateral_friction`, `spinning_friction`, `rolling_friction`, `restitution`, `urdf_path`, `C_flat`, `C_tilt_rad`, `suction_gate_reason`, `suction_attachment_probability`, `suction_compatible`, `notes`.

- `catalog_sha256`: SHA-256 over the compact JSON (`separators=(",", ":")`, `sort_keys=False`) of `items` only.
- The JSON artifact is the compact JSON of the payload with no trailing newline.

## 3. Evidence artifacts

- `runs/waste_items/d32_waste_items.json` - git-ignored catalog payload (schema `1.0`).
- `simulation/reports/d32_waste_items_report.md` - tracked evidence: the ten items, stream/condition coverage, PyBullet load verification table, metadata schema for Reza, probe criteria/verdict, pytest count and scope statement.
- Both writers resolve relative paths against the repository root and raise `ValueError` for a destination outside it.
