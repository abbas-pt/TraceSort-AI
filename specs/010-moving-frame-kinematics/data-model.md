# Data Model: Task D18 — Moving-Frame Kinematics (Dynamic Target Tracking `X_B(t)`)

## Constants (module-level, immutable)

| Constant | Value | Source / meaning |
|---|---|---|
| `NOMINAL_BELT_SPEED_MPS` | `0.25` | Roadmap nominal `v_b` |
| `MIN_BELT_SPEED_MPS` / `MAX_BELT_SPEED_MPS` | `0.10` / `0.50` | Roadmap belt-speed band (inclusive) |
| `BELT_VELOCITY_TOLERANCE_FRACTION` | `0.02` | Roadmap `±2%` speed tolerance (`±0.005 m/s` at nominal) |
| `BELT_TRANSPORT_AXIS_WORLD` | `(1.0, 0.0, 0.0)` | Belt transport axis (`+X`), identical in `{R1}` |
| `BELT_LENGTH_M` / `BELT_WIDTH_M` / `BELT_THICKNESS_M` | `1.8` / `0.5` / `0.10` | Imported from `simulation.workspace` (D17) |
| `BELT_ENTRY_X_M` | `-0.90` | Upstream belt end |
| `BELT_DISCHARGE_X_M` | `0.90` | Belt-end discharge boundary (`belt_length / 2`) |
| `DEFAULT_CAPTURE_LATENCY_S` | `0.05` | Roadmap `≤ 50 ms` end-to-end pipeline budget |
| `DEFAULT_PREDICTION_HORIZON_S` | `1.0` | Default window/horizon length |
| `JITTER_TRACKING_TOLERANCE_M` | `0.005` | `2%` of the `0.25 m` nominal travel in 1 s |
| `DEFAULT_WINDOW_SAMPLES` | `9` | D17 diagnostic samples per window query |
| `WINDOW_INSET_M` | `1e-6` | `1 µm` inset keeping every reported pose strictly feasible |

**Validation**: every constant is finite; `0 < MIN < NOMINAL < MAX`; `BELT_DISCHARGE_X_M == BELT_LENGTH_M / 2.0`; `BELT_ENTRY_X_M == -BELT_DISCHARGE_X_M`; `WINDOW_INSET_M > 0`.

## BeltVelocityProfileKind (string enum)

| Member | Meaning |
|---|---|
| `CONSTANT` | Single constant speed (nominal or measured) |
| `SAMPLED` | Piecewise-linear through `BeltVelocitySample` knots |
| `SINUSOIDAL` | Bounded `v_nom · (1 + a·sin(2π f (t − t_0) + φ))` |

## InterceptionWindowReason (string enum)

| Member | Meaning |
|---|---|
| `INTERCEPTABLE` | A feasible pick window exists |
| `BELT_EXIT_BOUNDARY` | Target already past `x = 0.90 m` (or leaves before becoming reachable) |
| `OUTSIDE_WORKSPACE_ENVELOPE` | Target is geometrically unreachable for every `x` along the transport line |
| `OUTSIDE_TIME_WINDOW` | A feasible interval exists but not inside `[t_min, t_max]` |
| `IK_NOT_CONVERGED` | Geometry passed but the D17 IK gate rejected every probed pose |

## WindowBoundary (string enum)

| Member | Meaning |
|---|---|
| `DISCHARGE` | Window closes at the belt discharge boundary `x = 0.90 m` |
| `ENVELOPE` | Window closes at the `R = 0.85 m` envelope edge |
| `OBSTACLE` | Window closes at a D17 keep-out volume edge |
| `HORIZON` | Window closes because the requested horizon expired |
| `NONE` | No window was found |


## BeltVelocitySample (frozen dataclass)

| Field | Type | Constraint |
|---|---|---|
| `time_s` | `float` | finite |
| `velocity_mps` | `float` | finite, `>= 0` |

**Behaviour**: a tuple of samples must be strictly increasing in `time_s`; the profile validates that every knot sits inside `[0.1, 0.5] m/s`.

## BeltVelocityProfile (frozen dataclass)

