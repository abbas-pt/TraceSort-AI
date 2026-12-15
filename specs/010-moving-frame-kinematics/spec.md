# Feature Specification: Task D18 — Moving-Frame Kinematics (Dynamic Target Tracking `X_B(t)`)

**Feature Branch**: `010-moving-frame-kinematics`

**Created**: 2026-12-15

**Status**: Implemented — D18 verification complete (30 D18 tests; 192/192 project tests pass)

**Input**: User description: "Task D18 — Moving-frame kinematics: implement exact moving-frame target prediction along the conveyor transport axis (`+X` in the world frame, mapped cleanly into the UR5 base frame `{R1}`) in `simulation/`, with `X_B(t) = X_0 + ∫ v_b(τ)dτ` (nominal `X_B(t) = X_0 + v_b (t − t_0)`). Support the constant nominal belt velocity (`v_b ∈ [0.1, 0.5] m/s`, nominal `0.25 m/s`, tolerance `±2%`) and time-varying / jittered belt velocity profiles (`v_b(t)` samples plus bounded stochastic or sinusoidal velocity jitter) so predicted interception poses stay accurate under Reza's D18 belt-velocity jitter tests. Propagate the full 6-DoF grasp pose `(position_m, rotation_so3)` and the target end-effector velocity twist `v_EE = [v_b, 0, 0, 0, 0, 0]^T` (ready for D19 Jacobian velocity boundary matching), compensate capture-to-actuation latency `Δt_latency`, and evaluate exit-boundary / workspace-envelope feasibility with the D17 `is_target_reachable` filter along the predicted trajectory window `[t_min, t_max]`. Expose typed, deterministic APIs (`MovingTargetState`, `BeltVelocitySample`, `MovingFramePredictor`, `predict_target_pose`, `find_reachable_interception_window`, `evaluate_jitter_tracking_error`) for Reza's D18 belt-velocity jitter synchronization. Scope only D18; do not implement D19 (quintic splines) or D20 (full PyBullet interception trial / mAP evaluation)."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Predict the exact belt-frame target pose `X_B(t)` (Priority: P1)

The perception stage reports an item at a capture pose on the moving belt, with a belt velocity in `[0.1, 0.5] m/s`. The trajectory planner needs the pose the item will occupy at any future pick time, expressed both in world coordinates and in the UR5 base frame `{R1}`, before it can plan an interception.

**Why this priority**: This is the D18 acceptance criterion ("accurate moving target tracking") and the geometric input for every later D19/D20 milestone. If the prediction is wrong, the interception misses regardless of how good the trajectory planner is.

**Independent Test**: Construct a target at a known capture pose and a known constant belt velocity, advance the prediction to several horizons, and compare the reported `X` coordinate against the closed-form `X_0 + v_b (t − t_0)` for the nominal (`0.25 m/s`), low (`0.10 m/s`) and high (`0.40–0.50 m/s`) conveyor speeds, in both world and `{R1}` frames.

**Acceptance Scenarios**:

1. **Given** a capture pose and the nominal belt velocity `0.25 m/s`, **When** the target is predicted `0.4 s` ahead, **Then** the predicted belt coordinate equals `X_0 + 0.25 × 0.4` to machine precision and the `Y`/`Z` coordinates and the SO(3) grasp orientation are unchanged.
2. **Given** the low (`0.10 m/s`) and high (`0.40 m/s`, `0.50 m/s`) belt speeds, **When** each is predicted over the same horizon, **Then** each prediction matches its own closed form exactly.
3. **Given** a capture pose in world metres, **When** the prediction is converted to `{R1}`, **Then** the `{R1}` position equals the world position minus the UR5 base mount `(0.48, −0.37, 0.10)` because the base axes stay parallel to the world axes.
4. **Given** any prediction, **When** the end-effector twist is read, **Then** it is `[v_b, 0, 0, 0, 0, 0]^T` for the belt speed at the predicted time.

---

### User Story 2 - Track a jittered belt speed with bounded error (Priority: P2)

Real conveyor drives do not hold the nominal speed exactly. Reza's D18 jitter tests inject `v_b(t)` samples and bounded (±2%) stochastic or sinusoidal speed jitter. The predictor must integrate the *measured* velocity profile exactly instead of assuming the nominal speed, and must quantify how far a nominal-only prediction would drift.

