# API Contract: Task D31 - Suction Compliance Model (`simulation/suction_compliance.py`)

**Feature**: `023-d31-suction-compliance` | **Date**: 2026-12-25 | **Schema**: `1.0` | **Consumer**: Reza (D31 DB log), Gate 7 evidence

All names below are public through `simulation.suction_compliance.__all__`. The module imports only the standard library plus `simulation.sim_gripper`; PyBullet is reached exclusively through the injected anchor backend (the D08 `SuctionGripper`).

## 1. Anchor backend protocol (duck-typed, satisfied by the unchanged D08 `SuctionGripper`)

| Member | Signature / type | Contract |
|---|---|---|
| `try_attach` | `(object_id: int, C_flat: float, C_tilt_rad: float) -> bool` | creates the PyBullet `JOINT_FIXED` constraint; returns `True` on success |
| `release` | `() -> None` | removes the active constraint; idempotent |
| `is_attached` | `bool` (property or attribute) | `True` while a constraint is active |
| `constraint_id` | `int \| None` (property or attribute) | id of the active constraint |
| `config` | `GripperConfig` (optional) | when present it must equal the model's `ComplianceConfig.gripper` |

The model always calls `try_attach(object_id, 1.0, 0.0)`, whose D08 seal probability is exactly `1.0`, so the D08 gate can never re-sample a decision the compliance model already made.

## 2. Signatures

```python
class SuctionComplianceModel:
    def __init__(
        self,
        gripper: AnchorBackend,
        config: ComplianceConfig | None = None,
        rng: random.Random | None = None,
    ) -> None: ...

    @property
    def is_attached(self) -> bool: ...
    @property
    def held_object_id(self) -> int | None: ...
    @property
    def telemetry(self) -> tuple[ComplianceTelemetryRecord, ...]: ...

    def assess(self, quality: SurfaceQualityInput) -> SurfaceAssessment: ...
    def record_surface_quality(
        self,
        quality: SurfaceQualityInput,
        *,
        object_id: int | None = None,
        sim_time_s: float = 0.0,
    ) -> ComplianceTelemetryRecord: ...
    def attempt_attach(
        self,
        object_id: int,
        quality: SurfaceQualityInput,
        *,
        sim_time_s: float = 0.0,
    ) -> AttachResult: ...
    def step(self, dt: float, *, sim_time_s: float = 0.0) -> SlipEvent | None: ...
    def release(self, *, sim_time_s: float = 0.0) -> bool: ...
    def telemetry_digest(self) -> str: ...
    def payload(self) -> CompliancePayload: ...

def telemetry_digest(records: Iterable[ComplianceTelemetryRecord]) -> str: ...
def summarize_records(records: Iterable[ComplianceTelemetryRecord]) -> ComplianceSummary: ...
def run_compliance_probe(*, seed: int = DEFAULT_PROBE_SEED) -> ComplianceProbeResult: ...
def write_compliance_json(
    path: str | Path = SUCTION_COMPLIANCE_JSON_PATH,
    *,
    result: ComplianceProbeResult | CompliancePayload | None = None,
    seed: int = DEFAULT_PROBE_SEED,
) -> Path: ...
def write_compliance_report(
    path: str | Path = SUCTION_COMPLIANCE_REPORT_PATH,
    *,
    result: ComplianceProbeResult | None = None,
    seed: int = DEFAULT_PROBE_SEED,
    json_path: str | Path | None = None,
    pytest_pass_count: int | None = None,
    pytest_total: int | None = None,
) -> Path: ...
```

## 3. Behavioural contract

### 3.1 `assess(quality)`

- Pure, deterministic, no RNG draw, no telemetry record.
- `C_tilt = min(1.0, C_tilt_rad / max_tilt_rad)`.
- `attachment_probability = SuctionGripper.attachment_probability(quality, config.gripper)` (exact float identity).
- `gate_reason`: `FLATNESS_BELOW_MIN` if `C_flat <= min_flatness`; else `TILT_ABOVE_MAX` if `C_tilt_rad >= max_tilt_rad`; else `ACCEPTED`.
- `passes_hard_gate == (gate_reason == "ACCEPTED")`.
- Raises `TypeError` when `quality` is not a `SurfaceQualityInput`; `ValueError` propagates from D08 for out-of-range numbers.

### 3.2 `record_surface_quality(quality, *, object_id=None, sim_time_s=0.0)`

- Appends one `ASSESS` record (`seal_sample=None`, `constraint_anchored=False`, `constraint_id=None`, slip fields `None`, `attached` = current attachment state) and returns it.
- `object_id` may be `None`; a non-`int`/`bool` raises `TypeError`.

### 3.3 `attempt_attach(object_id, quality, *, sim_time_s=0.0)`

1. Validates `object_id` (`int`, not `bool` -> `TypeError`), `quality` (`TypeError`), `sim_time_s` (`ValueError`/`TypeError`).
2. If the model holds an item and the backend is still attached: raises `RuntimeError` and appends **nothing**. If the model holds an item but the backend is no longer attached, an `ANCHOR_LOST` record is appended first and the attempt continues.
3. Runs `assess(quality)`.
   - Hard-gate rejection: appends one `ATTACH_ATTEMPT` record with `gate_reason` = `FLATNESS_BELOW_MIN` / `TILT_ABOVE_MAX`, `seal_sample=None`, `attached=False`, `constraint_anchored=False`; **no RNG draw**; returns `AttachResult(attached=False, ...)`.
