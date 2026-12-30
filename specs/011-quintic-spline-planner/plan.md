# Implementation Plan: Task D19 - Quintic Spline Planner (Jacobian-Mapped Joint-Space Trajectory Generation)

**Branch**: `011-quintic-spline-planner` | **Date**: 2026-12-15 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `/specs/011-quintic-spline-planner/spec.md`

## Summary

Add a standalone joint-space trajectory planner (`simulation/quintic_planner.py`) that turns a start joint configuration and a D18 moving-target interception state into six quintic polynomials `q(t) = a0 + a1 t + a2 t^2 + a3 t^3 + a4 t^4 + a5 t^5` with the roadmap's exact boundary conditions: rest at `t = 0`, arrival at `q(t*) = q_target`, zero terminal acceleration, and a terminal joint velocity `qdot(t*) = J_pinv(q(t*)) * v_EE(t*)` mapped through the D16 geometric Jacobian from the belt twist `v_EE = [v_b, 0, 0, 0, 0, 0]^T`, so the tool is already moving with the conveyor at contact. The terminal configuration comes from the D16 `solve_dls_ik` solver gated by the D17 `is_target_reachable` envelope, and the target pose and belt speed come straight from the D18 `MovingTargetState`. Analytic position/velocity/acceleration/jerk are evaluated in closed form, extrema are solved exactly (quadratic root tests plus endpoints) instead of sampled, and the resulting peaks are validated against the URDF joint position limits, the URDF `pi rad/s` velocity limit, a documented `10 rad/s^2` acceleration limit, and a configurable jerk bound (`max_jerk_rad_s3`, default `200 rad/s^3`). A too-short horizon either stretches to the minimum feasible duration (reported) or raises `QuinticPlanInfeasibleError` carrying a structured `QuinticInfeasibilityReport`. Every record is frozen, validated, deterministic and JSON-serializable, and `export_trajectory_for_viewer` produces Reza's D19 viewer payload with joint states, derivatives and Cartesian FK waypoints in `{R1}`. The module never creates a PyBullet client, database, network connection, or file.

## Technical Context

- **Language/runtime**: Python 3.10.1 at `D:\TraceSort-Data\.venv\Scripts\python.exe`.
- **Libraries**: NumPy 2.2.6 for the Jacobian pseudoinverse and matrix remapping; `simulation.ik_dls` (D16: `UR5_JOINT_NAMES`, `UR5_JOINT_LIMITS`, `solve_dls_ik`, `geometric_jacobian`, `forward_kinematics`, `DLSConfig`); `simulation.workspace` (D17: `WorkspaceEnvelope`, `is_target_reachable`, `ReachabilityReason`, `DEFAULT_TARGET_ROTATION_SO3`, `UR5_BASE_WORLD_POSITION_M`); `simulation.moving_frame` (D18: `MovingTargetState`, belt-speed contract constants); pytest (`pythonpath = .`).
- **New module**: `simulation/quintic_planner.py`.
- **New tests**: `tests/test_d19_quintic_planner.py`.
- **Boundary conditions**: `q(0) = q_start`, `qdot(0) = 0`, `qddot(0) = 0`, `q(t*) = q_target`, `qddot(t*) = 0`, `qdot(t*) = J_pinv(q(t*)) * v_EE(t*)`.
- **Velocity limits**: URDF `<limit velocity="3.141592653589793">` on all six joints → `UR5_JOINT_VELOCITY_LIMITS = (pi,) * 6`.
- **Acceleration/jerk limits**: not declared by the URDF; documented defaults `10.0 rad/s^2` per joint and `DEFAULT_MAX_JERK_RAD_S3 = 200.0 rad/s^3`, both overridable per plan and reported in the trajectory metadata.
- **Duration policy**: requested `t*` default `1.0 s`, auto-scaling up to `DEFAULT_MAX_DURATION_S = 5.0 s`, structured rejection beyond that.
- **Terminal IK**: D17 geometric gate (fast) plus one authoritative D16 `solve_dls_ik` at `1e-4 m` / `1e-4 rad`, seeded from `REACHABILITY_IK_SEED`; `verify_workspace_ik=True` adds the D17 IK stage and warm-starts from its joints.
- **Performance targets**: D19 synthesis kernel `< 1.0 ms` p95 and full D16 + D17 + D19 plan `< 10 ms` p95 (the D16 IK query has its own `<= 1 ms` budget); viewer export and sampling are outside the planning budget.
- **Storage**: no new storage; the audit report lives in `simulation/reports/`.
- **Unknowns**: none. All design decisions are resolved in [research.md](./research.md).

