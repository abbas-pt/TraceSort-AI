# Tasks: Task D32 - 10 Waste-Item URDFs (Rigid, Crushed & Deformed Packaging)

**Input**: Design documents from `/specs/024-d32-waste-item-urdfs/`

**Prerequisites**: `plan.md`, `spec.md`, `research.md`, `data-model.md`, `contracts/waste_item_catalog_api.md`, `quickstart.md`

**Tests**: REQUIRED. The roadmap mandates `pytest` for D32 (`Track A`); test tasks precede implementation for every user story.

**Organization**: Tasks are grouped by user story (US1-US4) so the ten loadable assets, the condition/stream coverage, Reza's JSON catalog handoff and the D08-consistent suction hints are independently verifiable.

**Status**: In progress - tasks are executed in order; `tests/test_d32_waste_items.py`, `simulation/reports/d32_waste_items_report.md` and the git-ignored `runs/waste_items/d32_waste_items.json` are generated from real runs.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files or independent test regions)
- **[Story]**: US1, US2, US3, US4
- Exact file paths are included in every task.

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Add the D32 module, the asset folder, the test scaffold and the artifact paths without touching any D01-D31 file.

- [ ] T001 Finish `specs/024-d32-waste-item-urdfs/research.md` (append decisions D-6 and D-7, the decision summary, the ten-item table and the carried-forward open items) and create the Phase 1 artifacts `data-model.md`, `contracts/waste_item_catalog_api.md`, `quickstart.md` and this `tasks.md`.
- [ ] T002 Create `simulation/waste_items.py` skeleton: module docstring, `from __future__ import annotations`, standard-library imports (`dataclasses`, `hashlib`, `json`, `math`, `pathlib`, `typing`), the read-only import `from simulation.streams import OperationalStream`, the D32 constants of `data-model.md` section 1 (`D32_WASTE_ITEMS_SCHEMA_VERSION`, `WASTE_ITEM_ASSET_DIR`, `WASTE_ITEMS_JSON_PATH`, `WASTE_ITEMS_REPORT_PATH`, `WASTE_ITEM_COUNT`, `CONDITIONS`, `SHAPES`, `STREAM_NAMES`, `MIN_DIMENSION_M`, `MIN_MASS_KG`, `FRICTION_TOLERANCE`, `INERTIA_TOLERANCE`, `CYLINDER_AABB_MARGIN_M`, the three `SUCTION_GATE_REASON_*` constants, `SUCTION_GATE_REASONS`, `WASTE_ITEM_VERDICT_PASS`, `WASTE_ITEM_VERDICT_FAIL`, `ITEM_FIELD_ORDER`, `PAYLOAD_FIELD_ORDER`) and `__all__`.
- [ ] T003 [P] Create the asset folder `simulation/assets/waste_items/` (via `write_waste_item_urdfs()` in T013) and confirm no `_tmp_*.py` helper or `_tmp_urdf/` probe leftover remains at the repository root.
- [ ] T004 [P] Confirm the module adds no third-party dependency, opens no database, and that the protected files (`simulation/train_obb.py`, `d13_yolo11_obb_colab.ipynb`, `simulation/paths.py`, `simulation/robot_daemon.py`, `simulation/suction_compliance.py`, `simulation/sim_gripper.py`, `simulation/reports/d26`..`d31`) stay unmodified.

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Validated spec record, analytic inertia, stream/condition grouping and URDF rendering - used by every user story.

**CRITICAL**: US1-US4 depend on this phase.

- [ ] T005 Implement `WasteItemSpec` (frozen dataclass, 16 fields, the full `ValueError` validation matrix of `data-model.md` section 2.1) plus the derived properties `stream_name`, `urdf_path`, `smallest_dimension_m`, `suction_gate_reason`, `suction_attachment_probability`, `suction_compatible` and `to_record()` in `ITEM_FIELD_ORDER`.
- [ ] T006 Implement `primitive_inertia(shape, dimensions_m, mass_kg)` for box, cylinder and sphere (`ValueError` on unknown shape or non-positive values).
- [ ] T007 Implement `WASTE_ITEM_SPECS` (the ten specs of `data-model.md` section 2.2, ordered `W01`..`W10`), the duplicate id/name/urdf-file assembly guard, the `_SPECS_BY_ID` index, `get_waste_item`, `items_by_stream`, `items_by_condition`, `urdf_relative_path` and `urdf_path`.
- [ ] T008 Implement `render_waste_item_urdf(spec)` - deterministic XML with `<inertial>`, `<visual>`, `<collision>` (primitive only) and `<contact>` inside `<link>` - and `write_waste_item_urdfs(directory=None)` writing all ten files byte-identically.

