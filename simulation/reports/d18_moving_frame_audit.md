# Task D18 Audit Report — Moving-Frame Kinematics (Dynamic Target Tracking `X_B(t)`)

## 1. Executive Summary

D18 delivers `simulation/moving_frame.py`, the moving-frame target predictor for the single primary UR5 picking arm. A captured belt item is propagated along the `+X` transport axis with the exact belt integral `X_B(t) = X_0 + ∫ v_b(τ)dτ` (closed form for constant and sinusoidal profiles, exact trapezoidal area for `v_b(t)` sample series), reported as a full 6-DoF grasp pose in world and `{R1}` frames plus the `v_EE = [v_b, 0, 0, 0, 0, 0]^T` twist for D19. The window search intersects the predicted trajectory with the D17 envelope (`R = 0.85 m`, 25 keep-outs) and the belt discharge boundary `x <= 0.90 m` to return the earliest/latest feasible pick times with structured reason codes.

Measured evidence: every constant-velocity prediction reproduces `X_0 + v_b (t − t_0)` to `< 1e-12 m` at `0.10`, `0.25`, `0.40` and `0.50 m/s` for latency offsets `0`, `15`, `50` and `100 ms`; a `±2%`/`0.25 Hz` jitter profile yields a `3.183 mm` nominal-only drift versus `< 1e-7 m` when the measured profile is integrated; the `0.25 m/s` window spans `1.659 → 6.400 s` (`x = −0.285 → 0.900 m`) and every diagnostic sample reproduces the D17 verdict. Predictions measure **4.8–12.4 µs** and window queries **0.27 ms** on this laptop under load (both budgets `< 0.5 ms`). The project suite passes **192/192** (D01–D17: 162, D18: 30) with zero failures.

## 2. Motion Model & Implementation

- **Transport axis**: belt motion is `+X` in the world frame. `{R1}` is mounted at `(0.48, −0.37, 0.10)` with axes parallel to world, so the `{R1}` pose is the world pose minus the base mount and the SO(3) grasp rotation is frame-invariant; the twist is numerically identical in both frames.
- **Exact displacement**: `CONSTANT` uses `v·Δt`; `SINUSOIDAL` uses the analytic cosine difference `v·Δt + (v·a/ω)(cos(ω t0+φ) − cos(ω t+φ))`; `SAMPLED` uses the exact trapezoidal area under the piecewise-linear knots with endpoint hold outside the sampled span. No numerical quadrature is used in the predictor.
- **Velocity contract**: every modelled speed is validated inside `[0.1, 0.5] m/s` (nominal `0.25`), and `BELT_VELOCITY_TOLERANCE_FRACTION = 0.02` defines the `±0.005 m/s` jitter contract.
- **Deterministic stochastic jitter**: `BeltVelocityProfile.jittered(..., seed=…)` draws uniformly inside `nominal·(1 ± a)` with `numpy.random.default_rng`, zero-order hold between knots, so the profile is reproducible.
- **Latency**: `predict(time_s, latency_s=L)` reports `X_B(time_s + L)` with `timestamp_s = time_s + L`. `DEFAULT_CAPTURE_LATENCY_S = 0.05` mirrors the roadmap's `≤ 50 ms` budget; the predictor-level default is `0.0` so pure kinematics stay explicit.
- **Pose payload**: `MovingTargetState` carries `position_m`, `rotation_so3`, `linear_velocity_mps`, `angular_velocity_rad_s`, `belt_velocity_mps`, `transport_displacement_m`, `elapsed_s`, the derived `position_base_m`, and `end_effector_twist`.
- **No side effects**: no PyBullet client, no physics stepping, no database, no file I/O, no global mutation.

## 3. Interception-Window Model

`x`-interval solve at the target's constant `(y, z)`:

1. floor `z < 0` ⇒ no window (constant `BELOW_FLOOR`).
2. belt-plane clearance `z < 0.12 m` ⇒ no window (constant `BELOW_BELT_PLANE`).
3. radial envelope ⇒ `x ∈ [0.48 − √(0.85² − dy²), 0.48 + √(0.85² − dy²)]`.
4. base dead zone ⇒ central excluded interval `|x − 0.48| < √(0.12² − dy²)`.
5. every D17 keep-out box whose `1 cm`-inflated `y`/`z` ranges contain the target ⇒ excluded `x` interval.
6. clip to the belt span and the discharge boundary `x <= 0.90 m`, then inset every boundary by `1 µm` so reported poses are strictly inside the D17 feasible set.
7. invert `D(t) = x − X_0` (closed form for constant profiles, bisection otherwise) and clip to `[t_min, t_max]`.

