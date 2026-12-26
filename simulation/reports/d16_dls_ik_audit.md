# Task D16 Audit Report — UR5 Numerical DLS IK Solver

## 1. Executive Summary

D16 delivers a self-contained numerical damped least-squares inverse-kinematics module for the single primary UR5 picking arm. `simulation/ik_dls.py` exposes forward kinematics, a geometric 6×6 Jacobian, and a full 6-DoF DLS solver for `(target_position_m, R_EE ∈ SO(3))` targets in the UR5 base frame `{R1}`. Warm-started single-query latency measured **0.157 ms mean / 0.250 ms p95** (0.377 ms max), comfortably inside the roadmap's `<= 1.0 ms` budget. The full project suite passes **146/146** (D01–D15: 136, D16: 10).

## 2. Kinematic Model & Implementation

- **Roadmap link parameters**: `d1 = 0.089`, `a2 = 0.425`, `a3 = 0.392`, `d4 = 0.109`, `d5 = 0.095`, `d6 = 0.082` m.
- **URDF chain**: the model mirrors the URDF joint origins and fixed RPY transforms, including `base_link → base_link_inertia` (`Rz(π)`), `shoulder_lift`/`wrist_2` (`Rx(π/2)`), `wrist_3` (`Rx(3π/2)`), and the `flange → tool0` statics. The end effector is `tool0`, matching `sim_arm.UR5Arm.end_effector_link`.
- **Joint limits**: `shoulder_pan/lift` ±2π, `elbow` ±π, `wrist_1/2/3` ±2π — verified against `simulation/assets/ur5/ur5.urdf` through `load_ur5`.
- **DLS**: geometric Jacobian rows `[a_i × (p_ee − p_i); a_i]`; update `Δq = Jᵀ(JJᵀ + λ²I)⁻¹e`; effective λ adapts as `clamp(0.02 + 0.05‖e‖, 0.01, 0.15)`. Step cap `0.35 rad`, joint-limit clamping after every update.
- **Latency path**: unrolled scalar FK/Jacobian (no NumPy inside the loop), target rotation transformed into the wrist frame once per query, unrolled 6×6 Cholesky solve, scalar input validation, early convergence exit, and a coarse maximum-reach guard (not the D17 `R = 0.85 m` envelope).
- **Warm start**: `q_init` is clamped to limits; the default seed is the workcell READY elbow-up posture `(0, -1.35, 1.55, -1.57, -1.57, 0)`.
- **No physics side effects**: the solver never connects to PyBullet, steps physics, writes files, or touches a database.

## 3. Accuracy & Validation Evidence

| Check | Result |
|---|---|
| FK vs PyBullet `tool0` (26 configurations) | max **0.8817 mm** position, **3.79e-7 rad** orientation |
| Jacobian vs central finite difference | max element difference **6.41e-10** |
| Full 6-DoF warm round-trip (30 queries) | **30/30 success**, max **0.0337 mm**, **2.78e-5 rad** |
| Full 6-DoF cold round-trip (6 sort poses) | **6/6 success**, max **0.0882 mm**, **8.58e-5 rad** |
| Singularity seeds (3) | **3/3 success**, finite bounded joints |
| Unreachable target | `success=False`, finite joints, immediate best-effort result |

Default convergence tolerances are `1e-4 m` and `1e-4 rad` (10× tighter than the D16 limits of `1 mm` and `1e-2 rad`). FK-vs-URDF residual is explained by the roadmap's millimetre-rounded parameters versus exact URDF values; orientation agreement is numerical precision.

## 4. Latency Evidence (single query, `<= 1.0 ms` budget)

| Query set | n | Success | Mean | p95 | Max |
|---|---|---|---|---|---|
| Warm-started sort poses | 30 | 30/30 | **0.157 ms** | **0.250 ms** | 0.377 ms |
| Cold start, sort poses | 6 | 6/6 | **0.167 ms** | **0.257 ms** | 0.257 ms |
| Near-singular seeds | 3 | 3/3 | **0.221 ms** | **0.343 ms** | 0.343 ms |
| Coarse out-of-reach guard | 10 | 0/10 (expected) | **0.041 ms** | **0.063 ms** | 0.063 ms |

## 5. Test Evidence

- New suite: `tests/test_d16_dls_ik.py` — **10 passed**.
  - Roadmap constants + URDF joint limits.
  - FK consistency against PyBullet `tool0`.
  - Geometric Jacobian finite-difference check.
  - Full 6-DoF warm round-trip across reachable poses.
  - Cold-start round-trip across representative sort poses.
  - Joint limits, step cap, and unreachable-target handling.
  - Singularity stability.
  - Single-query mean/p95 latency budget.
  - SO(3) error near π.
  - Public API/handoff contract for Reza.
- Full regression: `python -m pytest -q` → **146 passed in 34.74 s**, zero failures (D01–D15 plus D16).
- Compilation/type hygiene: `python -m compileall` clean for the new module and tests; new code uses explicit annotations and scalar input validation.

## 6. Handoff Contract for Reza (D16 IK pytest suite)

Import from `simulation.ik_dls`:

- Constants: `UR5_LINK_LENGTHS`, `UR5_DH_PARAMETERS`, `UR5_JOINT_NAMES`, `UR5_JOINT_LOWER_LIMITS`, `UR5_JOINT_UPPER_LIMITS`, `UR5_JOINT_LIMITS`, `DEFAULT_IK_SEED`.
- Functions: `forward_kinematics(q) -> (position_m, R_so3)`, `geometric_jacobian(q) -> (6, 6)`, `pose_error(...)`, `rotation_matrix_from_quaternion((w,x,y,z))`, `solve_dls_ik(position, rotation, q_init=None, *, config=None, damping=None, max_iterations=None, ...)`, aliases `solve_ik` and `inverse_kinematics_dls`.
- Result: `IKSolution` with `joint_positions`, `success`, `iterations`, `position_error_m`, `orientation_error_rad`, `damping`, `converged_early`.
- Inputs: matrix or quaternion rotation; invalid pose/rotation/q_init/config raises `ValueError`; non-convergence and unreachable targets return `success=False` (no exception).
- Non-goals for D16: workspace-envelope rejection (D17), moving-frame/belt kinematics (D18), quintic trajectory planning (D19), dynamic interception (D20).

## 7. Scope Guardrails Confirmed

- Single primary UR5 picking arm only; no second picking arm, no third arm, no secondary-arm work.
- `world.py`, `integration.py`, `sim_arm.py`, `run.py`, and all D01–D15 modules are unchanged.
- No SQLite databases added or touched; no new storage outside the repository/HDD rules.
- No D17–D20 functionality implemented.