| Field | Type | Default | Constraint |
|---|---|---|---|
| `nominal_velocity_mps` | `float` | `0.25` | `0.1 <= v <= 0.5` |
| `kind` | `BeltVelocityProfileKind` | `CONSTANT` | selects the displacement formula |
| `samples` | `tuple[BeltVelocitySample, ...]` | `()` | required and strictly increasing for `SAMPLED`, empty otherwise |
| `amplitude_fraction` | `float` | `0.0` | `0 <= a < 1`; `> 0` requires `SINUSOIDAL` and `frequency_hz > 0` |
| `frequency_hz` | `float` | `0.0` | finite, `>= 0`; `> 0` requires `SINUSOIDAL` |
| `phase_rad` | `float` | `0.0` | finite |

**Constructors**: `constant(velocity_mps=0.25)`, `from_samples(samples, nominal_velocity_mps=None)`, `sinusoidal(nominal, amplitude_fraction=0.02, frequency_hz=2.0, phase_rad=0.0)`, `jittered(nominal, amplitude_fraction=0.02, sample_interval_s=0.004, duration_s=1.0, seed=0)`.

**Methods**: `velocity_at(time_s)`, `displacement_between(start_s, end_s)`, `time_for_displacement(delta_m, *, start_time_s, max_elapsed_s)`, `velocity_bounds()`, `deviation_fraction()`, `is_constant()`, `to_dict()`.

**Integration guarantees**: constant/sinusoidal are closed form; sampled is the exact trapezoidal area; outside the sampled span the nearest endpoint speed holds. `displacement_between` is antisymmetric (`D(a,b) = −D(b,a)`).

## MovingTargetState (frozen dataclass)

| Field | Type | Default / constraint |
|---|---|---|
| `time_s` | `float` | finite; capture or prediction timestamp |
| `position_m` | `tuple[float, float, float]` | finite world metres |
| `rotation_so3` | 3×3 tuple / quaternion / array | SO(3); defaults to the D17 tool-down grasp |
| `linear_velocity_mps` | `tuple[float, float, float]` | finite, `|vy|,|vz| <= 1e-9`, `vx ∈ [0.1, 0.5]` |
| `angular_velocity_rad_s` | `tuple[float, float, float]` | finite (zero for belt transport) |
| `belt_velocity_mps` | `float` | must equal `linear_velocity_mps[0]` |
| `transport_displacement_m` | `float` | `>= 0`, accumulated along `+X` |
| `elapsed_s` | `float` | `>= 0`, elapsed prediction time since capture |
| `base_position_m` | `tuple[float, float, float]` | `(0.48, -0.37, 0.10)`; frame reference |

**Properties**: `position_base_m`, `end_effector_twist` (`[vx, vy, vz, wx, wy, wz]`), `speed_mps`, `on_belt` (world `x ∈ [-0.90, 0.90]` and `|y| <= 0.25`), `rotation_matrix()`.

**Methods**: `to_dict()` (JSON-serialisable), `to_base_frame(base_position_m)`.

## MovingFramePredictor (frozen dataclass)

| Field | Type | Default |
|---|---|---|
| `initial_position_m` | `tuple[float, float, float]` | required |
| `initial_time_s` | `float` | `0.0` |
| `nominal_velocity_mps` | `float` | `0.25` |
| `initial_rotation_so3` | SO(3) | `DEFAULT_TARGET_ROTATION_SO3` (D17) |
| `velocity_samples` | `tuple[BeltVelocitySample, ...]` | `()` |
| `jitter_amplitude_m_s` | `float` | `0.0` |
| `jitter_frequency_hz` | `float` | `0.0` |
| `jitter_phase_rad` | `float` | `0.0` |
| `envelope` | `WorkspaceEnvelope` | `DEFAULT_WORKSPACE` (D17) |
| `latency_s` | `float` | `0.0` (set to `DEFAULT_CAPTURE_LATENCY_S` to compensate the `50 ms` budget) |
| `horizon_s` | `float` | `1.0` |
| `window_samples` | `int` | `9` |

**Validation**: finite pose/time; speed inside `[0.1, 0.5]`; samples sorted and inside the band; `nominal ± amplitude` inside the band; `amplitude > 0 ⟹ frequency > 0`; `latency_s >= 0`; `horizon_s > 0`; `window_samples >= 2`; envelope is a D17 `WorkspaceEnvelope`.

**Methods**: `velocity_at(time_s)`, `displacement_m(time_s)`, `displacement_between_m(a, b)`, `time_at_x_m(x_m)`, `belt_exit_time_s()`, `profile()`, `predict(time_s, *, latency_s=None)`, `find_interception_window(*, t_min_s=None, t_max_s=None, latency_s=None, verify_ik=False, samples=None)`.

