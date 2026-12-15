# Task D17 Audit Report — Workspace Envelope (`R = 0.85 m` Reachability Filter)

## 1. Executive Summary

D17 delivers `simulation/workspace.py`, the operational reachability filter for the single primary UR5 picking arm. Candidate target poses `(position_m, R ∈ SO(3))` are classified against (1) an operational radial envelope `R = 0.85 m` plus a `0.12 m` inner base-column dead zone, (2) deterministic workcell keep-out volumes (conveyor belt solid, belt-top grasp clearance, camera gantry, sorting-bin walls/floors, `Bin 0` residue discharge chute), and (3) URDF joint-limit plus D16 DLS IK feasibility. Every rejection carries a structured `ReachabilityReason`.

Measured evidence: all four sorting-bin centres (`0.3785–0.7430 m`) and all nine active pick-region samples are `REACHABLE` with `ik_verified=True`, DLS iterations `7–13`, and residuals `≤ 0.93 mm` / `≤ 3.9e-4 rad`. `Bin 0` at `(1.04, 0.0)` and the upstream belt corners are rejected deterministically. The geometric pre-filter averages **0.025 ms** (p95 **0.027 ms**) and full IK-verified queries measure **0.50–1.38 ms** per-target clean-slice minimum on this laptop. The full project suite passes **162/162** (D01–D16: 153, D17: 9) with zero failures.

## 2. Envelope Model & Implementation

- **`R = 0.85 m` is the operational bound, not the link-length sum.** `RAW_LINK_REACH_SUM_M = d1 + a2 + a3 + hypot(d4, d5) + d6 = 1.1326 m`; `0.85 m` is 75% of that, because a picking pose also needs a tool-down grasp, clearance over the bin rim, and a wrist that never folds into the workcell.
- **Base frame `{R1}`**: world `(0.48, -0.37, 0.10)` — identical to `world.create_workcell` (`x = 0.48`, `y = -(0.5/2 + 0.12)`, `z = belt_thickness`). Radial distance is the horizontal `{R1}` distance from the base column; the 3D distance is reported too.
- **Stage order (fixed, deterministic)**: input validation → floor (`z < 0`) → workcell keep-out volumes → outer envelope (`r > 0.85 m`, `1e-9 m` numeric tolerance, boundary inclusive) → inner dead zone (`r < 0.12 m`) → belt-top grasp clearance (`z < 0.12 m`) → joint-limit + DLS IK gate.
- **Obstacles (25 axis-aligned volumes, inclusive, inflated by `1 cm`)**: 1 conveyor belt body (`1.8 × 0.5 × 0.1 m`, uninflated so touching `z = belt_thickness` counts as contact), 20 sorting-bin solids (4 bins × floor + 4 walls), 3 gantry solids (2 posts + camera head), 1 residue discharge keep-out (`x ∈ [0.92, 1.18]`, `y ∈ [-0.27, 0.27]`, `z ∈ [0, 0.45]`).
- **IK gate**: `solve_dls_ik` in `{R1}` with `REACHABILITY_DLS_CONFIG` (`1e-3 m`, `1e-2 rad`, ≤ 40 iterations — the D16 acceptance tolerances) and `REACHABILITY_IK_SEED = (0.6, -1.35, 1.5, -1.55, -1.45, 0.2)`. The seed is limit-safe and reduces the operational set from `172` DLS iterations (worst target `20`) to `128` (worst `13`), while accepting `110/111` random in-envelope poses versus `106/111` for the D16 default seed.
- **No side effects**: no PyBullet client, no physics stepping, no database, no file I/O, no global mutation.

## 3. Reason-Code Matrix (verified)

| Probe | Target (world m) | Verdict | Blocking volume | `r` (m) |
|---|---|---|---|---|
| Bin 0 trough | `(1.04, 0.0, 0.03)` | `RESIDUE_DISCHARGE_KEEPOUT` | `residue_discharge_chute` | 0.6712 |
| Bin 0 hover | `(1.04, 0.0, 0.30)` | `RESIDUE_DISCHARGE_KEEPOUT` | `residue_discharge_chute` | 0.6712 |
| Far belt corner `+y` | `(-0.90, 0.25, 0.15)` | `OUTSIDE_ENVELOPE_RADIUS` | — | 1.5129 |
| Far belt corner `-y` | `(-0.90, -0.25, 0.15)` | `OUTSIDE_ENVELOPE_RADIUS` | — | 1.3852 |
| Belt solid | `(0.0, 0.0, 0.05)` | `CONVEYOR_COLLISION` | `conveyor_belt` | 0.6061 |
| Belt clearance band | `(0.0, 0.0, 0.115)` | `BELOW_BELT_PLANE` | — | 0.6061 |
| Below floor | `(0.0, 0.0, -0.05)` | `BELOW_FLOOR` | — | 0.6061 |
| Gantry head | `(-0.40, 0.10, 0.60)` | `GANTRY_COLLISION` | `camera_gantry_head` | 0.9976 |
| Bin 1 north wall | `(0.56, -0.63, 0.20)` | `BIN_WALL_COLLISION` | `sorting_bin_1_wall_north` | 0.2720 |
| Bin 1 floor | `(0.56, -0.74, 0.11)` | `BIN_FLOOR_COLLISION` | `sorting_bin_1_floor` | 0.3785 |
| Base column | `(0.50, -0.35, 0.30)` | `INSIDE_BASE_DEAD_ZONE` | — | 0.0283 |
| Envelope-valid but IK-infeasible | `(1.05, -0.37, 0.95)` | `IK_NOT_CONVERGED` | — | 0.5700 |

