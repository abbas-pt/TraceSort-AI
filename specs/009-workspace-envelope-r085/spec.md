# Feature Specification: Task D17 — Workspace Envelope (`R = 0.85 m` Reachability Filter)

**Feature Branch**: `009-workspace-envelope-r085`

**Created**: 2026-12-15

**Status**: Implemented — D17 verification complete

**Input**: User description: "Task D17 — Workspace envelope: implement the `R = 0.85 m` operational reachability filter for the single primary UR5 picking arm in `simulation/`, measured from the UR5 shoulder/base frame `{R1}` at `(0.48, -0.37)` in world coordinates. Validate candidate target poses `(target_position_m, target_rotation_so3)` against (1) the operational radial envelope `R = 0.85 m` plus an inner dead-zone/self-collision guard, (2) workcell collision/obstacle clearance (conveyor belt plane `z >= belt_thickness`, gantry frame, bin walls), and (3) URDF joint-limit and DLS IK feasibility using `simulation/ik_dls.py`. Verify that all four sorting bin centers `(0.56, -0.74)` … `(0.84, -1.02)` (max radius `~0.743 m`) and the active conveyor pick zones pass, while `r > 0.85 m` targets and the end-of-belt `Bin 0` at `(1.04, 0.0)` are rejected with structured reason codes. Expose `is_target_reachable`, `filter_reachable_targets`, and `ReachabilityResult` for Reza's D17 unreachable-target rejection pipeline. Scope only D17; do not implement D18–D20."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Reject targets outside the `R = 0.85 m` operational envelope (Priority: P1)

The perception stage produces candidate grasp poses anywhere on or near the 1.8 m conveyor. Before any IK solve or motion is planned, the envelope filter must reject every candidate whose horizontal distance from the UR5 base column exceeds `R = 0.85 m`, and must also reject candidates that fall inside the base column's inner dead zone where the wrist would self-collide.

**Why this priority**: This is the D17 acceptance criterion ("`R = 0.85 m` reachability filter verified vs URDF, limits, obstacles") and the first-line protection for the pick pipeline. Rejecting out-of-range candidates before IK keeps the real-time loop inside its latency budget and prevents the UR5 from being commanded to stretch for items it can never touch.

**Independent Test**: Query `is_target_reachable` for synthetic points placed exactly on the `0.85 m` boundary, just inside it, and just outside it; the inside/boundary points are accepted and outside points are rejected with `OUTSIDE_ENVELOPE_RADIUS`, all without raising.

**Acceptance Scenarios**:

1. **Given** a target whose horizontal distance from the base column is `< 0.85 m`, **When** the geometric pre-filter runs, **Then** it is not rejected by the envelope stage.
2. **Given** a target at exactly `0.85 m`, **When** filtered, **Then** it is accepted by the envelope stage (the documented boundary is inclusive) and the result reports `radial_distance_m == 0.85` within tolerance.
3. **Given** a target at `0.8501 m`, **When** filtered, **Then** it is rejected with reason code `OUTSIDE_ENVELOPE_RADIUS`, `reachable == False`, and `ik_verified == False`.
4. **Given** a target at `r < 0.12 m` from the base column, **When** filtered, **Then** it is rejected with `INSIDE_BASE_DEAD_ZONE`.

---

### User Story 2 - Clear the workcell: belt plane, gantry, bins, and residue chute (Priority: P2)

A candidate that is radially in range can still be inside solid equipment. The filter must reject poses below the floor, below/inside the conveyor belt body, closer than the `2 cm` belt-top grasp clearance, inside the camera-gantry frame, inside the sorting-bin walls or floors, and inside the end-of-belt residue discharge keep-out (`Bin 0`), each with its own reason code.

**Why this priority**: Contact with the belt, bin walls, or gantry would damage the gripper or the workcell. The `Bin 0` residue trough is deliberately out of the picking scope (Stream 0 residue bypasses actuation), so it must be a deterministic rejection rather than an IK-dependent outcome.

**Independent Test**: Query the filter with points inside the belt body, `5 mm` above the belt top, inside a bin wall, inside the gantry camera head, and at the `Bin 0` centre; each is rejected with its documented reason code.

**Acceptance Scenarios**:

1. **Given** a target inside the belt solid (`z < belt_thickness`), **When** filtered, **Then** it is rejected with `CONVEYOR_COLLISION`.
2. **Given** a target `1 cm` above the belt top (`z = 0.11 m`, below the `0.12 m` grasp clearance), **When** filtered, **Then** it is rejected with `BELOW_BELT_PLANE`.
3. **Given** a target inside a sorting-bin wall or bin floor solid, **When** filtered, **Then** it is rejected with `BIN_WALL_COLLISION` / `BIN_FLOOR_COLLISION`.
4. **Given** the end-of-belt residue bin centre `(1.04, 0.0)`, **When** filtered at trough height or hover height, **Then** it is rejected with `RESIDUE_DISCHARGE_KEEPOUT`.
5. **Given** a target inside the overhead camera-gantry frame, **When** filtered, **Then** it is rejected with `GANTRY_COLLISION`.

---

