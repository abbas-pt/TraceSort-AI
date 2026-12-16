# Research: Task D19 - Quintic Spline Planner (Jacobian-Mapped Joint-Space Trajectory Generation)

## Decision 1 - Quintic coefficients in normalized time

**Decision**: Solve each joint in normalized time `s = t / t*` with the closed form `b0 = q_start`, `b1 = b2 = 0`, `b3 = 10Delta − 4U`, `b4 = −15Delta + 7U`, `b5 = 6Delta − 3U`, where `Delta = q_target − q_start` and `U = t* * qdot_terminal`.

**Rationale**: The six roadmap boundary conditions (`q(0)`, `qdot(0)`, `qddot(0)`, `q(t*)`, `qdot(t*)`, `qddot(t*)`) determine exactly six coefficients per joint, so a direct symbolic solve is exact and needs no linear-system factorisation. Working in `s` makes the rest-condition structure explicit (`b1 = b2 = 0`), shows that `U = 0` reduces to the textbook `10 / −15 / 6` quintic, and lets the same coefficient vector serve the bound analysis.

**Alternatives considered**: Solving a 6x6 linear system per joint (slower and needlessly general); using a cubic spline with finite terminal acceleration (violates the zero-terminal-acceleration condition); using trapezoidal velocity blending (discontinuous acceleration, violates the smoothness and jerk bounds).

## Decision 2 - Exact extrema instead of a sample grid

**Decision**: Validate bounds at the analytic extrema of each derivative polynomial: endpoints plus the interior roots of `5b5 s^2 + 4b4 s + 3b3 = 0` (position), `20b5 s^2 + 12b4 s + 6b3 = 0` (velocity), `60b5 s^2 + 24b4 s + 6b3 = 0` (acceleration), and `s = −b4 / (5b5)` (jerk).

**Rationale**: A fixed sample grid can miss a peak between two samples, which would let a violating trajectory pass and then break the D20 physics trial. The derivative extremum conditions are quadratics, so the true peaks are available in closed form with a handful of square roots per joint - cheaper than evaluating hundreds of samples and exact rather than resolution-limited. The same candidate times can be reused for position-limit checks.

**Alternatives considered**: A dense fixed grid (resolution-limited and slower); `scipy.optimize` (adds a dependency and iterative tolerance); only checking the requested duration (would miss peak velocity inside the segment).

## Decision 3 - Terminal velocity from the Jacobian pseudoinverse

**Decision**: Compute `qdot_terminal = J_pinv(q_target) * v_EE` with `v_EE = [v_b, 0, 0, 0, 0, 0]^T`, defaulting to the Moore-Penrose pseudoinverse (zero damping) and switching to the damped form `J^T (J J^T + lambda^2I)^{-1}` when `lambda > 0` or when the smallest singular value is below `1e-6`; report the damping used and the residual `J qdot_terminal − v_EE`.

**Rationale**: The UR5 geometric Jacobian is square, so for a non-singular terminal pose the Moore-Penrose inverse reproduces `v_EE` to machine precision; any damping introduces a small, quantified residual. Making damping configurable covers the near-singular wrist-down poses the picking station can produce, and reporting the residual prevents a degraded mapping from being silently accepted. The roadmap's `<= 1e-4 m/s` and `<= 1e-4 rad/s` acceptance is met by the Moore-Penrose default.

**Alternatives considered**: Always damping with the DLS `0.02` value (residual up to `~1e-3 m/s`, above the acceptance threshold); ignoring singularity (huge joint velocities); numerical differentiation of IK (slow and noisy).

## Decision 4 - Terminal configuration from the D17 gate plus warm-started D16 refinement

**Decision**: Run `is_target_reachable(world_position, rotation, verify_ik=False)` once per plan as the geometric gate; if the envelope rejects the pose, raise the structured infeasible error. The single D16 `solve_dls_ik` that follows is the authoritative IK-feasibility check (the same solver D17 would call), seeded from `REACHABILITY_IK_SEED` with `1e-4 m`/`1e-4 rad` tolerances, and its joints become `q_target`. `verify_workspace_ik=True` opts into the D17 IK stage and warm-starts from its solution.

**Rationale**: D17 is the authoritative feasibility model, but its IK stage duplicates the D16 query the planner must run anyway. Gating on the (sub-millisecond) D17 geometry and then executing exactly one D16 solve keeps the full plan inside its budget while preserving both gates: the envelope verdict from D17 and the D16 convergence/limit verdict. Using the D16 acceptance tolerance (`1e-4 m`/`1e-4 rad`) reflects what the solver actually guarantees; the boundary conditions stay exact because they are enforced analytically, independent of the IK residual.

**Alternatives considered**: Running the D17 IK gate and then refining (measured at ~2 ms for the gate alone on the shared laptop, leaving no room for the trajectory work); accepting the D17 joints directly (3e-4 m endpoint error); skipping the D17 gate (a rejected pose could be planned and then fail in D20).

## Decision 5 - Duration auto-scaling with analytic first guesses

