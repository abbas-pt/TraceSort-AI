# Implementation Plan: Task D32 - 10 Waste-Item URDFs (Rigid, Crushed & Deformed Packaging)

**Branch**: `024-d32-waste-item-urdfs` | **Date**: 2026-12-26 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `/specs/024-d32-waste-item-urdfs/spec.md`

## Summary

Deliver the Week 7 clutter assets as ten primitive-geometry waste-item URDFs under `simulation/assets/waste_items/` plus a new, additive catalog/loader module `simulation/waste_items.py`. The module is the single source of truth: it holds one frozen `WasteItemSpec` per item (id, name, stream, condition, geometry kind, bounding dimensions, mass, friction, restitution, URDF relative path, D31 surface-quality hint) and renders each URDF deterministically from that spec (`render_waste_item_urdf`), so the committed assets are byte-reproducible from the catalog and cannot drift from their metadata. `write_waste_item_urdfs()` regenerates all ten files; `load_waste_item()` is the one documented `pybullet.loadURDF` entry point (URDF inertia honoured via `URDF_USE_INERTIA_FROM_FILE`) that D33-D35 consume. The set covers the three conditions (`rigid`, `crushed`, `deformed`) and all five operational streams (`0` Residue / Debris, `1` Rigid Plastics, `2` Soft Plastics, `3` Cardboard & Paper, `4` Metals), and every crushed/deformed item is physically thinner than the rigid item of its stream. `catalog_payload()` exports the schema `1.0` deterministic JSON handoff (`item_count`, stream summary, condition summary, ten item records, `catalog_sha256`) for Reza's D32 catalog; each item's derived `suction_gate_reason` / `suction_attachment_probability` is computed by the unchanged D08 `SuctionGripper.attachment_probability`, so the hint cannot drift from D31. `run_waste_item_probe()` loads all ten URDFs in a `bullet.DIRECT` client, measures mass, inertia, friction, restitution, shape counts and AABB, and returns named criteria with a `PASS`/`FAIL` verdict; `write_waste_items_json()` and `write_waste_items_report()` write the git-ignored payload and the tracked Markdown evidence. `tests/test_d32_waste_items.py` proves the assets, the metadata, the coverage, the JSON export and the live PyBullet load path.

## Technical Context

**Language/Version**: Python 3.10.1 (`D:\TraceSort-Data\.venv`)

**Primary Dependencies**: Standard library only - `dataclasses`, `hashlib`, `json`, `math`, `pathlib`, `typing` - plus two existing repository modules consumed read-only: `simulation.streams` (`OperationalStream`, stdlib-only) and, lazily inside the suction-hint helper, `simulation.sim_gripper` (`GripperConfig`, `SurfaceQualityInput`, `SuctionGripper.attachment_probability`). `pybullet` is imported lazily inside `load_waste_item()` / `run_waste_item_probe()` and directly by the test module (`bullet.DIRECT` fixtures, as in `tests/test_d07_conveyor.py` and `tests/test_d31_suction_compliance.py`). `pytest` for the suite (`pytest.ini` sets `pythonpath = .`). No new third-party dependency, no database, no network.

**Storage**: No database. Ten tracked XML assets under `simulation/assets/waste_items/`, one git-ignored compact JSON artifact (`runs/waste_items/d32_waste_items.json`) and one tracked Markdown evidence report (`simulation/reports/d32_waste_items_report.md`).

**Testing**: `pytest` run as `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest tests/test_d32_waste_items.py -q`. Deterministic: fixed asset bytes, `bullet.DIRECT` clients only (no GUI, no threads, no wall-clock time), no sleeps.

**Target Platform**: Local Windows laptop, CPU only, offline, zero budget.

**Project Type**: Single Python simulation library (`simulation/`) with tests in `tests/`.

**Performance Goals**: Ten URDF parses, ten `bullet.DIRECT` loads and the probe must finish well under a second so the D32 test module stays fast; `catalog_payload()` is O(items) and recomputes nothing beyond the D08 hint.

