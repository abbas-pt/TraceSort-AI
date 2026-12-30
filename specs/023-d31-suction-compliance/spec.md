# Feature Specification: Task D31 - Suction Compliance Model (Surface-Quality Telemetry & Slip Logic)

**Feature Branch**: `023-d31-suction-compliance`

**Created**: 2026-12-25

**Status**: Specification phase — D31 is a Track A day (Full Spec-Kit Lifecycle) per the roadmap "Daily Task Execution Routing Rule" (`D31 ... D32, D33` are listed as full-lifecycle days). No D31 artifact existed on disk at specification time: `specs/023-d31-suction-compliance/` is the first D31 output, and the module, test module and report follow the task list.

**Verification**: Pending — not yet implemented. Planned verification: `pytest tests/test_d31_suction_compliance.py -q` (D31 test module, new). Evidence artifact: `simulation/reports/d31_suction_compliance_report.md` (new).

**Input**: User description: "Task D31 Suction compliance model — surface-quality telemetry & slip logic verified + `pytest` `[Share -> Reza for D31 DB log]`. Add `simulation/suction_compliance.py` (new, additive) implementing a PyBullet-terms suction compliance model: dynamic constraint anchoring (delegated to the existing D08 `simulation/sim_gripper.py` `SuctionGripper`, unchanged), a probabilistic surface-quality gate using `C_flat` and `C_tilt`, slip logic, and structured surface-quality telemetry (deterministic, schema-versioned, ready for Reza's D31 DB log). Add `tests/test_d31_suction_compliance.py` verifying surface-quality telemetry, flatness/tilt gating, slip triggers, deterministic behaviour and edge cases, plus `simulation/reports/d31_suction_compliance_report.md` summarising model parameters, telemetry schema, edge-case checks and the PASS/FAIL verdict. Keep physics 100% in PyBullet terms: dynamic constraint anchoring + probabilistic surface-quality gate (`C_flat`, `C_tilt`) and slip logic; do NOT model fluid/vacuum pressure dynamics (the physical vacuum switch is bounded to D47). Round-trip the roadmap line `D31 Suction compliance model — surface-quality telemetry & slip logic verified + pytest` (Week 7: Clutter Physics, 6-DoF Emptying Arm & RFTwin Start, Gate 7). Do not modify `simulation/train_obb.py`, `d13_yolo11_obb_colab.ipynb`, `simulation/paths.py`, `simulation/robot_daemon.py`, `simulation/sim_gripper.py`, or any completed D26-D30 file. Do not implement D32-D35, do not generate `simulation/reports/week_07_summary.md`, and do not run `git commit` or `git push`."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - A grasp is accepted or rejected by surface quality before any constraint is created (Priority: P1)

The suction cup is about to take an item. The perception stack hands over the local surface quality at the candidate grasp point: `C_flat` (normalised local flatness in `[0, 1]`, `1` = perfectly flat) and `C_tilt` (angular deviation of the local surface normal from the approach axis, expressed both in radians and as the normalised cost `C_tilt = tilt_rad / max_tilt_rad`, as in the D22 composite score). The compliance model first applies a **hard gate**: a flatness check (`C_flat <= min_flatness`) and a tilt check (`C_tilt_rad >= max_tilt_rad`) that reject outright with a named reason. Only then does it apply the **probabilistic seal gate**: the normalised seal score `p = ((C_flat - min_flatness) / (1 - min_flatness)) * (1 - C_tilt_rad / max_tilt_rad)` is compared against a deterministic uniform sample; the item is attached only when the sample is below `p`. Attachment is anchored as a **PyBullet fixed constraint** created by the unchanged D08 `SuctionGripper.try_attach()` — the compliance model decides *whether* to anchor, D08 owns *how* the constraint is created in the physics server. Every attempt, accepted or rejected, produces one structured telemetry record. No fluid flow, air leakage or vacuum pressure dynamics are modelled.

