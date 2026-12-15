# Data Model: Task D17 — Workspace Envelope (`R = 0.85 m` Reachability Filter)

## Constants (module-level, immutable)

| Constant | Value | Source / meaning |
|---|---|---|
| `OPERATIONAL_REACH_RADIUS_M` | `0.85` | Roadmap operational reach filter (not the link sum) |
| `RAW_LINK_REACH_SUM_M` | `≈ 1.1326` | `d1 + a2 + a3 + hypot(d4, d5) + d6` from `ik_dls` |
| `INNER_DEAD_ZONE_RADIUS_M` | `0.12` | Base-column / wrist self-collision guard |
| `UR5_BASE_WORLD_POSITION_M` | `(0.48, -0.37, 0.10)` | `world.create_workcell` arm base mount |
| `BELT_LENGTH_M` / `BELT_WIDTH_M` | `1.8` / `0.5` | Conveyor URDF `conveyor_base` box |
| `BELT_THICKNESS_M` | `0.10` | `SimulationConfig.belt_thickness`; belt top face |
| `BELT_CLEARANCE_M` | `0.02` | `world.UR5_TARGET_CLEARANCE_M` |
| `MIN_TARGET_HEIGHT_M` | `0.12` | `BELT_THICKNESS_M + BELT_CLEARANCE_M` |
| `OBSTACLE_CLEARANCE_M` | `0.01` | Default keep-out inflation margin |
| `BIN_DEPTH_M` / `BIN_WIDTH_M` | `0.25` / `0.22` | Sorting-bin footprint |
| `BIN_WALL_THICKNESS_M` / `BIN_WALL_HEIGHT_M` | `0.015` / `0.18` | Sorting-bin wall solids |
| `BIN_TRANSFER_HEIGHT_M` | `0.30` | `world.bin_transfer_height` |
| `SORTING_BIN_CENTERS_XY` | `(0.56, -0.74)`, `(0.84, -0.74)`, `(0.56, -1.02)`, `(0.84, -1.02)` | `world.SORTING_BIN_GRID` |
| `RESIDUE_BIN_CENTER_XY` | `(1.04, 0.0)` | `world.RESIDUE_BIN_CENTER_XY` (`Bin 0`) |
| `CONVEYOR_PICK_ZONE_X_RANGE_M` | `(-0.25, 0.05)` | Active pick region along the belt |
| `CONVEYOR_PICK_ZONE_Y_RANGE_M` | `(-0.25, 0.05)` | Reachable belt band (arm mounted at `y = -0.37`) |
| `CONVEYOR_PICK_HEIGHT_M` | `0.15` | Item-top grasp height above the belt |
| `DEFAULT_TARGET_ROTATION_SO3` | `((1,0,0),(0,-1,0),(0,0,-1))` | Tool-down grasp (`sim_arm.UR5_TOOL_DOWN_EULER`) |
| `REACHABILITY_DLS_CONFIG` | `1e-3 m`, `1e-2 rad`, 40 iters | D16 acceptance tolerances |
| `REACHABILITY_IK_SEED` | `(0.6, -1.35, 1.5, -1.55, -1.45, 0.2)` | D17 feasibility-probe seed (limit-safe, elbow-up) |

**Validation**: all values are finite; `OPERATIONAL_REACH_RADIUS_M > INNER_DEAD_ZONE_RADIUS_M > 0`; `MIN_TARGET_HEIGHT_M > BELT_THICKNESS_M`. Tests assert consistency with `world.py` / `config.py`.

## ReachabilityReason (string enum)

| Member | Meaning |
|---|---|
| `REACHABLE` | All stages passed |
| `OUTSIDE_ENVELOPE_RADIUS` | `r > 0.85 m` |
| `INSIDE_BASE_DEAD_ZONE` | `r < 0.12 m` |
| `BELOW_FLOOR` | `z < 0 m` |
| `CONVEYOR_COLLISION` | Inside the belt solid |
| `BELOW_BELT_PLANE` | `belt_thickness ≤ z < 0.12 m` |
| `BIN_WALL_COLLISION` | Inside a sorting-bin wall |
| `BIN_FLOOR_COLLISION` | Inside a sorting-bin floor |
| `GANTRY_COLLISION` | Inside the camera-gantry frame |
| `RESIDUE_DISCHARGE_KEEPOUT` | Inside the `Bin 0` discharge chute |
| `JOINT_LIMIT_VIOLATION` | IK returned an out-of-limit joint |
| `IK_NOT_CONVERGED` | DLS IK failed within tolerances |

