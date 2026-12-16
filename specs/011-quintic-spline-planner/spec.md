# Feature Specification: Task D19 - Quintic Spline Planner (Jacobian-Mapped Joint-Space Trajectory Generation)

**Feature Branch**: `011-quintic-spline-planner`

**Created**: 2026-12-15

**Status**: Implemented - D19 verification complete (22 D19 tests; 214/214 project tests pass)

**Input**: User description: "Task D19 - Quintic spline planner (Jacobian-mapped): implement smooth 6-DoF joint-space quintic polynomial trajectories `q(t) = a0 + a1 t + a2 t^2 + a3 t^3 + a4 t^4 + a5 t^5` for `t ∈ [0, t*]` across all six UR5 joints, with exact analytic velocity, acceleration and jerk, in `simulation/quintic_planner.py`. Enforce the roadmap's exact boundary conditions: initial position `q(0) = q_start` with zero initial velocity and zero initial acceleration; terminal interception configuration `q(t*) = q_target` solved with the D16 `solve_dls_ik`, validated by the D17 `is_target_reachable` envelope and consumed from the D18 moving-frame prediction; and terminal joint velocity `qdot(t*) = J_pinv(q(t*)) * v_EE(t*)` with `v_EE = [v_b, 0, 0, 0, 0, 0]^T` from the damped/Moore-Penrose Jacobian pseudoinverse of the D16 `geometric_jacobian`, so the end-effector linear velocity matches the conveyor belt speed at contact with zero tangential slip, plus zero terminal acceleration. Validate sampled joint positions against `UR5_JOINT_LIMITS`, joint velocity and acceleration limits, and configurable jerk bounds (`max_jerk_rad_s3`), with automatic minimum-duration scaling or structured infeasibility reporting when `t*` is too short. Expose typed, JSON-serializable records (`QuinticBoundaryConfig`, `TrajectorySample`, `QuinticTrajectory`, `QuinticPlanner`, `plan_quintic_interception`, `sample_trajectory`, `export_trajectory_for_viewer`) producing joint states, derivatives and Cartesian FK waypoints for Reza's D19 trajectory viewer. Scope only D19; do not implement D20 (full PyBullet dynamic interception trial, final `mAP@0.5 >= 82%` evaluation)."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Quintic joint trajectory with exact boundary conditions (Priority: P1)

Given a start joint configuration and a future interception joint configuration, the motion layer needs one smooth polynomial per joint that starts at rest, arrives exactly at the interception configuration, and has closed-form velocity, acceleration and jerk at any time so the controller can respect derivative limits without numerical differentiation.

**Why this priority**: This is the D19 acceptance criterion ("Quintic spline planner (Jacobian-mapped) - jerk-bounded joint motion") and the object every later trial (D20 onward) executes. A trajectory that misses its endpoints or rest boundaries produces a controller discontinuity at the pick instant.

**Independent Test**: Build trajectories between known joint configurations, evaluate position/velocity/acceleration at `t = 0` and `t = t*`, and compare with the requested boundary values; then evaluate the analytic derivatives against central finite differences at many interior times.

**Acceptance Scenarios**:

1. **Given** a start configuration and a terminal configuration with a positive duration, **When** the trajectory is evaluated at `t = 0`, **Then** the position equals `q_start`, every joint velocity is zero, and every joint acceleration is zero to machine precision.
2. **Given** the same trajectory, **When** it is evaluated at `t = t*`, **Then** the position equals `q_target` and every joint acceleration is zero to machine precision.
3. **Given** the same trajectory, **When** the analytic velocity, acceleration and jerk are compared with central finite differences at interior samples, **Then** the agreement is within the documented finite-difference tolerance for every joint and every sample.
4. **Given** a start configuration equal to the terminal configuration, **When** a trajectory is built, **Then** it degenerates to a constant (zero motion) trajectory instead of a division-by-zero failure.

---

### User Story 2 - Jacobian-mapped terminal velocity matching the conveyor (Priority: P2)

At the interception instant the tool must already be moving with the belt so the suction cup lands with zero tangential slip. The terminal joint velocity is therefore not a free choice: it is the joint-space image of the belt-velocity twist through the UR5 Jacobian at the terminal configuration.

**Why this priority**: This is the "Jacobian-mapped" half of D19 and the roadmap's exact boundary condition `qdot(t*) = J_pinv(q(t*)) * v_EE(t*)` with `v_EE = [v_b, 0, 0, 0, 0, 0]^T`. Without it the terminal pose is right but the contact is a slipping impact, which invalidates the D20 interception trial.

**Independent Test**: Solve the terminal configuration, compute the terminal joint velocity from the Jacobian pseudoinverse of `[v_b, 0, 0, 0, 0, 0]^T`, re-map it through the geometric Jacobian, and compare the recovered end-effector twist with the requested twist; repeat for the low, nominal and high belt speeds.