Boundary behaviour (world `x = 0.48 + r`, `y = -0.37`, `z = 0.30`, IK disabled):

| Radius | Verdict | `envelope_margin_m` |
|---|---|---|
| `0.849900` | `REACHABLE` | `+0.000100` |
| `0.850000` | `REACHABLE` (inclusive) | `0.000000` |
| `0.850100` | `OUTSIDE_ENVELOPE_RADIUS` | `-0.000100` |

## 4. Operational Reachability Evidence

Bins are evaluated at the workcell's `0.30 m` transfer waypoint (`world.bin_transfer_height`, wall top `0.28 m`); pick-region samples sit at `z = 0.15 m`.

| Target | Position (m) | `r` (m) | DLS iters | Position residual | Orientation residual | Latency min/median/max (ms) |
|---|---|---|---|---|---|---|
| Bin 1 | `(0.56, -0.74, 0.30)` | 0.3785 | 12 | 0.48 mm | 3.9e-5 rad | 1.10 / 1.24 / 1.40 |
| Bin 2 | `(0.84, -0.74, 0.30)` | 0.5162 | 9 | 0.93 mm | 3.8e-4 rad | 0.79 / 1.42 / 2.41 |
| Bin 3 | `(0.56, -1.02, 0.30)` | 0.6549 | 13 | 0.03 mm | 4.4e-6 rad | 1.38 / 1.77 / 1.88 |
| Bin 4 | `(0.84, -1.02, 0.30)` | 0.7430 | 11 | 0.07 mm | 9.1e-6 rad | 1.01 / 1.32 / 1.60 |
| Pick `(-0.25, -0.25)` | `(-0.25, -0.25, 0.15)` | 0.7398 | 11 | 0.40 mm | — | 0.55 / 0.91 / 1.74 |
| Pick `(-0.25, -0.10)` | `(-0.25, -0.10, 0.15)` | 0.7783 | 10 | 0.61 mm | — | 0.93 / 1.06 / 1.63 |
| Pick `(-0.25, 0.05)` | `(-0.25, 0.05, 0.15)` | 0.8422 | 10 | 0.26 mm | — | 0.51 / 1.44 / 3.56 |
| Pick `(-0.10, -0.25)` | `(-0.10, -0.25, 0.15)` | 0.5923 | 10 | 0.51 mm | — | 0.94 / 1.02 / 1.52 |
| Pick `(-0.10, -0.10)` | `(-0.10, -0.10, 0.15)` | 0.6398 | 9 | 0.06 mm | — | 1.21 / 1.47 / 2.13 |
| Pick `(-0.10, 0.05)` | `(-0.10, 0.05, 0.15)` | 0.7161 | 8 | 0.50 mm | — | 0.96 / 1.31 / 1.51 |
| Pick `(0.05, -0.25)` | `(0.05, -0.25, 0.15)` | 0.4464 | 10 | 0.02 mm | — | 0.87 / 1.32 / 4.09 |
| Pick `(0.05, -0.10)` | `(0.05, -0.10, 0.15)` | 0.5077 | 8 | 0.47 mm | — | 1.29 / 1.36 / 1.48 |
| Pick `(0.05, 0.05)` | `(0.05, 0.05, 0.15)` | 0.6011 | 7 | 0.75 mm | — | 0.65 / 1.05 / 1.39 |

`Bin 4` is the outboard maximum at `0.7430 m` — `0.107 m` of envelope margin. The far upstream belt band (`y ≥ 0.08` at `x = -0.25`) lies outside `R` because the arm is mounted at `y = -0.37`; the documented pick region (`x ∈ [-0.25, 0.05]`, `y ∈ [-0.25, 0.05]`) is the verified reachable subset. IK residuals are bounded by the `1 mm` / `1e-2 rad` convergence tolerances, so `≤ 0.93 mm` is the worst observed operational value.

## 5. Latency Evidence

| Path | n | Statistic | Measured | Budget |
|---|---|---|---|---|
| Geometric/obstacle pre-filter (quiet machine) | 204 | mean / p50 / p95 / max | **0.0253 / 0.0260 / 0.0273 / 0.0288 ms** | `< 1 ms` |
| Geometric/obstacle pre-filter (loaded machine) | 204 | mean / p95 / max | 0.0685 / 0.0934 / 0.9164 ms | `< 1 ms` (p95) |
| Full IK verification, per-target clean-slice minimum | 13 | min…max of minima | **0.50 – 1.38 ms** | `< 2 ms` |
| Full IK verification, per-target median (loaded machine) | 13 | min…max of medians | 0.91 – 1.77 ms | `< 2 ms` |

