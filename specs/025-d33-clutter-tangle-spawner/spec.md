# Feature Specification: Task D33 - Clutter and Tangle Spawner

**Feature Branch**: `025-d33-clutter-tangle-spawner`

**Created**: 2026-12-26

**Status**: Specification phase — D33 is a Track A day (Full Spec-Kit Lifecycle) per the roadmap "Daily Task Execution Routing Rule".

**Verification**: Planned verification: `pytest tests/test_d33_clutter_spawner.py -q` (D33 test module, new). Evidence artifact: `simulation/reports/d33_clutter_spawner_report.md` (new).

**Input**: User description: "Implement my D33 task strictly according to `tracesort_ai_abbas_coding_agent_roadmap_v3_4.md` (`Week 7: Clutter Physics, 6-DoF Emptying Arm & RFTwin Start`, Gate 7): **Clutter and tangle spawner**. This is a **Track A** task. You MUST follow the mandatory 4-step Spec Kit lifecycle in exact order: `$speckit-specify` → `$speckit-plan` → `$speckit-tasks` → `$speckit-implement` + `pytest`. Strict constraints: Do NOT modify `simulation/train_obb.py`, `d13_yolo11_obb_colab.ipynb`, `simulation/paths.py`, `simulation/robot_daemon.py`, `simulation/suction_compliance.py`, `simulation/waste_items.py`, or any completed D26–D32 files/reports. Do NOT run `git commit` or `git push`. Do NOT jump ahead to D34–D35 and do NOT generate `simulation/reports/week_07_summary.md`. Keep physics 100% in PyBullet terms and reuse the 10 waste-item URDFs/specs from D32 (`simulation/waste_items.py`). Budget = $0.00."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Deterministic seeded clutter spawning on the conveyor zone (Priority: P1)

The spawner places waste items onto the conveyor zone in headless PyBullet (`p.DIRECT`) using D32 URDFs (`simulation/waste_items.py`). Spawning must be fully deterministic given a random seed, producing repeatable item positions, orientations, and IDs across runs.

**Why this priority**: Determinism and repeatability are fundamental for simulation testing, regression suites, and fair comparison of clutter removal algorithms.

**Independent Test**: Call the spawner twice with the same seed and assert that all spawned item IDs, positions, orientations, and item specifications match exactly bit-for-bit.

**Acceptance Scenarios**:
1. **Given** a fixed random seed, **When** `spawn_clutter()` is invoked twice, **Then** identical item positions and orientations are generated.
2. **Given** different seeds, **When** `spawn_clutter()` is invoked, **Then** distinct spatial configurations are produced within valid conveyor boundaries.
3. **Given** loaded items, **When** queried via PyBullet physics server, **Then** all items reside within the conveyor spawn area limits.

---

### User Story 2 - Overlapping/touching clutter pairs and isolated control items (Priority: P1)

To test clutter handling (clutter physics and IoU rejection), the spawner generates both isolated control items and deliberately overlapping/touching waste-item pairs (tangled / clustered clutter).

**Why this priority**: Gate 7 requires testing against both isolated items and tangled clusters to ensure downstream perception and IoU rejectors (D34) function correctly.

**Independent Test**: Inspect generated spawn configurations and verify that the requested ratio of isolated items vs. overlapping pairs is respected, and measure bounding box overlaps or contact points.

**Acceptance Scenarios**:
1. **Given** a spawner config with overlapping pairs enabled, **When** clutter is spawned, **Then** at least one pair of items is placed within touching or overlapping proximity.
2. **Given** isolated control items, **When** spawned, **Then** their minimum separation distance exceeds the overlap threshold.
3. **Given** spawn metadata, **When** inspected, **Then each item record clearly indicates whether it belongs to an isolated item or an overlapping pair tag group.

---

### User Story 3 - Structured JSON-serializable spawn metadata & overlap tags for Reza (Priority: P2)

The spawner emits structured metadata and overlap/pair tags ready for handoff to Reza's D33 clutter annotation parser and our upcoming D34 IoU rejector.

**Why this priority**: Handoff contracts enable integration with annotation pipelines and D34 modules without tight coupling.

**Independent Test**: Export spawn metadata to JSON, assert it round-trips via `json.dumps`/`json.loads`, and verify schema compliance.

**Acceptance Scenarios**:
1. **Given** a completed spawn session, **When** metadata is exported, **Then** it contains schema version, item count, item records, pair group tags, and a stable SHA256 digest.
2. **Given** exported JSON, **When** validated against schema, **Then** all fields are JSON-serializable scalars, lists, or dictionaries.

---

### User Story 4 - Headless PyBullet verification & evidence report (Priority: P2)

The implementation verifies successful loading and settling in a headless `p.DIRECT` client and generates `simulation/reports/d33_clutter_spawner_report.md`.

**Why this priority**: Evidence reports provide transparent verification of spawner parameters, overlap schemas, and PASS/FAIL test verdicts.

**Independent Test**: Run probe and test suite, verifying that all criteria pass and report file is written correctly.

**Acceptance Scenarios**:
1. **Given** test execution, **When** `pytest tests/test_d33_clutter_spawner.py -q` runs, **Then** all tests pass successfully.
2. **Given** report generation, **When** executed, **Then** `simulation/reports/d33_clutter_spawner_report.md` is created and tracked.