**Checkpoint**: Ten specs render to ten files and validate; all stories can be built.

## Phase 3: User Story 1 - Ten physical waste-item assets exist and every one loads cleanly in headless PyBullet (Priority: P1) MVP

**Goal**: `load_waste_item(item_id, client_id, ...)` loads the URDF with `URDF_USE_INERTIA_FROM_FILE`; `run_waste_item_probe()` measures all ten bodies in `bullet.DIRECT` (mass, inertia, friction, restitution, shape counts, AABB) and returns named criteria plus a verdict.

**Independent Test**: Probe/load all ten URDFs in a `bullet.DIRECT` client: body id `>= 0`, `getNumJoints == 0`, positive mass equal to the catalog mass, positive-definite inertia diagonal equal to the analytic value with the flag (and still positive without it), friction/restitution equal to the catalog, one visual + one collision primitive, AABB matching the declared dimensions.

### Tests for User Story 1

- [ ] T009 [P] [US1] `tests/test_d32_waste_items.py`: ten `*.urdf` files exist, are well-formed XML with unique `<robot name>` and exactly one `<link>`, contain no `<mesh>`/URL/absolute path/joint/sensor/actuator, and the committed bytes equal `render_waste_item_urdf(spec)`.
- [ ] T010 [P] [US1] `test_every_item_loads_in_direct_client_with_valid_body` (body id `>= 0`, `getNumJoints == 0`, `removeBody` succeeds), parametrized over the ten ids.
- [ ] T011 [P] [US1] `test_loaded_physics_matches_catalog` (mass, inertia diagonal with the flag, friction/restitution, default-flag inertia still positive), parametrized over the ten ids.
- [ ] T012 [P] [US1] `test_loaded_geometry_matches_dimensions` (one visual + one collision primitive of the right kind, AABB within the declared dimensions with the cylinder margin tolerance).

### Implementation for User Story 1

- [ ] T013 [US1] Implement `load_waste_item` (lazy `import pybullet as bullet`, single `loadURDF` call with the flags switch, returns the body id; `KeyError` on unknown id).
- [ ] T014 [US1] Implement `WasteItemProbeRow`, `WasteItemProbeResult`, `ProbeCriterion` and `run_waste_item_probe(client_id=None)` measuring each item twice (flagged + default) and building the first eleven criteria of `data-model.md` section 2.5.

**Checkpoint**: All ten assets load and measure cleanly in `bullet.DIRECT`; the probe verdict covers the asset/load/geometry physics criteria.

## Phase 4: User Story 2 - Rigid, crushed and deformed conditions and all five operational streams are covered (Priority: P1)

**Goal**: All three conditions and all five streams appear; every crushed/deformed item is strictly thinner and not heavier than the rigid counterpart of its stream.

**Independent Test**: Group `WASTE_ITEM_SPECS` by condition and by stream; assert each condition has at least one item, `{0,1,2,3,4}` are all present and map to `OperationalStream`, and each crushed/deformed item is strictly thinner and not heavier than its stream's rigid item.

### Tests for User Story 2

- [ ] T015 [P] [US2] `test_conditions_and_streams_are_covered` (three conditions, five streams, valid `OperationalStream` ids, unique ids/names/urdf files, `W01`..`W10` ordering, all three shapes present).
- [ ] T016 [P] [US2] `test_crushed_and_deformed_items_are_thinner_and_not_heavier_than_the_rigid_counterpart` (per stream).
- [ ] T017 [P] [US2] `test_stream_and_condition_grouping_helpers` (`items_by_stream`, `items_by_condition`, `get_waste_item`, `urdf_relative_path`, `KeyError`/`ValueError` contract).

### Implementation for User Story 2

- [ ] T018 [US2] Add the probe criteria `condition_and_stream_coverage` and `crushed_deformed_thinner_than_rigid` to `run_waste_item_probe()`.

**Checkpoint**: The catalog is a stream-balanced, condition-balanced test set, not ten copies of one item.

## Phase 5: User Story 3 - A deterministic, JSON-serialisable metadata catalog is handed to Reza (Priority: P2)

**Goal**: `catalog_payload()` builds the schema `1.0` payload (fixed key order, stream/condition summary, ten records, `catalog_sha256`); the JSON artifact and the Markdown report are written by two deterministic writers that refuse outside-root paths.

**Independent Test**: Build the payload twice, assert identical compact JSON and digest, round-trip it through `json.dumps`/`json.loads`, assert the key order equals `ITEM_FIELD_ORDER`, and assert every value is a JSON scalar/list/dict.

### Tests for User Story 3

