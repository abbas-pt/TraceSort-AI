# Research: Task D16 — UR5 Numerical DLS IK Solver

## Decision 1 — Kinematic model source

**Decision**: Implement the UR5 chain as a direct homogeneous-transform chain that mirrors the URDF joint origins (translation + fixed RPY) with the roadmap-rounded link parameters (`d1=0.089`, `a2=0.425`, `a3=0.392`, `d4=0.109`, `d5=0.095`, `d6=0.082`).

**Rationale**: The URDF uses non-obvious fixed rotations (shoulder `Rx(π/2)`, wrist `Rx(π/2)`, wrist-3 `Rz(π)Ry(π)Rx(π/2)`, plus `flange`/`tool0` statics). Mirroring those transforms guarantees the solver's `tool0` frame matches `sim_arm.UR5Arm.end_effector_link`, while the roadmap constants remain the single documented parameter set.

**Alternatives considered**:
- Textbook Craig DH table: equivalent but requires an extra frame-convention mapping and is easier to misalign with `tool0`.
- Calling `pybullet.calculateInverseKinematics`: not DLS, needs a live physics client, and does not expose the Jacobian/damping contract D16 requires.
- Analytic 8-solution UR5 IK: fast but not the required numerical DLS solver and fragile at singular/limit boundaries.

## Decision 2 — Geometric Jacobian

**Decision**: Build the 6×6 geometric Jacobian from FK joint origins `p_i` and world joint axes `a_i`: linear rows `a_i × (p_ee − p_i)`, angular rows `a_i`.

**Rationale**: Exact for revolute joints, cheap to accumulate during the FK pass, and does not require numerical differentiation. It also gives the joint axes needed for future D17/D18 work without extra computation.

**Alternatives considered**: Finite-difference Jacobian (6 extra FK calls per iteration, too slow and noisy); geometric Jacobian via automatic differentiation (new dependency).

## Decision 3 — Damped least-squares update

**Decision**: `Δq = Jᵀ (J Jᵀ + λ² I)⁻¹ e`, solved with a small unrolled Cholesky decomposition and forward/back substitution, followed by a per-iteration step cap (`0.35 rad` default) and joint-limit clamping.

**Rationale**: Matches the roadmap formula exactly and handles redundant/near-singular configurations. The custom 6×6 Cholesky avoids the ~40 µs LAPACK/dispatch overhead of `np.linalg.solve` for a 6×6 system, while the step cap prevents overshoot when the seed is far from the solution.

**Alternatives considered**: `np.linalg.solve` (≈40 µs per iteration, too costly); Moore–Penrose pseudoinverse `np.linalg.pinv` (no damping, unstable at singularities); SVD-based DLS (robust but far slower per iteration).

## Decision 4 — Adaptive and configurable damping

**Decision**: Expose `damping` plus `damping_min`/`damping_max` and an `adaptive_damping` flag. Effective λ = clamp(`damping + adaptive_gain * pose_error_norm`, min, max). Defaults: base `0.02`, gain `0.05`, bounds `[0.01, 0.15]`.

**Rationale**: Large initial errors receive stronger damping for global stability; near convergence λ falls toward the minimum for fast convergence. Bounds are configurable for future tuning (D17/D22) without changing the API.

**Alternatives considered**: Fixed λ only (slower/fragile for cold starts); manipulability/SVD-driven λ (more principled but adds per-iteration decomposition cost that threatens the 1 ms budget).

## Decision 5 — Orientation error

**Decision**: Use the SO(3) log map of `R_target R_currentᵀ` (small-angle `vee` form, with a robust axis-angle fallback near π).

**Rationale**: Produces a proper 3-vector angular error consistent with the geometric Jacobian's angular rows, stays finite for all valid rotations, and avoids Euler-angle singularities.

**Alternatives considered**: Quaternion vector part with sign fix (adequate but slightly less accurate for large errors); Euler differences (gimbal-lock prone).

## Decision 6 — Latency strategy

**Decision**: Implement FK/Jacobian with unrolled scalar arithmetic (no NumPy calls inside the iteration loop), use a 6×6 unrolled Cholesky solve, apply a coarse out-of-reach guard, early-exit on convergence, default max 60 iterations with stagnation detection, and warm-start from `q_init` or the elbow-up default seed.

**Rationale**: NumPy's tiny-matrix BLAS dispatch costs ~12 µs per 3×3 product and ~90–210 µs for `np.allclose`, which made an early NumPy prototype ~4–17 ms per query. The scalar hot loop plus scalar input validation reduced warm-started queries to ~0.21 ms mean / ~0.23 ms p95. The coarse reach guard (not the D17 0.85 m envelope) keeps obviously unreachable queries below 1 ms.

**Alternatives considered**: NumPy FK/Jacobian (measured far over budget); pure-Python 6×6 Gaussian elimination (slower than unrolled Cholesky); compiled extension/numba (new dependency, violates minimal-stack expectation).

## Decision 7 — Public API and handoff

**Decision**: Document and export `UR5_LINK_LENGTHS`, `UR5_JOINT_NAMES`, `UR5_JOINT_LIMITS`, `forward_kinematics`, `geometric_jacobian`, `pose_error`, `rotation_matrix_from_quaternion`, `IKSolution`, `DLSConfig`, and `solve_dls_ik` (aliases `solve_ik` and `inverse_kinematics_dls`) from `simulation.ik_dls`.

**Rationale**: Reza's suite can solve poses, verify FK/Jacobian, and inspect residual metadata using only documented names. Aliases reduce integration friction without duplicating behavior.

**Alternatives considered**: A class-based solver only (less convenient for single-shot queries); exposing only a CLI (not usable as a library contract).

## Decision 8 — FK validation tolerance

**Decision**: Assert FK-vs-PyBullet `tool0` position agreement within `1.0 mm` and orientation within `1e-3 rad`.

**Rationale**: Roadmap-rounded parameters differ from exact URDF values by at most ~1.2 mm if all offsets aligned; typical poses are well under 1 mm. Orientation is unaffected by length rounding and should match to numerical precision.

**Alternatives considered**: Exact URDF constants only (violates the explicit roadmap parameter requirement); loosening to 2 mm (would hide modelling errors).