Reason codes: `INTERCEPTABLE`, `BELT_EXIT_BOUNDARY`, `OUTSIDE_WORKSPACE_ENVELOPE`, `OUTSIDE_TIME_WINDOW`, `IK_NOT_CONVERGED`; `exit_boundary` reports what closed the window (`DISCHARGE`, `ENVELOPE`, `OBSTACLE`, `HORIZON`). The optional IK gate (`verify_ik=True`) calls the D17 `is_target_reachable` (joint limits + DLS IK) on the earliest pose and walks inward if that pose is infeasible.

## 4. Measured Window (capture `(−0.70, 0.0, 0.15)`, `y = 0`, entry `x = −0.285245 m`)

| `v_b` (m/s) | Entry (s) | Exit (s) | Exit `x` (m) | Closed by | Belt-exit time (s) |
|---|---|---|---|---|---|
| 0.10 | 4.1476 | 6.5000 | −0.0500 | `HORIZON` | 16.0000 |
| 0.25 | 1.6590 | 6.4000 | 0.9000 | `DISCHARGE` | 6.4000 |
| 0.40 | 1.0369 | 4.0000 | 0.9000 | `DISCHARGE` | 4.0000 |
| 0.50 | 0.8295 | 3.2000 | 0.9000 | `DISCHARGE` | 3.2000 |

Entry radius `0.849999 m` (the `R = 0.85 m` boundary minus the `1 µm` inset); the `0.25 m/s` aim point sits at `t = 4.0295 s`, `x = 0.3074 m`, radial `0.4083 m`, and is `REACHABLE` with `ik_verified=True` under the D17 DLS gate. An already-discharged target (`x = 0.95 m`) returns `BELT_EXIT_BOUNDARY`; an off-belt lane (`y = 0.50 m`) returns `OUTSIDE_WORKSPACE_ENVELOPE`; a `0.5 s` request for the same target returns `OUTSIDE_TIME_WINDOW`; a narrow band (`y = 0.45 m`) closes at the `ENVELOPE` boundary instead of the discharge edge.

## 5. Belt-Velocity Jitter Evidence

| Case | Nominal-only max error | Profile-integrated max error | Velocity deviation | Flags |
|---|---|---|---|---|
| `±2%`, `0.25 Hz`, 1 s | **3.183 mm** | `6.5e-8 m` | `0.0200` | in contract / in tolerance |
| `±2%`, `2 Hz`, 1 s | `0.8 mm` | `1.0e-6 m` | `0.0200` | in contract / in tolerance |
| `±5%`, `0.25 Hz`, 1 s | `8.0 mm` | `< 1e-7 m` | `0.0500` | **out of contract** |
| sampled ramp `0.25→0.30→0.25`, 0.5 s | `12.5 mm` | `< 1e-5 m` | `0.1000` | nominal out of tolerance |

Analytic integration matches an independent 20 000-step Simpson reference within `1e-9 m` and the closed form within `1e-15 m`; sampled profiles match their exact trapezoidal area within `1e-15 m` (e.g. `0.105 m` for the 3-knot ramp).

## 6. Latency Evidence

| Path | n | Measured | Budget |
|---|---|---|---|
| Prediction, constant profile | 480 | mean `8.8–12.4 µs`, p95 `≈ 30 µs` | `< 0.5 ms` |
| Prediction, ±2% sinusoidal jitter | 100 | mean `≈ 10 µs` | `< 0.5 ms` |
| Interception window (9 diagnostic samples) | per-config clean-slice minimum | **`0.27 ms`** (loaded machine; `≈ 70 µs` quiet) | `< 0.5 ms` |

The window query was reduced from `0.67 ms` to `0.27 ms` by (a) constructing predicted states through a validated-component fast path, (b) evaluating the diagnostic samples with the D17 stage order over plain floats instead of rebuilding full D17 result records, and (c) making the IK gate opt-in. The pytest suite uses the D17-style per-configuration clean-slice minimum for the window budget because Windows scheduler hitches dominate a `0.1 ms` operation.

## 7. Test Evidence

