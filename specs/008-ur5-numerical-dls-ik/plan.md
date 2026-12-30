# Implementation Plan: Task D16 — UR5 Numerical DLS IK Solver

**Branch**: `008-ur5-numerical-dls-ik` | **Date**: 2026-12-14 | **Spec**: [spec.md](./spec.md)

## Summary

Add a self-contained numerical inverse-kinematics module (`simulation/ik_dls.py`) for the single primary UR5 picking arm. It exposes forward kinematics, a geometric 6×6 Jacobian, and a damped least-squares solver supporting full 6-DoF `(position_m, R_EE ∈ SO(3))` targets in the UR5 base frame, configurable/adaptive damping, joint-limit clamping, warm starts, and a stable public result contract for Reza's D16 pytest suite. No PyBullet client is required to solve IK; PyBullet is used only in tests to validate FK against the loaded URDF.

## Technical Context

- **Language/runtime**: Python 3.10.1 at `D:\TraceSort-Data\.venv\Scripts\python.exe`.
- **Libraries**: NumPy 2.2.6 (public pose arrays/validation), PyBullet 2020.1 (test-side URDF FK oracle), pytest (`pythonpath = .` via `pytest.ini`). The DLS hot loop is scalar Python; no SciPy, numba, or new dependency.
- **New module**: `simulation/ik_dls.py`.
- **New tests**: `tests/test_d16_dls_ik.py`.
- **Kinematic constants**: `d1 = 0.089`, `a2 = 0.425`, `a3 = 0.392`, `d4 = 0.109`, `d5 = 0.095`, `d6 = 0.082` m (roadmap), URDF joint limits.
- **End effector**: URDF `tool0` (same link used by `sim_arm.UR5Arm`).
- **Performance target**: `<= 1.0 ms` mean and p95 per query.
- **Storage**: no new files outside the repo; benchmark/test artifacts (if any) stay under `D:\TraceSort-Data\runs\d16_ik\`.
- **Unknowns**: none. All design decisions resolved in [research.md](./research.md).

## Constitution Check

| Principle | Status | Evidence |
|---|---|---|
| I. Zero-budget execution | PASS | Pure local Python/NumPy; no paid services or cloud runs. |
| II. PyBullet owns physics | PASS | Solver is kinematics only; no physics simulation or collision response introduced. |
| III. Two-arm scope only | PASS | Only the single primary UR5 chain is modeled; no second picking arm or third arm. |
| IV. Heavy data on HDD | PASS | No new large assets; no datasets/checkpoints/venv changes. |
| V. Pytest for every code task | PASS | `tests/test_d16_dls_ik.py` covers FK, IK round-trip, limits/singularities, latency, and API contract. |
| Single SQLite / no new DB | PASS | No database access or schema changes. |
| D11–D50 routing + weekly summary | PASS | D16 uses Track A Spec-Kit lifecycle; weekly summary remains a D20 (week-end) obligation. |
| No D17–D20 scope creep | PASS | Workspace envelope, moving-frame kinematics, spline planner, and interception are explicitly excluded. |

**Post-design re-check**: PASS. The design adds one module, one test file, one audit report, and Spec-Kit artifacts only.

## Project Structure

```text
specs/008-ur5-numerical-dls-ik/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/dls_ik_api.md
├── checklists/requirements.md
└── tasks.md

simulation/
├── ik_dls.py                 # NEW: FK, Jacobian, DLS IK, public contract
└── reports/d16_dls_ik_audit.md  # NEW: benchmark + handoff audit

tests/
└── test_d16_dls_ik.py        # NEW: D16 pytest suite
```

Existing D01–D15 modules (`world.py`, `integration.py`, `sim_arm.py`, `run.py`, etc.) are not modified.

## Phase 0 — Research (complete)

See [research.md](./research.md). Key decisions: URDF-consistent homogeneous chain with roadmap-rounded parameters, geometric Jacobian, damped pseudoinverse via `np.linalg.solve`, adaptive λ bounded by configurable min/max, SO(3) log-map orientation error, per-iteration step cap, warm-start default seed, and a latency-first implementation that avoids per-iteration SVD/allocation-heavy paths.

## Phase 1 — Design & Contracts (complete)

- Entities and validation: [data-model.md](./data-model.md)
- Public handoff contract: [contracts/dls_ik_api.md](./contracts/dls_ik_api.md)
- Runnable validation: [quickstart.md](./quickstart.md)

## Latency Strategy

1. Unroll the six-joint FK and Jacobian in scalar Python; avoid NumPy/BLAS inside the loop.
2. Transform the target rotation into the wrist frame once per query instead of multiplying by the static tool rotation every iteration.
3. Solve the 6×6 damped normal system with an unrolled Cholesky decomposition and forward/back substitution.
4. Validate inputs with scalar checks (not `np.allclose`/`np.linalg.det`, which cost 90–210 µs).
5. Stop as soon as both tolerances are met; cap iterations (default 60) and return the best configuration.
6. Return immediately for targets beyond the coarse maximum reach (not the D17 operational envelope).
7. Adaptive damping prevents step explosion near singularities without extra decomposition cost.
8. Benchmark mean and p95 in the pytest suite and document measured values in the audit report.

## Risks & Mitigations

- **Roadmap-rounded parameters vs URDF**: expected sub-millimetre FK offset; assert FK-vs-PyBullet within `1 mm` and document the delta.
- **Cold-start convergence**: default seed is elbow-up and limit-safe; solver returns best-effort `success=False` rather than throwing for unreachable targets.
- **Machine-dependent latency**: benchmark warms up, measures repeated single queries, and asserts `<= 1 ms` for mean/p95; the audit records the actual machine and values.
- **Type/Pylance cleanliness**: use explicit `np.ndarray` annotations, `from __future__ import annotations`, and typed dataclasses.

## Complexity Tracking

No constitution violations. No additional projects, services, databases, or dependencies.