**Acceptance Scenarios**:

1. **Given** a terminal configuration and a belt speed inside `[0.1, 0.5] m/s`, **When** the terminal joint velocity is mapped back through the geometric Jacobian, **Then** the linear error against `[v_b, 0, 0, 0, 0, 0]^T` is below `1e-4 m/s` and the angular error is below `1e-4 rad/s`.
2. **Given** the same inputs, **When** the trajectory is differentiated at `t = t*`, **Then** the analytic terminal joint velocity equals the Jacobian-mapped terminal velocity exactly.
3. **Given** the nominal, low and high belt speeds, **When** each trajectory is built, **Then** each matches its own belt speed and its terminal acceleration remains zero.
4. **Given** a damped pseudoinverse configuration, **When** the terminal velocity is produced, **Then** the damping value used is reported in the trajectory metadata and the residual twist error is reported truthfully.
---

### User Story 3 - Kinematic bounds and duration auto-scaling (Priority: P3)

A quintic polynomial over a short horizon can demand joint speeds, accelerations or jerks no UR5 joint can deliver. The planner must prove the motion is inside the roadmap joint position limits and the configured velocity, acceleration and jerk bounds, stretch a too-short horizon automatically when requested, and otherwise reject the plan with a structured, actionable report.

**Why this priority**: The roadmap acceptance line is "jerk-bounded joint motion", and the D20 trial will command these trajectories on a real physics simulation where a bound violation becomes a tracking failure. Silent clamping would corrupt the boundary conditions that P1/P2 guarantee.

**Independent Test**: Plan trajectories over horizons from unphysically short to generous, check every sampled joint position/velocity/acceleration/jerk against its limit, and confirm that a too-short horizon either stretches to a feasible duration or is rejected with a structured report naming the violated bound.

**Acceptance Scenarios**:

1. **Given** a generous horizon, **When** a trajectory is planned, **Then** no sampled joint position leaves `UR5_JOINT_LIMITS` and no sampled velocity, acceleration or jerk exceeds its configured limit; the achieved peaks are reported.
2. **Given** an unphysically short horizon and duration auto-scaling enabled, **When** the trajectory is planned, **Then** the duration is stretched to the minimum feasible value, the stretch is reported, and the stretched trajectory satisfies every bound.
3. **Given** an unphysically short horizon and auto-scaling disabled, **When** planning is requested, **Then** the plan is rejected with a structured infeasibility report naming the violated bound, the offending joint and the minimum duration that would be feasible.
4. **Given** an auto-scalable horizon that would have to exceed the documented maximum duration, **When** planning is requested, **Then** the plan is rejected with a structured report instead of returning an over-long trajectory.
5. **Given** a start or terminal configuration outside the URDF joint limits, **When** planning is requested, **Then** a clear `ValueError` is raised before any polynomial is produced.

---

### User Story 4 - Deterministic typed handoff for Reza D19 viewer (Priority: P4)

Reza D19 trajectory viewer consumes one JSON payload: joint states and derivatives over time plus Cartesian waypoints, with stable field names, stable enum/string codes and repeatable numbers.

**Why this priority**: The roadmap marks D19 as "Share trajectory points -> Reza for D19 viewer". An unstable payload or non-deterministic output forces rework across the team boundary and breaks viewer screenshots used in the Gate 4 evidence.

**Independent Test**: Import only the documented names, plan the same interception twice, compare every field, JSON-encode the viewer export, and benchmark the planning call.

**Acceptance Scenarios**:

1. **Given** identical inputs, **When** the plan is repeated, **Then** every field of the returned trajectory and every sample is identical.
2. **Given** a finished trajectory, **When** the viewer export is produced, **Then** it JSON-encodes successfully, contains the joint names in URDF order, the trajectory duration and sample count, per-sample joint positions/velocities/accelerations/jerks and Cartesian end-effector poses, and no non-serializable values.
3. **Given** the export schema, **When** it is validated against the documented contract, **Then** every documented key is present and the sample count matches the requested density.
4. **Given** a nominal interception plan, **When** the planning call is timed, **Then** the D19 trajectory-synthesis kernel p95 stays below `1.0 ms` and the full D16 + D17 + D19 plan p95 stays below `10 ms`.

---

### Edge Cases