**Why this priority**: This is the roadmap's literal D31 deliverable ("Suction compliance model") and the Week 7 physics rule ("Dynamic constraint anchoring + probabilistic surface-quality gate (`C_flat`, `C_tilt`)"). Without a measurable, reproducible gate that names its rejection reasons, "the cup either holds or it does not" is an assertion rather than evidence for Gate 7.

**Independent Test**: Assess a perfect surface (`C_flat = 1.0`, `C_tilt_rad = 0.0`) and assert `attachment_probability == 1.0`, `gate_reason == "ACCEPTED"` and that `attempt_attach()` always attaches; assess a flatness violation (`C_flat = 0.55`) and a tilt violation (`C_tilt_rad = 0.70 rad`) and assert `attachment_probability == 0.0` with `gate_reason` `FLATNESS_BELOW_MIN` / `TILT_ABOVE_MAX` and `attached is False`; assert the probability is non-decreasing in `C_flat`, non-increasing in `C_tilt_rad` and identical to the D08 `SuctionGripper.attachment_probability` for the same configuration.

**Acceptance Scenarios**:

1. **Given** a surface inside both hard limits, **When** the model assesses it, **Then** `attachment_probability` equals the D08 normalised seal score, `C_tilt` is reported as the clipped ratio `C_tilt_rad / max_tilt_rad`, `gate_reason == "ACCEPTED"` and `passes_hard_gate is True`.
2. **Given** `C_flat <= min_flatness` (including the exact boundary), **When** the model assesses it, **Then** `attachment_probability == 0.0`, `gate_reason == "FLATNESS_BELOW_MIN"` and no attachment is possible.
3. **Given** `C_tilt_rad >= max_tilt_rad` (including the exact boundary), **When** the model assesses it, **Then** `attachment_probability == 0.0`, `gate_reason == "TILT_ABOVE_MAX"` and no attachment is possible.
4. **Given** an accepted surface whose uniform sample is above the seal score, **When** `attempt_attach()` runs, **Then** `attached is False`, `gate_reason == "SEAL_SAMPLE_FAILED"` and the record carries the sampled value and the probability for audit.
5. **Given** an accepted and sampled-attached surface, **When** a D08 `SuctionGripper` is injected, **Then** the model calls `try_attach(object_id, C_flat=1.0, C_tilt_rad=0.0)` (probability `1.0`, so the D08 gate cannot re-sample) and records `constraint_anchored is True`; **Given** the anchor call returns `False`, **Then** the record reports `attached is False` with `gate_reason == "ANCHOR_FAILED"`.

### User Story 2 - A held item slips only when the probabilistic slip hazard fires, and the anchor is then removed (Priority: P1)

While the item is held, the model advances a timestep-normalised slip hazard that degrades with the quality of the seal that produced the attachment: `hazard = slip_hazard_per_s * (1 - attachment_probability)` and `p_slip(dt) = 1 - exp(-hazard * dt)`. Slip is decided by one deterministic uniform sample per `step(dt)` and is the only place where the model removes the anchor; the D08 `SuctionGripper.release()` call removes the PyBullet constraint. A perfect seal (`attachment_probability == 1.0`) has zero hazard and therefore never slips. Every slip produces one structured record carrying the sampled value, the computed probability, `dt`, the simulated time and the object identity. No fluid, leakage or vacuum pressure dynamics are modelled: the hazard is a documented simulation heuristic.

**Why this priority**: The roadmap line names both halves of D31 — "surface-quality telemetry **& slip logic** verified". Without an explicit, sampled slip decision the module would only prove the attach gate, and the D08 slip path would stay untested against the D31 surface-quality record.

**Independent Test**: Attach a perfect surface (`attachment_probability == 1.0`), call `step(0.05)` 200 times and assert no slip and no slip record; attach a degraded surface with a fixed seed, step at `dt = 0.05` and assert a slip occurs on the exact step predicted by the pre-computed `1 - exp(-hazard * dt)` probability sequence, that the backend `release()` was called exactly once, that `is_attached` is `False` afterwards and that exactly one `SLIP` record exists.

**Acceptance Scenarios**:

