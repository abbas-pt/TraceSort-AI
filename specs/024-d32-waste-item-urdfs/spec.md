# Feature Specification: Task D32 - 10 Waste-Item URDFs (Rigid, Crushed & Deformed Packaging)

**Feature Branch**: `024-d32-waste-item-urdfs`

**Created**: 2026-12-26

**Status**: Specification phase — D32 is a Track A day (Full Spec-Kit Lifecycle) per the roadmap "Daily Task Execution Routing Rule" (`D31 ... D32, D33` and `D35` are listed as full-lifecycle days). No D32 artifact existed on disk at specification time: `specs/024-d32-waste-item-urdfs/` is the first D32 output, and the asset folder, module, test module and report follow the task list.

**Verification**: Pending — not yet implemented. Planned verification: `pytest tests/test_d32_waste_items.py -q` (D32 test module, new). Evidence artifact: `simulation/reports/d32_waste_items_report.md` (new).

**Input**: User description: "Task D32 10 waste-item URDFs — rigid, crushed, deformed packaging items `[Share specs -> Reza for D32 catalog]`. Create 10 waste-item URDFs under `simulation/assets/waste_items/` covering rigid, crushed and deformed packaging items across the operational streams (`1: Rigid Plastics`, `2: Soft Plastics`, `3: Cardboard & Paper`, `4: Metals`, `0: Residue / Debris`). Add a lightweight catalog/loader module (`simulation/waste_items.py`) exporting structured metadata/specs for all 10 items (item ID, stream ID, condition, dimensions, mass, friction, URDF relative path and a surface-quality hint for D31 suction compatibility) ready to hand off to Reza's D32 metadata catalog. Add `tests/test_d32_waste_items.py` verifying exactly 10 items exist, all 10 URDFs parse and load cleanly in headless PyBullet (`p.DIRECT`), valid positive mass/inertia/collision/visual geometry, rigid/crushed/deformed coverage, valid operational stream mapping and JSON-serializable metadata export. Generate `simulation/reports/d32_waste_items_report.md` summarising the 10 items, stream/condition coverage, PyBullet load verification, metadata schema for Reza and the PASS/FAIL verdict. Keep physics 100% in PyBullet terms and use relative mesh paths (if any) so every URDF loads cleanly offline via `pybullet.loadURDF`. Budget = $0.00. Round-trip the roadmap line `D32 10 waste-item URDFs — rigid, crushed, deformed packaging items` (Week 7: Clutter Physics, 6-DoF Emptying Arm & RFTwin Start, Gate 7). Do not modify `simulation/train_obb.py`, `d13_yolo11_obb_colab.ipynb`, `simulation/paths.py`, `simulation/robot_daemon.py`, `simulation/suction_compliance.py` or any completed D26-D31 file/report. Do not implement D33-D35, do not generate `simulation/reports/week_07_summary.md`, and do not run `git commit` or `git push`."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Ten physical waste-item assets exist and every one loads cleanly in headless PyBullet (Priority: P1)

The Week 7 clutter work needs something to clutter. D32 delivers ten waste-item URDFs under `simulation/assets/waste_items/` — rigid, crushed and deformed packaging items spread across the five operational streams — so D33's clutter/tangle spawner, D34's IoU overlap rejector and D35's evacuation arm all spawn real physical bodies instead of ad-hoc primitives. Each URDF is a single rigid body with an explicit visual geometry, an explicit collision geometry, an explicit inertial block (positive mass, positive-definite inertia) and PyBullet contact properties, built only from primitive geometry so no mesh file or network access is needed. Every one of the ten files loads through `pybullet.loadURDF` in a headless `p.DIRECT` client and returns a usable body id.

**Why this priority**: This is the roadmap's literal D32 deliverable ("10 waste-item URDFs"). Without ten loadable files there is no D32, and D33-D35 cannot start.

**Independent Test**: Enumerate the ten asset files under `simulation/assets/waste_items/`, load each with `pybullet.loadURDF` in a `p.DIRECT` client and assert a valid body id, `getNumJoints(body) == 0`, a positive `getDynamicsInfo` mass, a positive-definite local inertia diagonal, and one visual plus one collision geometry reported by `getVisualShapeData` / `getCollisionShapeData` — then remove the body.

