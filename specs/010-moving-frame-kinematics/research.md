# Research: Task D18 — Moving-Frame Kinematics (Dynamic Target Tracking `X_B(t)`)

## Decision 1 — Frames and transport axis

**Decision**: Model belt transport as `+X` in the world frame and state explicitly that the UR5 base frame `{R1}` axes stay parallel to the world axes, so the `{R1}` belt axis is also `+X` and poses convert by subtracting the base mount `(0.48, −0.37, 0.10)`.

**Rationale**: `world.create_workcell` loads the UR5 URDF at `(0.48, −0.37, belt_thickness)` with no yaw rotation, and D17 already documents the parallel-axes assumption. Belt motion is therefore a pure translation in both frames, the SO(3) grasp rotation is frame-invariant, and the 6-vector twist is numerically identical in either frame. Modelling any frame rotation would add a rotation matrix that is exactly the identity.

**Alternatives considered**: Deriving `{R1}` from live PyBullet link states (needs a client and destroys the standalone contract); carrying a general `(R, p)` transform (extra math and validation for a transform that is provably identity-plus-translation).

## Decision 2 — Velocity profile representation

**Decision**: Support exactly three profile kinds behind one immutable record: `CONSTANT` (a single speed), `SAMPLED` (piecewise-linear through `BeltVelocitySample` knots with endpoint hold outside the sampled span), and `SINUSOIDAL` (`v_nom · (1 + a·sin(2π f (t − t_0) + φ))` with `0 ≤ a < 1`).

**Rationale**: Reza's D18 jitter tests inject either a sample series or a bounded oscillation, and the operational baseline is a constant speed. Each kind has a closed-form displacement, so "exact" prediction needs no numerical quadrature: constant is `v·Δt`, sampled is the exact trapezoidal area under a piecewise-linear function, and sinusoidal is the analytic cosine difference. A single record with a preferred constructor per kind keeps the public surface small and makes invalid combinations rejectable.

**Alternatives considered**: A numerical integrator (introduces step-size error into an acceptance criterion that says "exact"); one sample-only representation with a dense resampling of the sine (adds interpolation error and 1000+ knots per call); an abstract class hierarchy (heavier than three validated constructors for a frozen data record).

## Decision 3 — Speed contract and jitter bounds

**Decision**: Validate every modelled speed inside the roadmap band `[0.1, 0.5] m/s` (inclusive), keep `NOMINAL_BELT_SPEED_MPS = 0.25`, and expose `BELT_VELOCITY_TOLERANCE_FRACTION = 0.02` (`0.005 m/s`). Sinusoidal jitter must satisfy `nominal · (1 ± a) ∈ [0.1, 0.5]`, and the seeded stochastic generator draws speeds uniformly inside `nominal · (1 ± a)`.

**Rationale**: The roadmap fixes the band and the tolerance, and the D04 belt-transport physics already drives toward `config.belt_speed` inside the same band. Keeping every modelled speed inside the band guarantees a positive, bounded velocity, which is exactly what makes the displacement strictly monotone and the time inversion well posed. Bounds are enforced at construction time so a malformed profile fails fast instead of silently producing an unphysical prediction.