1. **Given** an attached item whose recorded `attachment_probability` is `1.0`, **When** `step(dt)` is called with any finite positive `dt`, **Then** no slip is reported and no `SLIP` record is appended.
2. **Given** an attached item whose recorded `attachment_probability` is in `[0, 1)`, **When** `step(dt)` runs, **Then** a slip is reported only when the deterministic uniform sample is strictly below `1 - exp(-slip_hazard_per_s * (1 - attachment_probability) * dt)`, and the `SLIP` record carries `slip_hazard_per_s`, `slip_probability`, `slip_sample`, `dt_s`, `sim_time_s`, `object_id` and the `C_flat` / `C_tilt_rad` / `C_tilt` of the seal that held the item.
3. **Given** a detached model, **When** `step(dt)` is called, **Then** it returns no slip, draws no random sample and appends no record; **Given** an attached model and a non-finite or non-positive `dt`, **Then** `step(dt)` raises `ValueError`.
4. **Given** the physics backend lost the constraint outside the model (for example an external `release()`), **When** `step(dt)` observes the backend is no longer attached, **Then** the model records `event == "ANCHOR_LOST"` with `gate_reason == "ANCHOR_LOST"`, clears its attachment and reports `is_attached is False`.

### User Story 3 - Surface-quality telemetry is deterministic and handoff-ready for Reza's D31 DB log (Priority: P2)

The model owns an append-only telemetry stream. Every assessment request (`record_surface_quality`), every attach attempt (`attempt_attach`), every slip, every release and every anchor loss appends exactly one record with a stable, fixed key order and a monotonic `sequence`. The stream serialises as compact JSON with a declared `schema_version` (`"1.0"`), a configuration block (the D08 `GripperConfig` values actually used), a deterministic summary (attempt, anchor and rejection counts by reason) and a `telemetry_sha256` digest over the records, so the same seed and the same call sequence produce byte-identical output that Reza's D31 DB log can ingest and Abbas's pytest can re-verify.

**Why this priority**: D31 is a `[Share -> Reza for D31 DB log]` day. The handoff needs a stable, self-describing schema with provenance (record digest, configuration echo) rather than free-form print output; it is P2 because the gate and slip behaviour must exist first.

**Independent Test**: Build two models with the same seed, replay the same assessment/attach/slip script, assert both `telemetry_sha256` digests and both JSON payloads are byte-identical; assert a different seed changes the digest; assert `write_compliance_json` and `write_compliance_report` write deterministic artifacts; assert the probe verdict is `PASS` and the rendered report contains the measured numbers.

**Acceptance Scenarios**:

1. **Given** the same seed and the same call sequence, **When** the telemetry payload is produced twice, **Then** `schema_version == "1.0"`, the record key order is fixed, the JSON is compact and both payloads and both `telemetry_sha256` digests are byte-identical.
2. **Given** any recorded event, **When** the summary is computed, **Then** every record carries one documented event name (`ASSESS`, `ATTACH_ATTEMPT`, `SLIP`, `RELEASE`, `ANCHOR_LOST`) and one documented gate reason, and the summary counts agree with the records (rejections split by `FLATNESS_BELOW_MIN`, `TILT_ABOVE_MAX`, `SEAL_SAMPLE_FAILED`, `ANCHOR_FAILED`).
3. **Given** a probe run, **When** the report and JSON artifact are written, **Then** the report states the model parameters, the telemetry schema, the edge-case checks and a `PASS`/`FAIL` verdict consistent with the probe, and the JSON artifact is the schema `1.0` payload.
4. **Given** an invalid configuration or usage, **When** the model is constructed or called, **Then** a `ValueError` or `RuntimeError` names the offending value, and no telemetry record is produced for the rejected call.

### Edge Cases