**Acceptance Scenarios**:

1. **Given** the repository checkout, **When** the waste-item asset folder is listed, **Then** exactly ten `*.urdf` files exist there and each one is a well-formed XML document whose `<robot>` name is unique.
2. **Given** a fresh headless `p.DIRECT` client, **When** each of the ten URDFs is loaded with `pybullet.loadURDF`, **Then** the returned body id is `>= 0` for all ten, `getNumJoints(body)` is `0` (a single rigid body, no joints), and `removeBody` succeeds.
3. **Given** a loaded body, **When** `getDynamicsInfo` is read, **Then** the mass is strictly positive, the local inertia diagonal is strictly positive on all three axes, and the lateral/spinning/rolling friction and restitution values reported by the physics server equal the values declared for that item.
4. **Given** a loaded body, **When** `getVisualShapeData` and `getCollisionShapeData` are read, **Then** both report exactly one primitive geometry (box, cylinder or sphere) and the world-space `getAABB` matches the item's declared bounding dimensions.
5. **Given** any URDF in the folder, **When** the file is inspected for external references, **Then** it contains no absolute path, no URL and no mesh reference that would require a file outside the repository.

---

### User Story 2 - Rigid, crushed and deformed conditions and all five operational streams are covered (Priority: P1)

D32 is not ten copies of a bottle. The set must exercise the clutter physics that Week 7 cares about: a rigid item that keeps its shape, a crushed item that has collapsed into a flatter footprint, and a deformed item that is folded, flattened or torn. At the same time every operational stream from the v3.4 taxonomy must be represented — `1: Rigid Plastics`, `2: Soft Plastics`, `3: Cardboard & Paper`, `4: Metals` and `0: Residue / Debris` — so that a D33 spawner can build a stream-balanced clutter bed and D34's overlap rejection can be exercised per stream.

**Why this priority**: The roadmap line names all three conditions and the task names all five streams. A catalog that covers only rigid items would leave the crushed/deformed clutter cases unbuilt and would fail Gate 7's "picks isolated items; rejects tangled clusters" evidence. It is P1 because coverage is what makes the ten assets a test set rather than a sample.

**Independent Test**: Group the ten item specs by `condition` and by `stream_id`; assert that all three conditions appear at least once each, that all five stream ids `{0, 1, 2, 3, 4}` appear, that every `stream_id` maps to a valid `simulation.streams.OperationalStream` member, and that the crushed/deformed items have a strictly smaller thickness than their rigid counterpart in the same stream.

**Acceptance Scenarios**:

1. **Given** the item catalog, **When** the items are grouped by condition, **Then** `rigid`, `crushed` and `deformed` each contain at least one item and together account for all ten.
2. **Given** the item catalog, **When** the items are grouped by stream, **Then** stream ids `0` (Residue / Debris), `1` (Rigid Plastics), `2` (Soft Plastics), `3` (Cardboard & Paper) and `4` (Metals) are all present, and every stream id is a valid `OperationalStream` value (so it inherits the `TARGET_BINS` routing of the workcell).
3. **Given** a stream that contains both a rigid and a crushed/deformed item, **When** their declared bounding dimensions are compared, **Then** the crushed/deformed item's smallest dimension is strictly smaller than the rigid item's smallest dimension in that stream (the collapse is physically reflected, not just labelled).
4. **Given** any item, **When** its condition and its mass are compared with a fully rigid counterpart of similar material, **Then** the crushed/deformed item is not heavier than the rigid one.
5. **Given** the item set, **When** the item ids and names are listed, **Then** ids are unique, names are unique, and the ids follow the `W01`..`W10` convention in the same order as the asset file names.

---

### User Story 3 - A deterministic, JSON-serialisable metadata catalog is handed to Reza for the D32 catalog (Priority: P2)

D32 is a `[Share specs -> Reza for D32 catalog]` day. Reza's catalog does not read Python objects; it consumes a documented, versioned, deterministic payload. The D32 catalog therefore exports one frozen record per item — item id, name, display name, stream id and stream name, condition, geometry kind, bounding dimensions, mass, lateral/spinning/rolling friction, restitution, URDF relative path and the D31 suction surface-quality hint — with a fixed key order, a schema version, a stream/condition summary and a `catalog_sha256` digest over the items, so that the same catalog always serialises to the same bytes and Reza's side can ingest and re-verify it.

