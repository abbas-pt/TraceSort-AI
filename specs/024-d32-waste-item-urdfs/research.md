# Phase 0 Research: Task D32 - 10 Waste-Item URDFs

**Feature**: `024-d32-waste-item-urdfs` | **Date**: 2026-12-26 | **Spec**: [spec.md](./spec.md) | **Plan**: [plan.md](./plan.md)

D32 has no `[NEEDS CLARIFICATION]` markers in the specification. The research below records the decisions that fix the asset and module shape, each with the alternative that was rejected. The governing constraints are the roadmap's Week 7 line ("D32 10 waste-item URDFs — rigid, crushed, deformed packaging items"), the constitution's "PyBullet owns all physics" rule, the Week 7 physics rule that everything stays in PyBullet terms, and the D32 handoff note `[Share specs -> Reza for D32 catalog]`.

## D-1 - Primitive geometry with an explicit inertial block, no meshes

- **Decision**: Every item is a single `<link>` whose `<visual>` and `<collision>` are one primitive (`box`, `cylinder` or `sphere`) with an inline `<material><color rgba="..."/>`, plus an explicit `<inertial>` block (`<mass>` and the analytic diagonal `<inertia>` for that primitive). No `<mesh>`, no texture, no `<joint>`, no `<sensor>`, no URL, no absolute path.
- **Why**: The task requires every URDF to load cleanly offline through `pybullet.loadURDF`. Primitive geometry guarantees that with zero external files (the conveyor precedent `simulation/assets/conveyor.urdf` is a box-only URDF), makes the inertia analytically verifiable, and keeps the collision geometry cheap for D33's clutter bed. PyBullet reports the primitive geometry back through `getCollisionShapeData` / `getVisualShapeData`, so the probe can verify what actually loaded.
- **Rejected**: Importing STL/DAE meshes for ten items (adds `.stl` assets that `.gitignore` deliberately narrows to `simulation/assets/**`, makes inertia dependent on a mesh import path, and adds no Gate 7 evidence); a box-only set (would not exercise PyBullet's cylinder/sphere inertia paths that D32 must prove load).

## D-2 - The catalog renders the URDFs; the URDFs are never hand-edited

- **Decision**: `simulation/waste_items.py` holds one frozen `WasteItemSpec` per item and `render_waste_item_urdf(spec)` returns the complete URDF text deterministically. `write_waste_item_urdfs()` writes all ten files. A pytest case asserts each committed file's bytes equal `render_waste_item_urdf(spec)`, and the probe re-checks it.
- **Why**: Mass, dimensions, friction and inertia appear in both the catalog and the URDF. Rendering the URDF from the spec makes drift structurally impossible, keeps the inertia math in one place (`_primitive_inertia`), and turns "the asset matches its metadata" from a manual review into an assertion.
- **Rejected**: Ten hand-written URDFs plus a separate Python table (two sources of truth for the same numbers); generating the files once from a throwaway script and deleting the generator (the numbers would then be unverifiable and unreproducible).

## D-3 - Condition is expressed as collapsed rigid geometry, not soft-body deformation

- **Decision**: A `crushed` or `deformed` item is a *smaller or flatter rigid body* of the same material: the crushed HDPE jug is a collapsed box instead of a tall container, the deformed LDPE bag is a thin folded slab, the crumpled paper ball is a sphere of reduced volume. `FR-007` requires the crushed/deformed item's smallest dimension to be strictly smaller than the rigid item's smallest dimension of the same stream, and mass is not increased.
- **Why**: PyBullet rigid-body physics has no crush state; the Week 7 gate needs clutter and tangle behaviour (`IoU > 0.25` rejection and evacuation), not material failure. Encoding the collapse in the geometry makes the difference measurable in `getAABB` rather than a label nobody can check.
- **Rejected**: A soft-body / FEM crush model (new dependency, non-deterministic, contradicts "PyBullet owns all physics" for zero gate value); a purely textual `condition` label with identical geometry (unverifiable; D33's overlap geometry would be blind to the condition).

## D-4 - PyBullet contact properties live in `<contact>` inside `<link>`

- **Decision**: Each URDF declares `lateral_friction`, `spinning_friction`, `rolling_friction` and `restitution` in a `<contact>` element *inside its `<link>`*. The probe asserts `getDynamicsInfo` reports exactly those values after a plain `loadURDF`, so no `changeDynamics` call is needed downstream.
- **Why**: Measured on this machine's PyBullet build: a `<contact>` block at the top level of `<robot>` is ignored (the body keeps the `0.5 / 0.0 / 0.0 / 0.0` defaults), while the same block inside `<link>` is honoured exactly. Keeping friction in the URDF means "physics 100% in PyBullet terms" and removes a per-body `changeDynamics` step from D33.
- **Rejected**: Applying friction with `changeDynamics` after every load (splits the physics definition between the asset and the caller, and a caller that forgets it silently gets the wrong friction); storing friction only as metadata (the physics server would never see it).

## D-5 - Cylinder inertia needs `URDF_USE_INERTIA_FROM_FILE`; boxes and spheres do not

- **Decision**: `load_waste_item()` loads with `flags=bullet.URDF_USE_INERTIA_FROM_FILE` so the URDF inertial block is authoritative. The probe measures the flagged load (and asserts exact equality with the catalog inertia) **and** a default-flag load (and asserts only that the inertia stays strictly positive).
- **Why**: Measured on this build: for a box the default load reproduces the URDF inertia exactly, and so does a sphere, but for a cylinder PyBullet recomputes the tensor from its collision shape (Bullet's cylinder inertia differs from the analytic `m(3r^2 + h^2)/12` and `m r^2/2`), so a plain load gives `1.3127e-4 / 2.4192e-5` instead of the declared `1.20556e-4 / 1.5246e-5`. Honouring the file keeps the catalog and the physics server in agreement; the default-flag check proves a downstream caller that forgets the flag still gets a physically valid body.
- **Rejected**: Not passing the flag and simply accepting PyBullet's recomputed tensor (metadata and physics would disagree for the two cylinder items); declaring the URDF inertia and never checking it (would let a typo ship unnoticed).

## D-6 - Surface-quality hints are derived by the unchanged D08 gate, never re-implemented

- **Decision**: Each `WasteItemSpec` carries one `(C_flat, C_tilt_rad)` hint (the pair a perception stack would hand to the D31 compliance gate). The derived fields - `suction_attachment_probability`, `suction_gate_reason`, `suction_compatible` - are produced by calling the *unchanged* D08 `SuctionGripper.attachment_probability(SurfaceQualityInput(C_flat, C_tilt_rad), GripperConfig())`, imported lazily inside the hint helper so the catalog module keeps importing only the standard library plus `simulation.streams`. The named reason follows the D31 ordering: `C_flat <= min_flatness` -> `FLATNESS_BELOW_MIN` first, then `C_tilt_rad >= max_tilt_rad` -> `TILT_ABOVE_MAX`, otherwise `ACCEPTED`.
- **Why**: D31's compliance layer is the single owner of the seal formula and its hard gate. Re-implementing `((C_flat - min)/(1 - min)) * (1 - C_tilt/max)` in D32 would silently drift the moment D08 changes, and the spec (FR-013) requires the catalog's probability to be *identical* to the D08 value. Importing lazily keeps the catalog importable (and the JSON handoff buildable) without a physics stack, while the D08 class still does the arithmetic. The hints are documented simulation heuristics (like D31's own values), not calibrated surface metrology - the physical vacuum switch stays bounded to D47.
- **Rejected**: Copying the D08 formula into `simulation/waste_items.py` (two formulas, guaranteed to diverge; the test would only prove the copy matches itself); storing only `(C_flat, C_tilt_rad)` and leaving the gate reason to the consumer (Reza's catalog would have to re-derive `ACCEPTED`/`FLATNESS_BELOW_MIN`/`TILT_ABOVE_MAX` and could disagree with D31).

## D-7 - A `bullet.DIRECT` probe measures the load, and two deterministic writers own the evidence

- **Decision**: `run_waste_item_probe()` opens its own `bullet.DIRECT` client (or reuses a caller-supplied one), loads all ten URDFs twice - once with `URDF_USE_INERTIA_FROM_FILE` and once with default flags - and records per item: body id, joint count, mass, local inertia diagonal, lateral/spinning/rolling friction, restitution, visual/collision shape counts and AABB. It returns named `ProbeCriterion` rows plus a `PASS`/`FAIL` verdict. `write_waste_items_json()` writes the schema `1.0` catalog payload (compact JSON) to the git-ignored `runs/waste_items/d32_waste_items.json`, and `write_waste_items_report()` writes the tracked `simulation/reports/d32_waste_items_report.md` from a real probe result. Both writers refuse a destination outside the repository root with `ValueError`.
- **Why**: The roadmap's D32 line and the spec's SC-001/SC-002 ask for "all 10 URDFs load cleanly in headless PyBullet", and a report that only re-states the catalog would be a claim, not evidence. Measuring the loaded body catches the failures an XML-only check cannot: a `<contact>` block in the wrong place, a cylinder inertia recomputed by Bullet, an AABB inflated by the collision margin, a mass that turns the body static. The JSON artifact lives under the git-ignored `runs/` tree (matching D21-D31) while the Markdown report is tracked evidence (matching D31's report convention), and the outside-root refusal keeps a typo'd path from writing outside the repo.
- **Rejected**: Checking only the XML text (never exercises `pybullet.loadURDF`, misses the D-4/D-5 behaviours measured on this build); a GUI client (breaks headless determinism on CI); writing the evidence inline from the test module (the report must be reproducible from a module call, like `write_compliance_report` in D31); letting the probe print to stdout only (no tracked artifact for Gate 7).

## Decision summary

| ID | Decision | Primary evidence |
|---|---|---|
| D-1 | Primitive geometry (box/cylinder/sphere) with explicit `<inertial>`; no meshes, textures, URLs, joints, sensors | ten `*.urdf` files parse, contain no external reference, load offline |
| D-2 | `simulation/waste_items.py` renders each URDF from its `WasteItemSpec`; committed bytes equal the rendered text | pytest byte-equality case; probe `assets_match_catalog` criterion |
| D-3 | `crushed`/`deformed` are collapsed rigid bodies, strictly thinner (and never heavier) than the rigid item of the same stream | probe `condition_and_stream_coverage`, `crushed_deformed_thinner_than_rigid` criteria |
| D-4 | Contact properties live in `<contact>` inside `<link>` | probe compares `getDynamicsInfo` friction/restitution with the catalog |
| D-5 | `load_waste_item` passes `URDF_USE_INERTIA_FROM_FILE`; the probe also checks a default-flag load stays positive-definite | probe `inertia_from_file_matches_catalog`, `default_flag_inertia_positive` |
| D-6 | Suction hints are derived by the unchanged D08 `SuctionGripper.attachment_probability` + the D31 gate-reason ordering | probe `suction_hint_matches_d08` criterion; pytest D08 identity case |
| D-7 | `bullet.DIRECT` probe, git-ignored JSON artifact and tracked Markdown report, both refusing outside-root paths | probe verdict; `write_waste_items_json` / `write_waste_items_report` |

## The ten items (stream-balanced, condition-balanced)

| ID | Name | Stream | Condition | Geometry | Bounding dimensions (m) | Mass (kg) |
|---|---|---|---|---|---|---|
| W01 | `rigid_pet_bottle` | 1 Rigid Plastics | rigid | cylinder | D 0.066 x 0.220 | 0.032 |
| W02 | `crushed_hdpe_jug` | 1 Rigid Plastics | crushed | box | 0.170 x 0.120 x 0.045 | 0.026 |
| W03 | `rigid_ldpe_pouch` | 2 Soft Plastics | rigid | box | 0.200 x 0.140 x 0.036 | 0.018 |
| W04 | `crushed_pp_wrapper` | 2 Soft Plastics | crushed | box | 0.140 x 0.095 x 0.010 | 0.006 |
| W05 | `rigid_cardboard_box` | 3 Cardboard & Paper | rigid | box | 0.240 x 0.180 x 0.150 | 0.180 |
| W06 | `flattened_cardboard` | 3 Cardboard & Paper | deformed | box | 0.240 x 0.180 x 0.018 | 0.140 |
| W07 | `crumpled_paper_ball` | 3 Cardboard & Paper | deformed | sphere | D 0.090 | 0.022 |
| W08 | `rigid_aluminium_can` | 4 Metals | rigid | cylinder | D 0.066 x 0.122 | 0.015 |
| W09 | `crushed_steel_can` | 4 Metals | crushed | box | 0.110 x 0.066 x 0.032 | 0.014 |
| W10 | `residue_debris_shard` | 0 Residue / Debris | rigid | box | 0.080 x 0.055 x 0.020 | 0.009 |

Every stream that holds a crushed or deformed item also holds a rigid item of the same stream (streams 1, 2, 3 and 4), because FR-007 can only be measured against a rigid counterpart; stream 0 carries the rigid debris shard. Conditions: 5 rigid, 3 crushed, 2 deformed; shapes: 7 box, 2 cylinder, 1 sphere - PyBullet's three primitive inertia paths are all exercised.

## Open items carried forward

- The surface-quality hints are simulation heuristics; the physical vacuum switch and any real surface metrology stay bounded to D47.
- D33's clutter spawner, D34's IoU `> 0.25` overlap rejector, D35's 6-DoF evacuation arm and the Week 7 summary are out of scope for D32 and consume `WASTE_ITEM_SPECS` / `get_waste_item` / `load_waste_item` without re-declaring item constants.