- **Exact boundaries**: `C_flat == min_flatness` (`0.60` by default) and `C_tilt_rad == max_tilt_rad` (`0.5236 rad` by default) are rejections, not acceptances - the D08 gate uses `<=` and `>=`.
- **Tilt beyond the limit**: a `C_tilt_rad` between `max_tilt_rad` and `pi` is a valid D08 input; the assessment rejects it with `TILT_ABOVE_MAX` and reports `C_tilt == 1.0` (the ratio is clipped to `[0, 1]`, as in the D22 composite score).
- **Invalid surface-quality numbers**: `NaN`, `inf`, `C_flat` outside `[0, 1]` and `C_tilt_rad` outside `[0, pi]` raise `ValueError` from the unchanged D08 `SurfaceQualityInput` before any telemetry record is appended.
- **Zero slip hazard**: `slip_hazard_per_s == 0` makes `slip_probability == 0.0` exactly, so an attachment can never slip even after thousands of steps.
- **Perfect seal**: `attachment_probability == 1.0` gives `hazard == 0` and therefore no slip, no matter the timestep.
- **Tiny timestep**: `dt` so small that `p_slip` rounds to `0.0` never slips; the hazard is linear in `dt` for small `dt`.
- **Attach while attached**: a second `attempt_attach` before `release()` is a usage error (`RuntimeError`) and appends no record.
- **Anchor backend failure**: the injected D08 `SuctionGripper.try_attach` returning `False` or raising reports `ANCHOR_FAILED` with `attached is False` and `constraint_anchored is False`.
- **Backend without a constraint id**: a backend that returns `True` but exposes no integer constraint id still records `attached is True` and stores `constraint_id == null`.
- **Release is idempotent**: releasing a detached model is a no-op that returns `False` and appends no record.
- **External anchor loss**: the backend dropping the constraint outside the model is detected on the next `step(dt)` and recorded once as `ANCHOR_LOST`.
- **Degenerate but valid configuration**: `min_flatness == 0.0` reduces the probability to `C_flat * (1 - C_tilt_rad / max_tilt_rad)`; `max_tilt_rad == pi` accepts every tilt below `pi`.
- **Seed sensitivity**: two models with different seeds agree on `attachment_probability` and on every gate reason, and differ only in sampled decisions.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The system MUST provide a new additive module `simulation/suction_compliance.py` that implements the D31 suction compliance model without modifying the D08 `simulation/sim_gripper.py`.
- **FR-002**: The model MUST express all physics in PyBullet terms: the attachment is anchored by the unchanged D08 `SuctionGripper.try_attach()` (a `JOINT_FIXED` constraint) and removed by the unchanged D08 `SuctionGripper.release()` (`removeConstraint`); the model MUST NOT model fluid flow, air leakage or vacuum pressure dynamics.
- **FR-003**: The system MUST expose a surface-quality assessment that returns the normalised flatness `C_flat`, the tilt `C_tilt_rad` in radians, the clipped normalised tilt cost `C_tilt = min(1, C_tilt_rad / max_tilt_rad)`, the attachment probability, a `passes_hard_gate` flag and a named `gate_reason`.
- **FR-004**: The assessment MUST apply the hard gate first and reject with `FLATNESS_BELOW_MIN` when `C_flat <= min_flatness` and with `TILT_ABOVE_MAX` when `C_tilt_rad >= max_tilt_rad`; a rejected assessment MUST report `attachment_probability == 0.0`.
- **FR-005**: For a surface inside both hard limits the assessment MUST report `gate_reason == "ACCEPTED"` and an `attachment_probability` identical to the unchanged D08 `SuctionGripper.attachment_probability(quality, config)` for the same configuration, and that probability MUST be non-decreasing in `C_flat` and non-increasing in `C_tilt_rad`.
- **FR-006**: The attach attempt MUST draw exactly one deterministic uniform sample from the model's seeded RNG and attach only when the sample is strictly below `attachment_probability`; otherwise it MUST reject with `SEAL_SAMPLE_FAILED` and record the sample and the probability.
- **FR-007**: On a passing sample the model MUST call the injected anchor backend exactly once as `try_attach(object_id, 1.0, 0.0)` (probability `1.0`, so the D08 gate cannot re-sample), MUST record `constraint_anchored is True` and the returned constraint id when the call succeeds, and MUST record `ANCHOR_FAILED` with `attached is False` when the backend returns `False` or raises.
- **FR-008**: The model MUST reject a second `attempt_attach` while attached with `RuntimeError`, and MUST validate `object_id` and `sim_time_s` inputs (`ValueError`/`TypeError`) without appending a record.
- **FR-009**: The model MUST implement slip logic with the timestep-normalised hazard `1 - exp(-slip_hazard_per_s * (1 - attachment_probability) * dt)`, one deterministic uniform sample per `step(dt)`, release of the PyBullet constraint through the anchor backend on a slip, and no slip when detached or when the probability is zero.
- **FR-010**: `step(dt)` MUST reject non-finite or non-positive `dt` with `ValueError` while attached, MUST return no slip and draw no sample while detached, and MUST detect an externally lost anchor as `ANCHOR_LOST`.
- **FR-011**: The model MUST append exactly one structured, schema-versioned telemetry record per `record_surface_quality` call, attach attempt, slip, release and anchor loss, with a monotonic `sequence` and a fixed key order.
- **FR-012**: The telemetry record MUST carry the surface-quality fields (`C_flat`, `C_tilt_rad`, `C_tilt`), `attachment_probability`, `passes_hard_gate`, `gate_reason`, the sampled `seal_sample` when drawn, `attached`, `constraint_anchored`, `constraint_id`, the slip fields (`slip_hazard_per_s`, `slip_probability`, `slip_sample`, `dt_s`), `object_id`, `sim_time_s` and `event`.
- **FR-013**: The system MUST serialise the telemetry as deterministic compact JSON with `schema_version == "1.0"`, a configuration echo of the effective `GripperConfig` values, a deterministic summary (attempts, anchored attachments, rejections by reason, slips, releases, anchor loss) and a `telemetry_sha256` digest over the records, byte-identical for identical seeds and call sequences.
- **FR-014**: The system MUST provide a deterministic compliance probe over a documented surface-quality matrix (perfect, flatness boundary, tilt boundary, marginal, degraded-with-slip) that verifies the gate outcomes, the D08 probability identity, the monotonicity grid, the slip behaviour and the digest stability, and returns a `PASS`/`FAIL` verdict.
- **FR-015**: The system MUST provide artifact writers for the git-ignored JSON payload (`runs/suction/d31_suction_compliance.json`) and the tracked Markdown evidence report (`simulation/reports/d31_suction_compliance_report.md`) recording the model parameters, telemetry schema, edge-case checks and the PASS/FAIL verdict.
- **FR-016**: The system MUST provide `tests/test_d31_suction_compliance.py` covering surface-quality telemetry, flatness/tilt gating, slip triggers, deterministic behaviour, the live PyBullet constraint path through the D08 `SuctionGripper` and the documented edge cases.
- **FR-017**: The system MUST NOT modify `simulation/train_obb.py`, `d13_yolo11_obb_colab.ipynb`, `simulation/paths.py`, `simulation/robot_daemon.py`, `simulation/sim_gripper.py` or any completed D26-D30 file/report, and MUST NOT create `simulation/reports/week_07_summary.md` or any D32-D35 artifact.