String values equal the member names so the codes are stable for JSON logging.

## BoxObstacle (frozen dataclass)

| Field | Type | Constraint |
|---|---|---|
| `name` | `str` | non-empty, unique within the tuple |
| `reason_code` | `ReachabilityReason` | must not be `REACHABLE` |
| `minimum_m` | `tuple[float, float, float]` | finite, component-wise `< maximum_m` |
| `maximum_m` | `tuple[float, float, float]` | finite |
| `clearance_m` | `float` | finite, `>= 0` |

**Behaviour**: `contains(point)` is an inclusive AABB test on bounds inflated by `clearance_m` on every axis.

## WorkspaceEnvelope (frozen dataclass)

| Field | Type | Default |
|---|---|---|
| `base_position_m` | `tuple[float, float, float]` | `UR5_BASE_WORLD_POSITION_M` |
| `operational_radius_m` | `float` | `0.85` |
| `inner_dead_zone_radius_m` | `float` | `0.12` |
| `minimum_target_height_m` | `float` | `0.12` |
| `obstacles` | `tuple[BoxObstacle, ...]` | `WORKCELL_OBSTACLES` |
| `ik_config` | `DLSConfig` | `REACHABILITY_DLS_CONFIG` |

**Methods**: `to_base_frame(position)`, `to_world_frame(position)`, `radial_distance_m(position)`, `static_rejection(position) -> (ReachabilityReason, obstacle_name | None)`, `evaluate(position, rotation=None, *, verify_ik=True, q_init=None) -> ReachabilityResult`, `is_target_reachable(...)`, `filter_targets(...)`.

**Batch inputs**: `filter_reachable_targets` accepts `TargetCandidate` records, `(position, rotation)` pairs, or bare length-3 world positions (which use the default tool-down rotation). Ordering is preserved in every case.

**Validation**: finite base; `operational_radius_m > inner_dead_zone_radius_m > 0`; `minimum_target_height_m >= 0`; non-empty unique obstacle names.

## TargetCandidate (frozen dataclass)

| Field | Type | Constraint |
|---|---|---|
| `position_m` | `tuple[float, float, float]` | finite (world metres) |
| `rotation_so3` | `tuple` / `np.ndarray` / `None` | SO(3) when supplied; `None` ⇒ tool-down default |
| `label` | `str` | free-form diagnostics tag |

## ReachabilityResult (frozen dataclass)

| Field | Type | Meaning / validation |
|---|---|---|
| `reachable` | `bool` | `True` iff `reason_code == REACHABLE` |
| `reason_code` | `ReachabilityReason` | exactly one code per query |
| `radial_distance_m` | `float` | finite, `>= 0`; horizontal distance from the base column |
| `ik_verified` | `bool` | `True` only when the IK stage ran and passed |
| `target_position_m` | `tuple[float, float, float]` | echoed world target |
| `target_position_base_m` | `tuple[float, float, float]` | target in `{R1}` |
| `straight_line_distance_m` | `float` | 3D distance from the base origin |
| `envelope_margin_m` | `float` | `R − radial_distance_m` (may be negative) |
| `blocking_obstacle` | `str \| None` | obstacle name for obstacle rejections |
| `joint_positions` | `tuple[float, ...] \| None` | 6 joints when the IK stage ran |
| `ik_iterations` | `int` | `>= 0` |
| `ik_position_error_m` | `float \| None` | finite, `>= 0` |
| `ik_orientation_error_rad` | `float \| None` | finite, `>= 0` |

**Consistency rules (enforced in `__post_init__`)**: `reachable == (reason_code is REACHABLE)`; `ik_verified` implies `reachable`; IK metadata present iff the IK stage ran; `to_dict()` yields JSON-serializable primitives with `reason_code.value`.

**State transitions**: `candidate → validation → floor → obstacles → radial envelope → dead zone → belt clearance → [IK] → ReachabilityResult`. Invalid input raises `ValueError` before any result is produced; every other outcome is a result.

