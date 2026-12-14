# Quickstart: Task D16 — UR5 Numerical DLS IK Solver

## Prerequisites

- Repository root: `C:\Users\hp\Desktop\TraceSortAI`
- Interpreter: `D:\TraceSort-Data\.venv\Scripts\python.exe` (Python 3.10, NumPy 2.2.6)
- No GPU, no database, and no network access required.
- PyBullet is used only by the FK cross-check tests; the solver itself is pure NumPy.

## Validate the public contract (Reza handoff)

1. Run the D16 test suite:

   ```powershell
   D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q tests\test_d16_dls_ik.py
   ```

   Expected: all D16 tests pass, including FK-vs-URDF, 6-DoF round-trip, joint limits/singularities, latency, and API-contract cases.

2. Run the full regression suite:

   ```powershell
   D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q
   ```

   Expected: every D01–D15 test plus every D16 test passes with zero failures.

3. Inspect the audit report:

   `simulation/reports/d16_dls_ik_audit.md` records the measured mean/p95 latency, accuracy results, kinematic constants, and the handoff surface. See [contracts/dls_ik_api.md](./contracts/dls_ik_api.md) for the exact signatures.

## Reproduce a single round-trip solve

```python
from simulation.ik_dls import forward_kinematics, solve_dls_ik

q_goal = (0.3, -1.2, 1.4, -1.6, -1.5, 0.2)
position, rotation = forward_kinematics(q_goal)
solution = solve_dls_ik(position, rotation)
print(solution.success, solution.position_error_m, solution.orientation_error_rad)
```

Expected: `True` with position error below `1e-3 m` and orientation error below `1e-2 rad`.

## Measure latency yourself

```python
import time
from simulation.ik_dls import forward_kinematics, solve_dls_ik

target = forward_kinematics((0.0, -1.35, 1.55, -1.57, -1.57, 0.0))
latencies = []
for _ in range(200):
    start = time.perf_counter()
    solve_dls_ik(*target, q_init=(0.0, -1.35, 1.55, -1.57, -1.57, 0.0))
    latencies.append((time.perf_counter() - start) * 1e3)
latencies.sort()
print(f"mean={sum(latencies)/len(latencies):.3f} ms p95={latencies[int(0.95*len(latencies))-1]:.3f} ms")
```

Expected: mean and p95 both `<= 1.0 ms` after a warm-up iteration.

## Validation scenarios and expected outcomes

| Scenario | Input | Expected |
|---|---|---|
| Warm-started reachable pose | `q_goal` FK pose, `q_init = q_goal + 0.1` | `success=True`, position `< 1 mm`, orientation `< 1e-2 rad` |
| Cold-started reachable pose | `q_goal` FK pose, no `q_init` | `success=True` or clean best-effort; never raises |
| URDF FK consistency | Random joint vectors loaded in PyBullet | position `< 1 mm`, orientation `< 1e-3 rad` vs `tool0` |
| Wrist singularity | `q5 ≈ 0` seed, nearby reachable target | finite joints, bounded step, inside limits |
| Unreachable target | position far outside workspace | `success=False`, finite joints, residual reported |
| Invalid rotation | non-orthonormal 3×3 | `ValueError` |
| Latency | 200 single queries | mean and p95 `<= 1.0 ms` |

## Artifacts

- Specification: [spec.md](./spec.md)
- Plan: [plan.md](./plan.md)
- Research decisions: [research.md](./research.md)
- Data model: [data-model.md](./data-model.md)
- Public contract: [contracts/dls_ik_api.md](./contracts/dls_ik_api.md)
- Task breakdown: [tasks.md](./tasks.md)
