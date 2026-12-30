# Data Model: Task D19 — Quintic Spline Planner (Jacobian-Mapped Joint-Space Trajectory Generation)

## Constants (module-level, immutable)

| Constant | Value | Source / meaning |
|---|---|---|
| `QUINTIC_SCHEMA_VERSION` | `"d19.1"` | Viewer export schema version |
| `UR5_JOINT_VELOCITY_LIMITS` | `(pi,) * 6` | URDF `<limit velocity="3.141592653589793">` |
| `MAX_JOINT_VELOCITY_RAD_S` | `3.141592653589793` | Scalar form of the URDF velocity limit |
| `UR5_JOINT_ACCELERATION_LIMITS` | `(10.0,) * 6` | Documented conservative acceleration bound (URDF declares none) |
| `DEFAULT_MAX_JERK_RAD_S3` | `200.0` | Default configurable jerk bound |
| `DEFAULT_PLANNING_DURATION_S` | `1.0` | Default requested `t*` |
| `DEFAULT_MAX_DURATION_S` | `5.0` | Auto-scaling ceiling |
| `DEFAULT_SAMPLE_COUNT` | `51` | Default samples for sampling/export |
| `MIN_BELT_SPEED_MPS` / `MAX_BELT_SPEED_MPS` / `NOMINAL_BELT_SPEED_MPS` | `0.1` / `0.5` / `0.25` | Re-exported D18 belt contract |
| `JACOBIAN_SINGULAR_VALUE_THRESHOLD` | `1e-6` | Below this the damped pseudoinverse is used |
| `LIMIT_TOLERANCE` | `1e-9` | Inclusive-bound tolerance for peak checks |
| `DURATION_SCALE_SAFETY` | `1.0005` | Safety factor per auto-scaling step |
| `MAX_DURATION_SCALE_ITERATIONS` | `64` | Loop cap for the scaling search |

**Validation**: every constant finite; `0 < MIN < NOMINAL < MAX`; all limits positive; `DEFAULT_MAX_DURATION_S >= DEFAULT_PLANNING_DURATION_S`; `DEFAULT_SAMPLE_COUNT >= 2`.

## QuinticInfeasibilityReason (string enum)

| Member | Meaning |
|---|---|
| `JOINT_POSITION_LIMIT` | The polynomial leaves `UR5_JOINT_LIMITS` (not fixable by scaling) |
| `JOINT_VELOCITY_LIMIT` | Peak joint speed exceeds the UR5 `pi rad/s` limit |
| `JOINT_ACCELERATION_LIMIT` | Peak joint acceleration exceeds the configured limit |
| `JOINT_JERK_LIMIT` | Peak joint jerk exceeds `max_jerk_rad_s3` |
| `MAX_DURATION_EXCEEDED` | A feasible duration exists but is longer than `max_duration_s` |
| `IK_NOT_CONVERGED` | The D16 terminal IK did not converge |
| `TARGET_UNREACHABLE` | The D17 envelope rejected the terminal pose |

Values equal the member names, so `reason.value` is stable in JSON logs.

## QuinticBoundaryConfig (frozen dataclass)

| Field | Type | Default | Constraint |
|---|---|---|---|
| `q_start` | `tuple[float, ...]` | required | 6 finite values inside the position limits |
| `q_target` | `tuple[float, ...]` | required | 6 finite values inside the position limits |
| `duration_s` | `float` | required | finite, `> 0`, `<= max_duration_s` |
| `terminal_velocity_rad_s` | `tuple[float, ...]` | `(0.0,) * 6` | 6 finite values |
| `joint_position_limits` | `tuple[tuple[float, float], ...]` | `UR5_JOINT_LIMITS` | 6 ordered `(lower, upper)` pairs, `lower < upper` |
| `joint_velocity_limits` | `tuple[float, ...]` | `UR5_JOINT_VELOCITY_LIMITS` | 6 finite positive values |
| `joint_acceleration_limits` | `tuple[float, ...]` | `UR5_JOINT_ACCELERATION_LIMITS` | 6 finite positive values |
| `max_jerk_rad_s3` | `float` | `200.0` | finite, `> 0` |
| `auto_scale_duration` | `bool` | `True` | must be a bool |
| `max_duration_s` | `float` | `5.0` | finite, `> 0`, `>= duration_s` |

**Behaviour**: purely declarative; construction validates shape/finiteness/limit ordering and raises `ValueError` on malformed data, but never solves anything.

## TrajectorySample (frozen dataclass)

| Field | Type | Meaning |
|---|---|---|
| `time_s` | `float` | absolute time from the segment start |
| `phase` | `float` | `time_s / duration_s`, in `[0, 1]` |
| `joint_positions` | `tuple[float, ...]` | 6 joint angles (rad) |
| `joint_velocities` | `tuple[float, ...]` | 6 joint velocities (rad/s) |
| `joint_accelerations` | `tuple[float, ...]` | 6 joint accelerations (rad/s^2) |
| `joint_jerks` | `tuple[float, ...]` | 6 joint jerks (rad/s^3) |
| `end_effector_position_m` | `tuple[float, float, float]` | `tool0` position in `{R1}` |
| `end_effector_rotation_so3` | 3x3 tuple | `tool0` rotation in `{R1}` |

