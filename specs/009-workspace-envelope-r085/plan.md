# Implementation Plan: Task D17 — Workspace Envelope (`R = 0.85 m` Reachability Filter)

**Branch**: `009-workspace-envelope-r085` | **Date**: 2026-12-15 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `/specs/009-workspace-envelope-r085/spec.md`

## Summary

Add a standalone workspace-envelope module (`simulation/workspace.py`) that classifies candidate target poses for the single primary UR5 picking arm in three stacked stages: the operational radial envelope `R = 0.85 m` (plus a `0.12 m` inner base-column dead zone), deterministic workcell keep-out volumes (floor, conveyor belt solid and `2 cm` belt-top grasp clearance, camera-gantry frame, sorting-bin walls/floors, residue discharge keep-out), and URDF joint-limit plus DLS IK feasibility reusing `simulation/ik_dls.solve_dls_ik`. Every rejection carries an enumerated reason code, and the public API (`is_target_reachable`, `filter_reachable_targets`, `ReachabilityResult`) is the D17 handoff for Reza's unreachable-target rejection pipeline. The module never creates a PyBullet client, a database, or files.

## Technical Context

- **Language/runtime**: Python 3.10.1 at `D:\TraceSort-Data\.venv\Scripts\python.exe`.
- **Libraries**: NumPy 2.2.6 for SO(3) validation only; `simulation.ik_dls` (D16) for FK/DLS IK; PyBullet 2020.1 only in tests as the URDF oracle; pytest (`pythonpath = .`).
- **New module**: `simulation/workspace.py`.
- **New tests**: `tests/test_d17_workspace.py`.
- **Operational envelope**: `R = 0.85 m` horizontal, measured from the UR5 base column at world `(0.48, -0.37)`, base origin `(0.48, -0.37, 0.10)`. Raw link-length sum `d1 + a2 + a3 + hypot(d4, d5) + d6 ≈ 1.135 m` is documented as *not* the filter bound.
- **Inner dead zone**: `0.12 m` radius around the base column (wrist self-collision guard).
- **Belt geometry**: conveyor URDF solid `1.8 × 0.5 × 0.1 m` centred at the origin, top face `z = 0.10 m`; grasp clearance `0.02 m` ⇒ minimum target height `0.12 m`.
- **Workcell constants mirrored from `world.py`/`config.py`**: bin centres `(0.56, -0.74)`, `(0.84, -0.74)`, `(0.56, -1.02)`, `(0.84, -1.02)`; residue bin centre `(1.04, 0.0)`; bin `0.25 × 0.22 m` footprint, `0.015 m` walls, `0.18 m` wall height; transfer height `0.30 m`.
- **Performance targets**: `< 1 ms` p95 geometric/obstacle pre-filter; `< 2 ms` p95 with full DLS IK verification.
- **Storage**: no new storage; the audit report lives in `simulation/reports/`.
- **Unknowns**: none. All design decisions resolved in [research.md](./research.md).

## Constitution Check

| Principle | Status | Evidence |
|---|---|---|
| I. Zero-budget execution | PASS | Pure local Python/NumPy; no paid services or cloud runs. |
| II. PyBullet owns physics | PASS | The filter is analytic geometry + kinematics; it never steps or simulates physics. |
| III. Two-arm scope only | PASS | Only the single primary UR5 arm's workspace is modelled; no second picking arm. |
| IV. Heavy data on HDD | PASS | No new assets, datasets, checkpoints, or venv changes. |
| V. Pytest for every code task | PASS | `tests/test_d17_workspace.py` covers boundary, obstacles, IK consistency, determinism, and latency. |
| Single SQLite / no new DB | PASS | No database access or schema changes. |
| D11–D50 routing + weekly summary | PASS | D17 is Track A (Spec-Kit lifecycle); the weekly summary remains a D20 obligation. |
| No D18–D20 scope creep | PASS | Moving-frame kinematics, quintic planning, and dynamic interception are explicitly excluded. |

**Post-design re-check**: PASS. The design adds one module, one test file, one audit report, and Spec-Kit artifacts only.

## Project Structure

```text
specs/009-workspace-envelope-r085/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/workspace_reachability_api.md
├── checklists/requirements.md
└── tasks.md

simulation/
├── workspace.py                    # NEW: R = 0.85 m envelope, obstacles, IK gate, handoff API
└── reports/d17_workspace_audit.md   # NEW: verification + handoff audit

tests/
└── test_d17_workspace.py           # NEW: D17 pytest suite
```

Existing D01–D16 modules (`ik_dls.py`, `world.py`, `integration.py`, `sim_arm.py`, `run.py`, …) are not modified; `workspace.py` only imports `simulation.ik_dls`.

## Phase 0 — Research (complete)

