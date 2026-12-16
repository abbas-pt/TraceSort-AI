# Contract: D19 Quintic Spline Planner Public API (Handoff to Reza's D19 Viewer)

**Module**: `simulation.quintic_planner`
**Stability**: Public for Reza's D19 trajectory viewer and later D20 interception trials. Private helpers are prefixed with `_` and are not part of the contract.

## Exported constants

```python
QUINTIC_SCHEMA_VERSION: str              # "d19.1"
MIN_BELT_SPEED_MPS: float                # 0.10   (D18 contract)
NOMINAL_BELT_SPEED_MPS: float            # 0.25
MAX_BELT_SPEED_MPS: float                # 0.50
UR5_JOINT_VELOCITY_LIMITS: tuple[float, ...]        # (pi,) * 6  (URDF velocity limit)
MAX_JOINT_VELOCITY_RAD_S: float                     # 3.141592653589793
UR5_JOINT_ACCELERATION_LIMITS: tuple[float, ...]    # (10.0,) * 6 (documented default)
DEFAULT_MAX_JERK_RAD_S3: float           # 200.0
DEFAULT_PLANNING_DURATION_S: float       # 1.0
DEFAULT_MAX_DURATION_S: float            # 5.0
DEFAULT_SAMPLE_COUNT: int                # 51
JACOBIAN_SINGULAR_VALUE_THRESHOLD: float # 1e-6
LIMIT_TOLERANCE: float                   # 1e-9
DURATION_SCALE_SAFETY: float             # 1.0005
DEFAULT_PLANNER: QuinticPlanner
```

Re-exported D16/D17/D18 names used by the contract: `UR5_JOINT_NAMES`, `UR5_JOINT_LIMITS`, `UR5_BASE_WORLD_POSITION_M`, `DEFAULT_TARGET_ROTATION_SO3`, `DEFAULT_WORKSPACE`.

## Types

### `QuinticInfeasibilityReason` (string enum)
`JOINT_POSITION_LIMIT`, `JOINT_VELOCITY_LIMIT`, `JOINT_ACCELERATION_LIMIT`, `JOINT_JERK_LIMIT`, `MAX_DURATION_EXCEEDED`, `IK_NOT_CONVERGED`, `TARGET_UNREACHABLE`. Values equal the member names.

### `QuinticBoundaryConfig(q_start, q_target, duration_s, ...)`
Frozen boundary record: `q_start`, `q_target`, `duration_s`, `terminal_velocity_rad_s=(0.0,)*6`, `joint_position_limits=UR5_JOINT_LIMITS`, `joint_velocity_limits=UR5_JOINT_VELOCITY_LIMITS`, `joint_acceleration_limits=UR5_JOINT_ACCELERATION_LIMITS`, `max_jerk_rad_s3=200.0`, `auto_scale_duration=True`, `max_duration_s=5.0`. Raises `ValueError` for wrong length, non-finite values, `duration_s <= 0`, `max_duration_s < duration_s`, malformed limits, or start/target outside the position limits. `to_dict()` included.

### `TrajectorySample`
Frozen record: `time_s`, `phase`, `joint_positions`, `joint_velocities`, `joint_accelerations`, `joint_jerks` (6-tuples), `end_effector_position_m`, `end_effector_rotation_so3` (3x3). `to_dict()` included.

### `QuinticTrajectory`
Frozen solved segment: `config`, `coefficients` (6x6), `duration_s`, `requested_duration_s`, `duration_scaled`, `terminal_velocity_rad_s`, `peak_position_rad`, `peak_velocity_rad_s`, `peak_acceleration_rad_s2`, `peak_jerk_rad_s3`, optional `target_position_base_m`, `target_rotation_so3`, `terminal_twist`, `terminal_twist_residual`, `jacobian_damping_used`, `ik_iterations`, `ik_position_error_m`, `ik_orientation_error_rad`, `reachability_reason`.

```python
trajectory.position_at(time_s) -> tuple[float, ...]
trajectory.velocity_at(time_s) -> tuple[float, ...]
trajectory.acceleration_at(time_s) -> tuple[float, ...]
trajectory.jerk_at(time_s) -> tuple[float, ...]
trajectory.sample(samples=None) -> tuple[TrajectorySample, ...]
trajectory.to_dict() -> dict[str, object]
```

Raises `ValueError` when `time_s` is non-finite or outside `[0, duration_s]` (a `1e-12 s` tolerance is applied at the boundaries).

### `QuinticPlanner`
Frozen configuration: `envelope=DEFAULT_WORKSPACE`, `ik_config=<1e-4 m / 1e-4 rad terminal solve>`, `ik_seed=None`, position/velocity/acceleration limits, `max_jerk_rad_s3=200.0`, `max_duration_s=5.0`, `default_duration_s=1.0`, `auto_scale_duration=True`, `jacobian_damping=0.0`, `singular_value_threshold=1e-6`, `sample_count=51`, `default_target_rotation_so3=DEFAULT_TARGET_ROTATION_SO3`, `verify_workspace_gate=True`, `verify_workspace_ik=False` (the D17 geometric gate plus one authoritative D16 solve; set it to `True` to add the D17 IK stage).