**Why this priority**: The roadmap names this synchronization point explicitly ("`[Sync <-> Reza's D18 belt velocity jitter]`") and the `±2%` belt-speed tolerance is a core workcell constant. A prediction built on the nominal speed alone accumulates unbounded drift on any sustained deviation.

**Independent Test**: Build a sinusoidal ±2% jitter profile and a sampled stochastic profile, integrate the predicted displacement, and compare against an independent high-resolution numerical integral. Then compare a nominal-only prediction and a profile-integrated prediction against the same ground truth.

**Acceptance Scenarios**:

1. **Given** a sinusoidal speed profile bounded by `±2%` of nominal, **When** the displacement over a horizon is integrated, **Then** it matches the closed-form integral to machine precision and every sampled speed stays inside `[0.98, 1.02] × v_nominal`.
2. **Given** a piecewise-linear `v_b(t)` sample series, **When** the displacement over a horizon is integrated, **Then** it equals the exact trapezoidal area under the samples.
3. **Given** a jittered profile and a nominal-only prediction over the same horizon, **When** both are compared with the true displacement, **Then** the nominal prediction error is strictly larger, the profile-integrated error stays inside the documented tracking tolerance, and the measured speed deviation is reported against the `±2%` contract.
4. **Given** a jitter amplitude outside the `±2%` contract, **When** the tracking report is produced, **Then** it flags the velocity deviation as out of tolerance instead of silently accepting it.

---

### User Story 3 - Find the reachable interception window (Priority: P3)

An item only becomes pickable after it enters the `R = 0.85 m` operational envelope, and it stops being pickable when it reaches the belt discharge boundary `x <= 0.90 m`. The planner needs the earliest and latest feasible pick times, the pose at those times, and the reason when no window exists.

**Why this priority**: This is the "exit-boundary / workspace-envelope feasibility" half of D18 and the input to D19's velocity-matched trajectory and D24's deadline math. Without it, the planner would command picks at poses D17 must reject.

**Independent Test**: Predict a target from upstream of the pick station, evaluate the interception window against the D17 envelope and the belt discharge boundary, and cross-check the reported window boundaries against dense D17 reachability sampling.

**Acceptance Scenarios**:

1. **Given** a target upstream of the `R = 0.85 m` envelope, **When** the window is searched over a horizon long enough to reach the envelope, **Then** the reported start time is the instant the target crosses into the envelope and every reported diagnostic sample is D17-reachable.
2. **Given** the same target and a horizon that extends past the belt end, **When** the window is searched, **Then** the reported end time is the instant the target reaches `x = 0.90 m` and the window is labelled as discharge-limited.
3. **Given** a target off the reachable belt band (for example `y = 0.50 m`), **When** the window is searched, **Then** no window is reported and the reason is an outside-envelope rejection.
4. **Given** a target that only enters the envelope after the requested time window, **When** the window is searched, **Then** no window is reported and the reason distinguishes "not yet in range" from "geometrically unreachable".
5. **Given** a target whose nose is already past `x = 0.90 m`, **When** the window is searched, **Then** no window is reported and the reason is the belt discharge boundary.

---

### User Story 4 - Deterministic, typed handoff for Reza's D18 jitter tests (Priority: P4)

Reza's D18 suite needs one typed call per question: "where will the target be", "when can we hit it", and "how much error does the jitter cause", with structured, JSON-friendly diagnostics and repeatable outputs.

**Why this priority**: The roadmap marks D18 as "Sync <-> Reza's D18 belt velocity jitter". A stable, documented contract avoids rework across the team boundary.

**Independent Test**: Import only the documented names, run each API twice with identical inputs, compare every field, serialise every result to JSON, and benchmark prediction and window queries.

**Acceptance Scenarios**:

1. **Given** the same inputs, **When** any prediction, window, or tracking query is repeated, **Then** every field of the returned record is identical.
2. **Given** any result record, **When** it is converted to a dictionary and JSON-encoded, **Then** the round-trip succeeds and the reason codes remain stable strings.
3. **Given** a prediction or window query, **When** it is benchmarked, **Then** the p95 latency stays under `0.5 ms`.
4. **Given** invalid input (non-finite pose, out-of-contract belt speed, unsorted samples, negative horizon or latency), **When** the API is called, **Then** a clear `ValueError` is raised and ordinary "not feasible" outcomes never raise.