## InterceptionWindowSample (frozen dataclass)

| Field | Type | Meaning |
|---|---|---|
| `time_s` | `float` | elapsed seconds from the capture state |
| `position_m` / `position_base_m` | `tuple[float, float, float]` | world / `{R1}` pose at `time_s` |
| `radial_distance_m` | `float` | D17 horizontal distance from the base column |
| `reachable` | `bool` | D17 geometric verdict |
| `reason_code` | `ReachabilityReason` | D17 reason code |

## InterceptionWindow (frozen dataclass)

| Field | Type | Meaning / validation |
|---|---|---|
| `feasible` | `bool` | `True` iff `reason_code is INTERCEPTABLE` |
| `reason_code` | `InterceptionWindowReason` | exactly one code |
| `start_time_s` / `end_time_s` | `float \| None` | earliest/latest feasible pick time (elapsed) |
| `duration_s` | `float` | `end − start` when feasible, else `0` |
| `start_x_m` / `end_x_m` | `float \| None` | world `x` at those times |
| `start_state` / `end_state` / `intercept_state` | `MovingTargetState \| None` | poses at start, end, and the window midpoint |
| `intercept_time_s` | `float \| None` | window midpoint (nominal aim point) |
| `command_deadline_s` | `float \| None` | `start_time_s − latency_s` |
| `belt_exit_time_s` | `float \| None` | instant the target reaches `x = 0.90 m` |
| `envelope_entry_time_s` | `float \| None` | instant the target enters the reachable `x` set |
| `window_count` | `int` | number of disjoint feasible intervals inside the request |
| `feasible_ranges_s` | `tuple[tuple[float, float], ...]` | every feasible interval, time-ordered |
| `samples` | `tuple[InterceptionWindowSample, ...]` | D17-backed diagnostic trace |
| `exit_boundary` | `WindowBoundary` | what closed the reported window on the late side |
| `ik_verified` | `bool` | `True` only when the D17 IK gate ran and passed |
| `ik_result` | `ReachabilityResult \| None` | D17 result for the verified pose |
| `blocking_reason` | `ReachabilityReason \| None` | D17 code when no window exists |

**Consistency rules**: `feasible == (reason_code is INTERCEPTABLE)`; feasible records populate every time/pose field; non-feasible records leave them `None` and report `blocking_reason`; `to_dict()` yields JSON-serialisable primitives.

**State transitions**: `x-interval solve → belt clip → time inversion → inset/clip to [t_min, t_max] → InterceptionWindow`.

## JitterTrackingReport (frozen dataclass)

| Field | Type | Meaning |
|---|---|---|
| `horizon_s` / `latency_s` | `float` | evaluation span (performance time `horizon + latency`) |
| `sample_count` | `int` | truth samples (`>= 2`) |
| `measurement_rate_hz` | `float` | `v_b(t)` measurement rate for the compensated estimate |
| `nominal_velocity_mps` | `float` | nominal baseline |
| `jitter_amplitude_m_s` / `jitter_frequency_hz` | `float` | profile jitter parameters (`jitter_amplitude` = half the profile speed span) |
| `relative_velocity_deviation` | `float` | `max |v − v_nom| / v_nom` of the profile |
| `minimum_velocity_mps` / `maximum_velocity_mps` / `mean_velocity_mps` | `float` | measured speed statistics |
| `max_relative_velocity_error` | `float` | `max |v − v_nom| / v_nom` |
| `velocity_tolerance_fraction` | `float` | `0.02` |
| `tolerance_m` | `float` | position tolerance (`5 mm` default) |
| `nominal_max_error_m` / `nominal_mean_error_m` / `nominal_final_error_m` | `float` | nominal-only prediction error |
| `compensated_max_error_m` / `compensated_mean_error_m` / `compensated_final_error_m` | `float` | profile-integrated prediction error |
| `improvement_ratio` | `float` | `nominal_max / max(compensated_max, 1e-12)` |
| `velocity_within_tolerance` | `bool` | measured deviation inside `±2%` |
| `nominal_within_tolerance` | `bool` | nominal-only max error inside `tolerance_m` |
| `within_tolerance` | `bool` | compensated max error inside `tolerance_m` |

**State transitions**: `capture pose + profile → MovingFramePredictor → predict / window / jitter report`. Invalid input raises `ValueError` before any result is produced; every other outcome is a result record.