**Constraints**: `simulation/train_obb.py`, `d13_yolo11_obb_colab.ipynb`, `simulation/paths.py`, `simulation/robot_daemon.py`, `simulation/suction_compliance.py`, `simulation/sim_gripper.py` and every completed D26-D31 module/test/report stay unmodified; primitive geometry only (no mesh/texture/URL/absolute path in any URDF); no soft-body or crush modelling; no SQLite; no second picking arm; `ValueError`/`KeyError` on invalid catalog values and lookups; no `simulation/reports/week_07_summary.md`; no `git commit`/`git push`.

**Scale/Scope**: Ten URDF assets, one new module (`simulation/waste_items.py`), one new test module (`tests/test_d32_waste_items.py`), one new report (`simulation/reports/d32_waste_items_report.md`), one git-ignored JSON artifact path and this Spec-Kit folder.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Gate | Status | Evidence |
|---|---|---|
| I. Zero-Budget Execution | PASS | Standard library plus two existing repository modules; assets are inline primitive geometry; no paid service, no new dependency, no download. |
| II. PyBullet Owns All Physics | PASS | Every item is a PyBullet rigid body loaded with `pybullet.loadURDF`; mass, inertia, friction, restitution and geometry are URDF properties read back from the physics server, and the probe proves the load in a `bullet.DIRECT` client. Nothing in the module computes physics outside PyBullet. |
| III. Two-Arm Scope Only | PASS | The items are inert manipulanda; no arm, gripper or third body is added or modified. |
| IV. Heavy Data on HDD | PASS | Ten XML files of a few kB each under `simulation/assets/waste_items/`; no dataset, checkpoint or media; the JSON artifact is a small file under the git-ignored `runs/` tree. |
| V. Pytest for Every Code Task | PASS | New `tests/test_d32_waste_items.py` plus a full-suite regression run. |
| Single SQLite database | PASS | No storage layer touched; the payload is a handoff contract for Reza's catalog, not a database. |
| Day-level scope discipline | PASS | Scope limited to D32 (ten URDFs, catalog/loader, tests, evidence); no D33-D35 work and no Week 7 summary. |
| Automatic Weekly Summary Rule | PASS | The Week 7 summary is a D35 deliverable and is not claimed here. |
| Open Item honesty | PASS | Dimensions, masses, friction, restitution and surface-quality hints are recorded as documented simulation estimates, not calibrated hardware values; the physical vacuum switch stays bounded to D47. |
| D08/D31 contract fidelity | PASS | The suction hint is derived by calling the unchanged D08 `SuctionGripper.attachment_probability`, and D31's named gate reasons are reused verbatim; neither module is modified. |
| Stream routing fidelity | PASS | Every item's `stream_id` is validated against `simulation.streams.OperationalStream` and labelled with the v3.4 roadmap stream names, so the item inherits the workcell's `TARGET_BINS` routing. |

**Result**: No violations; Complexity Tracking records the two deliberate modelling assumptions (condition expressed as shrunken/flattened rigid geometry instead of soft-body crushing, and per-item URDF generation from the catalog instead of hand-written XML).

## Project Structure

### Documentation (this feature)

```text
specs/024-d32-waste-item-urdfs/
├── spec.md              # Feature specification (completed by $speckit-specify)
├── plan.md              # This file ($speckit-plan output)
├── research.md          # Phase 0 output: asset, geometry, inertia, hint and evidence decisions
├── data-model.md        # Phase 1 output: entities, validation, item schema and payload contract
├── quickstart.md        # Phase 1 output: runnable validation guide
├── contracts/           # Phase 1 output: public API contract
│   └── waste_item_catalog_api.md
├── checklists/
│   └── requirements.md  # Requirement quality checklist
└── tasks.md             # Phase 2 output ($speckit-tasks)
```

### Source Code (repository root)