### Key Entities

- **Surface quality**: the perception hand-off `(C_flat, C_tilt_rad)` with `C_flat` in `[0, 1]` and `C_tilt_rad` in `[0, pi]`.
- **Surface assessment**: the gate result (clipped `C_tilt`, `attachment_probability`, `passes_hard_gate`, `gate_reason`).
- **Attach result**: the outcome of one attempt (`attached`, `gate_reason`, `seal_sample`, `constraint_anchored`, `constraint_id`, assessment and telemetry record).
- **Slip event**: the outcome of one `step(dt)` (`object_id`, `dt_s`, `sim_time_s`, hazard, `slip_probability`, `slip_sample`, `released`, telemetry record).
- **Telemetry record**: one fixed-key, JSON-serialisable row for Reza's D31 DB log with a monotonic `sequence` and a documented `event`/`gate_reason`.
- **Compliance payload**: `schema_version`, configuration echo, summary and records plus the `telemetry_sha256` digest.
- **Probe result**: the deterministic scenario matrix outcome, criteria booleans and the `PASS`/`FAIL` verdict.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A perfect surface (`C_flat = 1.0`, `C_tilt_rad = 0.0`) reports `attachment_probability == 1.0`, `gate_reason == "ACCEPTED"`, attaches on every seed and anchors a PyBullet constraint (`getNumConstraints == 1` on a live `DIRECT` client).
- **SC-002**: Every hard-gate rejection (flatness boundary, tilt boundary and all documented invalid inputs) reports `attachment_probability == 0.0` with the named reason and leaves the physics server unchanged.
- **SC-003**: The attachment probability matches the D08 `SuctionGripper.attachment_probability` exactly (floating-point equality) across a flatness/tilt grid and at least three configurations, and is monotonic in both `C_flat` and `C_tilt_rad`.
- **SC-004**: Slip logic is deterministic: for a fixed seed and fixed `dt` the slip step index is reproducible, `attachment_probability == 1.0` never slips over 200 steps, and a slip removes exactly one constraint and appends exactly one `SLIP` record.
- **SC-005**: Identical seeds and call sequences produce byte-identical JSON payloads and identical `telemetry_sha256` digests; different seeds change the digest but never the gate reasons.
- **SC-006**: `pytest tests/test_d31_suction_compliance.py -q` passes with zero failures and zero skips, and the probe verdict recorded in `simulation/reports/d31_suction_compliance_report.md` is `PASS`.

