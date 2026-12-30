# Quickstart: Task D17 — Workspace Envelope (`R = 0.85 m` Reachability Filter)

## Prerequisites

- Repository root: `C:\Users\hp\Desktop\TraceSortAI`
- Interpreter: `D:\TraceSort-Data\.venv\Scripts\python.exe` (Python 3.10, NumPy 2.2.6)
- No GPU, no database, no network, and no PyBullet client are required by the module itself.
- PyBullet is used only by the FK/URDF cross-check tests.
- The IK gate runs the D16 DLS solver from `REACHABILITY_IK_SEED = (0.6, -1.35, 1.5, -1.55, -1.45, 0.2)`; pass `q_init=...` to override.

## Validate the public contract (Reza handoff)

1. Run the D17 test suite:

   ```powershell
   D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q tests\test_d17_workspace.py
   ```

   Expected: all D17 tests pass — radial boundary, bin/pick-region reachability, `Bin 0` and far-corner rejection, obstacle/belt-plane clearance, joint-limit/IK consistency, determinism, and latency budgets.

2. Run the full regression suite:

   ```powershell
   D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q
   ```

   Expected: every D01–D16 test (153) plus every D17 test passes with zero failures.

3. Inspect the audit report:

   `simulation/reports/d17_workspace_audit.md` records the measured radii, reason-code table, IK verification results, and latency evidence. See [contracts/workspace_reachability_api.md](./contracts/workspace_reachability_api.md) for exact signatures.

## Single-target query

```python
from simulation.workspace import is_target_reachable, sorting_bin_center_world

for bin_number in (1, 2, 3, 4):
    target = sorting_bin_center_world(bin_number)
    result = is_target_reachable(target)
    print(bin_number, target, result.reachable, result.reason_code.value,
          round(result.radial_distance_m, 4), result.ik_verified)
```

Expected: `True REACHABLE 0.3785/0.5162/0.6549/0.7430 True` (Bin 4 is the maximum at `0.743 m`).

## Fast geometric rejection (no IK)

```python
from simulation.workspace import is_target_reachable

for target in ((1.40, -0.37, 0.30), (1.04, 0.0, 0.03), (-0.90, 0.25, 0.15)):
    result = is_target_reachable(target, verify_ik=False)
    print(target, result.reachable, result.reason_code.value, round(result.envelope_margin_m, 4))
```

Expected:

| Target | `reachable` | `reason_code` |
|---|---|---|
| `(1.40, -0.37, 0.30)` (`r = 0.92 m`) | `False` | `OUTSIDE_ENVELOPE_RADIUS` |
| `(1.04, 0.0, 0.03)` (`Bin 0`) | `False` | `RESIDUE_DISCHARGE_KEEPOUT` |
| `(-0.90, 0.25, 0.15)` (far belt corner) | `False` | `OUTSIDE_ENVELOPE_RADIUS` |

## Batch filtering

```python
from simulation.workspace import (
    TargetCandidate,
    belt_pick_zone_targets,
    filter_reachable_targets,
    sorting_bin_centers_world,
)

batch = [TargetCandidate(position) for position in sorting_bin_centers_world()]
batch += list(belt_pick_zone_targets())
batch.append(TargetCandidate((1.04, 0.0, 0.30), label="bin0-hover"))

results = filter_reachable_targets(batch, include_rejected=True)
print(len(results), sum(r.reachable for r in results), results[-1].reason_code.value)
```

Expected: `14 13 RESIDUE_DISCHARGE_KEEPOUT` — four bins plus nine pick-region samples accepted, the `Bin 0` hover rejected.

## Measure latency yourself

```python
import time
from simulation.workspace import belt_pick_zone_targets, is_target_reachable, sorting_bin_centers_world

full = [r for r in sorting_bin_centers_world()] + [c.position_m for c in belt_pick_zone_targets()]
for target in full[:3]:
    is_target_reachable(target)          # warm-up

latencies = []
for target in full:
    start = time.perf_counter()
    is_target_reachable(target)
    latencies.append((time.perf_counter() - start) * 1e3)
latencies.sort()
print(f"full IK mean={sum(latencies)/len(latencies):.3f} ms p95={latencies[int(0.95*len(latencies))-1]:.3f} ms")

geometric = [is_target_reachable(target, verify_ik=False) for target in full]
```

Expected: full IK verification per-target clean-slice minima `< 2 ms`; geometric pre-filter mean/p95/p99 `< 1 ms` (typically ~`0.03 ms`).

## Validation scenarios and expected outcomes

| Scenario | Input | Expected |
|---|---|---|
| Exact boundary | `r = 0.85 m` probe point | accepted by the radial stage (`envelope_margin_m ≈ 0`) |
| Just outside | `r = 0.8501 m` | `OUTSIDE_ENVELOPE_RADIUS`, `ik_verified=False` |
| Base column | `r = 0.05 m` | `INSIDE_BASE_DEAD_ZONE` |
| Bin centres | `(0.56, -0.74)` … `(0.84, -1.02)` at `z = 0.30` | `REACHABLE`, `ik_verified=True` |
| Belt solid | `(0.0, 0.0, 0.05)` | `CONVEYOR_COLLISION` |
| Belt clearance | `(0.0, 0.0, 0.11)` | `BELOW_BELT_PLANE` |
| Bin wall | `(0.56, -0.74 + 0.11, 0.20)` | `BIN_WALL_COLLISION` |
| Gantry head | `(-0.40, 0.10, 0.60)` | `GANTRY_COLLISION` |
| `Bin 0` | `(1.04, 0.0, 0.03)` and `(1.04, 0.0, 0.30)` | `RESIDUE_DISCHARGE_KEEPOUT` |
| Far belt corner | `(-0.90, ±0.25, 0.15)` | `OUTSIDE_ENVELOPE_RADIUS` |
| Envelope-valid but IK-infeasible | `(1.05, -0.37, 0.95)` | `IK_NOT_CONVERGED` |
| Invalid input | NaN position / non-orthonormal rotation | `ValueError` |

## Artifacts

- Specification: [spec.md](./spec.md)
- Plan: [plan.md](./plan.md)
- Research decisions: [research.md](./research.md)
- Data model: [data-model.md](./data-model.md)
- Public contract: [contracts/workspace_reachability_api.md](./contracts/workspace_reachability_api.md)
- Task breakdown: [tasks.md](./tasks.md)
- Audit report: `simulation/reports/d17_workspace_audit.md`