4. Draws exactly one `seal_sample = rng.random()`.
   - `seal_sample >= attachment_probability`: appends one `ATTACH_ATTEMPT` record with `gate_reason="SEAL_SAMPLE_FAILED"`, the sample and the probability; backend is **not** called.
5. Calls the backend exactly once as `try_attach(object_id, 1.0, 0.0)`.
   - Backend returns `False` or raises: appends `gate_reason="ANCHOR_FAILED"`, `attached=False`, `constraint_anchored=False`; returns `AttachResult(attached=False, ...)`.
   - Backend returns `True`: appends `gate_reason="ANCHORED"`, `attached=True`, `constraint_anchored=True`, `constraint_id` = backend `constraint_id` when it is an `int`, else `None`.

### 3.4 `step(dt, *, sim_time_s=0.0)`

- Not holding an item -> returns `None`; no RNG draw, no record, `dt` not validated.
- Holding an item but the backend is no longer attached -> appends one `ANCHOR_LOST` record (`constraint_id` = last known id), clears the hold, returns `None`.
- Otherwise validates `dt` (real, finite, `> 0`) and `sim_time_s`; `hazard = slip_hazard_per_s * (1 - attachment_probability)`; `slip_probability = -math.expm1(-hazard * dt)`; `slip_sample = rng.random()`.
- `slip_sample < slip_probability` -> calls backend `release()`, appends one `SLIP` record (`attached=False`, `constraint_anchored=False`, `constraint_id` = removed id, all four slip fields set), clears the hold and returns `SlipEvent(released=True, ...)`.
- Otherwise returns `None` and appends nothing.
- `attachment_probability == 1.0` gives `hazard == 0.0` and `slip_probability == 0.0`, so a perfect seal never slips.

### 3.5 `release(*, sim_time_s=0.0)`

- Not holding -> returns `False`, appends nothing (idempotent, no backend call).
- Holding -> calls backend `release()`, appends one `RELEASE` record, clears the hold, returns `True`.

## 4. JSON payload contract (schema `1.0`)

```json
{"schema_version":"1.0",
 "config":{"min_flatness":0.6,"max_tilt_rad":0.5236,"slip_hazard_per_s":0.2},
 "summary":{"record_count":0,"assess_records":0,"attach_attempts":0,
            "attachments_anchored":0,"attach_rejections":0,"flatness_rejections":0,
            "tilt_rejections":0,"seal_sample_failures":0,"anchor_failures":0,
            "slips":0,"releases":0,"anchor_lost_events":0},
 "records":[{"sequence":1,"event":"ASSESS", "...": "18 keys in RECORD_FIELD_ORDER"}],
 "telemetry_sha256":"<64 hex>"}
```

- Compact JSON (`separators=(",", ":")`, `sort_keys=False`, no trailing newline), UTF-8.
- `telemetry_sha256` = SHA-256 over the compact JSON of `records` only.
- `RECORD_FIELD_ORDER` = `("sequence","event","object_id","sim_time_s","C_flat","C_tilt_rad","C_tilt","attachment_probability","passes_hard_gate","gate_reason","seal_sample","attached","constraint_anchored","constraint_id","slip_hazard_per_s","slip_probability","slip_sample","dt_s")`.

## 5. Probe and artifacts

- `run_compliance_probe(seed=...)` executes the fixed script twice with `seed` and once with `seed + 1`; `verdict` is `PASS` only when every `ProbeCriterion` passes. Criteria names: `perfect_surface_accepts_and_anchors`, `flatness_gate_named`, `tilt_gate_named`, `probability_matches_d08`, `probability_monotonic`, `marginal_sampling_matches_probability`, `perfect_seal_never_slips`, `degraded_seal_slips`, `zero_hazard_never_slips`, `telemetry_deterministic`, `seed_changes_digest_not_gates`.
- `write_compliance_json(...)` writes the compact payload bytes to a path inside the repository root (default `runs/suction/d31_suction_compliance.json`).
- `write_compliance_report(...)` renders the Markdown report (default `simulation/reports/d31_suction_compliance_report.md`); `pytest_pass_count`/`pytest_total` are optional and the report says so when they are absent.

## 6. Error contract

| Situation | Raised |
|---|---|
| `ComplianceConfig.gripper` is not a `GripperConfig` | `ValueError` |
| backend missing `try_attach` / `release` / `is_attached` | `TypeError` |
| `config` is not a `ComplianceConfig` / `rng` is not a `random.Random` | `TypeError` |
| backend `GripperConfig` differs from `ComplianceConfig.gripper` | `ValueError` |
| `quality` is not a `SurfaceQualityInput` | `TypeError` |
| invalid `C_flat` / `C_tilt_rad` values | `ValueError` (from D08) |
| `object_id` not an `int` (or is a `bool`) | `TypeError` |
| `sim_time_s` non-numeric / negative / non-finite | `TypeError` / `ValueError` |
| `dt` non-numeric / non-finite / `<= 0` while attached | `TypeError` / `ValueError` |
| `attempt_attach` while still attached | `RuntimeError` |
| probe `seed` not an `int` (or is a `bool`) | `ValueError` |
| writer destination is a directory or its directory cannot be created | `OSError` |
| writer `result` is not a probe result / payload / `None` | `ValueError` |
| invalid `pytest_pass_count` / `pytest_total` | `ValueError` |