- Duration exactly zero or negative: `ValueError` (a quintic segment needs a positive horizon).
- Terminal configuration equal to the start configuration with zero terminal velocity: the trajectory is constant.
- Terminal configuration equal to the start configuration with a non-zero terminal velocity: the polynomial still respects all six boundary conditions.
- Belt speed exactly `0.1 m/s`, `0.5 m/s` (contract limits) and `0.25 m/s` (nominal).
- Belt speed outside `[0.1, 0.5] m/s`: `ValueError` (the roadmap contract).
- Non-zero angular belt velocity or a twist with lateral/vertical components: rejected as out of contract, because the roadmap fixes `v_EE = [v_b, 0, 0, 0, 0, 0]^T`.
- Terminal pose rejected by the D17 envelope: `ValueError` (or a structured rejection) before polynomial construction.
- D16 IK not converged at the terminal pose: reported as an infeasible interception, never silently accepted.
- Near-singular Jacobian: the damped pseudoinverse is used and its damping is reported.
- Trajectory samples that touch (not cross) a joint position limit: accepted, because the URDF limits are inclusive.
- Non-finite, wrong-length or wrongly shaped inputs: `ValueError`.
- Duration auto-scaling that would exceed the documented maximum duration: structured rejection.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The implementation MUST generate, for each of the six UR5 joints (`UR5_JOINT_NAMES` in URDF order), a quintic polynomial `q(t) = a0 + a1 t + a2 t^2 + a3 t^3 + a4 t^4 + a5 t^5` over `t in [0, t*]` and MUST expose its analytic first, second and third time derivatives.
- **FR-002**: The polynomial MUST satisfy the exact boundary conditions `q(0) = q_start`, `qdot(0) = 0`, `qddot(0) = 0`, `q(t*) = q_target`, `qddot(t*) = 0`, and `qdot(t*) = qdot_terminal` for every joint.
- **FR-003**: The terminal configuration MUST be obtained through the D16 `solve_dls_ik` and MUST be gated by the D17 `is_target_reachable` envelope evaluation (base column, `R = 0.85 m` radius, belt clearance, keep-out volumes and the D16 IK feasibility stage); an unreachable or unconverged terminal pose MUST be reported as infeasible.
- **FR-004**: The terminal joint velocity MUST be computed as `J_pinv(q(t*)) @ v_EE(t*)` from the D16 `geometric_jacobian` with the damped/Moore-Penrose pseudoinverse, where `v_EE(t*) = [v_b, 0, 0, 0, 0, 0]^T` and `v_b` is the D18 belt speed at the interception instant. The pseudoinverse MUST default to the Moore-Penrose form (zero damping) and switch to a configurable damped form when configured or when the Jacobian is near-singular; the damping actually used MUST be reported.
- **FR-005**: Re-mapping the terminal joint velocity through `J(q(t*))` MUST reproduce `[v_b, 0, 0, 0, 0, 0]^T` within `1e-4 m/s` linear and `1e-4 rad/s` angular error, and the analytic terminal velocity of the trajectory MUST equal that joint velocity.
- **FR-006**: The planner MUST validate joint positions against `UR5_JOINT_LIMITS`, joint velocities against a documented UR5 velocity limit (`3.141592653589793 rad/s`, the URDF `velocity` limit), joint accelerations against a documented acceleration limit, and jerks against the configurable `max_jerk_rad_s3`; validation MUST cover the analytic interior extrema, not only the sample grid.
- **FR-007**: The planner MUST support automatic minimum-duration scaling when the requested `t*` is too short, up to a documented maximum duration, and MUST return the stretch factor and the requested duration in the trajectory record.
- **FR-008**: The planner MUST reject an infeasible horizon with a structured, machine-readable report naming the violated bound, the offending joint, the requested duration and the minimum feasible duration; the report MUST be attachable to the raised error and JSON-serializable.
- **FR-009**: The public API MUST expose `QuinticBoundaryConfig`, `TrajectorySample`, `QuinticTrajectory`, `QuinticPlanner`, `QuinticInfeasibilityReport`, `QuinticPlanInfeasibleError`, `plan_quintic_interception`, `sample_trajectory`, `export_trajectory_for_viewer`, the documented limits and `__all__`.
- **FR-010**: The planner MUST accept a D18 `MovingTargetState` as the interception target (world pose, grasp orientation and belt speed) and MUST accept a bare world position plus belt speed for standalone use, so the D18 window/prediction chain feeds D19 without translation code.
- **FR-011**: Every sample MUST carry the time, the normalized phase, the six joint positions, velocities, accelerations and jerks, and the Cartesian end-effector position and orientation from the D16 `forward_kinematics` in the UR5 base frame `{R1}`.
- **FR-012**: `export_trajectory_for_viewer` MUST return a JSON-serializable payload with a documented schema version, the joint names, duration, sample count, the boundary configuration, the terminal Jacobian-mapped velocity, the achieved peaks and the per-sample records; `to_dict()` MUST exist on every public record.
- **FR-013**: Results MUST be deterministic for identical inputs; repeated planning MUST return identical field values.
- **FR-014**: The D19 trajectory-synthesis kernel (Jacobian mapping + exact bound analysis + quintic solve) MUST complete below `1.0 ms` (p95) for the documented operational inputs; the full D16 + D17 + D19 interception plan MUST stay below `10 ms` (p95) and both measurements MUST be reported, because the D16 IK query carries its own `<= 1 ms` budget.
- **FR-015**: Invalid input MUST raise `ValueError`; infeasible-but-valid planning requests MUST raise `QuinticPlanInfeasibleError` carrying a structured report, and MUST NEVER return a trajectory that violates a bound.
- **FR-016**: The module MUST be standalone simulation code (no PyBullet client, no database, no network, no file writes) and MUST NOT modify any `D01-D18` module or behaviour.
- **FR-017**: The implementation MUST NOT execute the D20 PyBullet dynamic interception trial, MUST NOT evaluate `mAP@0.5`, and MUST NOT plan the secondary bin-emptying arm.

