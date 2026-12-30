# Phase 0 Research: Task D31 - Suction Compliance Model

**Feature**: `023-d31-suction-compliance` | **Date**: 2026-12-25 | **Spec**: [spec.md](./spec.md) | **Plan**: [plan.md](./plan.md)

D31 has no `[NEEDS CLARIFICATION]` markers in the specification. The research below records the decisions that fix the implementation shape, each with the alternative that was rejected. The governing constraints are the roadmap's Week 7 physics rule ("Dynamic constraint anchoring + probabilistic surface-quality gate (`C_flat`, `C_tilt`)"), the D08 module that already owns the PyBullet suction constraint, and the D31 handoff note `[Share -> Reza for D31 DB log]`.

## D-1 - Constraint anchoring is delegated to the unchanged D08 `SuctionGripper`

- **Decision**: `SuctionComplianceModel` receives an anchor backend (the D08 `SuctionGripper`, or any object exposing `try_attach(object_id, C_flat, C_tilt_rad)`, `release()`, `is_attached` and `constraint_id`). The model decides *whether* to anchor; D08 still creates the single `JOINT_FIXED` constraint and removes it with `removeConstraint`.
- **Why**: The constitution makes PyBullet the owner of all physics and D31 must not modify `simulation/sim_gripper.py`. Composition keeps D08 byte-identical and makes the compliance layer testable both with a live `bullet.DIRECT` gripper and with a deterministic in-process backend for the probe.
- **Rejected**: Re-implementing `createConstraint` inside the D31 module (duplicates the D08 contract, risks two constraint owners); editing `sim_gripper.py` to add telemetry (violates the protected-file rule and would re-open D08, which is signed off).

## D-2 - The attach probability is the D08 static formula, reused verbatim

- **Decision**: `SuctionComplianceModel.assess()` computes `attachment_probability` by calling `SuctionGripper.attachment_probability(SurfaceQualityInput(C_flat, C_tilt_rad), config.gripper)`. The D31 module adds the clipped `C_tilt = min(1, C_tilt_rad / max_tilt_rad)` report (the D22 composite-score convention) and the named `gate_reason`, and never re-derives the probability itself.
- **Why**: The specification requires the D31 probability to be identical to the D08 probability for the same configuration. Delegating the arithmetic makes that identity structural instead of something a test has to police, and the pytest grid still asserts exact equality as a regression guard.
- **Rejected**: A D31-local copy of the formula (drifts silently if D08 changes); a different D31 formula such as a logistic seal model (would break the D08/D31 single source of truth and change D08-governed behaviour).

## D-3 - One seeded uniform sample per attach attempt, then a probability-1.0 anchor call

- **Decision**: `attempt_attach` first runs the hard gate (rejecting with `FLATNESS_BELOW_MIN` / `TILT_ABOVE_MAX` and **no** RNG draw), then draws exactly one `seal_sample = rng.random()` and attaches only when `seal_sample < attachment_probability` (otherwise `SEAL_SAMPLE_FAILED`). On a pass it calls the backend as `try_attach(object_id, 1.0, 0.0)`, whose D08 probability is exactly `1.0`, so the D08 gate cannot re-sample and cannot convert a D31 acceptance into a D08 rejection.
- **Why**: A single sampled decision is auditable (one sample, one probability, one record) and deterministic for a fixed seed. Passing a perfect quality to D08 keeps the compliance model the single place where probability is sampled, while D08 remains the owner of the constraint.
- **Rejected**: Letting D08 sample as well (two samples for one attempt, unexplained failures); drawing the sample before the hard gate (consumes RNG state on rejections, making the stream depend on irrelevant inputs).

## D-4 - Slip is a constant-hazard memoryless process sampled per `step(dt)`