**Why this priority**: The handoff is the roadmap's stated D32 output, but the assets and their coverage must exist first, which is why it is P2.

**Independent Test**: Build the catalog payload twice, assert the two compact JSON strings and the two `catalog_sha256` digests are identical, assert `json.loads(json.dumps(payload))` round-trips, assert the item key order equals the documented field order, and assert every value is a JSON scalar, list or dict (no `Path`, no `tuple`, no `Enum`).

**Acceptance Scenarios**:

1. **Given** the item catalog, **When** the payload is produced, **Then** `schema_version == "1.0"`, the payload carries `item_count == 10`, a stream summary, a condition summary, the ten item records and a `catalog_sha256` digest, and the digest is stable across repeated calls.
2. **Given** any item record, **When** its keys are listed, **Then** the key order equals the documented field order and every value is JSON-serialisable without a custom encoder.
3. **Given** an item record, **When** the URDF path is read, **Then** it is a POSIX-style path relative to the repository root (`simulation/assets/waste_items/<file>.urdf`) and the file it names exists.
4. **Given** an unknown item id, **When** the catalog is queried for it, **Then** a `KeyError` naming the offending id is raised and no partial catalog is returned.
5. **Given** the report writer, **When** it is run, **Then** it writes the tracked Markdown report `simulation/reports/d32_waste_items_report.md` from a real probe result and a git-ignored JSON artifact under `runs/`, and refuses a path outside the repository.

---

### User Story 4 - Each item carries a surface-quality hint that is consistent with the D31 suction compliance gate (Priority: P2)

D31 shipped a probabilistic suction gate over the unchanged D08 `SuctionGripper` (`C_flat`, `C_tilt_rad`). D32's catalog carries, per item, the surface quality a perception stack would plausibly hand to that gate — a flatness `C_flat` in `[0, 1]` and a tilt `C_tilt_rad` in radians — so that D33-D35 and Reza's catalog can reason about which items a suction cup can actually pick. The hint is a simulator heuristic (documented as such, not a calibrated hardware measurement), but the derived verdict must be *the* D31/D08 verdict, not a copy of the formula: the catalog asks the unchanged D08 gate for the attachment probability and the named gate reason.

**Why this priority**: The Week 7 chain requires D32's assets to be usable by the D31 compliance model; the hint is what makes that connection explicit. It is P2 because the assets and catalog must exist first.

**Independent Test**: For each item, call the unchanged D08 `SuctionGripper.attachment_probability` with the item's hint and the default `GripperConfig`, and assert the catalog's derived `suction_attachment_probability` equals it exactly; assert `suction_gate_reason` is `ACCEPTED` when `C_flat > min_flatness` and `C_tilt_rad < max_tilt_rad`, `FLATNESS_BELOW_MIN` at or below the flatness limit, `TILT_ABOVE_MAX` at or above the tilt limit; assert the set of ten hints contains both accepted and rejected items.

**Acceptance Scenarios**:

1. **Given** an item spec, **When** its derived suction fields are read, **Then** `suction_gate_reason` is one of `ACCEPTED`, `FLATNESS_BELOW_MIN`, `TILT_ABOVE_MAX`, `suction_attachment_probability` is in `[0, 1]` and equals the D08 `SuctionGripper.attachment_probability` for the same hint and the default `GripperConfig`, and `suction_compatible` is `True` only when the reason is `ACCEPTED`.
2. **Given** the ten items, **When** the hints are collected, **Then** at least one item is suction-compatible and at least one is not, and every `C_flat` lies in `[0, 1]` and every `C_tilt_rad` lies in `[0, pi]`.
3. **Given** a crushed or deformed item, **When** its flatness hint is compared with the rigid item's hint in the same stream (when one exists), **Then** the crushed/deformed hint is not higher (a collapsed item does not present a better suction face than the intact one).

---

### Edge Cases