```text
simulation/
├── waste_items.py                 # D32 NEW: specs, URDF renderer/writer, loader, catalog, probe, writers
├── streams.py                     # UNCHANGED (OperationalStream consumed read-only)
├── sim_gripper.py                 # D08 UNCHANGED (suction gate consumed read-only, lazily)
├── suction_compliance.py          # D31 UNCHANGED
├── paths.py                       # UNCHANGED
├── robot_daemon.py                # D09/D26 UNCHANGED
├── assets/
│   ├── conveyor.urdf              # D07 UNCHANGED
│   ├── ur5/                       # D06 UNCHANGED
│   └── waste_items/               # D32 NEW asset folder
│       ├── w01_rigid_pet_bottle.urdf
│       ├── w02_crushed_hdpe_jug.urdf
│       ├── w03_rigid_ldpe_pouch.urdf
│       ├── w04_crushed_pp_wrapper.urdf
│       ├── w05_rigid_cardboard_box.urdf
│       ├── w06_flattened_cardboard.urdf
│       ├── w07_crumpled_paper_ball.urdf
│       ├── w08_rigid_aluminium_can.urdf
│       ├── w09_crushed_steel_can.urdf
│       └── w10_residue_debris_shard.urdf
└── reports/
    └── d32_waste_items_report.md  # D32 NEW evidence report

tests/
├── test_d07_conveyor.py            # UNCHANGED (URDF load fixture pattern reused)
├── test_d31_suction_compliance.py  # UNCHANGED
├── test_d32_waste_items.py         # D32 NEW test module
└── ...                             # all other existing tests unchanged

runs/
└── waste_items/
    └── d32_waste_items.json        # D32 NEW artifact, git-ignored
```

**Structure Decision**: The repository is a single Python simulation project. D32 adds one asset folder with ten URDFs, one module under `simulation/`, one test module under `tests/`, one Markdown report and one git-ignored JSON artifact, matching the D21-D31 convention. The catalog owns the assets in one direction only: specs render URDFs, URDFs are never edited by hand, and a pytest case asserts the committed bytes equal the rendered spec, so metadata and asset cannot drift apart while D33-D35 build on them. Every stream that holds a crushed or deformed item also holds a rigid counterpart in that stream (FR-007 can only be measured against one), so stream 2 carries the rigid LDPE pouch (W03) as the counterpart of the crushed PP wrapper (W04); the full ten-item table is in `research.md` and `data-model.md`.

## Phase 0 / Phase 1 Outputs

- `research.md` records the seven D32 decisions (primitive geometry with inline inertia, per-item URDF rendered from the catalog, condition expressed as collapsed rigid geometry, `<contact>` inside `<link>` for friction/restitution, `URDF_USE_INERTIA_FROM_FILE` for cylinder inertia fidelity, D08-derived surface-quality hints, and a `bullet.DIRECT` probe plus deterministic artifact writers) with rejected alternatives.
- `data-model.md` records every entity, field validation rule, the ten-item catalog table, the fixed item key order, the payload and digest contract and the report contract.
- `contracts/waste_item_catalog_api.md` records the public call signatures, return types, JSON key order, loader flags and the error contract.
- `quickstart.md` records the runnable validation commands and expected outcomes.

## Complexity Tracking

| Violation | Why Needed | Simpler Alternative Rejected Because |
|-----------|------------|-------------------------------------|
| Condition is expressed as shrunken/flattened rigid geometry, not soft-body crushing | PyBullet rigid-body physics has no crush state, the Week 7 gate only needs clutter and tangle behaviour, and a soft-body model would add dependency cost and non-determinism for zero gate evidence. | A deformable-body (FEM/soft-body) packing model would break "PyBullet owns all physics" determinism, add a dependency and delay D33-D35 without changing any Gate 7 check. |
| The ten URDFs are rendered from the catalog instead of being hand-written | A single source of truth makes metadata/asset drift impossible and lets pytest assert byte equality; inertia, contact properties and the stream/condition coverage are then enforced by construction. | Hand-writing ten URDFs and a separate metadata table duplicates mass/dimension/inertia numbers in two places that silently drift on the first edit. |
| The probe loads all ten URDFs in a `bullet.DIRECT` client from inside the module | D32's acceptance criterion is "all 10 URDFs load cleanly in headless PyBullet", and the report must carry the measured evidence (mass, inertia, AABB) from a real load, not a claim. | An XML-only check would never exercise `pybullet.loadURDF`, the very thing the roadmap's D32 line requires; a GUI client would break headless determinism. |

**Post-design re-check**: PASS after Phase 1 design. The design adds no dependency, no soft-body physics, no second arm, no database and no D33+ scope; asset presence/parse/load, geometry, inertia, contact properties, coverage, JSON export and the D08-consistent suction hint are all verifiable with `pytest`.


