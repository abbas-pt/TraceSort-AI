# Research: Task D17 — Workspace Envelope (`R = 0.85 m` Reachability Filter)

## Decision 1 — Meaning and measurement of `R = 0.85 m`

**Decision**: Treat `R = 0.85 m` as the **operational** horizontal reachability bound, measured in the UR5 base plane (`{R1}` XY) from the base column axis at world `(0.48, -0.37)` (base origin `(0.48, -0.37, 0.10)`), and document explicitly that it is *not* the raw link-length sum.

**Rationale**: The roadmap states the filter is "`R = 0.85 m` (operational workspace reachability filter, **not** link-length sum; verify in D17)". The UR5 raw extended reach `d1 + a2 + a3 + hypot(d4, d5) + d6 ≈ 1.135 m` is a kinematic maximum that assumes the tool is aligned with the forearm; the picking task always demands a tool-down grasp plus a clear bin/belt approach, so the usable envelope is smaller. `0.85 m` is 75% of the raw sum and comfortably contains every operational target: the outboard bin corners reach only `0.743 m`.

**Alternatives considered**:
- Spherical `0.85 m` about the base origin: identical for belt targets (`z ≈ 0.15 m`) but shrinks the usable radius at bin-transfer height and contradicts the roadmap's "reachability filter" semantics.
- Raw link-length sum (`1.135 m`): would accept targets the arm cannot reach with a tool-down grasp; explicitly ruled out by the roadmap.
- Measured from the tool/wrist: requires a joint configuration the filter does not have at the rejection stage.

## Decision 2 — Inner dead zone

**Decision**: Reject `r < 0.12 m` from the base column with `INSIDE_BASE_DEAD_ZONE`.

**Rationale**: The shoulder housing and the folded wrist occupy roughly a `0.09 m` radius column; a `0.12 m` guard keeps a `~30 mm` shell so the wrist never has to self-collide. Every operational target is far outside it (nearest is Bin 1 at `0.379 m`), so the guard costs nothing operationally while making the envelope a proper annulus.

**Alternatives considered**: No inner bound (would accept unreachable poses above the base); pure joint-limit reliance (only detected later, after a wasted IK solve).

## Decision 3 — Obstacle representation

**Decision**: Represent every workcell keep-out as a frozen axis-aligned `BoxObstacle` (name, reason code, min/max corner in world metres, per-volume clearance margin) and evaluate them in a fixed tuple order with inclusive bounds. The default margin is `1 cm`; the conveyor belt solid uses `0 cm` so that `z = belt_thickness` itself counts as contact.

**Rationale**: The workcell is built from PyBullet boxes (`world._create_box`), so AABBs are exact rather than approximate; a point-versus-box test is four float comparisons per volume, keeping the pre-filter far below `1 ms`. Keeping the belt solid uninflated preserves the roadmap rule "prevent arm/wrist collisions with the conveyor belt plane `z >= belt_thickness`" while the separate `0.02 m` grasp-clearance stage rejects `z ∈ [belt_thickness, 0.12)`.

**Alternatives considered**: Querying PyBullet's collision detector (requires a client and a synced body state, breaks the standalone contract); mesh-level clearance (needs trimesh/FCL and is far slower); a single merged keep-out region (loses per-obstacle reason codes).

## Decision 4 — `Bin 0` rejection

**Decision**: Model the end-of-belt residue trough as an explicit `RESIDUE_DISCHARGE_KEEPOUT` volume spanning `x ∈ [0.92, 1.18]`, `y ∈ [-0.27, 0.27]`, `z ∈ [0.0, 0.45]`.

**Rationale**: Measured against the base, `Bin 0` at `(1.04, 0.0)` is only `0.671 m` away and the D16 solver *does* converge for it (probe: 5 iterations, `0.02 mm` residual). Relying on IK failure would make the D17 acceptance criterion accidental and fragile. The roadmap routes Stream 0 residue by gravity ("Residue → no sorting bin"), so the discharge chute is a declared no-fly volume. The keep-out extends upward to `0.45 m` so even a hover above the trough is rejected, and it starts at `x = 0.92` so the belt's own last centimetres stay classifiable.

**Alternatives considered**: Treating `Bin 0` as an IK-failure case (accidental, not deterministic); rejecting everything with `x > 0.9` (would also reject the reachable downstream belt/`Bin 2`/`Bin 4` region); shrinking `R` to `0.66 m` (would break Bin 3/Bin 4).

## Decision 5 — IK verification reuse

**Decision**: Reuse `simulation.ik_dls.solve_dls_ik` on the base-frame target with a module-level `DLSConfig(position_tolerance_m=1e-3, orientation_tolerance_rad=1e-2, max_iterations=40)` and the D16 default seed, then check joint-limit compliance and convergence.