- **Decision**: While attached, `step(dt)` computes `hazard = slip_hazard_per_s * (1 - attachment_probability)` and `slip_probability = -expm1(-hazard * dt)`, draws one uniform sample and slips when `sample < slip_probability`. A slip calls the backend `release()` (removing the constraint), appends one `SLIP` record and detaches. `attachment_probability == 1.0` gives `hazard == 0`, so a perfect seal never slips; a detached model returns `None` without drawing. The model does **not** call `gripper.step(dt)`, because D08 would draw a second sample for the same step.
- **Why**: `1 - exp(-hazard * dt)` is the exact discretisation of the D08 `slip_hazard_per_s` heuristic, so splitting a second into twenty 0.05 s steps gives the same hold probability as one 1.0 s step. It also keeps the physics in PyBullet terms: a slip is a constraint removal, not a pressure simulation.
- **Rejected**: Modelling pressure decay, leakage or pump behaviour (bounded to D47 and explicitly excluded by the constitution's "no fluid/vacuum dynamics" rule); a deterministic slip after a fixed hold time (not the D08 heuristic and not probabilistic); calling both D08 `step()` and a D31 sampler (double-sampling, non-reproducible).

## D-5 - One append-only telemetry stream with a fixed key order and a `telemetry_sha256` digest

- **Decision**: Every `record_surface_quality`, `attempt_attach`, slip, release and anchor loss appends exactly one `ComplianceTelemetryRecord` with a monotonic `sequence` (starting at `1`) and a fixed key order. The payload is `{schema_version: "1.0", config: {...}, summary: {...}, records: [...], telemetry_sha256: "<hex>"}`, serialised with `json.dumps(..., separators=(",", ":"), sort_keys=False)`; the digest is the SHA-256 of the compact JSON of the record list. Rejected calls (`ValueError`, `RuntimeError`, `TypeError`) append nothing.
- **Why**: Reza's D31 DB log needs a stable, self-describing, reproducible row stream; a record digest lets both sides prove the same run produced the same rows without shipping wall-clock data or absolute paths.
- **Rejected**: Free-form log lines (not ingestible); per-record UUIDs or timestamps (non-deterministic and not available in a headless simulation); hashing the whole payload including the digest itself (circular); a ring buffer with a maximum length (would silently break the audit trail).

## D-6 - A deterministic probe plus artifact writers, with the live PyBullet path proven in pytest

- **Decision**: `run_compliance_probe(seed=...)` runs a fixed scenario matrix on an in-process anchor backend: perfect surface, flatness boundary, tilt boundary, marginal surface across several seeds, degenerated (zero-hazard and wide-tilt) configurations, a `10x10` monotonicity/D08-identity grid, and a degraded-surface slip sweep; it then re-runs the identical script for a digest-stability check and returns a `PASS`/`FAIL` verdict with per-criterion booleans. `write_compliance_json()` writes `runs/suction/d31_suction_compliance.json` (git-ignored); `write_compliance_report()` writes `simulation/reports/d31_suction_compliance_report.md` (tracked). `tests/test_d31_suction_compliance.py` proves the real PyBullet path with a `bullet.DIRECT` client and the unchanged D08 `SuctionGripper` (`getNumConstraints() == 1` after an anchored attach, `0` after slip/release).
- **Why**: The evidence artifact must be byte-reproducible and fast; a physics server in the probe would add GUI/thread nondeterminism for evidence that is about gate math. The live constraint path is still proven, in the test suite where a `DIRECT` client is cheap and where D08's own tests already establish the fixture pattern.
- **Rejected**: Running the probe through the protected D09 daemon (coupling, wall-clock); skipping the live PyBullet test and proving anchoring only with a fake backend (would not prove "dynamic constraint anchoring" in PyBullet terms).

## D-7 - Import boundary: stdlib plus `simulation.sim_gripper` only

- **Decision**: `simulation/suction_compliance.py` imports `dataclasses`, `hashlib`, `json`, `math`, `pathlib`, `random`, `typing` and `simulation.sim_gripper`. It does not import `pybullet`, does not import `simulation.paths` or `simulation.robot_daemon`, opens no database and adds no third-party dependency; the test module imports `pybullet` for the `DIRECT` fixture.
- **Why**: Keep D31 additive and side-effect free, avoid touching protected modules (`paths.py`, `robot_daemon.py`) and keep the module importable in any environment that can import D08.
- **Rejected**: Writing to `simulation/paths.py`'s `runs/` helpers (protected file, and the writers already resolve paths relative to the repository root as D29 does); adding `numpy`/`scipy` for the grid (pure-Python loops are trivial at this size).

## Open items carried forward (not D31 scope)

- Physical vacuum switch / pressure behaviour: bounded to D47 by the roadmap.
- D32 waste-item URDFs, D33 clutter/tangle spawner, D34 IoU overlap rejector, D35 6-DoF evacuation, the Week 7 summary and the Gate 7 report: later Week 7 days.
- Reza's D31 DB ingestion: consumes the payload contract delivered here; the table/sink is Reza's backend work.