### User Story 3 - Confirm the operational targets are reachable (Priority: P3)

The four outboard sorting-bin centres (max radius `~0.743 m`) and the active conveyor pick region must pass every stage, including the full URDF joint-limit and DLS IK feasibility check, so the D16 solver is never asked for a pose the workcell cannot achieve.

**Why this priority**: These targets are the entire operational payload of the pick-and-place loop. If any were rejected, the pipeline would silently stop sorting; if they were accepted without IK verification, the daemon would fail later in the cycle.

**Independent Test**: Filter the four bin centres at the documented `0.30 m` transfer height and a grid of pick-region targets; all are accepted with `ik_verified == True`, in-limit joints, and FK residuals below `1 mm` / `1e-2 rad`.

**Acceptance Scenarios**:

1. **Given** the four sorting-bin centres at `z = 0.30 m`, **When** filtered with IK verification, **Then** all four are reachable, `ik_verified == True`, and the returned joints are inside the URDF limits.
2. **Given** the maximum bin radius (`Bin 4`, `~0.743 m`), **When** filtered, **Then** `radial_distance_m` is below `0.85 m` with a documented positive margin.
3. **Given** the active conveyor pick region (`x ∈ [-0.25, 0.05]`, `y ∈ [-0.25, 0.05]`, `z = 0.15 m`), **When** filtered, **Then** every sampled target is reachable.
4. **Given** a candidate inside the envelope but infeasible for the DLS solver with the requested orientation, **When** filtered with IK verification, **Then** it is rejected with `IK_NOT_CONVERGED` and the residual errors are reported.

---

### User Story 4 - Fast, deterministic rejection API for Reza's D17 pipeline (Priority: P4)

Reza's unreachable-target rejection pipeline needs one call that scores a batch of candidates, keeps the accepted subset, and exposes structured reason codes for logging, without importing private helpers or a PyBullet client.

**Why this priority**: The roadmap marks D17 as "Share -> Reza for D17 unreachable reject". A stable, typed, deterministic contract avoids rework across the team boundary.

**Independent Test**: Import only documented names, pass a mixed batch of candidates, and check ordering, counts, reason codes, determinism across repeated calls, and the latency budgets.

**Acceptance Scenarios**:

1. **Given** a mixed batch, **When** `filter_reachable_targets(..., include_rejected=True)` runs, **Then** one `ReachabilityResult` is returned per input in input order.
2. **Given** the same batch run twice, **When** results are compared, **Then** they are identical (determinism).
3. **Given** a geometric pre-filter query, **When** benchmarked, **Then** p95 latency is `< 1 ms`; with full DLS IK verification, p95 latency is `< 2 ms`.
4. **Given** invalid input (NaN/inf position, wrong shape, non-orthonormal rotation), **When** filtered, **Then** a clear `ValueError` is raised.

---

### Edge Cases

- Boundary point at exactly `r = 0.85 m`: accepted (inclusive bound), reported with `envelope_margin_m == 0`.
- Point exactly on the inner dead-zone radius `r = 0.12 m`: accepted.
- Boundary point at exactly `z = 0.12 m` (belt top + `2 cm` clearance): accepted.
- Point exactly on the belt top `z = belt_thickness`: rejected as `CONVEYOR_COLLISION` (solid boundary is inclusive).
- Bin centre at exactly `z = 0.30 m` with wall top `0.28 m` + `1 cm` obstacle clearance: accepted.
- Target NaN/inf, wrong-length position, wrong-shape/non-orthonormal/left-handed rotation: `ValueError`.
- Rotation omitted: the documented tool-down orientation is used for IK verification.
- `verify_ik=False`: geometric/obstacle verdict is returned with `ik_verified == False` (never `True`).
- Empty batch: returns an empty list.
- Envelope accepted but IK infeasible: `IK_NOT_CONVERGED` with finite residual metadata.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The implementation MUST define the operational reachability radius `R = 0.85 m` and document that it is an operational envelope bound, **not** the raw UR5 link-length sum (`d1 + a2 + a3 + hypot(d4, d5) + d6 ≈ 1.135 m`).
- **FR-002**: Radial distance MUST be measured in the `{R1}` base plane from the UR5 base column at world `(0.48, -0.37)` (base origin `(0.48, -0.37, 0.10)`), and the base constants MUST stay consistent with the workcell (`world.py`).
- **FR-003**: The filter MUST reject `r > 0.85 m` with `OUTSIDE_ENVELOPE_RADIUS` and `r < 0.12 m` with `INSIDE_BASE_DEAD_ZONE`.
- **FR-004**: The filter MUST reject targets below the ground plane (`BELOW_FLOOR`), inside the conveyor belt body (`CONVEYOR_COLLISION`), below the `belt_thickness + 0.02 m` grasp clearance (`BELOW_BELT_PLANE`), inside the gantry frame (`GANTRY_COLLISION`), inside sorting-bin walls/floors (`BIN_WALL_COLLISION` / `BIN_FLOOR_COLLISION`), and inside the residue discharge keep-out (`RESIDUE_DISCHARGE_KEEPOUT`).
- **FR-005**: Obstacle clearance MUST be evaluated with a documented `1 cm` inflation margin on keep-out volumes, while the belt-top grasp clearance stays `2 cm`.
- **FR-006**: When `verify_ik=True`, the filter MUST call `simulation.ik_dls.solve_dls_ik` on the base-frame target pose from the documented `REACHABILITY_IK_SEED` (overridable via `q_init`) and confirm convergence plus joint-limit compliance; failures MUST return `JOINT_LIMIT_VIOLATION` or `IK_NOT_CONVERGED`.
- **FR-007**: All four sorting-bin centres at the documented `0.30 m` transfer height MUST be reachable with `ik_verified == True`.
- **FR-008**: All targets in the documented active conveyor pick region MUST be reachable; the end-of-belt `Bin 0` at `(1.04, 0.0)` and upstream belt corners MUST be rejected.
- **FR-009**: The public API MUST expose `is_target_reachable`, `filter_reachable_targets`, `ReachabilityResult` (with `reachable`, `reason_code`, `radial_distance_m`, `ik_verified`), plus `ReachabilityReason`, `TargetCandidate`, `WorkspaceEnvelope`, and the documented constants.
- **FR-010**: Results MUST be deterministic for identical inputs and ordering-preserving for batch filters.
- **FR-011**: Geometric/obstacle pre-filter queries MUST complete in `< 1 ms` and full IK-verified queries in `< 2 ms` (measured per operational target as the clean-slice minimum of repeated samples; the audit report also records medians and maxima).
- **FR-012**: Invalid input MUST raise `ValueError`; ordinary rejections MUST NOT raise.
- **FR-013**: The module MUST be standalone simulation code (no PyBullet client, no database, no file writes) and MUST NOT modify D01–D16 modules or behaviour.
- **FR-014**: The implementation MUST NOT implement D18–D20 (moving-frame kinematics, quintic planner, dynamic interception) or collision-aware IK.