- **Missing asset file**: an item whose URDF file is absent is a hard load failure — the probe reports the item as failed, the verdict is `FAIL`, and no exception escapes the probe.
- **Malformed URDF**: a file that is not well-formed XML, or whose `<robot name>` duplicates another item's, fails the parse check and the verdict is `FAIL`.
- **Zero or negative mass**: a URDF whose `<mass value>` is `<= 0` is invalid; the probe rejects it rather than loading a static body.
- **Degenerate inertia**: a zero or negative diagonal inertia entry (for example a zero-thickness slab) is rejected; every item's smallest dimension is at least `10 mm` so the inertia stays strictly positive.
- **Geometry/dimension disagreement**: an item whose declared `dimensions_m` disagrees with the loaded body's `getAABB` beyond the cylinder collision-margin tolerance fails the probe.
- **Cylinder collision margin**: PyBullet inflates a cylinder AABB by the collision margin (`0.002 m` per side) even though `getCollisionShapeData` reports the nominal radius/length; the check tolerates exactly that margin and no more.
- **Cylinder inertia without the URDF flag**: PyBullet recomputes a cylinder's inertia from the collision shape unless `URDF_USE_INERTIA_FROM_FILE` is passed; the probe therefore checks the URDF inertia with the flag and separately asserts that a default-flag load still yields a positive inertia (so a downstream caller that does not pass the flag cannot get an invalid body).
- **Invalid catalog values**: a negative friction, a restitution outside `[0, 1]`, a non-finite dimension, an unknown condition, an unknown shape, a stream id outside `0..4`, a missing `W`-prefixed id, a `C_flat` outside `[0, 1]` or a `C_tilt_rad` outside `[0, pi]` raise `ValueError` at spec construction.
- **Non-square cylinder / sphere declaration**: a cylinder whose two cross-section dimensions differ, or a sphere whose three dimensions differ, is a `ValueError` — the geometry renderer would otherwise silently use one of them.
- **Duplicate ids or file names**: two specs sharing an item id, a name or a URDF file name raise `ValueError` at catalog assembly.
- **Unknown item lookup**: `get_waste_item("W99")` raises `KeyError` naming the id.
- **Path escape on write**: the JSON and report writers refuse a target path outside the repository root (`ValueError`), matching the D31 writer contract.
- **Ordering**: the catalog is ordered by item id (`W01`..`W10`), never by dictionary iteration order, so the digest is independent of insertion details.
- **No optional physics**: no item declares a mesh, a texture, a joint, a sensor or an actuator; a URDF that gains one of those would break the "single rigid body" contract.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The system MUST provide exactly ten waste-item URDF assets under `simulation/assets/waste_items/`, each a well-formed URDF (`<robot>` with one `<link>`) that `pybullet.loadURDF` loads in a headless `bullet.DIRECT` client without any network or out-of-repository asset access.
- **FR-002**: Each URDF MUST declare a `<visual>` and a `<collision>` geometry built from a primitive shape (box, cylinder or sphere) and an explicit `<inertial>` block with a strictly positive mass and a strictly positive-definite diagonal inertia tensor.
- **FR-003**: Each URDF MUST declare PyBullet contact properties inside its `<link>` (`<contact>` with `lateral_friction`, `spinning_friction`, `rolling_friction` and `restitution`) so a plain `pybullet.loadURDF` call applies the catalog friction and restitution without extra `changeDynamics` calls.
- **FR-004**: Each URDF MUST reference no external file: no mesh, texture, URL or absolute path — only inline primitive geometry and colour.
- **FR-005**: The ten items MUST cover the three conditions `rigid`, `crushed` and `deformed` with at least one item each, and MUST cover all five operational streams `0` (Residue / Debris), `1` (Rigid Plastics), `2` (Soft Plastics), `3` (Cardboard & Paper) and `4` (Metals) with at least one item each.
- **FR-006**: Every item's stream id MUST be a valid `simulation.streams.OperationalStream` value so the item inherits the workcell's bin routing.
- **FR-007**: A crushed or deformed item MUST be physically distinguishable from the rigid item of the same stream: its smallest bounding dimension MUST be strictly smaller than the rigid item's smallest bounding dimension in that stream.
- **FR-008**: The system MUST provide a new additive module `simulation/waste_items.py` exporting a frozen `WasteItemSpec` record per item with item id, name, display name, stream id, stream name, condition, geometry kind, bounding dimensions in metres, mass in kilograms, lateral/spinning/rolling friction, restitution, URDF relative path, surface-quality hint (`C_flat`, `C_tilt_rad`) and notes.
- **FR-009**: The module MUST expose `get_waste_item`, per-stream and per-condition grouping helpers, and a URDF path resolver returning the repository-relative POSIX path plus an absolute path for loading.
- **FR-010**: The module MUST reject invalid catalog values (unknown condition, unknown shape, out-of-range stream id, non-positive mass, non-positive or mismatched dimensions, negativity or out-of-range friction/restitution, `C_flat` outside `[0, 1]`, `C_tilt_rad` outside `[0, pi]`, malformed item id) with `ValueError`, and duplicate ids/names/file names with `ValueError` at catalog assembly.
- **FR-011**: The module MUST render each URDF deterministically from its spec (`render_waste_item_urdf`) and provide a writer (`write_waste_item_urdfs`) so the committed assets are reproducible; the committed file MUST be byte-identical to the rendered spec.
- **FR-012**: The module MUST provide `load_waste_item(item_id, client_id, ...)` that loads the item through `pybullet.loadURDF` with URDF inertia honoured and returns the body id, so D33-D35 have a single documented loader.
- **FR-013**: Each item's surface-quality hint MUST be consistent with the D31/D08 suction gate: the catalog's derived `suction_attachment_probability` MUST equal the unchanged D08 `SuctionGripper.attachment_probability` for the same hint and the default `GripperConfig`, and `suction_gate_reason` MUST be the named D08/D31 hard-gate reason.
- **FR-014**: The module MUST export a deterministic, schema-versioned, JSON-serialisable catalog payload with fixed item key order, item count, stream summary, condition summary and a `catalog_sha256` digest over the item records.
- **FR-015**: The module MUST provide a headless probe (`run_waste_item_probe`) that loads all ten URDFs in a `bullet.DIRECT` client and returns per-item measurements (mass, inertia, friction, restitution, collision and visual shape counts, AABB) plus named criteria and a `PASS`/`FAIL` verdict covering asset presence, parse, load, geometry, inertia, contact properties, coverage and JSON export.
- **FR-016**: The module MUST provide artifact writers for the git-ignored JSON payload (`runs/waste_items/d32_waste_items.json`) and the tracked Markdown evidence report (`simulation/reports/d32_waste_items_report.md`) recording the ten items, stream/condition coverage, PyBullet load verification, the metadata schema for Reza, the pytest count and the PASS/FAIL verdict; both writers MUST refuse a target outside the repository root.
- **FR-017**: The system MUST provide `tests/test_d32_waste_items.py` verifying exactly ten items exist, all ten URDFs parse and load cleanly in headless PyBullet, valid positive mass/inertia/collision/visual geometry, rigid/crushed/deformed coverage, valid operational stream mapping, and JSON-serialisable metadata export.
- **FR-018**: The system MUST NOT modify `simulation/train_obb.py`, `d13_yolo11_obb_colab.ipynb`, `simulation/paths.py`, `simulation/robot_daemon.py`, `simulation/suction_compliance.py` or any completed D26-D31 file/report, and MUST NOT create `simulation/reports/week_07_summary.md` or any D33-D35 artifact.