**Methods**: `to_dict()` (JSON-safe lists).

## QuinticTrajectory (frozen dataclass)

| Field | Type | Meaning |
|---|---|---|
| `config` | `QuinticBoundaryConfig` | source boundaries and limits |
| `coefficients` | `tuple[tuple[float, ...], ...]` | 6 joints x 6 coefficients `a0..a5` in absolute time |
| `duration_s` | `float` | achieved `t*` |
| `requested_duration_s` | `float` | requested `t*` before scaling |
| `duration_scaled` | `bool` | `duration_s > requested_duration_s` |
| `terminal_velocity_rad_s` | `tuple[float, ...]` | boundary `qdot(t*)` |
| `peak_velocity_rad_s` | `tuple[float, ...]` | exact per-joint peak speed |
| `peak_acceleration_rad_s2` | `tuple[float, ...]` | exact per-joint peak acceleration |
| `peak_jerk_rad_s3` | `tuple[float, ...]` | exact per-joint peak jerk |
| `peak_position_rad` | `tuple[float, ...]` | exact per-joint extreme `abs(q)` |
| `target_position_base_m` | `tuple[float, float, float] or None` | terminal `{R1}` pose for interception plans |
| `target_rotation_so3` | 3x3 tuple `or None` | terminal grasp rotation |
| `terminal_twist` | `tuple[float, ...] or None` | requested `v_EE` |
| `terminal_twist_residual` | `tuple[float, ...] or None` | `J qdot_terminal - v_EE` |
| `jacobian_damping_used` | `float` | damping actually applied |
| `ik_iterations` | `int` | D16 refinement iterations |
| `ik_position_error_m` | `float or None` | D16 refinement position error |
| `ik_orientation_error_rad` | `float or None` | D16 refinement orientation error |
| `reachability_reason` | `ReachabilityReason or None` | D17 verdict for the terminal pose |

**Methods**: `position_at(t)`, `velocity_at(t)`, `acceleration_at(t)`, `jerk_at(t)` (6-tuples), `sample(samples=None)`, `to_dict()`.

## QuinticPlanner (frozen dataclass)

| Field | Type | Default |
|---|---|---|
| `envelope` | `WorkspaceEnvelope` | `DEFAULT_WORKSPACE` (D17) |
| `ik_config` | `DLSConfig` | terminal solve config (`1e-4 m`, `1e-4 rad`, 20 iterations) |
| `ik_seed` | `tuple[float, ...] or None` | `None` (use the D17 gate solution, else the D17 seed) |
| `joint_position_limits` | `tuple[tuple[float, float], ...]` | `UR5_JOINT_LIMITS` |
| `joint_velocity_limits` | `tuple[float, ...]` | `UR5_JOINT_VELOCITY_LIMITS` |
| `joint_acceleration_limits` | `tuple[float, ...]` | `UR5_JOINT_ACCELERATION_LIMITS` |
| `max_jerk_rad_s3` | `float` | `200.0` |
| `max_duration_s` | `float` | `5.0` |
| `default_duration_s` | `float` | `1.0` |
| `auto_scale_duration` | `bool` | `True` |
| `jacobian_damping` | `float` | `0.0` (Moore-Penrose) |
| `singular_value_threshold` | `float` | `1e-6` |
| `sample_count` | `int` | `51` |
| `default_target_rotation_so3` | 3x3 tuple | `DEFAULT_TARGET_ROTATION_SO3` (D17) |
| `verify_workspace_gate` | `bool` | `True` |
| `verify_workspace_ik` | `bool` | `False` (D17 geometric gate + one authoritative D16 solve; `True` adds the D17 IK stage) |

**Methods**: `plan(q_start, target, *, duration_s=None, belt_velocity_mps=None, target_rotation_so3=None, auto_scale_duration=None) -> QuinticTrajectory`.

## QuinticInfeasibilityReport (frozen dataclass)

| Field | Type | Meaning |
|---|---|---|
| `reason` | `QuinticInfeasibilityReason` | violated bound or gate |
| `joint_name` | `str` | offending joint (empty for gate failures) |
| `joint_index` | `int` | joint index, `-1` for gate failures |
| `requested_duration_s` | `float` | requested `t*` |
| `minimum_feasible_duration_s` | `float or None` | smallest feasible duration, when known |
| `max_duration_s` | `float` | configured ceiling |
| `peak_value` | `float` | achieved peak |
| `limit_value` | `float` | configured limit |
| `detail` | `str` | human-readable explanation |

**Methods**: `to_dict()`.

## QuinticPlanInfeasibleError

Exception raised for a valid-but-impossible plan. Carries `report` (a `QuinticInfeasibilityReport`), formats a concise message, and exposes `to_dict()` for logging. Malformed input still raises plain `ValueError`.

## State transitions

`q_start + D18 target -> D17 gate -> D16 terminal IK -> Jacobian terminal velocity -> QuinticBoundaryConfig -> solve_quintic_trajectory -> bounds/auto-scale -> QuinticTrajectory -> sample/export`. Invalid input fails at construction (`ValueError`); a valid request that cannot satisfy the bounds fails in the solve with `QuinticPlanInfeasibleError`.

