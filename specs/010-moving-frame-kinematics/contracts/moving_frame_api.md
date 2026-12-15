# Contract: D18 Moving-Frame Kinematics Public API (Handoff to Reza)

**Module**: `simulation.moving_frame`
**Stability**: Public for Reza's D18 belt-velocity jitter test suite and later D19/D20 consumers. Private helpers are prefixed with `_` and are not part of the contract.

## Exported constants

```python
NOMINAL_BELT_SPEED_MPS: float            # 0.25
MIN_BELT_SPEED_MPS: float                # 0.10
MAX_BELT_SPEED_MPS: float                # 0.50
BELT_VELOCITY_TOLERANCE_FRACTION: float  # 0.02  (±0.005 m/s at nominal)
BELT_TRANSPORT_AXIS_WORLD: tuple[float, float, float]   # (1.0, 0.0, 0.0)
BELT_ENTRY_X_M: float                    # -0.90
BELT_DISCHARGE_X_M: float                # +0.90  (belt discharge boundary)
DEFAULT_CAPTURE_LATENCY_S: float         # 0.05  (roadmap ≤ 50 ms budget)
DEFAULT_PREDICTION_HORIZON_S: float      # 1.0
JITTER_TRACKING_TOLERANCE_M: float       # 0.005 (2% of the 1 s nominal travel)
DEFAULT_WINDOW_SAMPLES: int              # 9
WINDOW_INSET_M: float                    # 1e-6
DEFAULT_PREDICTOR: MovingFramePredictor
```

Re-exported D17 geometry used by the model: `BELT_LENGTH_M`, `BELT_WIDTH_M`, `BELT_THICKNESS_M`, `DEFAULT_TARGET_ROTATION_SO3`, `UR5_BASE_WORLD_POSITION_M`, `OPERATIONAL_REACH_RADIUS_M`, `DEFAULT_WORKSPACE`.

## Types

### `BeltVelocitySample(time_s, velocity_mps)`
Frozen, validated. `time_s` finite; `velocity_mps` finite and `>= 0`. A sample tuple must be strictly increasing in time and its values must sit inside `[0.1, 0.5] m/s`.

### `BeltVelocityProfile`
Frozen profile record with the constructors `constant(velocity_mps=0.25)`, `from_samples(samples, nominal_velocity_mps=None)`, `sinusoidal(nominal, amplitude_fraction=0.02, frequency_hz=2.0, phase_rad=0.0)`, and `jittered(nominal, amplitude_fraction=0.02, sample_interval_s=0.004, duration_s=1.0, seed=0)`.

```python
profile.velocity_at(time_s) -> float
profile.displacement_between(start_s, end_s) -> float            # exact ∫ v dτ
profile.time_for_displacement(delta_m, *, start_time_s, max_elapsed_s) -> float | None
profile.velocity_bounds() -> tuple[float, float]
profile.deviation_fraction() -> float                            # max |v − v_nom| / v_nom
profile.is_constant() -> bool
profile.to_dict() -> dict[str, object]
```

### `MovingTargetState`
Frozen record with `time_s`, `position_m` (world), `rotation_so3`, `linear_velocity_mps`, `angular_velocity_rad_s`, `belt_velocity_mps`, `transport_displacement_m`, `elapsed_s`, `base_position_m`.

Properties: `position_base_m` (`{R1}`), `end_effector_twist` (`v_EE = [v_b, 0, 0, 0, 0, 0]^T`), `speed_mps`, `on_belt`, `rotation_matrix()`. Methods: `to_dict()`, `to_base_frame(base_position_m)`.

### `MovingFramePredictor`
Frozen configuration: `initial_position_m`, `initial_time_s=0.0`, `nominal_velocity_mps=0.25`, `initial_rotation_so3=DEFAULT_TARGET_ROTATION_SO3`, `velocity_samples=()`, `jitter_amplitude_m_s=0.0`, `jitter_frequency_hz=0.0`, `jitter_phase_rad=0.0`, `envelope=DEFAULT_WORKSPACE`, `latency_s=0.0` (set it to `DEFAULT_CAPTURE_LATENCY_S` to compensate the roadmap `50 ms` budget automatically), `horizon_s=1.0`, `window_samples=9`.

```python
predictor.velocity_at(time_s) -> float
predictor.displacement_m(time_s) -> float
predictor.displacement_between_m(start_s, end_s) -> float
predictor.time_at_x_m(x_m) -> float                    # raises if x_m < current x
predictor.belt_exit_time_s() -> float
predictor.profile() -> BeltVelocityProfile
predictor.predict(time_s, *, latency_s=None) -> MovingTargetState
predictor.find_interception_window(*, t_min_s=None, t_max_s=None, latency_s=None,
                                   verify_ik=False, samples=None) -> InterceptionWindow
```

### `WindowBoundary` / `InterceptionWindowReason` / `BeltVelocityProfileKind`
String enums whose values equal their member names (`DISCHARGE`, `INTERCEPTABLE`, `SINUSOIDAL`, …), so every code is stable in JSON logs.

## Functions

### `predict_target_pose(target, time_s, *, latency_s=0.0) -> MovingTargetState`

