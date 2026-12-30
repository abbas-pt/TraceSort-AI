# Implementation Plan: Task D18 — Moving-Frame Kinematics (Dynamic Target Tracking `X_B(t)`)

**Branch**: `010-moving-frame-kinematics` | **Date**: 2026-12-15 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `/specs/010-moving-frame-kinematics/spec.md`

## Summary

Add a standalone moving-frame kinematics module (`simulation/moving_frame.py`) that predicts where a belt-transported item will be at any future instant, how fast it will be moving there, and when it can actually be intercepted. The belt model transports along `+X` in the world frame (and therefore along `+X` in the UR5 base frame `{R1}`, whose axes are parallel) with a nominal speed of `0.25 m/s`, an operational band of `[0.1, 0.5] m/s`, and a `±2%` speed tolerance. Displacement is the exact integral `X_B(t) = X_0 + ∫ v_b(τ)dτ`: closed-form for a constant or sinusoidal profile and exact trapezoidal for a piecewise-linear `v_b(t)` sample series, so Reza's D18 belt-velocity jitter tests get a compensated prediction that is orders of magnitude more accurate than a nominal-speed extrapolation. Every prediction carries the full 6-DoF grasp pose plus the `[v_b, 0, 0, 0, 0, 0]^T` end-effector twist for D19, compensates a capture-to-actuation latency, and the window search intersects the predicted trajectory with the D17 envelope (`R = 0.85 m`, keep-outs) and the belt discharge boundary `x <= 0.90 m` to return the earliest/latest feasible pick times with structured reasoning. The module never creates a PyBullet client, a database, or files.

## Technical Context

