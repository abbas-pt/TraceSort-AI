# Phase 1 Data Model: Task D31 - Suction Compliance Model

**Feature**: `023-d31-suction-compliance` | **Date**: 2026-12-25 | **Spec**: [spec.md](./spec.md) | **Plan**: [plan.md](./plan.md)

The data model defines the D31 entities, their validation rules, the closed event/gate-reason vocabulary, the fixed telemetry record key order, the deterministic summary/payload contract and the two evidence artifacts. Record keys are a **contract with Reza's D31 DB log**: they may be appended to in a later schema version, but existing keys, their order and their meaning must not change inside schema `1.0`.

## 1. Constants

| Constant | Value | Meaning |
|---|---|---|
| `D31_COMPLIANCE_SCHEMA_VERSION` | `"1.0"` | Telemetry payload schema version |
| `GATE_REASON_ACCEPTED` | `"ACCEPTED"` | Surface inside both hard limits |
| `GATE_REASON_FLATNESS_BELOW_MIN` | `"FLATNESS_BELOW_MIN"` | `C_flat <= min_flatness` |
| `GATE_REASON_TILT_ABOVE_MAX` | `"TILT_ABOVE_MAX"` | `C_tilt_rad >= max_tilt_rad` |
| `GATE_REASON_SEAL_SAMPLE_FAILED` | `"SEAL_SAMPLE_FAILED"` | Accepted surface, `seal_sample >= attachment_probability` |
| `GATE_REASON_ANCHOR_FAILED` | `"ANCHOR_FAILED"` | Sampling passed, backend `try_attach` returned `False` or raised |
| `GATE_REASON_ANCHORED` | `"ANCHORED"` | Constraint created by the anchor backend |
| `GATE_REASON_SLIP_DETECTED` | `"SLIP_DETECTED"` | Slip sample fired; constraint removed |
| `GATE_REASON_RELEASED` | `"RELEASED"` | Explicit `release()` removed the constraint |
| `GATE_REASON_ANCHOR_LOST` | `"ANCHOR_LOST"` | Backend no longer attached outside the model |
| `EVENT_ASSESS` | `"ASSESS"` | `record_surface_quality` |
| `EVENT_ATTACH_ATTEMPT` | `"ATTACH_ATTEMPT"` | Every `attempt_attach` (attached or rejected) |
| `EVENT_SLIP` | `"SLIP"` | `step(dt)` slip decision |
| `EVENT_RELEASE` | `"RELEASE"` | Explicit release |
| `EVENT_ANCHOR_LOST` | `"ANCHOR_LOST"` | Externally lost anchor detected |
| `SUCTION_COMPLIANCE_JSON_PATH` | `Path("runs/suction/d31_suction_compliance.json")` | Git-ignored payload artifact |
| `SUCTION_COMPLIANCE_REPORT_PATH` | `Path("simulation/reports/d31_suction_compliance_report.md")` | Tracked Markdown evidence |
| `DEFAULT_PROBE_SEED` | `20261225` | Deterministic probe seed |
| `PERFECT_SEAL_STEPS` | `200` | Steps run on the perfect-seal no-slip check |
| `DEFAULT_SLIP_DT_S` | `0.05` | Probe slip timestep |
| `PROBE_MARGINAL_TRIALS` | `200` | Seeded marginal-surface attempts in the probe |
| `PROBE_MARGINAL_TOLERANCE` | `0.10` | Allowed deviation between the anchored fraction and `p` (~3.3 sigma at 200 trials) |
| `PROBE_DEGRADED_ATTEMPTS` | `40` | Attempts allowed to anchor the degraded surface before the slip sweep |
| `PROBE_MAX_SLIP_STEPS` | `4000` | Slip-step budget for the degraded surface |
| `COMPLIANCE_VERDICT_PASS` / `_FAIL` | `"PASS"` / `"FAIL"` | Probe verdict |

## 2. Entities

### 2.1 `ComplianceConfig` (frozen dataclass)

| Field | Type | Default | Validation |
|---|---|---|---|
| `gripper` | `GripperConfig` (D08) | `GripperConfig()` | must be a `GripperConfig`; its own `__post_init__` keeps `min_flatness in [0,1)`, `max_tilt_rad in (0, pi]`, `slip_hazard_per_s >= 0` and all values finite |