### Key Entities *(include if feature involves data)*

- **QuinticBoundaryConfig**: Immutable boundary/limit description of one segment - start configuration, terminal configuration, requested duration, terminal joint velocity (or the terminal twist to map), position/velocity/acceleration limits, jerk limit, pseudoinverse damping, auto-scaling flag and maximum duration.
- **TrajectorySample**: Immutable state at one instant - time, phase, six joint positions/velocities/accelerations/jerks and the Cartesian end-effector pose in `{R1}`.
- **QuinticTrajectory**: Immutable solved segment - requested and achieved duration, scaling metadata, the six polynomial coefficient vectors, the terminal Jacobian-mapped velocity and twist residual, achieved peak derivatives, the source boundary configuration, and sampling/export helpers.
- **QuinticPlanner**: Immutable planner configuration - D17 envelope, D16 IK configuration and seed, pseudoinverse damping, limit overrides, auto-scaling policy, default duration and default sample density.
- **QuinticInfeasibilityReport**: Immutable structured rejection record - reason code, violated limit kind, offending joint, requested duration, minimum feasible duration and the achieved peak.
- **QuinticPlanInfeasibleError**: Raised exception carrying the `QuinticInfeasibilityReport` for a valid but impossible planning request.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: 100% of boundary evaluations match the requested start/terminal positions to `1e-9 rad` and match the zero-velocity/zero-acceleration rest conditions to `1e-9 rad/s` and `1e-9 rad/s^2`.
- **SC-002**: 100% of trajectories reproduce the terminal twist `[v_b, 0, 0, 0, 0, 0]^T` through the geometric Jacobian with linear error `< 1e-4 m/s` and angular error `< 1e-4 rad/s` at the nominal, low and high belt speeds.
- **SC-003**: Analytic derivatives agree with central finite differences at every interior sample within the documented tolerance (`1e-4` relative for velocity, `1e-3` for acceleration and jerk).
- **SC-004**: 100% of sampled and analytic-extremum joint values stay inside the URDF position limits and the configured velocity, acceleration and jerk bounds, and 100% of unphysically short horizons with auto-scaling disabled are rejected with a structured report.
- **SC-005**: The viewer export JSON round-trips and validates against the documented schema for every generated trajectory.
- **SC-006**: D19 synthesis-kernel p95 latency `< 1.0 ms` and full D16 + D17 + D19 plan p95 latency `< 10 ms` on the local Windows laptop; both numbers are recorded in the audit report (`0.29 / 0.53 ms` kernel p50/p95 and `1.72 / 5.29 ms` chain p50/p95 in the D19 verification run).
- **SC-007**: The full project pytest suite (192 existing D01-D18 tests plus the new D19 tests) passes with zero failures.
- **SC-008**: No new Pylance/type errors are reported for the new module and tests.

## Assumptions

- The quintic segment is planned in joint space with a scalar duration; the six joints share the same `t*` and are solved independently, coupled only through the Jacobian-mapped terminal velocity.
- The terminal configuration is a full 6-DoF grasp pose in the UR5 base frame `{R1}`; the D16 `solve_dls_ik` solver is the authoritative numerical IK and the D17 envelope is the authoritative geometric feasibility gate.
- The D18 `MovingTargetState` is the authoritative moving-target prediction: its world pose converts to `{R1}` by subtracting the base mount `(0.48, -0.37, 0.10)`, its grasp orientation is frame-invariant, and its belt speed is the `v_b` used in `v_EE`.
- The UR5 velocity limit is the URDF `velocity` attribute (`pi rad/s` on all six joints). The URDF declares no acceleration or jerk limits, so the module documents conservative configurable defaults and reports them in the trajectory metadata.
- The physical pick path is a short interception motion (roughly `0.2-3 rad` per joint over `0.4-2 s`), and the documented maximum duration bounds the auto-scaling search.
- Jerk bounds are configurable per plan; the default is documented and used by the tests.
- Reza consumes only the documented public API and the viewer export payload; no PyBullet runtime, database or network access is required.
- Benchmarks run on the local Windows laptop with `D:\TraceSort-Data\.venv`, without GPU or network access.