---

### Edge Cases

- Capture-to-actuation latency of zero: the prediction and the pick time coincide.
- Capture-to-actuation latency larger than the requested horizon: the compensated time is the sum of both.
- Prediction exactly at the capture time: displacement is zero and the pose is unchanged.
- Target exactly on the envelope boundary `r = 0.85 m`: D17 treats the boundary as inclusive, so the window includes it.
- Target exactly at the discharge boundary `x = 0.90 m`: reported as feasible at the boundary, never beyond it.
- Belt speed exactly `0.1 m/s` or `0.5 m/s` (contract limits) and exactly `0.25 m/s` (nominal).
- Jitter amplitude `0` with any frequency: the profile degenerates to a constant speed.
- Sample series with a repeated timestamp or a decreasing timestamp: `ValueError`.
- Sample series whose measured speeds leave `[0.1, 0.5] m/s`: `ValueError`.
- Belt speed outside `[0.1, 0.5] m/s`: `ValueError` (the roadmap contract).
- Non-orthonormal, left-handed, non-finite, or wrongly shaped grasp rotation: `ValueError`.
## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The implementation MUST define the belt transport axis as `+X` in the world frame, document that the UR5 base frame `{R1}` axes stay parallel to the world axes, and transform every predicted pose between the two frames by the base mount `(0.48, −0.37, 0.10)`.
- **FR-002**: The predictor MUST compute the belt coordinate as `X_B(t) = X_0 + ∫_{t_0}^{t} v_b(τ)dτ` and MUST reproduce the closed form `X_0 + v_b (t − t_0)` exactly for a constant profile.
- **FR-003**: The implementation MUST support the belt-speed contract `v_b ∈ [0.1, 0.5] m/s` with nominal `0.25 m/s` and tolerance `±2%` (`0.005 m/s`), and MUST reject speeds outside the `[0.1, 0.5]` interval.
- **FR-004**: The implementation MUST support time-varying speed profiles defined by `v_b(t)` samples (piecewise-linear interpolation, exact trapezoidal integration, endpoint hold outside the sampled range) and bounded sinusoidal jitter (analytic integration), plus deterministic bounded stochastic sample generation.
- **FR-005**: Every predicted state MUST carry the full 6-DoF grasp pose (`position_m`, `rotation_so3`), the belt speed at the predicted time, the linear and angular velocity, the accumulated transport displacement, and the 6-vector end-effector twist `v_EE = [v_b, 0, 0, 0, 0, 0]^T`.
- **FR-006**: Predictions MUST compensate a capture-to-actuation latency `Δt_latency` by advancing the prediction time, and MUST expose the latency default as a documented constant derived from the roadmap's `≤ 50 ms` end-to-end budget.
- **FR-007**: The window search MUST combine moving-frame prediction with the D17 workspace envelope (`R = 0.85 m`, base-column dead zone, belt-top clearance, workcell keep-outs) and the belt discharge boundary `x <= 0.90 m`, returning the earliest/latest feasible pick times, the pose at each boundary, the belt-exit time, and the count of disjoint feasible intervals.
- **FR-008**: The window search MUST return a structured reason when no feasible window exists, distinguishing "already past the discharge boundary", "not reachable within the requested time window", "geometrically unreachable", and "IK-verified rejection" (when full D17 IK verification is requested).
- **FR-009**: The jitter report MUST compare a nominal-velocity prediction with a profile-integrated prediction against the same ground truth, report maximum/mean/final position error for both, report the measured speed deviation against the `±2%` contract, and state whether each stayed inside the documented tracking tolerance.
- **FR-010**: The public API MUST expose `MovingTargetState`, `BeltVelocitySample`, `MovingFramePredictor`, `InterceptionWindow`, `InterceptionWindowReason`, `JitterTrackingReport`, `predict_target_pose`, `find_reachable_interception_window`, `evaluate_jitter_tracking_error`, and the documented constants.
- **FR-011**: Results MUST be deterministic for identical inputs; repeated queries MUST return identical field values, and every result record MUST provide a JSON-serialisable snapshot.
- **FR-012**: Each prediction and each window query MUST complete below `0.5 ms` (p95) for the documented operational inputs.
- **FR-013**: Invalid input MUST raise `ValueError`; feasible/not-feasible outcomes MUST be returned as records and MUST NEVER raise.
- **FR-014**: The module MUST be standalone simulation code (no PyBullet client, no database, no file writes) and MUST NOT modify any `D01–D17` module or behaviour.
- **FR-015**: The implementation MUST NOT implement D19 quintic spline planning, D19 Jacobian velocity boundary matching, D20 PyBullet interception trials, or D20 mAP evaluation.