## Constitution Check

| Principle | Status | Evidence |
|---|---|---|
| I. Zero-budget execution | PASS | Pure local Python/NumPy; no paid services or cloud runs. |
| II. PyBullet owns physics | PASS | D19 is analytic kinematics; it never steps or simulates physics. |
| III. Two-arm scope only | PASS | Single primary UR5 picking arm; no second picking arm and no D35 work. |
| IV. Heavy data on HDD | PASS | No new assets, datasets, checkpoints, or venv changes. |
| V. Pytest for every code task | PASS | `tests/test_d19_quintic_planner.py` covers boundaries, derivatives, Jacobian mapping, limits, infeasibility, chain integration, export, and latency. |
| Single SQLite / no new DB | PASS | No database access or schema changes. |
| D11-D50 routing + weekly summary | PASS | D19 is Track A (full Spec-Kit lifecycle); the weekly summary remains a D20 obligation. |
| No D20 scope creep | PASS | No PyBullet interception trial, no `mAP@0.5` evaluation, no secondary arm. |

**Post-design re-check**: PASS. The design adds one module, one test file, one audit report, and Spec-Kit artifacts only.
## Project Structure

```text
specs/011-quintic-spline-planner/
+-- spec.md
+-- plan.md
+-- research.md
+-- data-model.md
+-- quickstart.md
+-- contracts/quintic_planner_api.md
+-- checklists/requirements.md
+-- tasks.md

simulation/
+-- quintic_planner.py                    # NEW: quintic solver, Jacobian mapping, bounds, viewer export
+-- reports/d19_quintic_planner_audit.md  # NEW: verification + handoff audit

tests/
+-- test_d19_quintic_planner.py           # NEW: D19 pytest suite
```

Existing D01-D18 modules (`ik_dls.py`, `workspace.py`, `moving_frame.py`, `world.py`, `integration.py`, `sim_arm.py`, `run.py`, ...) are not modified; `quintic_planner.py` only imports the three kinematics modules.

## Phase 0 - Research (complete)

See [research.md](./research.md). Key decisions: closed-form quintic coefficients in normalized time; exact interior-extrema validation instead of fixed-grid sampling; Moore-Penrose terminal mapping with a configurable damped fallback that is reported; iterative duration auto-scaling with analytic first-guess orders; structured infeasibility records; D17 gate plus warm-started D16 refinement; D18 state as the first-class interception target; deterministic, JSON-safe records; NumPy confined to the 6x6 Jacobian algebra.

## Phase 1 - Design & Contracts (complete)

- Entities, constants, and validation rules: [data-model.md](./data-model.md)
- Public handoff contract: [contracts/quintic_planner_api.md](./contracts/quintic_planner_api.md)
- Runnable validation: [quickstart.md](./quickstart.md)

## Motion Model

1. **Normalized polynomial** - with `s = t / t*` and `Delta = q_target - q_start`, the six boundary conditions give `b0 = q_start`, `b1 = b2 = 0`, `b3 = 10 Delta - 4U`, `b4 = -15 Delta + 7U`, `b5 = 6 Delta - 3U`, where `U = t* * qdot_terminal`. For `U = 0` this is the textbook `10 / -15 / 6` quintic.
2. **Analytic derivatives** - `qdot = (3b3 s^2 + 4b4 s^3 + 5b5 s^4)/t*`, `qddot = (6b3 s + 12b4 s^2 + 20b5 s^3)/t*^2`, `qdddot = (6b3 + 24b4 s + 60b5 s^2)/t*^3`, evaluated directly from the coefficient vector.
3. **Terminal Jacobian mapping** - `J = geometric_jacobian(q_target)` is square and usually full rank, so `qdot_terminal = pinv(J) * [v_b, 0, 0, 0, 0, 0]^T`; a damped solve `J^T (J J^T + lambda^2 I)^{-1} v` is used when `lambda > 0` or when the smallest singular value falls below `1e-6`. The residual `J qdot_terminal - v_EE` is reported.
4. **Terminal configuration** - `is_target_reachable(world_position, rotation, verify_ik=False)` gates the pose geometrically (floor, keep-outs, `R = 0.85 m`, base column, belt clearance); the D16 `solve_dls_ik` call that follows is the single authoritative IK-feasibility check and must converge inside `1e-4 m` / `1e-4 rad`. `verify_workspace_ik=True` additionally runs the D17 IK stage and warm-starts the terminal solve from its joints; non-convergence or a D17 rejection raises the structured infeasible error.
5. **Interception target** - a D18 `MovingTargetState` contributes the world pose (`{R1}` via the envelope base subtraction), the grasp rotation, and the belt speed used in `v_EE`; a bare world position plus explicit belt speed is also accepted.
## Bound Validation and Duration Scaling

