# Contract: D16 UR5 DLS IK Public API (Handoff to Reza)

**Module**: `simulation.ik_dls`
**Stability**: Public for Reza's D16 IK pytest suite and later D17–D20 consumers. Private helpers are prefixed with `_` and are not part of the contract.

## Exported constants

```python
UR5_LINK_LENGTHS: Mapping[str, float]      # d1, a2, a3, d4, d5, d6 (m)
UR5_JOINT_NAMES: tuple[str, ...]           # 6 names in URDF order
UR5_JOINT_LOWER_LIMITS: tuple[float, ...]  # rad
UR5_JOINT_UPPER_LIMITS: tuple[float, ...]  # rad
UR5_JOINT_LIMITS: tuple[tuple[float, float], ...]
DEFAULT_IK_SEED: tuple[float, ...]         # limit-safe elbow-up seed (rad)
```

## Functions

### `forward_kinematics(joint_positions) -> tuple[np.ndarray, np.ndarray]`

- Returns `(position_m, rotation_so3)` of the UR5 `tool0` frame in the UR5 base frame.
- `position_m` shape `(3,)`, `rotation_so3` shape `(3, 3)`, orthonormal, `det = +1`.
- Raises `ValueError` for wrong length / non-finite input.

### `geometric_jacobian(joint_positions) -> np.ndarray`

- Returns the 6×6 geometric Jacobian in `[linear; angular]` row order, expressed in the UR5 base frame at the current `tool0` pose.
- Raises `ValueError` for wrong length / non-finite input.

### `rotation_matrix_from_quaternion(quaternion) -> np.ndarray`

- Accepts `(w, x, y, z)` (scalar first), normalizes it, and returns a 3×3 rotation matrix.
- Raises `ValueError` for non-finite or zero-norm input.

### `pose_error(current_position, current_rotation, target_position, target_rotation) -> tuple[np.ndarray, np.ndarray]`

- Returns `(translation_error_m, orientation_error_rad_vector)`; the orientation vector is the SO(3) log map in the base frame.
- Shapes: `(3,)` and `(3,)`.

### `solve_dls_ik(target_position_m, target_rotation_so3, q_init=None, *, config=None, damping=None, max_iterations=None, position_tolerance_m=None, orientation_tolerance_rad=None) -> IKSolution`

- Solves full 6-DoF IK with the damped least-squares step `Δq = Jᵀ(JJᵀ + λ²I)⁻¹e`.
- `target_position_m`: length-3 finite sequence, metres, UR5 base frame `{R1}`.
- `target_rotation_so3`: 3×3 SO(3) matrix or quaternion `(w, x, y, z)`.
- `q_init`: optional warm start, length 6; defaults to `DEFAULT_IK_SEED` when `None`.
- `config`: optional `DLSConfig`; scalar keyword overrides are applied on top.
- Default convergence tolerances are `1e-4 m` and `1e-4 rad`, 10× tighter than the D16 acceptance limits (`1 mm`, `1e-2 rad`). `DLSConfig` can tighten or relax them.
- Targets farther than the UR5 maximum extended reach are returned immediately as a finite best-effort `success=False` result (a coarse numerical guard; the D17 `R = 0.85 m` operational envelope is out of scope).
- Returns `IKSolution` in all numerically valid cases, including unreachable targets (`success == False`).
- Raises `ValueError` for invalid pose, invalid `q_init`, invalid rotation, or invalid solver parameters.
- Aliases: `solve_ik(...)` and `inverse_kinematics_dls(...)`.

## Result contract (`IKSolution`)

| Attribute | Type | Guarantee |
|---|---|---|
| `joint_positions` | `tuple[float, ...]` | Always length 6, finite, within `UR5_JOINT_LIMITS` |
| `success` | `bool` | `True` iff both residual errors are within tolerances |
| `iterations` | `int` | Number of DLS iterations performed |
| `position_error_m` | `float` | Residual translation error in metres |
| `orientation_error_rad` | `float` | Residual orientation error in radians |
| `damping` | `float` | Effective λ on the last iteration |
| `converged_early` | `bool` | `True` when stopped before the iteration cap |

## Guarantees and non-goals

- **Guaranteed**: deterministic results for identical inputs; no PyBullet client required; no exceptions on non-convergence; joints always clamped; quaternion and matrix rotations are equivalent inputs.
- **Not in D16**: workspace-envelope rejection (D17), moving-frame/belt kinematics (D18), trajectory/spline generation (D19), dynamic interception (D20), collision-aware solving, and physics stepping.

## Minimal usage

```python
import numpy as np
from simulation.ik_dls import forward_kinematics, solve_dls_ik

q_goal = np.array([0.0, -1.35, 1.55, -1.57, -1.57, 0.0])
position, rotation = forward_kinematics(q_goal)

solution = solve_dls_ik(position, rotation, q_init=q_goal + 0.1)
assert solution.success
assert solution.position_error_m < 1e-3
assert solution.orientation_error_rad < 1e-2
```