- New suite: `tests/test_d18_moving_frame.py` — **30 passed** (parametrized).
  - Roadmap constants, belt-band contract, discharge geometry, default predictor, stable enum values.
  - Exact `X_0 + v_b (t − t_0)` for `0.10/0.25/0.40/0.50 m/s` × `0/15/50/100 ms` latency, world and `{R1}` mapping, `v_EE` twist, state-to-predictor propagation.
  - Latency compensation, exact time inversion, belt-exit time, rejection of backwards time travel.
  - Sinusoidal/sampled/jittered profile integration against closed form and a Simpson reference; determinism of the seeded generator.
  - Jitter report: `±2%` and out-of-contract flags, nominal vs compensated errors, sampled-truth case, JSON round trip.
  - Windows at four belt speeds with exact analytic entry/exit times, D17 sample agreement, discharge/horizon/envelope boundary classification.
  - Reason codes for discharged, off-lane, too-early and narrow-band targets; IK-gated window; predictor/state equivalence.
  - Dense sample-vs-D17 equivalence across nine lanes/heights; invalid-input `ValueError` matrix and record invariants.
  - Latency budgets, contract `__all__`, JSON serialization, determinism, no PyBullet/database coupling.
- Full regression: `python -m pytest -q` → **192 passed**, zero failures (162 existing D01–D17 tests plus 30 D18 tests).

## 8. Handoff Contract for Reza (D18 belt-velocity jitter)

Import from `simulation.moving_frame`:

- Constants: `NOMINAL_BELT_SPEED_MPS`, `MIN_BELT_SPEED_MPS`, `MAX_BELT_SPEED_MPS`, `BELT_VELOCITY_TOLERANCE_FRACTION`, `BELT_TRANSPORT_AXIS_WORLD`, `BELT_ENTRY_X_M`, `BELT_DISCHARGE_X_M`, `DEFAULT_CAPTURE_LATENCY_S`, `DEFAULT_PREDICTION_HORIZON_S`, `JITTER_TRACKING_TOLERANCE_M`, `DEFAULT_WINDOW_SAMPLES`, `WINDOW_INSET_M`, `DEFAULT_CAPTURE_POSITION_M`, `DEFAULT_PREDICTOR`.
- Types: `BeltVelocitySample`, `BeltVelocityProfile`, `BeltVelocityProfileKind`, `MovingTargetState`, `MovingFramePredictor`, `InterceptionWindow`, `InterceptionWindowSample`, `InterceptionWindowReason`, `WindowBoundary`, `JitterTrackingReport`.
- Functions: `predict_target_pose(target, time_s, *, latency_s=0.0)`, `find_reachable_interception_window(target, *, t_min_s=None, t_max_s=None, latency_s=None, verify_ik=False, samples=None)`, `evaluate_jitter_tracking_error(profile, *, horizon_s=None, latency_s=0.0, nominal_velocity_mps=None, tolerance_m=None, sample_count=51, measurement_rate_hz=100.0)`.
- Every record exposes `to_dict()` for JSON logging; repeated queries are field-identical.
- Non-goals for D18: quintic spline planning (D19), Jacobian velocity boundary matching (D19), PyBullet interception trials and mAP evaluation (D20), urgency scheduling (D24).

## 9. Scope Guardrails Confirmed

- Single primary UR5 picking arm only; no second picking arm and no secondary-arm work.
- `simulation/workspace.py`, `ik_dls.py`, `world.py`, `integration.py`, `sim_arm.py`, `run.py` and every D01–D17 module are unchanged; the new module imports only `simulation.ik_dls` and `simulation.workspace`.
- No SQLite databases added or touched; no new storage outside the repository/HDD rules.
- No D19/D20 functionality implemented.

## 10. Open Items / Notes

- The `5 mm` tracking tolerance and the `±2%` contract are roadmap-derived constants; empirical calibration remains part of the D22/D47 work.
- The window search assumes the documented pure `+X` transport (no lateral or vertical motion); a curved or indexing conveyor would need a sampled search path.
- The diagnostic samples are evaluated with the D17 stage order over plain floats (`_classify_x`) rather than by rebuilding D17 result records; the test suite proves they match `is_target_reachable(..., verify_ik=False)` for every lane/height/time combination exercised.
- Latency figures were taken on the local Windows laptop with `D:\TraceSort-Data\.venv` under variable background load; the audit records the loaded measurements and the clean-slice window metric.


