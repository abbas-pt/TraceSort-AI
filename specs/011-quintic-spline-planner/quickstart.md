# Quickstart: Task D19 — Quintic Spline Planner (Jacobian-Mapped Joint-Space Trajectory Generation)

## Prerequisites

- Repository root: `C:\Users\hp\Desktop\TraceSortAI`
- Interpreter: `D:\TraceSort-Data\.venv\Scripts\python.exe` (Python 3.10, NumPy 2.2.6)
- No GPU, database, network, or PyBullet client is required by the module itself.
- The terminal IK reuses D16 (`simulation/ik_dls.py`), the envelope gate reuses D17 (`simulation/workspace.py`), and the interception target reuses D18 (`simulation/moving_frame.py`).

## Validate the contract

1. Run the D19 suite:

   ```powershell
   D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q tests\test_d19_quintic_planner.py
   ```

2. Run the full regression suite:

   ```powershell
   D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q
   ```

   Expected: 192 existing D01–D18 tests plus the 22 new D19 tests pass with zero failures (214 total).

3. Inspect the audit report: `simulation/reports/d19_quintic_planner_audit.md`. Exact signatures live in
   [contracts/quintic_planner_api.md](./contracts/quintic_planner_api.md).

## Boundary conditions at rest

```python
from simulation.quintic_planner import QuinticBoundaryConfig, solve_quintic_trajectory

config = QuinticBoundaryConfig(
    q_start=(0.0, -1.35, 1.55, -1.57, -1.57, 0.0),
    q_target=(0.4, -1.00, 1.20, -1.40, -1.40, 0.30),
    duration_s=1.0,
)
trajectory = solve_quintic_trajectory(config)
print(trajectory.position_at(0.0)[0], trajectory.velocity_at(0.0)[0], trajectory.acceleration_at(0.0)[0])
print(trajectory.position_at(1.0)[0], trajectory.acceleration_at(1.0)[0])
```

Expected: `0.0`, `0.0`, `0.0`, then `0.4` and `0.0` to machine precision.

## Jacobian-mapped terminal velocity

```python
from simulation.ik_dls import DEFAULT_IK_SEED, geometric_jacobian
from simulation.moving_frame import MovingFramePredictor
from simulation.quintic_planner import plan_quintic_interception
import numpy as np

predictor = MovingFramePredictor(initial_position_m=(-0.70, 0.0, 0.15), nominal_velocity_mps=0.25)
target = predictor.predict(0.4)
trajectory = plan_quintic_interception(DEFAULT_IK_SEED, target, duration_s=0.8)
twist = geometric_jacobian(trajectory.config.q_target) @ np.asarray(trajectory.terminal_velocity_rad_s)
print(target.belt_velocity_mps, np.round(twist, 6).tolist())
print(trajectory.duration_s, trajectory.duration_scaled, trajectory.reachability_reason.value)
```

Expected: the first three twist entries match `(0.25, 0.0, 0.0)` within `1e-4 m/s`, the last three are zero within `1e-4 rad/s`, and `reachability_reason` is `REACHABLE`.

## Duration auto-scaling and structured rejection

```python
from simulation.quintic_planner import (
    QuinticBoundaryConfig, QuinticPlanInfeasibleError, solve_quintic_trajectory,
)

q_start = (0.0, -1.35, 1.55, -1.57, -1.57, 0.0)
q_target = (0.8, -0.90, 1.10, -1.30, -1.30, 0.60)

scaled = solve_quintic_trajectory(QuinticBoundaryConfig(q_start=q_start, q_target=q_target, duration_s=0.05))
print(scaled.requested_duration_s, scaled.duration_s, scaled.duration_scaled)

try:
    solve_quintic_trajectory(
        QuinticBoundaryConfig(q_start=q_start, q_target=q_target, duration_s=0.02, auto_scale_duration=False)
    )
except QuinticPlanInfeasibleError as error:
    print(error.report.reason.value, error.report.joint_name, error.report.minimum_feasible_duration_s)
```

Expected: the first plan stretches to the minimum feasible duration and reports `duration_scaled = True`; the second raises with a reason such as `JOINT_VELOCITY_LIMIT` (or `JOINT_JERK_LIMIT`) and a minimum feasible duration longer than `0.02 s`.

## Viewer export for Reza

```python
import json
from simulation.quintic_planner import export_trajectory_for_viewer

payload = export_trajectory_for_viewer(trajectory, samples=51)
encoded = json.dumps(payload)
print(payload["schema_version"], payload["sample_count"], len(encoded))
print(sorted(payload["samples"][0]))
```

Expected: `d19.1`, `51`, and a sample record containing `time_s`, `phase`, the six joint derivative vectors and the Cartesian end-effector pose.

## Validation scenarios and expected outcomes

| Scenario | Input | Expected |
|---|---|---|
| Rest boundaries | `q_start`, `q_target`, `t* = 1.0` | `q(0) = q_start`, `qdot(0) = qddot(0) = 0` |
| Terminal arrival | same | `q(t*) = q_target`, `qddot(t*) = 0` |
| Terminal twist | `v_b = 0.25`, pick pose | `J qdot(t*) = (0.25, 0, 0, 0, 0, 0)` within `1e-4` |
| Low/high speed | `v_b = 0.10 / 0.40 / 0.50` | each twist matched within `1e-4` |
| Constant segment | `q_start == q_target`, zero terminal velocity | zero coefficients, no motion |
| Derivative check | central differences at interior times | velocity `1e-4`, acceleration/jerk `1e-3` relative |
| Short horizon | `t* = 0.02 s`, auto-scaling off | `QuinticPlanInfeasibleError` with report |
| Short horizon, scaling on | `t* = 0.05 s` | stretched duration, all bounds satisfied |
| Unreachable target | `y = 0.50 m` world | `QuinticPlanInfeasibleError` (`TARGET_UNREACHABLE`) |
| Out-of-contract belt speed | `v_b = 0.60` | `ValueError` |
| Bad duration | `t* = 0.0` | `ValueError` |
| Viewer export | `samples = 51` | JSON round-trip, 51 samples, joint names in URDF order |
| Synthesis latency | 40 warmed `solve_quintic_trajectory` calls | p50 `0.29 ms`, p95 `0.53 ms` (`< 1.0 ms`) |
| Chain latency | 8 warmed `plan_quintic_interception` calls | p50 `1.72 ms`, p95 `5.29 ms` (`< 10 ms`; D16 IK separately budgeted) |

## Artifacts

- Specification: [spec.md](./spec.md)
- Plan: [plan.md](./plan.md)
- Research decisions: [research.md](./research.md)
- Data model: [data-model.md](./data-model.md)
- Public contract: [contracts/quintic_planner_api.md](./contracts/quintic_planner_api.md)
- Task breakdown: [tasks.md](./tasks.md)
- Audit report: `simulation/reports/d19_quintic_planner_audit.md`