**Alternatives considered**: Allowing arbitrary positive speeds (breaks the monotonicity/bracket guarantee and the roadmap contract); clamping out-of-band samples silently (hides a data-quality fault Reza's suite must see).

## Decision 4 — Capture-to-actuation latency

**Decision**: Model latency as a pure time advance. `MovingFramePredictor.predict(time_s, latency_s=L)` evaluates the profile at `time_s + L` and reports `X_B(time_s + L)` with `timestamp_s = time_s + L`. The default is `DEFAULT_CAPTURE_LATENCY_S = 0.05` (the roadmap's `≤ 50 ms` end-to-end pipeline budget), and window searches expose `command_deadline_s = entry_time − latency`.

**Rationale**: The pipeline budget is a *time* budget: whatever the camera captured at `t_c` describes the world at `t_c`, so a command that actuates `L` seconds later must be aimed at `X_B(t_c + L)`. Making the advance explicit keeps `predict` a pure function and lets the D19 planner consume the same pose with a velocity boundary. The default matches the documented budget so a caller who omits latency still gets a conservative, contract-consistent answer.

**Alternatives considered**: Hiding latency inside the capture timestamp (not inspectable, and the caller cannot verify it); modelling latency as a position offset (wrong whenever the speed changes); making latency mandatory (noisier API for the common zero-latency test case).

## Decision 5 — Reachability along the predicted trajectory

**Decision**: Reduce D17 feasibility to an exact one-dimensional `x` interval. Because `y` and `z` are constant under belt transport, the floor and belt-clearance stages become constant verdicts, the radial envelope becomes `x ∈ [base_x ± sqrt(R² − dy²)]`, the base dead zone becomes a central `x` interval, and every keep-out box whose clearance-inflated `y`/`z` ranges contain the target contributes an excluded `x` interval. Interval subtraction over the D17 obstacle tuple yields the exact feasible set; the right edge is then clamped to the belt discharge boundary `x = 0.90 m`.

**Rationale**: Dense sampling of `is_target_reachable` over a multi-second window costs milliseconds and would break the `0.5 ms` budget, while the interval solve costs a handful of float comparisons and is *exact* rather than resolution-limited. It reuses the D17 geometry (base, radii, minimum height, obstacle boxes with their clearance margins) instead of re-deriving rules, so the two modules cannot drift. Tests cross-check every boundary and every diagnostic sample against `is_target_reachable`/`static_rejection`.

**Alternatives considered**: Brute-force sampling plus bisection (0.3–0.6 ms and resolution-limited, too close to the budget); re-running full DLS IK inside the window by default (1 ms per sample, absurd for a scan); duplicating the envelope rules inside D18 (guaranteed drift).

## Decision 6 — Window inset and diagnostic samples

**Decision**: Shrink every feasible `x` interval by `1 µm` before converting it to times, and evaluate the reported diagnostic samples with the D17 `is_target_reachable(..., verify_ik=False)` call.

**Rationale**: D17 uses inclusive bounds with a `1e-9 m` tolerance, so a boundary point is accepted but a point one ulp past an obstacle edge is not. Insetting by `1 µm` (`0.001 mm`, far below any physical meaning) guarantees that the reported start/end poses and every diagnostic sample are strictly inside the feasible set, which makes "100% of samples reproduce the D17 verdict" a true statement rather than a floating-point coin flip. The samples then give Reza and the audit report a verifiable D17-backed trace of the window.

**Alternatives considered**: Reporting exact boundaries and excluding them from the sample check (leaves an inconsistent diagnostic record); using half-open intervals in the D17 sense (would require modifying D17, which is out of scope).

## Decision 7 — Window reason codes

**Decision**: Enumerate `InterceptionWindowReason` = `INTERCEPTABLE`, `BELT_EXIT_BOUNDARY`, `OUTSIDE_WORKSPACE_ENVELOPE`, `OUTSIDE_TIME_WINDOW`, `IK_NOT_CONVERGED`.

**Rationale**: The planner needs to distinguish four genuinely different failures: the item is gone (`BELT_EXIT_BOUNDARY`), the item can never be reached at this `(y, z)` (`OUTSIDE_WORKSPACE_ENVELOPE`), the request window is too early (`OUTSIDE_TIME_WINDOW`), or geometry passed but the D17 IK gate did not (`IK_NOT_CONVERGED`). Each implies a different corrective action — drop the item, re-check the belt lane, extend the horizon, or re-seed the solver — so a single boolean would be insufficient for Reza's logging.

**Alternatives considered**: A single `feasible` boolean (loses the corrective information); reusing D17's reason codes alone (they do not express belt discharge or time-window exhaustion).

## Decision 8 — Jitter error reporting

**Decision**: Compare three trajectories over the same horizon: the true profile integral, a nominal-speed prediction, and a measurement-integrated prediction built from `v_b(t)` samples at `measurement_rate_hz` (default `100 Hz`). Report max/mean/final position error for both predictions, the measured speed range and deviation fraction, the documented tolerance, per-metric flags, and the improvement ratio.

**Rationale**: A single "compensated error" number cannot show *why* compensation matters. Reporting the nominal error alongside it makes the D18 synchronization evidence direct: for a sustained deviation the nominal error grows linearly with the horizon while the sampled-integration error stays at the interpolation residual. The `±2%` flag checks Reza's contract explicitly, and the improvement ratio is a single number the audit report can quote.

**Alternatives considered**: Only reporting the compensated error (no evidence the compensation is needed); Monte-Carlo over random profiles (non-deterministic, and the D18 acceptance asks for a deterministic bounded error).

## Decision 9 — Latency and determinism strategy

**Decision**: Keep the hot path in plain floats (no NumPy), use closed-form displacement/inversion for constant profiles, precompute the cumulative displacement at sample knots for sampled profiles, evaluate the analytic `x` interval once per window query, and make full D17 IK verification opt-in (`verify_ik=False` by default). Prove determinism by repeating every query and comparing all fields, and by JSON round-tripping every record.

**Rationale**: A prediction is a handful of multiplications, so `0.5 ms` leaves three orders of magnitude of headroom; the only realistic risk is a window query that accidentally scans millisecond-scale IK calls, which the opt-in gate removes. The module has no clock, no RNG in the prediction path (the stochastic generator is seeded), no I/O, and no global mutation, so field-identical repeat results are achievable and are the cleanest proof for Reza.

**Alternatives considered**: Vectorising over horizons with NumPy (conversion overhead exceeds the arithmetic); caching window results (stateful, breaks the documented purity); running IK for every window sample (thousands of times slower).