`ComplianceConfig` is a thin D31 wrapper so the effective thresholds can be echoed in the payload; the values themselves are always the D08 `GripperConfig` values (`min_flatness = 0.60`, `max_tilt_rad = 0.5236 rad`, `slip_hazard_per_s = 0.20 s^-1` by default).

### 2.2 Surface quality input (reused D08 `SurfaceQualityInput`)

| Field | Type | Validation |
|---|---|---|
| `C_flat` | `float` | finite, `0 <= C_flat <= 1` (`1` = perfectly flat) |
| `C_tilt_rad` | `float` | finite, `0 <= C_tilt_rad <= pi` (radians off the approach axis) |

Invalid numbers raise `ValueError` from the unchanged D08 class before any telemetry record is created.

### 2.3 `SurfaceAssessment` (frozen dataclass)

| Field | Type | Derivation |
|---|---|---|
| `C_flat` | `float` | input echo |
| `C_tilt_rad` | `float` | input echo |
| `C_tilt` | `float` | `min(1.0, C_tilt_rad / max_tilt_rad)` (D22 composite-score convention, clipped to `[0, 1]`) |
| `attachment_probability` | `float` | D08 `SuctionGripper.attachment_probability(quality, config.gripper)` (exact float identity) |
| `passes_hard_gate` | `bool` | `True` only when `C_flat > min_flatness` and `C_tilt_rad < max_tilt_rad` |
| `gate_reason` | `str` | `FLATNESS_BELOW_MIN` checked first, then `TILT_ABOVE_MAX`, else `ACCEPTED` |

### 2.4 `ComplianceTelemetryRecord` (frozen dataclass) - the fixed key order

`to_dict()` emits exactly these 18 keys in this order:

| # | Key | Type | Meaning |
|---|---|---|---|
| 1 | `sequence` | `int` | 1-based monotonic counter over the model's stream |
| 2 | `event` | `str` | one `EVENT_*` constant |
| 3 | `object_id` | `int \| None` | item the event refers to (`None` for a perception-only `ASSESS`) |
| 4 | `sim_time_s` | `float` | simulated time supplied by the caller (no wall clock) |
| 5 | `C_flat` | `float` | surface flatness of the event |
| 6 | `C_tilt_rad` | `float` | surface tilt in radians |
| 7 | `C_tilt` | `float` | clipped normalised tilt cost |
| 8 | `attachment_probability` | `float` | D08 seal probability for this surface and configuration |
| 9 | `passes_hard_gate` | `bool` | hard-gate outcome |
| 10 | `gate_reason` | `str` | one `GATE_REASON_*` constant |
| 11 | `seal_sample` | `float \| None` | uniform sample drawn for an attach attempt, else `None` |
| 12 | `attached` | `bool` | attachment state **after** the event |
| 13 | `constraint_anchored` | `bool` | `True` only when this event created a PyBullet constraint |
| 14 | `constraint_id` | `int \| None` | constraint created (attach) or removed (slip/release/anchor-lost) |
| 15 | `slip_hazard_per_s` | `float \| None` | effective hazard on a `SLIP` record |
| 16 | `slip_probability` | `float \| None` | `-expm1(-hazard * dt)` on a `SLIP` record |
| 17 | `slip_sample` | `float \| None` | uniform sample that triggered the slip |
| 18 | `dt_s` | `float \| None` | timestep of the `SLIP` step |

Event field rules:

| Event | `seal_sample` | `attached` | `constraint_anchored` | `constraint_id` | slip fields |
|---|---|---|---|---|---|
| `ASSESS` | `None` | current state | `False` | `None` | `None` |
| `ATTACH_ATTEMPT` | sample or `None` (hard-gate rejects draw none) | `True` iff anchored | `True` iff anchored | new id or `None` | `None` |
| `SLIP` | `None` | `False` | `False` | removed id or `None` | all four set |
| `RELEASE` | `None` | `False` | `False` | removed id or `None` | `None` |
| `ANCHOR_LOST` | `None` | `False` | `False` | lost id or `None` | `None` |

### 2.5 `AttachResult` (frozen dataclass)