### Key Entities

- **Waste item spec**: the frozen catalog record for one asset (id, name, display name, stream, condition, geometry kind, dimensions, mass, friction, restitution, URDF path, surface-quality hint, notes).
- **Waste-item URDF**: the on-disk asset for one spec — a single-link robot with primitive visual and collision geometry, an inertial block and contact properties.
- **Condition**: the physical state of the packaging — `rigid` (keeps its shape), `crushed` (collapsed into a smaller volume) or `deformed` (folded, flattened or torn).
- **Surface-quality hint**: the `(C_flat, C_tilt_rad)` pair a perception stack would hand to the D31 suction compliance gate for that item, plus the derived gate reason, attachment probability and compatibility flag.
- **Catalog payload**: the schema `1.0` JSON handoff for Reza's D32 catalog — schema version, item count, stream summary, condition summary, the ten item records and the `catalog_sha256` digest.
- **Load verification row**: one probe row per item with the `bullet.DIRECT` measurements (body id, joints, mass, inertia, friction, restitution, shape counts, AABB).
- **Probe result / verdict**: the deterministic per-criterion booleans and the `PASS`/`FAIL` verdict that the report records.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Exactly ten waste-item URDFs exist under `simulation/assets/waste_items/`, and all ten load in a headless `bullet.DIRECT` client with a valid body id, zero joints and a positive mass (10 of 10, zero failures).
- **SC-002**: Every loaded item reports strictly positive inertia on all three axes, one visual primitive and one collision primitive, and physical values (mass, lateral/spinning/rolling friction, restitution) that match its catalog record.
- **SC-003**: All three conditions and all five operational streams are represented, and every crushed/deformed item is strictly thinner than the rigid item of its stream.
- **SC-004**: The catalog payload serialises to identical bytes and an identical `catalog_sha256` on repeated calls, round-trips through `json.dumps`/`json.loads`, and carries the documented field order for all ten records.
- **SC-005**: Every item's suction hint reproduces the unchanged D08 `SuctionGripper.attachment_probability` exactly and the set of hints contains at least one accepted and one rejected item.
- **SC-006**: `pytest tests/test_d32_waste_items.py -q` passes with zero failures and zero skips, and the probe verdict recorded in `simulation/reports/d32_waste_items_report.md` is `PASS`.