1. **Exact extrema** - per joint and per order, candidate times are `s = 0`, `s = 1`, and the interior roots of the derivative polynomial: position `5b5 s^2 + 4b4 s + 3b3 = 0`, velocity `20b5 s^2 + 12b4 s + 6b3 = 0`, acceleration `60b5 s^2 + 24b4 s + 6b3 = 0`, jerk `s = -b4 / (5b5)`. Evaluating at those candidates yields the true peak magnitudes, so the validation is exact rather than grid-limited.
2. **Limit checks** - positions against `UR5_JOINT_LIMITS` (inclusive), velocities against the UR5 `pi rad/s` limit, accelerations against the configured limit, jerks against `max_jerk_rad_s3`; every peak is stored per joint.
3. **Auto-scaling** - when a peak exceeds its limit, the required scale is `peak/limit` for velocity, `sqrt(peak/limit)` for acceleration and `cbrt(peak/limit)` for jerk; the largest estimate is applied with a `1.0005` safety factor and the exact extrema are re-evaluated. The loop stops at the first feasible duration or when `max_duration_s` is exceeded. Position-limit violations are not scalable and reject immediately.
4. **Structured report** - `QuinticInfeasibilityReport` records the reason enum, joint name/index, requested duration, minimum feasible duration, maximum duration, achieved peak, limit and a human-readable detail; `QuinticPlanInfeasibleError` carries it and serializes it.

## Sampling and Viewer Export

1. `sample_trajectory(trajectory, samples=None)` returns evenly spaced samples from `t = 0` to `t = t*` (inclusive), each with phase, joint position/velocity/acceleration/jerk and the `forward_kinematics` end-effector pose in `{R1}`.
2. `export_trajectory_for_viewer(trajectory, samples=None)` returns a JSON-safe payload with `schema_version`, `joint_names`, duration/scaling metadata, the boundary configuration, achieved peaks, the terminal twist and its residual, optional interception metadata, and the per-sample records.
3. `to_dict()` is implemented on every public record; no NumPy arrays or enums leak into the payload (enums are serialized by value).

## Latency Strategy

1. The hot path uses scalar Python arithmetic for polynomial evaluation and exact extrema; NumPy appears only in the 6x6 Jacobian pseudoinverse (one SVD or one 6x6 solve) and the residual product.
2. The D17 geometric gate runs once per plan (sub-millisecond) and exactly one D16 solve is executed, seeded from `REACHABILITY_IK_SEED` (or from the D17 IK solution when `verify_workspace_ik=True`), so a plan never pays for two IK queries.
3. The default plan uses one bound evaluation in the common feasible case; scaling iterations are budgeted by the `max_duration_s` guard.
4. Sampling and viewer export are separate calls and never run inside the planning measurement.

## Risks & Mitigations

- **Jacobian near-singularity**: the damped fallback and the reported damping value keep the terminal velocity finite; the residual is always reported so a poor mapping cannot be mistaken for a good one.
- **Belt-jitter terminal speed**: D19 consumes the belt speed from the D18 state, so a jitter-compensated prediction carries its own `v_b` into `v_EE`.
- **Duration scaling oscillation**: the analytic scale estimates are close to the true orders and a `1.0005` safety factor removes boundary chattering; the loop is capped and falls back to the structured rejection.
- **Latency jitter on Windows**: the latency test warms up and asserts p95, not max.
- **Type/Pylance cleanliness**: `from __future__ import annotations`, explicit tuple annotations, frozen dataclasses, no untyped globals.

## Complexity Tracking

No constitution violations. No additional projects, services, databases, or dependencies.