| Field | Type | Meaning |
|---|---|---|
| `attached` | `bool` | `True` only when the backend anchored the item |
| `assessment` | `SurfaceAssessment` | the gate result that drove the attempt |
| `gate_reason` | `str` | `ANCHORED` on success, else `FLATNESS_BELOW_MIN` / `TILT_ABOVE_MAX` / `SEAL_SAMPLE_FAILED` / `ANCHOR_FAILED` |
| `seal_sample` | `float \| None` | the drawn sample (`None` when the hard gate rejected) |
| `constraint_anchored` | `bool` | mirror of `attached` |
| `constraint_id` | `int \| None` | created constraint id |
| `record` | `ComplianceTelemetryRecord` | the row appended for this attempt |

### 2.6 `SlipEvent` (frozen dataclass)

`object_id`, `dt_s`, `sim_time_s`, `slip_hazard_per_s`, `slip_probability`, `slip_sample`, `released` (whether the backend was asked to remove the constraint) and `record`.

### 2.7 `ComplianceSummary` (frozen dataclass)

`record_count`, `assess_records`, `attach_attempts`, `attachments_anchored`, `attach_rejections` (sum of the four rejection reasons), `flatness_rejections`, `tilt_rejections`, `seal_sample_failures`, `anchor_failures`, `slips`, `releases`, `anchor_lost_events`. `to_dict()` emits the fields in that order.

### 2.8 `CompliancePayload` (frozen dataclass)

`to_dict()` key order: `schema_version`, `config` (`min_flatness`, `max_tilt_rad`, `slip_hazard_per_s`), `summary`, `records` (list of record dicts), `telemetry_sha256`. `to_json()` uses `json.dumps(..., separators=(",", ":"), sort_keys=False)`.

`telemetry_sha256` = SHA-256 hex digest of the compact JSON of the record list only (so the digest is independent of the schema/summary wrapper).

### 2.9 `ProbeCriterion`, `ProbeScenario`, `ComplianceProbeResult`

- `ProbeCriterion(name, passed, evidence)` - one named probe check and its measured evidence.
- `ProbeScenario(name, seed, C_flat, C_tilt_rad, C_tilt, attachment_probability, gate_reason, seal_sample, attached, constraint_anchored, slip_step, steps)` - one row of the probe matrix.
- `ComplianceProbeResult(schema_version, seed, config, scenarios, criteria, payload, verdict)`; `verdict_passed` is `verdict == "PASS"`, and `verdict` is `PASS` only when every criterion passed.

## 3. Validation Rules

| Input | Rule | Failure |
|---|---|---|
| `ComplianceConfig.gripper` | `isinstance(..., GripperConfig)` | `ValueError` |
| `SuctionComplianceModel(gripper=...)` | `try_attach` and `release` callable, `is_attached` present | `TypeError` |
| `SuctionComplianceModel(config=..., rng=...)` | `ComplianceConfig` / `random.Random` or `None` | `TypeError` |
| backend `config` vs `ComplianceConfig.gripper` | must be equal when the backend exposes a `GripperConfig` | `ValueError` |
| `SurfaceQualityInput` | D08 rules (`C_flat in [0,1]`, `C_tilt_rad in [0,pi]`, finite) | `ValueError` |
| `object_id` | `int` and not `bool` | `TypeError` |
| `sim_time_s` | real number, finite, `>= 0` | `ValueError` (non-numeric: `TypeError`) |
| `dt` (attached `step`) | real number, finite, `> 0` | `ValueError` |
| duplicate attach | `attempt_attach` while the backend is still attached | `RuntimeError` |
| probe `seed` | `int` and not `bool` | `ValueError` |
| writer destination | must not be a directory and its parent must be creatable | `OSError` |
| writer `result` | `ComplianceProbeResult`, `CompliancePayload` or `None` | `ValueError` |
| `pytest_pass_count` / `pytest_total` | `int >= 0` and `pass <= total` | `ValueError` |

## 4. Artifact Contracts

- **JSON payload** (`runs/suction/d31_suction_compliance.json`): the `CompliancePayload.to_json()` bytes of the probe result, written UTF-8; relative paths resolve against the repository root and the parent directory is created; an existing directory destination raises `OSError`.
- **Markdown report** (`simulation/reports/d31_suction_compliance_report.md`): deterministic render of the probe result with fixed sections - header/meta line, Executive Summary, Model Parameters, Telemetry Schema, Probe Matrix, Probe Criteria & Verdict, Edge-Case Checks, Pytest Verification, Scope & Boundaries. Measured values come from the probe result; the pytest counts are optional inputs (the report states that the exact count must be supplied when absent).