```python
planner.plan(q_start, target, *, duration_s=None, belt_velocity_mps=None,
             target_rotation_so3=None, auto_scale_duration=None) -> QuinticTrajectory
```

- `target`: a D18 `MovingTargetState` (world pose, grasp rotation, belt speed) or a 3-element world position.
- `belt_velocity_mps`: required for a bare position; ignored/overridable for a D18 state; must sit inside `[0.1, 0.5]`.
- Runs the D17 gate, the D16 refinement, the Jacobian mapping and the bound solve; raises `ValueError` for malformed input and `QuinticPlanInfeasibleError` for a valid but impossible request.

### `QuinticInfeasibilityReport`
Frozen record: `reason`, `joint_name`, `joint_index`, `requested_duration_s`, `minimum_feasible_duration_s`, `max_duration_s`, `peak_value`, `limit_value`, `detail`; `to_dict()` included.

### `QuinticPlanInfeasibleError`
Exception (subclasses `ValueError`) with a `report: QuinticInfeasibilityReport` attribute and `to_dict()`.

## Functions

### `solve_quintic_trajectory(config) -> QuinticTrajectory`
Solves the six quintic polynomials for `config`, applies exact bound validation and auto-scaling, and raises `QuinticPlanInfeasibleError` when no duration up to `config.max_duration_s` is feasible. Pure polynomial work: no IK, no D17 gate.

### `jacobian_pseudoinverse(joint_positions, *, damping=0.0, singular_value_threshold=1e-6) -> numpy.ndarray`
Returns the 6x6 damped/Moore-Penrose pseudoinverse of the D16 geometric Jacobian. With `damping=0.0` and a well-conditioned Jacobian it is the Moore-Penrose inverse; otherwise the damped form is returned.

### `map_terminal_velocity(joint_positions, end_effector_twist, *, damping=0.0, singular_value_threshold=1e-6) -> tuple[tuple[float, ...], float]`
Returns `(qdot_terminal, damping_used)` for the 6-vector `end_effector_twist`. The roadmap twist is `[v_b, 0, 0, 0, 0, 0]`.

### `plan_quintic_interception(q_start, target, *, duration_s=None, belt_velocity_mps=None, target_rotation_so3=None, planner=None) -> QuinticTrajectory`
Module-level form of `QuinticPlanner().plan(...)`.

### `sample_trajectory(trajectory, samples=None) -> tuple[TrajectorySample, ...]`
Evenly spaced samples including both endpoints; each carries the joint state, derivatives and the `forward_kinematics` Cartesian pose in `{R1}`. `samples` defaults to `DEFAULT_SAMPLE_COUNT`.

### `export_trajectory_for_viewer(trajectory, *, samples=None) -> dict[str, object]`
JSON-safe payload for Reza's D19 viewer:

```text
schema_version, joint_names, duration_s, requested_duration_s, duration_scaled,
sample_count, boundary{q_start, q_target, terminal_velocity_rad_s,
joint_velocity_limits, joint_acceleration_limits, max_jerk_rad_s3, max_duration_s},
peaks{position_rad, velocity_rad_s, acceleration_rad_s2, jerk_rad_s3},
terminal_twist, terminal_twist_residual, jacobian_damping_used,
target{position_base_m, rotation_so3} | null, ik{iterations, position_error_m,
orientation_error_rad} | null, samples[TrajectorySample.to_dict()]
```

## Guarantees and non-goals

- **Guaranteed**: exact boundary conditions; analytic derivatives; exact extrema-based bound enforcement; deterministic, JSON-safe payloads; no PyBullet client, database, network, or file I/O; D19 synthesis-kernel p95 latency `< 1.0 ms` and full D16 + D17 + D19 plan p95 `< 10 ms` (measured `0.29 / 0.53 ms` and `1.72 / 5.29 ms` p50/p95 in the D19 verification run).
- **Not in D19**: the D20 PyBullet dynamic interception trial, `mAP@0.5` evaluation, collision-aware replanning, D24 urgency scheduling, and D35 secondary-arm planning.

## Minimal usage

```python
from simulation.moving_frame import MovingFramePredictor
from simulation.quintic_planner import plan_quintic_interception, export_trajectory_for_viewer
from simulation.ik_dls import geometric_jacobian, DEFAULT_IK_SEED
import numpy as np

predictor = MovingFramePredictor(initial_position_m=(-0.70, 0.0, 0.15), nominal_velocity_mps=0.25)
target = predictor.predict(0.4)                       # D18 predicted interception state

trajectory = plan_quintic_interception(DEFAULT_IK_SEED, target, duration_s=0.8)
assert trajectory.duration_s >= 0.8
j_twist = geometric_jacobian(trajectory.config.q_target) @ np.asarray(trajectory.terminal_velocity_rad_s)
assert np.linalg.norm(j_twist[:3] - (target.belt_velocity_mps, 0.0, 0.0)) < 1e-4
payload = export_trajectory_for_viewer(trajectory, samples=51)
```