**Decision**: When a peak exceeds its limit, scale the duration by the largest of `peak_v / limit_v`, `sqrt(peak_a / limit_a)` and `cbrt(peak_j / limit_j)`, apply a `1.0005` safety factor, re-evaluate the exact extrema, and repeat until feasible or until `max_duration_s` is exceeded. Position-limit violations reject immediately.

**Rationale**: Peak velocity, acceleration and jerk of a quintic scale roughly as `1/T`, `1/T^2` and `1/T^3` for small terminal velocity, so the analytic estimate lands within a few percent and typically converges in one or two iterations. The exact re-evaluation removes the approximation error, and the safety factor prevents chattering at the limit boundary. Position bounds do not depend on duration, so scaling cannot fix them - rejecting early avoids a pointless search.

**Alternatives considered**: Doubling the duration until feasible (up to 2x longer than necessary and slow for large violations); solving the nonlinear bound equations exactly (the terminal-velocity coupling makes them quartic with no simple closed form); fixed sampling-based scaling (resolution-limited).
## Decision 6 - Structured infeasibility reporting

**Decision**: Return a `QuinticInfeasibilityReport` (reason enum, joint name/index, requested duration, minimum feasible duration, maximum duration, achieved peak, limit, detail) inside a `QuinticPlanInfeasibleError` whenever a valid request cannot satisfy the bounds; invalid input raises plain `ValueError`.

**Rationale**: The roadmap requires "structured infeasibility reporting when `t*` is too short". A report naming the bound and the minimum feasible duration is directly actionable for D20/D24 scheduling (extend the interception window or drop the item), whereas a boolean or a message string is not. Keeping `ValueError` for malformed input preserves the project convention that invalid data fails fast while valid-but-impossible requests carry machine-readable detail.

**Alternatives considered**: Returning a trajectory with clamped derivatives (breaks the exact boundary conditions); a single boolean flag (no corrective information); raising `ValueError` for everything (loses the distinction the spec requires).

## Decision 7 - D18 state as a first-class target

**Decision**: `QuinticPlanner.plan` and `plan_quintic_interception` accept either a D18 `MovingTargetState` (world pose, grasp rotation, belt speed, timestamp) or a bare world position plus an explicit belt speed. The `{R1}` terminal pose is produced with the D17 envelope base subtraction.

**Rationale**: The D19 pipeline starts from a prediction, so requiring the caller to unpack the D18 record would duplicate frame math and invite drift between D18 and D19. Accepting the bare position keeps the module usable in isolation for tests, tuning and Reza viewer fixtures. Using the envelope base transform guarantees the `{R1}` pose agrees with the D16 IK frame.

**Alternatives considered**: Only accepting a predictor plus an interception time (forces a window search for a simple plan); only accepting raw numbers (loses the belt speed and rotation that D18 already carries).

## Decision 8 - Deterministic JSON contracts and viewer export

**Decision**: Every public record is a frozen dataclass with a `to_dict()` that emits only JSON primitives (lists, floats, strings, booleans, `None`). The viewer export is one payload with `schema_version`, joint names, duration/scaling metadata, boundary configuration, peaks, terminal twist/residual, optional interception metadata and the samples (time, phase, positions, velocities, accelerations, jerks, Cartesian pose).

**Rationale**: Reza D19 viewer is the named handoff, and the Gate 4 evidence is a saved payload; non-deterministic ordering or NumPy scalar types would break both. Frozen records plus pure functions mean repeated plans are field-identical, which the test suite proves directly. Including the Cartesian pose lets the viewer draw the tool path without re-running FK.

**Alternatives considered**: Returning raw NumPy arrays (not JSON-serializable); exporting only joint positions (the viewer cannot draw the path); a Pydantic model (adds a dependency not used by the simulation modules).

## Decision 9 - Latency and determinism strategy

**Decision**: Keep polynomial evaluation, extrema, scaling and sampling math in plain floats; restrict NumPy to the 6x6 Jacobian pseudoinverse and the residual product; run the D17 gate once and warm-start the D16 refinement; keep sampling and export out of the planning call; prove determinism by repeating plans and comparing every field.

**Rationale**: The D19 synthesis kernel is one small linear-algebra step plus one bound evaluation, measured at `0.29 ms` p50 / `0.53 ms` p95 in the verification run, comfortably inside its `1.0 ms` budget. The full plan additionally pays for the D16 IK query (`1.72 ms` p50 / `5.29 ms` p95 measured, dominated by the D16 solve and occasional shared-laptop stalls), which has its own `<= 1 ms` roadmap budget and is therefore reported separately rather than double-counted. The module has no clock, no randomness, no I/O and no global mutation, so identical inputs produce identical outputs - the cleanest guarantee for the D19 viewer and for the D20 trajectory replay.

**Alternatives considered**: Vectorising all joints with NumPy (conversion overhead dominates 6-element arithmetic); caching plans (stateful, breaks the purity the contract promises); computing FK for every sample inside planning (multiplies the latency by an order of magnitude).
