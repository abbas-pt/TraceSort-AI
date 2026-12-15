# Contract: D17 Workspace Envelope Public API (Handoff to Reza)

**Module**: `simulation.workspace`
**Stability**: Public for Reza's D17 unreachable-target rejection pipeline and later D18–D20 consumers. Private helpers are prefixed with `_` and are not part of the contract.

## Exported constants

```python
OPERATIONAL_REACH_RADIUS_M: float          # 0.85 (operational bound, NOT the link sum)
RAW_LINK_REACH_SUM_M: float                # ~1.1348, documented for contrast only
INNER_DEAD_ZONE_RADIUS_M: float            # 0.12
UR5_BASE_WORLD_POSITION_M: tuple[float, float, float]   # (0.48, -0.37, 0.10)
BELT_THICKNESS_M: float                    # 0.10
BELT_CLEARANCE_M: float                    # 0.02
MIN_TARGET_HEIGHT_M: float                 # 0.12
OBSTACLE_CLEARANCE_M: float                # 0.01
BIN_TRANSFER_HEIGHT_M: float               # 0.30
SORTING_BIN_CENTERS_XY: tuple[tuple[float, float], ...]
RESIDUE_BIN_CENTER_XY: tuple[float, float]             # (1.04, 0.0)  = Bin 0
CONVEYOR_PICK_ZONE_X_RANGE_M: tuple[float, float]
CONVEYOR_PICK_ZONE_Y_RANGE_M: tuple[float, float]
CONVEYOR_PICK_HEIGHT_M: float                          # 0.15
DEFAULT_TARGET_ROTATION_SO3: tuple[tuple[float, float, float], ...]
REACHABILITY_DLS_CONFIG: DLSConfig                     # 1e-3 m, 1e-2 rad, 40 iters
REACHABILITY_IK_SEED: tuple[float, ...]                # (0.6, -1.35, 1.5, -1.55, -1.45, 0.2)
WORKCELL_OBSTACLES: tuple[BoxObstacle, ...]
DEFAULT_WORKSPACE: WorkspaceEnvelope
```

## Functions

### `is_target_reachable(target_position_m, target_rotation_so3=None, *, verify_ik=True, q_init=None, workspace=None) -> ReachabilityResult`

- `target_position_m`: length-3 finite sequence, **world** metres.
- `target_rotation_so3`: 3×3 SO(3) matrix (or `(w, x, y, z)` quaternion); `None` ⇒ `DEFAULT_TARGET_ROTATION_SO3` tool-down grasp.
- `verify_ik`: when `True`, run the D16 DLS IK gate (joint limits + convergence) and set `ik_verified=True` on success. When `False`, return the geometric/obstacle verdict with `ik_verified=False`.
- `q_init`: optional warm start forwarded to `solve_dls_ik`; defaults to `REACHABILITY_IK_SEED`.
- `workspace`: optional `WorkspaceEnvelope` override (default `DEFAULT_WORKSPACE`).
- Returns a `ReachabilityResult` for every valid query, including rejections. **Never** raises for a simple rejection.
- Raises `ValueError` for non-finite/wrong-shape position or rotation.

### `filter_reachable_targets(targets, *, verify_ik=True, q_init=None, include_rejected=False, workspace=None) -> list[ReachabilityResult]`

- `targets`: iterable of `TargetCandidate`, `(position, rotation | None)` pairs, or bare length-3 world positions (which use the default tool-down rotation).
- Returns one result per input **in input order**; with `include_rejected=False` (default) only the reachable ones are returned.
- Ordering-preserving, deterministic, and short-circuits geometric rejects before the IK stage.
- Raises `ValueError` on invalid input; an empty batch returns `[]`.

### Helpers

- `sorting_bin_center_world(bin_number, *, height_m=BIN_TRANSFER_HEIGHT_M) -> tuple[float, float, float]` — `bin_number ∈ 1..4`, else `ValueError`.
- `sorting_bin_centers_world(*, height_m=BIN_TRANSFER_HEIGHT_M) -> tuple[tuple[float, float, float], ...]`.
- `residue_bin_center_world(*, height_m=0.03) -> tuple[float, float, float]` — `Bin 0` (always rejected).
- `belt_pick_zone_targets(*, height_m=CONVEYOR_PICK_HEIGHT_M, steps=3, rotation_so3=None) -> tuple[TargetCandidate, ...]` — grid over the active pick region.

## Result contract (`ReachabilityResult`)

| Attribute | Type | Guarantee |
|---|---|---|
| `reachable` | `bool` | `True` iff `reason_code == ReachabilityReason.REACHABLE` |
| `reason_code` | `ReachabilityReason` | one structured code; `.value` is JSON-friendly |
| `radial_distance_m` | `float` | horizontal distance from the base column (`{R1}` XY) |
| `ik_verified` | `bool` | `True` only when the DLS IK gate ran and passed |
| `target_position_m` / `target_position_base_m` | `tuple[float, float, float]` | world / `{R1}` target |
| `straight_line_distance_m` | `float` | 3D distance from the base origin |
| `envelope_margin_m` | `float` | `0.85 − radial_distance_m` |
| `blocking_obstacle` | `str \| None` | obstacle name for obstacle rejections |
| `joint_positions` | `tuple[float, ...] \| None` | six in-limit joints when the IK stage ran |
| `ik_iterations` / `ik_position_error_m` / `ik_orientation_error_rad` | `int` / `float \| None` / `float \| None` | residual metadata |
| `to_dict()` | `dict[str, object]` | JSON-serializable snapshot |

## Guarantees and non-goals

- **Guaranteed**: deterministic results; no PyBullet client, database, network, or file I/O; `r ≤ 0.85 m` inclusive; explicit reason code for every rejection; batch ordering preserved.
- **Rejection codes**: `OUTSIDE_ENVELOPE_RADIUS`, `INSIDE_BASE_DEAD_ZONE`, `BELOW_FLOOR`, `CONVEYOR_COLLISION`, `BELOW_BELT_PLANE`, `BIN_WALL_COLLISION`, `BIN_FLOOR_COLLISION`, `GANTRY_COLLISION`, `RESIDUE_DISCHARGE_KEEPOUT`, `JOINT_LIMIT_VIOLATION`, `IK_NOT_CONVERGED`.
- **Not in D17**: moving-frame/belt kinematics (D18), quintic trajectory planning (D19), dynamic interception (D20), collision-aware IK, motion planning, and physics stepping.

## Minimal usage

```python
from simulation.workspace import (
    ReachabilityReason,
    belt_pick_zone_targets,
    filter_reachable_targets,
    is_target_reachable,
    sorting_bin_center_world,
)

result = is_target_reachable(sorting_bin_center_world(1))
assert result.reachable and result.ik_verified
assert result.reason_code is ReachabilityReason.REACHABLE

rejected = is_target_reachable((1.04, 0.0, 0.03))   # Bin 0 residue trough
assert not rejected.reachable
assert rejected.reason_code is ReachabilityReason.RESIDUE_DISCHARGE_KEEPOUT

accepted = filter_reachable_targets(belt_pick_zone_targets())  # active pick region
assert len(accepted) == 9
```