## Assumptions

- The ten assets are simulation assets for clutter physics, not scans of real packaging: dimensions, masses, friction and restitution are documented engineering estimates in SI units (metres, kilograms, seconds) chosen to be plausible for the material and to stay inside the UR5 workspace envelope (`R = 0.85 m` of D17 is far larger than every item's largest dimension of `0.30 m`).
- Primitive geometry (box, cylinder, sphere) is deliberately preferred over meshes: it keeps every URDF loadable offline with zero external files, keeps the collision geometry cheap for D33's clutter bed and makes the inertia analytically verifiable.
- Condition is expressed by geometry, not by a deformable model: a `crushed` or `deformed` item is a smaller or flatter rigid body, because PyBullet rigid-body physics has no crush state and the Week 7 gate only needs the clutter and tangle behaviour.
- The surface-quality hints are simulation heuristics for D31 compatibility, not calibrated measurements; the physical vacuum switch and real surface metrology stay bounded to D47.
- PyBullet is available in the local `D:\TraceSort-Data\.venv` environment; the catalog module itself imports only the standard library plus `simulation.streams`, reaching PyBullet lazily inside the loader and the probe, and reaching the D08 gate lazily for the suction hint.
- Reza's D32 catalog consumes the JSON payload as-is; D32 delivers the contract and the digest, not the database or API write.
- The asset folder name `simulation/assets/waste_items/` and the module name `simulation/waste_items.py` are the D32 paths fixed by the task; D33's spawner is expected to consume `WASTE_ITEM_SPECS` / `get_waste_item` / `load_waste_item` rather than re-declaring item constants.

## Out of Scope

- D33 clutter and tangle spawner, D34 IoU overlap rejector (`> 0.25`), D35 6-DoF secondary-arm evacuation, the Week 7 summary and the Gate 7 report.
- Any change to `simulation/train_obb.py`, `d13_yolo11_obb_colab.ipynb`, `simulation/paths.py`, `simulation/robot_daemon.py`, `simulation/suction_compliance.py`, `simulation/sim_gripper.py` or any D26-D31 test/report.
- Deformable-body (soft-body) modelling of crushing, photorealistic meshes/textures, or a physics model of the packaging material.
- Reza's catalog database schema, FastAPI endpoints, OEE or dashboard work.
- `git commit` / `git push` (all Week 7 work is pushed together after D35).

## Dependencies

- Read-only: `simulation/streams.py` (`OperationalStream` stream ids and names), `simulation/taxonomy.py` (`TARGET_BINS` routing), and — for the surface-quality hint only — `simulation/sim_gripper.py` (`GripperConfig`, `SurfaceQualityInput`, `SuctionGripper.attachment_probability`), consumed lazily and never modified.
- Test-only: `pybullet` (`bullet.DIRECT` client fixtures as in `tests/test_d07_conveyor.py` and `tests/test_d31_suction_compliance.py`) and `pytest` (`pytest.ini` sets `pythonpath = .`).
- Evidence: `simulation/reports/d32_waste_items_report.md` (tracked) and `runs/waste_items/d32_waste_items.json` (git-ignored).