- `target`: a `MovingFramePredictor` or a `MovingTargetState` (a state is wrapped in a default predictor using its measured belt speed, capture time, and grasp rotation).
- `time_s`: absolute prediction time on the target's clock.
- `latency_s`: capture-to-actuation advance added to `time_s` (default `0.0`; the predictor default is used when the argument is omitted on `MovingFramePredictor.predict`).
- Returns the predicted state, including the `{R1}` pose and the `v_EE` twist. Raises `ValueError` for non-finite or out-of-contract input.

### `find_reachable_interception_window(target, *, t_min_s=None, t_max_s=None, latency_s=None, verify_ik=False, samples=None) -> InterceptionWindow`

- `target`: `MovingFramePredictor` or `MovingTargetState`.
- `t_min_s` / `t_max_s`: elapsed time interval (defaults `0.0` and the predictor horizon). `t_max_s <= t_min_s` raises `ValueError`.
- `verify_ik`: when `True`, run the D17 full gate (joint limits + DLS IK) on candidate poses inside the window (earliest first). Default `False`, which keeps the query geometric and inside `0.5 ms`.
- Returns an `InterceptionWindow`; never raises for a "not feasible" outcome.

### `evaluate_jitter_tracking_error(profile, *, horizon_s=None, latency_s=0.0, nominal_velocity_mps=None, tolerance_m=None, sample_count=51, measurement_rate_hz=100.0, predictor=None) -> JitterTrackingReport`

- Compares a nominal-speed prediction with a measurement-integrated prediction against the exact profile integral.
- `profile`: `BeltVelocityProfile` or a `MovingFramePredictor` (whose profile is used).
- Returns the error statistics, the measured speed deviation against the `±2%` contract, and the tolerance flags.

## Result contracts

### `InterceptionWindow`
`feasible`, `reason_code` (`INTERCEPTABLE`, `BELT_EXIT_BOUNDARY`, `OUTSIDE_WORKSPACE_ENVELOPE`, `OUTSIDE_TIME_WINDOW`, `IK_NOT_CONVERGED`), `start_time_s`, `end_time_s`, `duration_s`, `start_x_m`, `end_x_m`, `start_state`, `end_state`, `intercept_state`, `intercept_time_s`, `command_deadline_s`, `belt_exit_time_s`, `envelope_entry_time_s`, `window_count`, `feasible_ranges_s`, `samples` (`InterceptionWindowSample`), `exit_boundary` (`DISCHARGE` / `ENVELOPE` / `OBSTACLE` / `HORIZON` / `NONE`), `ik_verified`, `ik_result`, `blocking_reason`, `to_dict()`.

Guarantees: `feasible == (reason_code is INTERCEPTABLE)`; every diagnostic sample reproduces the D17 geometric verdict for its pose; times are elapsed seconds from the capture state.

### `JitterTrackingReport`
Position errors (max/mean/final) for the nominal and compensated predictions, measured speed statistics (`min`, `max`, `mean`, `max_relative_velocity_error`), `relative_velocity_deviation`, `jitter_amplitude_m_s` (half the profile's speed span), `tolerance_m`, `velocity_within_tolerance`, `nominal_within_tolerance`, `within_tolerance`, `improvement_ratio`, `to_dict()`.

## Guarantees and non-goals

- **Guaranteed**: deterministic results; no PyBullet client, database, network, or file I/O; exact `X_B(t)` integration per profile kind; `±2%` contract reporting; explicit reason codes; p95 `< 0.5 ms` for predictions and window queries.
- **Not in D18**: quintic spline trajectory planning (D19), Jacobian velocity boundary matching (D19), PyBullet interception trials and mAP evaluation (D20), multi-item urgency scheduling (D24), collision-aware motion planning.

## Minimal usage

```python
from simulation.moving_frame import (
    InterceptionWindowReason,
    MovingFramePredictor,
    evaluate_jitter_tracking_error,
    find_reachable_interception_window,
    predict_target_pose,
)

predictor = MovingFramePredictor(
    initial_position_m=(-0.70, 0.0, 0.15),
    nominal_velocity_mps=0.25,
)

state = predict_target_pose(predictor, 0.4)          # X_B(0.4) = -0.70 + 0.25 * 0.4
assert abs(state.position_m[0] - (-0.60)) < 1e-12
assert state.end_effector_twist == (0.25, 0.0, 0.0, 0.0, 0.0, 0.0)

window = find_reachable_interception_window(predictor, t_max_s=6.5)
assert window.feasible and window.reason_code is InterceptionWindowReason.INTERCEPTABLE
assert 1.65 < window.start_time_s < 1.67               # enters R = 0.85 m
assert abs(window.end_time_s - 6.4) < 1e-6             # leaves at x = 0.90 m

jittered = MovingFramePredictor(
    initial_position_m=(-0.70, 0.0, 0.15),
    nominal_velocity_mps=0.25,
    jitter_amplitude_m_s=0.005,
    jitter_frequency_hz=0.25,
)
report = evaluate_jitter_tracking_error(jittered.profile(), horizon_s=1.0)
assert report.compensated_max_error_m < report.tolerance_m
assert report.nominal_max_error_m > report.compensated_max_error_m
```

