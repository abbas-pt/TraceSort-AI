# Quickstart: Task D18 — Moving-Frame Kinematics (Dynamic Target Tracking `X_B(t)`)

## Prerequisites

- Repository root: `C:\Users\hp\Desktop\TraceSortAI`
- Interpreter: `D:\TraceSort-Data\.venv\Scripts\python.exe` (Python 3.10, NumPy 2.2.6)
- No GPU, database, network, or PyBullet client is required by the module itself.
- The window search reuses the D17 envelope from `simulation/workspace.py`; `verify_ik=True` reuses the D16 DLS solver.

## Validate the contract

1. Run the D18 suite:

   ```powershell
   D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q tests\test_d18_moving_frame.py
   ```

2. Run the full regression suite:

   ```powershell
   D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q
   ```

   Expected: 162 existing D01–D17 tests plus the new D18 tests pass with zero failures.

3. Inspect the audit report: `simulation/reports/d18_moving_frame_audit.md`. Exact signatures live in
   [contracts/moving_frame_api.md](./contracts/moving_frame_api.md).

## Exact prediction at the three contract speeds

```python
from simulation.moving_frame import MovingFramePredictor, predict_target_pose

for speed in (0.10, 0.25, 0.40, 0.50):
    predictor = MovingFramePredictor(initial_position_m=(-0.70, 0.0, 0.15), nominal_velocity_mps=speed)
    state = predict_target_pose(predictor, 0.4, latency_s=0.01)
    print(speed, round(state.position_m[0], 12), state.end_effector_twist)
```

Expected: `X = -0.70 + speed * 0.41` exactly (`1e-12`) and `twist = (speed, 0, 0, 0, 0, 0)`.

## Belt-velocity jitter vs. nominal integration

```python
from simulation.moving_frame import MovingFramePredictor, evaluate_jitter_tracking_error

jittered = MovingFramePredictor(
    initial_position_m=(-0.70, 0.0, 0.15),
    nominal_velocity_mps=0.25,
    jitter_amplitude_m_s=0.005,      # ±2% of nominal
    jitter_frequency_hz=0.25,
)
report = evaluate_jitter_tracking_error(jittered.profile(), horizon_s=1.0)
print(report.nominal_max_error_m, report.compensated_max_error_m,
      report.max_relative_velocity_error, report.within_tolerance)
```

Expected: `nominal_max_error_m ≈ 3.2 mm`, `compensated_max_error_m < 1e-3 mm`,
`max_relative_velocity_error = 0.02`, `within_tolerance = True`.

## Reachable interception window

```python
from simulation.moving_frame import MovingFramePredictor, find_reachable_interception_window

predictor = MovingFramePredictor(initial_position_m=(-0.70, 0.0, 0.15), nominal_velocity_mps=0.25)
window = find_reachable_interception_window(predictor, t_max_s=6.5)
print(window.reason_code.value, round(window.start_time_s, 4), round(window.end_time_s, 4),
      round(window.intercept_time_s, 4), window.window_count, window.exit_boundary.value)
```

Expected: `INTERCEPTABLE 1.6590 6.4000 4.0295 1 DISCHARGE` — the target enters
`R = 0.85 m` at `x = -0.2852 m` and leaves at the `x = 0.90 m` discharge boundary.

## Latency compensation

```python
from simulation.moving_frame import MovingFramePredictor, predict_target_pose

predictor = MovingFramePredictor(initial_position_m=(-0.70, 0.0, 0.15), nominal_velocity_mps=0.25)
uncompensated = predict_target_pose(predictor, 0.20)
compensated = predict_target_pose(predictor, 0.20, latency_s=0.05)
print(uncompensated.position_m[0], compensated.position_m[0], compensated.time_s)
```

Expected: `-0.6500`, `-0.6375`, `0.25` (a `12.5 mm` advance for the `50 ms` budget).

## Validation scenarios and expected outcomes

| Scenario | Input | Expected |
|---|---|---|
| Nominal speed | `v_b = 0.25`, `Δt = 0.4` | `X = X_0 + 0.10` |
| Low speed | `v_b = 0.10`, `Δt = 0.4` | `X = X_0 + 0.04` |
| High speed | `v_b = 0.40/0.50`, `Δt = 0.4` | `X = X_0 + 0.16/0.20` |
| Latency | `predict(0.2, latency_s=0.05)` | `X_B(0.25)` |
| Sinusoidal ±2% | `a = 0.02`, `f = 0.25 Hz`, `T = 1 s` | nominal error `≈ 3.2 mm`, compensated `< 1e-6 m` |
| Sampled profile | 3-knot ramp `0.25 → 0.30 → 0.20` | displacement `0.105 m` exactly |
| Envelope entry | `x_0 = -0.70`, `y = 0`, `z = 0.15`, `v = 0.25` | window start `≈ 1.659 s` |
| Discharge clamp | same, `t_max = 6.5 s` | window end `≈ 6.4 s`, boundary `DISCHARGE` |
| Off-belt lane | `y = 0.50 m` | `OUTSIDE_WORKSPACE_ENVELOPE` |
| Too early request | `t_max = 0.5 s` | `OUTSIDE_TIME_WINDOW` |
| Already discharged | `x_0 = 0.95 m` | `BELT_EXIT_BOUNDARY` |
| Out-of-contract speed | `v_b = 0.60` | `ValueError` |
| Unsorted samples | `t = 0.2, 0.1` | `ValueError` |

## Artifacts

- Specification: [spec.md](./spec.md)
- Plan: [plan.md](./plan.md)
- Research decisions: [research.md](./research.md)
- Data model: [data-model.md](./data-model.md)
- Public contract: [contracts/moving_frame_api.md](./contracts/moving_frame_api.md)
- Task breakdown: [tasks.md](./tasks.md)
- Audit report: `simulation/reports/d18_moving_frame_audit.md`