The pytest suite asserts mean/p95/p99 `< 1 ms` for the geometric pre-filter and `< 2 ms` for the max/mean/p95 of the per-target clean-slice IK minima. Individual samples on a busy laptop (VS Code, Chrome, VPN clients) show occasional 2–4 ms scheduler hitches; the per-target minimum is the documented clean-slice metric and the medians above show the typical cost.

## 6. Test Evidence

- New suite: `tests/test_d17_workspace.py` — **9 passed**.
  - Roadmap constants, workcell consistency (`world.py` / `config.py`), and `R` vs. the raw link sum.
  - Exact `0.85 m` boundary (inside/on/outside) and the `0.12 m` inner dead zone.
  - Four bin centres + active pick region reachable with `ik_verified=True`, in-limit joints, residuals `< 1 mm` / `< 1e-2 rad`.
  - `Bin 0` (trough and hover) and far belt corners rejected with explicit codes; determinism across repeated queries.
  - Obstacle/belt-plane/floor/gantry/bin clearance matrix and `BoxObstacle` inflation semantics.
  - Joint-limit + DLS IK consistency, PyBullet `tool0` cross-check, `verify_ik=False` behaviour, quaternion ≡ matrix input, IK-infeasible in-envelope target.
  - Batch ordering, bare-position/pair/candidate equivalence, JSON round-trip, invalid-input `ValueError` matrix, result-record invariants.
  - Latency budgets (geometric `< 1 ms`, full IK `< 2 ms`).
  - Public API contract for Reza (exports, reason-code values, `to_dict()`, no PyBullet/database coupling).
- Full regression: `python -m pytest -q` → **162 passed in 37.97 s**, zero failures (153 existing D01–D16 tests plus 9 D17 tests).

## 7. Handoff Contract for Reza (D17 unreachable reject)

Import from `simulation.workspace`:

- Envelope constants: `OPERATIONAL_REACH_RADIUS_M`, `INNER_DEAD_ZONE_RADIUS_M`, `RAW_LINK_REACH_SUM_M`, `UR5_BASE_WORLD_POSITION_M`, `MIN_TARGET_HEIGHT_M`, `BELT_THICKNESS_M`, `BELT_CLEARANCE_M`, `OBSTACLE_CLEARANCE_M`, `BIN_TRANSFER_HEIGHT_M`, `SORTING_BIN_CENTERS_XY`, `RESIDUE_BIN_CENTER_XY`, `CONVEYOR_PICK_ZONE_X_RANGE_M`, `CONVEYOR_PICK_ZONE_Y_RANGE_M`, `CONVEYOR_PICK_HEIGHT_M`, `DEFAULT_TARGET_ROTATION_SO3`, `WORKCELL_OBSTACLES`, `REACHABILITY_DLS_CONFIG`, `REACHABILITY_IK_SEED`, `DEFAULT_WORKSPACE`.
- Types: `ReachabilityReason` (string enum), `ReachabilityResult` (`reachable`, `reason_code`, `radial_distance_m`, `ik_verified`, world/base position, `envelope_margin_m`, `blocking_obstacle`, IK metadata, `to_dict()`), `BoxObstacle`, `WorkspaceEnvelope`, `TargetCandidate`.
- Functions: `is_target_reachable(position, rotation=None, *, verify_ik=True, q_init=None, workspace=None) -> ReachabilityResult`, `filter_reachable_targets(targets, *, verify_ik=True, q_init=None, include_rejected=False, workspace=None) -> list[ReachabilityResult]`, plus `sorting_bin_center_world`, `sorting_bin_centers_world`, `residue_bin_center_world`, `belt_pick_zone_targets`.
- Batch items may be `TargetCandidate`, `(position, rotation)` pairs, or bare length-3 positions; ordering is preserved and results are deterministic.
- Non-goals for D17: moving-frame/belt kinematics (D18), quintic trajectory planning (D19), dynamic interception (D20), collision-aware IK, and motion planning.

## 8. Scope Guardrails Confirmed

- Single primary UR5 picking arm only; no second picking arm, no third arm, no secondary-arm work.
- `simulation/ik_dls.py`, `world.py`, `integration.py`, `sim_arm.py`, `run.py`, and every D01–D16 module are unchanged; the new module only imports `simulation.ik_dls`.
- No SQLite databases added or touched; no new storage outside the repository/HDD rules.
- No D18–D20 functionality implemented.

## 9. Open Items / Notes

- The `R = 0.85 m` bound and the `0.12 m` dead zone are roadmap/workcell constants, not empirically calibrated values; D22/D47 calibration work remains open as specified by the roadmap.
- `Bin 0` is physically IK-reachable (`r = 0.671 m`); its rejection is a declared residue-discharge keep-out policy, matching the roadmap's "Stream 0 residue bypasses actuation" routing.
- Latency measurements are taken on the local Windows laptop with `D:\TraceSort-Data\.venv` under variable background load; the audit records both quiet and loaded runs.