## Assumptions

- The D08 `SuctionGripper` (`simulation/sim_gripper.py`), its `GripperConfig` defaults (`min_flatness = 0.60`, `max_tilt_rad = 0.5236 rad`, `slip_hazard_per_s = 0.20`) and its gate formula are the authoritative seal model for D31 and are consumed read-only; D31 adds the D22-style `C_tilt` ratio report, the named hard-gate reasons, the telemetry stream and the probe on top of it.
- `C_flat` (`1` = perfectly flat) and `C_tilt_rad` (angle between the local surface normal and the approach axis) arrive from the perception side (D22 `GraspPoseDescriptor` / RGB-D surface estimate); D31 does not estimate them.
- All quality, tilt and slip values are simulation heuristics, not calibrated hardware figures; no fluid flow, vacuum pressure, leakage or pump dynamics are modelled (the physical vacuum switch stays bounded to D47).
- The slip hazard and seal gate are probabilistic, so pytest asserts reproducibility through fixed seeds and deterministic replay rather than fixed outcomes for arbitrary seeds.
- PyBullet is available in the local `D:\TraceSort-Data\.venv` environment (as used by D08); the pure gate/telemetry code paths do not require a physics server, and the live constraint path is exercised in a `bullet.DIRECT` client.
- Reza's D31 DB log consumes the JSON payload as-is; D31 delivers the contract and the digest, not the database write.

## Out of Scope

- Modelling vacuum pressure, airflow, leakage, pump curves or a physical vacuum switch (bounded to D47).
- D32 waste-item URDFs, D33 clutter/tangle spawner, D34 IoU overlap rejector, D35 6-DoF secondary-arm evacuation and the Week 7 summary / Gate 7 report.
- Any change to `simulation/sim_gripper.py`, the D22 grasp scoring weights, the D24 queue, `simulation/train_obb.py`, `d13_yolo11_obb_colab.ipynb`, `simulation/paths.py` or `simulation/robot_daemon.py`.
- Database schema work, FastAPI endpoints or any second database.
- `git commit` / `git push` (all Week 7 work is pushed together after D35).

## Dependencies

- Read-only: `simulation/sim_gripper.py` (`SuctionGripper`, `GripperConfig`, `SurfaceQualityInput`) and `SuctionGripper.attachment_probability`.
- Test-only: `pybullet` (`bullet.DIRECT` client fixtures as in `tests/test_d08_gripper.py`) and `pytest` (`pytest.ini` sets `pythonpath = .`).
- Evidence: `simulation/reports/d31_suction_compliance_report.md` (tracked) and `runs/suction/d31_suction_compliance.json` (git-ignored).