- [ ] T019 [P] [US3] `test_catalog_payload_is_deterministic_and_round_trips` (schema `1.0`, `item_count == 10`, summary counts, stable `catalog_sha256`, `json` round-trip, JSON-only values).
- [ ] T020 [P] [US3] `test_catalog_item_records_follow_the_documented_key_order` and `test_urdf_paths_are_repo_relative_and_exist`.
- [ ] T021 [P] [US3] `test_catalog_validation_rejects_invalid_values` (the `ValueError` matrix: condition, shape, stream, mass, dimensions, friction, restitution, `C_flat`, `C_tilt_rad`, item id, duplicate ids) and `test_unknown_item_lookup_raises_key_error`.
- [ ] T022 [P] [US3] `test_json_and_report_writers_are_deterministic_and_write_the_verdict` plus `test_writers_refuse_paths_outside_the_repository` (`ValueError`), and the report content checks (ten items, coverage, load verification, schema for Reza, verdict, pytest count).

### Implementation for User Story 3

- [ ] T023 [US3] Implement `catalog_digest`, `catalog_payload`, `_compact_json`, `_resolved`, `_prepare_destination` (outside-root `ValueError`) and the payload validation.
- [ ] T024 [US3] Implement `write_waste_items_json`, the report renderer `_render_report` and `write_waste_items_report` (schema, ten-item table, stream/condition coverage, PyBullet verification table, metadata schema for Reza, criteria and verdict, pytest count, scope).

**Checkpoint**: Reza's D32 catalog can ingest `runs/waste_items/d32_waste_items.json` and re-verify `catalog_sha256`; the tracked report carries the measured evidence.

## Phase 6: User Story 4 - Each item carries a surface-quality hint consistent with the D31 suction gate (Priority: P2)

**Goal**: Each spec carries `(C_flat, C_tilt_rad)`; `suction_hint` derives the gate reason, probability and compatibility from the unchanged D08 `SuctionGripper.attachment_probability` and the D31 reason ordering.

**Independent Test**: For each item, call the D08 `SuctionGripper.attachment_probability` with the hint and the default `GripperConfig` and assert equality with the catalog value; assert the reason ordering and that accepted and rejected items both exist.

### Tests for User Story 4

- [ ] T025 [P] [US4] `test_suction_hint_matches_the_d08_gate_exactly` (every item, probability identity, reason ordering, `suction_compatible` iff `ACCEPTED`).
- [ ] T026 [P] [US4] `test_suction_hints_cover_accepted_and_rejected_and_are_monotonic_under_collapse` (at least one accepted, one rejected; crushed/deformed `C_flat` not above the rigid counterpart; ranges `[0, 1]` and `[0, pi]`).

### Implementation for User Story 4

- [ ] T027 [US4] Implement `suction_hint` (lazy D08 import, `SurfaceQualityInput`, `GripperConfig`, D31 reason ordering) and the `suction_hint_matches_d08` probe criterion.

**Checkpoint**: D33-D35 and Reza's catalog can ask "would the D31 cup pick this?" and get the D08/D31 answer.

## Phase 7: Polish & Verification

- [ ] T028 Run `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest tests/test_d32_waste_items.py -q` and record the exact pass count.
- [ ] T029 Generate the evidence artifacts from a real probe result: `runs/waste_items/d32_waste_items.json` and `simulation/reports/d32_waste_items_report.md` (with the pytest count from T028).
- [ ] T030 Delete the `_tmp_*.py` helpers and `_tmp_*` probe leftovers at the repository root and confirm `git status` shows only the intended D32 files.
- [ ] T031 Confirm the protected files (`simulation/train_obb.py`, `d13_yolo11_obb_colab.ipynb`, `simulation/paths.py`, `simulation/robot_daemon.py`, `simulation/suction_compliance.py`, `simulation/sim_gripper.py`, D26-D31 reports) are unmodified, that `simulation/reports/week_07_summary.md` was not created, and that no `git commit`/`git push` was run.

## Dependencies & Execution Order

- Phase 1 (T001-T004) -> Phase 2 (T005-T008) -> US1 (T009-T014) -> US2 (T015-T018) -> US3 (T019-T024) -> US4 (T025-T027) -> Polish (T028-T031).
- US1 is the MVP: ten loadable URDFs in `bullet.DIRECT`.
- US2 depends on the specs and helpers of Phase 2 only; US3 and US4 depend on Phase 2 plus the probe (US1) for their criteria.
- Test tasks are parallel within a story (`[P]`) because they touch independent regions of `tests/test_d32_waste_items.py`.

## Implementation Strategy

Implement in ID order: finish the spec-kit artifacts, build the catalog module bottom-up (spec -> inertia -> render -> loader -> probe -> payload -> writers -> hints), generate the ten URDFs, then write the test module and run it before generating the JSON artifact and the report.