### Key Entities *(include if feature involves data)*

- **MovingTargetState**: Immutable record of a target at one instant — world pose (position + SO(3) grasp rotation), `{R1}` pose, belt speed, linear/angular velocity, accumulated transport displacement, on-belt flag, and the 6-vector end-effector twist.
- **BeltVelocitySample**: Immutable timestamped belt-speed measurement used to build a piecewise-linear velocity profile, validated against the `[0.1, 0.5] m/s` contract.
- **MovingFramePredictor**: Immutable predictor configuration — capture pose and time, nominal speed, optional velocity samples, optional bounded sinusoidal jitter, the D17 envelope, latency default, prediction horizon, and window sampling density.
- **InterceptionWindow**: Immutable window record — feasibility flag, reason code, start/end/intercept times and poses, window duration and count, belt-exit time, D17 diagnostic samples, and optional IK verification data.
- **JitterTrackingReport**: Immutable comparison record — nominal vs. compensated position errors (max/mean/final), measured speed statistics and deviation, tolerance and flags, and the improvement ratio.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: 100% of constant-velocity predictions match `X_0 + v_b (t − t_0)` within `1e-12 m` for the nominal, low, and high belt speeds and for every tested latency offset.
- **SC-002**: Jittered-profile displacement matches an independent numerical reference within `1e-9 m`, and the compensated error stays below the documented `5 mm` tracking tolerance while the nominal-only error is at least an order of magnitude larger for a sustained deviation.
- **SC-003**: Every reported window boundary agrees with dense D17 reachability sampling within `1 ms` of belt travel, and 100% of diagnostic window samples reproduce the D17 verdict for the same pose.
- **SC-004**: Prediction p95 latency `< 0.5 ms` and window-query p95 latency `< 0.5 ms` on the local Windows laptop.
- **SC-005**: The full project pytest suite (162 existing D01–D17 tests plus the new D18 tests) passes with zero failures.
- **SC-006**: No new Pylance/type errors are reported for the new module and tests.

## Assumptions

- `{R1}` is the URDF `base_link` root placed at world `(0.48, −0.37, 0.10)` by `world.create_workcell`; its axes stay parallel to the world axes, so belt transport in `{R1}` is the same `+X` direction as in the world frame and the SO(3) grasp rotation is unchanged by the frame change.
- The conveyor transports items at the belt speed along `+X` with no lateral or vertical motion and no rotation; the grasp pose therefore translates rigidly.
- The belt body spans `x ∈ [−0.90, 0.90] m` (`belt_length = 1.8 m`), so the discharge boundary is `x = 0.90 m`; an item whose centre passes that boundary is out of the picking scope.
- Items ride at a constant grasp height (for example `0.15 m`, the D17 pick height) and a constant lateral offset, so reachability along the predicted trajectory reduces to a one-dimensional test in `x`.
- The D17 envelope (`R = 0.85 m`, `0.12 m` dead zone, `0.12 m` minimum target height, 25 keep-out volumes) is the authoritative geometric feasibility model; D18 reuses it instead of duplicating the rules.
- The `±2%` belt-speed tolerance applies to the speed signal: a measured speed within `±0.005 m/s` of nominal is in contract; the position tolerance is `5 mm`, which is `2%` of the `0.25 m` travelled in a 1 s nominal prediction horizon.
- Capture-to-actuation latency is modelled as a pure time advance; it is data-driven and configurable, defaulting to the roadmap's `50 ms` end-to-end pipeline budget.
- Reza consumes only the documented public API; no PyBullet runtime, database, or network access is required.
- Benchmarks run on the local Windows laptop with `D:\TraceSort-Data\.venv`, without GPU or network access.