### Key Entities *(include if feature involves data)*

- **ReachabilityResult**: Frozen record with `reachable`, `reason_code`, `radial_distance_m`, `ik_verified`, world/base target position, envelope margin, obstacle name, and optional IK metadata (`joint_positions`, iterations, residual errors).
- **ReachabilityReason**: Enumerated, string-valued rejection reason codes suitable for JSON logging.
- **WorkspaceEnvelope**: Frozen configuration of base pose, `R`, inner dead zone, minimum target height, obstacle set, and IK verification tolerances; one documented default instance.
- **BoxObstacle**: Named axis-aligned workcell keep-out volume with an associated reason code and clearance margin.
- **TargetCandidate**: Position (world metres) + optional SO(3) rotation + optional label, the unit of batch filtering.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: 100% of `r ≤ 0.85 m` in-envelope probe points are accepted by the radial stage and 100% of `r > 0.85 m` points are rejected with `OUTSIDE_ENVELOPE_RADIUS`.
- **SC-002**: All four sorting-bin centres and every sampled active pick-region target are accepted with `ik_verified == True`, in-limit joints, and FK residual `< 1 mm` / `< 1e-2 rad`.
- **SC-003**: `Bin 0` at `(1.04, 0.0)` and the upstream belt corners are rejected deterministically with explicit reason codes.
- **SC-004**: p95 latency `< 1 ms` for the geometric/obstacle pre-filter and per-target clean-slice latency `< 2 ms` for full DLS IK verification.
- **SC-005**: The full project pytest suite (D01–D16 plus D17) passes with zero failures and the 153 existing tests are unchanged.
- **SC-006**: No new Pylance/type errors are reported for the new module and tests.

## Assumptions

- `{R1}` is the URDF `base_link` root placed at world `(0.48, -0.37, 0.10)` by `world.create_workcell`; its axes stay parallel to the world axes, so the same SO(3) matrices apply in both frames.
- `radial_distance_m` is the **horizontal** (XY) distance from the base column axis, which is the documented D17 envelope metric; the 3D distance is also reported.
- The belt plane is the conveyor URDF top face at `z = belt_thickness = 0.10 m`; the workcell's own minimum Cartesian target height is `0.12 m` (`UR5_TARGET_CLEARANCE_M = 0.02`).
- The sorting-bin transfer waypoint is `0.30 m` (`world.bin_transfer_height`), above the `0.28 m` wall top, so bin centres are evaluated at that height.
- The active pick region is the reachable subset of the belt near the pick station: `x ∈ [-0.25, 0.05]`, `y ∈ [-0.25, 0.05]`, `z = 0.15 m`. The far (`y > 0.05`) upstream belt edge lies outside `R = 0.85 m` because the arm is mounted at `y = -0.37`.
- `Bin 0` (residue discharge) is an explicit keep-out: Stream 0 residue leaves the cell by gravity, never by the picking arm.
- IK verification uses the D16 acceptance tolerances (`1e-3 m`, `1e-2 rad`) and the documented tool-down grasp orientation when the caller omits a rotation.
- Reza consumes only the documented public API; no PyBullet runtime is required to run the filter.
- Benchmarks run on the local Windows laptop with `D:\TraceSort-Data\.venv`, without GPU or network access.


