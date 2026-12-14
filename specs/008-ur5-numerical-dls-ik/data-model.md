# Data Model: Task D16 — UR5 Numerical DLS IK Solver

## UR5_LINK_LENGTHS (constant mapping)

| Field | Value (m) | Source |
|---|---|---|
| `d1` | `0.089` | Roadmap UR5 parameters |
| `a2` | `0.425` | Roadmap UR5 parameters |
| `a3` | `0.392` | Roadmap UR5 parameters |
| `d4` | `0.109` | Roadmap UR5 parameters |
| `d5` | `0.095` | Roadmap UR5 parameters |
| `d6` | `0.082` | Roadmap UR5 parameters |

**Validation**: immutable; positive; used by both FK and the Jacobian.

## UR5_JOINT_NAMES / UR5_JOINT_LIMITS (constants)

| Index | Joint | Lower (rad) | Upper (rad) |
|---|---|---|---|
| 0 | `shoulder_pan_joint` | `-2π` | `+2π` |
| 1 | `shoulder_lift_joint` | `-2π` | `+2π` |
| 2 | `elbow_joint` | `-π` | `+π` |
| 3 | `wrist_1_joint` | `-2π` | `+2π` |
| 4 | `wrist_2_joint` | `-2π` | `+2π` |
| 5 | `wrist_3_joint` | `-2π` | `+2π` |

**Validation**: exactly six joints; `lower < upper`; values must match `simulation/assets/ur5/ur5.urdf` (verified via `load_ur5`).

## DLSConfig (frozen dataclass, all fields optional)

| Field | Type | Default | Constraint |
|---|---|---|---|
| `damping` | `float` | `0.02` | `> 0` |
| `damping_min` | `float` | `0.01` | `> 0`, `<= damping_max` |
| `damping_max` | `float` | `0.15` | `>= damping_min` |
| `adaptive_damping` | `bool` | `True` | — |
| `adaptive_gain` | `float` | `0.05` | `>= 0` |
| `max_iterations` | `int` | `60` | `>= 1` |
| `max_joint_step_rad` | `float` | `0.35` | `> 0` |
| `position_tolerance_m` | `float` | `1e-4` | `> 0` |
| `orientation_tolerance_rad` | `float` | `1e-4` | `> 0` |

**Validation**: invalid values raise `ValueError` before solving.

## IKSolution (frozen dataclass)

| Field | Type | Meaning | Validation |
|---|---|---|---|
| `joint_positions` | `tuple[float, ...]` | Six joint angles in URDF order (rad) | length 6, finite, inside limits |
| `success` | `bool` | Both tolerances met | — |
| `iterations` | `int` | DLS iterations actually executed | `>= 0` |
| `position_error_m` | `float` | `‖p_target − p_fk(q)‖₂` | finite, `>= 0` |
| `orientation_error_rad` | `float` | `‖log(R_target R_fk(q)ᵀ)‖` | finite, `>= 0` |
| `damping` | `float` | Effective λ on the last iteration | finite, `>= 0` |
| `converged_early` | `bool` | True if termination happened before the iteration cap | — |

**Relationships**:
- A solution is produced by exactly one `solve_dls_ik` call.
- FK is evaluated on `IKSolution.joint_positions` to verify the reported errors.
- `DLSConfig` controls how the solution is computed; it is not stored on the result.

## Input pose (implicit entity)

| Field | Type | Validation |
|---|---|---|
| `target_position_m` | length-3 float sequence | finite; converted to `float64` |
| `target_rotation_so3` | 3×3 float array, or quaternion `(w, x, y, z)` | finite; orthonormal (`RᵀR ≈ I` at `1e-6`); `det ≈ +1` |
| `q_init` | length-6 float sequence or `None` | finite when provided; clamped/validated to joint count |

**State transitions**: `target pose → DLS iterations (FK → J → error → Δq → clamp) → IKSolution`. Terminal states are `success=True` (tolerances met) or `success=False` (iteration cap / unreachable best effort). No exceptions for numerical non-convergence; only invalid inputs raise.