See [research.md](./research.md). Key decisions: horizontal radial metric from the base column, inclusive outer bound plus `0.12 m` inner dead zone, axis-aligned keep-out volumes with a `1 cm` inflation margin, belt solid vs. belt-plane-clearance split at `z = belt_thickness`, `Bin 0` as an explicit keep-out rather than an IK accident, D16 DLS verification with the `1e-3 m` / `1e-2 rad` acceptance tolerances and a 40-iteration cap, and scalar-first validation for latency.

## Phase 1 — Design & Contracts (complete)

- Entities, constants, and validation rules: [data-model.md](./data-model.md)
- Public handoff contract: [contracts/workspace_reachability_api.md](./contracts/workspace_reachability_api.md)
- Runnable validation: [quickstart.md](./quickstart.md)

## Stage Pipeline

1. **Input validation** — position must be a finite 3-vector; rotation (when supplied) must be a finite, orthonormal, right-handed 3×3 SO(3) matrix. Invalid input raises `ValueError` ("hard" error, not a reason code).
2. **Floor** — `z < 0` ⇒ `BELOW_FLOOR`.
3. **Workcell obstacles** — ordered tuple of `BoxObstacle` volumes (conveyor belt solid, bin floors, bin walls, gantry posts/head, residue discharge keep-out), inclusive bounds inflated by each volume's clearance margin ⇒ `CONVEYOR_COLLISION`, `BIN_FLOOR_COLLISION`, `BIN_WALL_COLLISION`, `GANTRY_COLLISION`, `RESIDUE_DISCHARGE_KEEPOUT`. This stage runs before the radial stage so a named solid reports its specific code.
4. **Outer envelope** — `r = hypot(x_world − 0.48, y_world + 0.37) > 0.85` (plus a `1e-9 m` numeric tolerance) ⇒ `OUTSIDE_ENVELOPE_RADIUS`.
5. **Inner dead zone** — `r < 0.12` ⇒ `INSIDE_BASE_DEAD_ZONE`.
6. **Belt-plane grasp clearance** — `z < 0.12` (belt top `0.10` + `0.02`) ⇒ `BELOW_BELT_PLANE`.
7. **URDF joint limits + DLS IK** (optional, `verify_ik=True`) — transform the target into `{R1}` (`p_base = p_world − base_origin`), call `solve_dls_ik` with the reachability `DLSConfig` and `REACHABILITY_IK_SEED` (unless the caller supplies `q_init`), then verify every returned joint is inside `UR5_JOINT_LIMITS` (`JOINT_LIMIT_VIOLATION`) and the solver converged (`IK_NOT_CONVERGED`). Success ⇒ `REACHABLE`, `ik_verified=True`.

Ordering is fixed and documented so identical inputs always yield identical reason codes.


## Latency Strategy

1. Scalar position validation (`math.isfinite`) instead of `np.allclose`/`np.any`.
2. Rotation validation only when a rotation is needed (IK stage) or explicitly supplied.
3. Radial and obstacle tests are plain float comparisons over a short, immutable obstacle tuple — no NumPy, no allocation, no I/O.
4. IK verification reuses the D16 solver with a cached `DLSConfig` (`1e-3 m`, `1e-2 rad`, 40 iterations) and a cached D17 probe seed (`REACHABILITY_IK_SEED`, 7–15 iterations for the operational set) so the hot path never rebuilds a config or restarts the search from a folded posture.
5. Batch filtering short-circuits rejected candidates before the IK stage, which is where 99% of the cost lives.
6. Benchmarks in `tests/test_d17_workspace.py` assert `< 1 ms` for every geometric pre-filter sample and `< 2 ms` for the per-target clean-slice minima of the full IK verification; the audit report records the measured minima, medians, and maxima.

## Risks & Mitigations

- **Drift between `workspace.py` constants and `world.py`**: tests assert equality with `world.SORTING_BIN_GRID`, `world.residue_bin_center`, `world.bin_transfer_height`, and `SimulationConfig` belt geometry.
- **Envelope too tight for the pick station**: the pick station sits at `r = 0.818 m`, so `R = 0.85 m` leaves `~32 mm`; the pick-region constant is the verified reachable subset and the far upstream belt edge is explicitly documented as out of range.
- **`Bin 0` is physically IK-reachable** (`r = 0.671 m`): it is therefore rejected by an explicit discharge-chute keep-out volume, not by relying on IK failure.
- **Latency jitter on Windows**: benchmarks warm up first and assert p95 (not max) budgets.
- **Type/Pylance cleanliness**: `from __future__ import annotations`, explicit `tuple[float, float, float]` annotations, frozen dataclasses, and no untyped globals.

## Complexity Tracking

No constitution violations. No additional projects, services, databases, or dependencies.