**Rationale**: The D16 acceptance tolerances are exactly D17's definition of "reachable" (`1 mm`, `1e-2 rad`), and the default seed reaches every operational target (measured 9–20 iterations). Capping at 40 iterations bounds the worst-case rejection cost while leaving 2× headroom over the observed maximum. Reusing the solver avoids a second kinematics implementation and guarantees the filter's verdict matches what the trajectory planner will later solve.

**Alternatives considered**: Calling PyBullet `calculateInverseKinematics` (needs a client; different algorithm than D16); a coarse analytical reach test only (does not validate joint limits or orientation feasibility); running IK for every candidate including geometric rejects (wastes 0.5–1 ms per rejected point).

## Decision 6 — Latency strategy

**Decision**: Scalar-first validation and comparisons, an immutable module-level obstacle tuple, a cached IK `DLSConfig`, and short-circuiting before the IK stage. Assert p95 budgets (`< 1 ms` geometry, `< 2 ms` full) after a warm-up.

**Rationale**: A probe measured a pure geometric check at `0.93 µs` and full D17-style IK verification at `0.28–1.32 ms` for operational targets, so the budgets are met with room to spare as long as the hot path avoids NumPy bulk helpers and per-call dataclass construction.

**Alternatives considered**: Vectorising the batch with NumPy (adds conversion overhead for the 1–100 candidate batches the pipeline actually uses); caching verdicts per position (adds state and destroys determinism documentation).

## Decision 7 — Public API and handoff

**Decision**: Export `OPERATIONAL_REACH_RADIUS_M`, `INNER_DEAD_ZONE_RADIUS_M`, `RAW_LINK_REACH_SUM_M`, `UR5_BASE_WORLD_POSITION_M`, `MIN_TARGET_HEIGHT_M`, `SORTING_BIN_CENTERS_XY`, `RESIDUE_BIN_CENTER_XY`, `CONVEYOR_PICK_ZONE_*`, `DEFAULT_TARGET_ROTATION_SO3`, `BoxObstacle`, `WorkspaceEnvelope`, `TargetCandidate`, `ReachabilityReason`, `ReachabilityResult`, `DEFAULT_WORKSPACE`, `is_target_reachable`, `filter_reachable_targets`, `sorting_bin_center_world`, `sorting_bin_centers_world`, `residue_bin_center_world`, and `belt_pick_zone_targets` from `simulation.workspace`.

**Rationale**: Reza's D17 unreachable-reject pipeline needs (a) one boolean-with-reason call, (b) one batch call that keeps accepted targets in order, and (c) structured, JSON-friendly reason codes. Exposing the workcell constants also lets his suite assert the same geometry without importing PyBullet.

**Alternatives considered**: A class-only API (fine but noisier for single queries); returning bare booleans (loses the reason codes the roadmap explicitly asks for).

## Decision 8 — D17 feasibility-probe seed

**Decision**: Add `REACHABILITY_IK_SEED = (0.6, -1.35, 1.5, -1.55, -1.45, 0.2)` and use it as the default `q_init` for the D17 IK gate (callers can override).

**Rationale**: The D16 default seed is the folded READY posture, which forces the solver to unwind before reaching belt-level tool-down poses. Measured over the 13 operational targets: `172` iterations in total (worst target `20`) with the D16 seed versus `128` (worst `13`) with the D17 probe seed. The D17 seed also accepts `110/111` random geometrically-valid in-envelope poses versus `106/111` for the D16 seed, so the gate is faster *and* reports fewer false rejections. It is limit-safe (`shoulder_lift = -1.35`, `elbow = 1.5`). Two other candidates were rejected during tuning: `(0.9, -1.2, 1.3, -1.6, -1.6, 0)` converges the operational set in `127` iterations but needs up to `15` per target and accepts only `108/111`; `(0.0, -1.57, 1.57, -1.57, -1.57, 0)` fails to converge on one pick-region target.

**Alternatives considered**: Keeping the D16 seed and loosening tolerances (fewer, but not fewer enough, iterations and a weaker "reachable" definition); warm-starting from the previous query (stateful, breaks determinism guarantees); raising `max_iterations` (more rejection-path cost with no benefit).

## Decision 9 — Determinism evidence

**Decision**: Prove determinism by evaluating the same mixed batch twice and comparing the full result tuples field-by-field, and by asserting that identical single queries return identical reason codes with and without IK verification enabled where the geometric verdict already rejects.

**Rationale**: The filter is pure (no RNG, no clock, no I/O, no global mutation) and the D16 solver is deterministic for a fixed seed and config, so bitwise-identical results are achievable and are the cleanest proof for Reza's pipeline that repeated rejections cannot flip.

**Alternatives considered**: Statistical repeatability sampling (weaker and slower); monkeypatching time/RNG (does not prove anything about the algorithm).