- **Language/runtime**: Python 3.10.1 at `D:\TraceSort-Data\.venv\Scripts\python.exe`.
- **Libraries**: NumPy 2.2.6 for SO(3) validation and the seeded jitter generator; `simulation.workspace` (D17) for the envelope/obstacles and `is_target_reachable`; pytest (`pythonpath = .`).
- **New module**: `simulation/moving_frame.py`.
- **New tests**: `tests/test_d18_moving_frame.py`.
- **Belt speed contract**: `v_b ∈ [0.1, 0.5] m/s`, nominal `0.25 m/s`, tolerance `±2%` (`0.005 m/s`).
- **Transport geometry**: conveyor `1.8 × 0.5 × 0.1 m` centred at the origin, transported `+X`, entry `x = −0.90 m`, discharge boundary `x = +0.90 m`.
- **Frames**: world and `{R1}` (base mount `(0.48, −0.37, 0.10)`, axes parallel to world) differ by a pure translation, so the transport axis and the SO(3) grasp rotation are identical in both.
- **Latency**: `DEFAULT_CAPTURE_LATENCY_S = 0.05` (the roadmap's `≤ 50 ms` end-to-end pipeline budget), configurable per call.
- **Tracking tolerance**: `JITTER_TRACKING_TOLERANCE_M = 0.005` — `2%` of the `0.25 m` travelled in a 1 s nominal horizon.
- **Performance targets**: `< 0.5 ms` p95 per prediction and per window query.
- **Storage**: no new storage; the audit report lives in `simulation/reports/`.
- **Unknowns**: none. All design decisions are resolved in [research.md](./research.md).

## Constitution Check

| Principle | Status | Evidence |
|---|---|---|
| I. Zero-budget execution | PASS | Pure local Python/NumPy; no paid services or cloud runs. |
| II. PyBullet owns physics | PASS | D18 is analytic kinematics + geometry; it never steps or simulates physics. |
| III. Two-arm scope only | PASS | Only belt-transport kinematics for the single primary UR5 picking arm. |
| IV. Heavy data on HDD | PASS | No new assets, datasets, checkpoints, or venv changes. |
| V. Pytest for every code task | PASS | `tests/test_d18_moving_frame.py` covers prediction, jitter, windows, contract, and latency. |
| Single SQLite / no new DB | PASS | No database access or schema changes. |
| D11–D50 routing + weekly summary | PASS | D18 is Track A (Spec-Kit lifecycle); the weekly summary remains a D20 obligation. |
| No D19/D20 scope creep | PASS | Quintic splines, Jacobian boundary matching, PyBullet interception, and mAP evaluation are excluded. |

**Post-design re-check**: PASS. The design adds one module, one test file, one audit report, and Spec-Kit artifacts only.

## Project Structure

```text
specs/010-moving-frame-kinematics/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/moving_frame_api.md
├── checklists/requirements.md
└── tasks.md

simulation/
├── moving_frame.py                  # NEW: X_B(t) prediction, jitter integration, interception window
└── reports/d18_moving_frame_audit.md # NEW: verification + handoff audit

tests/
└── test_d18_moving_frame.py         # NEW: D18 pytest suite
```

Existing D01–D17 modules (`workspace.py`, `ik_dls.py`, `world.py`, `integration.py`, …) are not modified; `moving_frame.py` only imports `simulation.workspace`.

## Phase 0 — Research (complete)

See [research.md](./research.md). Key decisions: analytic belt integration per profile kind, a piecewise-linear sample model with exact trapezoidal area, bounded sinusoidal jitter with a closed-form integral, a deterministic seeded sample generator (`numpy.random.default_rng`), latency as a pure time advance, a one-dimensional `x`-interval reachability solve derived from the D17 obstacle set, and a `1 µm` window inset so every reported sample is strictly inside the D17 feasible set.

## Phase 1 — Design & Contracts (complete)

- Entities, constants, and validation rules: [data-model.md](./data-model.md)
- Public handoff contract: [contracts/moving_frame_api.md](./contracts/moving_frame_api.md)
- Runnable validation: [quickstart.md](./quickstart.md)

## Motion Model

1. **Transport axis** — `+X` world (mapped to `+X` in `{R1}`), lateral `y` and height `z` constant, SO(3) grasp rotation constant, angular velocity zero.
2. **Velocity profile** — exactly one of: `CONSTANT` (nominal or measured speed), `SAMPLED` (piecewise-linear through `BeltVelocitySample` knots, endpoint hold outside the sampled span), `SINUSOIDAL` (bounded `v_nom · (1 + a·sin(2π f (t − t_0) + φ))`, `0 ≤ a < 1`).
3. **Displacement** — `X_B(t) = X_0 + D(t)`, where `D` is the closed-form constant/ sinusoidal integral or the exact trapezoidal area under the sampled profile. Because every profile speed is validated inside `[0.1, 0.5] m/s`, `D` is strictly increasing, which makes time inversion well posed.
4. **Latency** — `predict(t, latency_s=L)` evaluates the profile at `t + L` and reports `X_B(t + L)` with `timestamp_s = t + L`.
5. **Twist** — `v_EE = [v_b(t), 0, 0, 0, 0, 0]^T` at the predicted time, ready for D19's `J_pinv(q(t*)) · v_EE(t*)` boundary condition.

## Interception Window

1. **Feasible `x` set** — derived from the D17 envelope data at the target's constant `y`/`z`: the belt-plane/floor stages collapse to a constant verdict, the radial envelope becomes `x ∈ [base_x − sqrt(R² − dy²), base_x + sqrt(R² − dy²)]`, the dead zone becomes a central `x` interval, and each keep-out box whose inflated `y`/`z` range contains the target contributes an excluded `x` interval. Interval subtraction yields the exact feasible `x` set.
2. **Belt limits** — clip to the belt span and clamp the right edge to `x = 0.90 m`.
3. **Time inversion** — solve `D(t) = x_target − X_0` by closed form (constant profile) or bisection on the monotone displacement with a guaranteed bracket from the `0.1 m/s` minimum speed.
4. **Window inset** — shrink each feasible `x` interval by `1 µm` so every reported pose is strictly inside the D17 feasible set and every diagnostic sample reproduces the D17 verdict.
5. **Time clipping** — intersect with `[t_min, t_max]` and with the belt-exit time; the earliest interval becomes the primary window and all intervals are retained as diagnostics.
6. **Reasons** — `INTERCEPTABLE`, `BELT_EXIT_BOUNDARY`, `OUTSIDE_WORKSPACE_ENVELOPE`, `OUTSIDE_TIME_WINDOW`, `IK_NOT_CONVERGED`, plus an `exit_boundary` classification (`DISCHARGE`, `ENVELOPE`, `OBSTACLE`, `HORIZON`).
7. **Optional IK** — `verify_ik=True` runs the D17 full gate on candidate poses inside the window (earliest first) and reports `ik_verified` plus the D17 result; the default `False` keeps the query inside the `0.5 ms` budget.
8. **Diagnostic samples** — each sample's verdict is produced by the D17 stage order over plain floats (`_classify_x`: floor → keep-outs → envelope → dead zone → belt clearance), which the test suite proves equal to `is_target_reachable(..., verify_ik=False)` across nine lanes/heights.

## Jitter Tracking Report

1. Sample the true profile over `[t_0, t_0 + horizon]`.
2. Integrate the truth, a nominal-speed prediction (`v_nom · Δt`), and a measurement-integrated prediction built from `v_b(t)` samples at `measurement_rate_hz` (default `100 Hz`).
3. Report max/mean/final position errors for both predictions, the measured speed range and deviation fraction against `±2%`, tolerance flags, and the improvement ratio.

## Latency Strategy

1. No NumPy in the hot path: displacement, velocity, and validation are plain float arithmetic; NumPy is used only for one-off SO(3) validation and seeded jitter generation.
2. Constant profiles take the closed-form displacement and inversion (a few float operations).
3. Sampled profiles bisect the precomputed cumulative displacement at the knots instead of scanning the sample list per inversion.
4. Predicted states are built through `MovingTargetState._validated` (components already validated) so a prediction stays in the low microseconds.
5. Window queries solve the analytic `x` interval once; the diagnostic samples use the D17 stage order in plain floats and the only `is_target_reachable` call is the opt-in IK gate.
6. Benchmarks assert p95 `< 0.5 ms` after a warm-up for both prediction and window queries (the window budget uses the D17-style per-configuration clean-slice minimum).

## Risks & Mitigations

- **Drift between D18 and D17 geometry**: D18 imports the D17 `WorkspaceEnvelope`, its base, radii, minimum height, and obstacle tuple; tests compare every window boundary and sample against `is_target_reachable`/`static_rejection`.
- **Sampled-profile coverage gaps**: samples outside their span hold the nearest endpoint speed, so displacement stays defined and monotone; tests cover the hold regions.
- **Bisection cost**: sampled inversion is bounded because the cumulative curve is precomputed; constant profiles never bisect.
- **Latency jitter on Windows**: benchmarks warm up first and assert p95 (not max).
- **Type/Pylance cleanliness**: `from __future__ import annotations`, explicit tuple annotations, frozen dataclasses, and no untyped globals.

## Complexity Tracking

No constitution violations. No additional projects, services, databases, or dependencies.

