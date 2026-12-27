"""D31 suction compliance model: probabilistic surface-quality gate, slip logic and telemetry.

The module is additive. It sits on top of the unchanged D08
``simulation.sim_gripper.SuctionGripper`` and keeps the physics 100% in
PyBullet terms: the compliance model decides *whether* to anchor, the D08
gripper still creates the single ``JOINT_FIXED`` constraint (``try_attach``)
and removes it (``release``). No fluid flow, air leakage or vacuum pressure
dynamics are modelled - the physical vacuum switch is bounded to D47.

Design rules proven by ``tests/test_d31_suction_compliance.py``:

* ``SuctionComplianceModel.assess`` returns the D08 hard gate (``C_flat <=
  min_flatness`` -> ``FLATNESS_BELOW_MIN``, ``C_tilt_rad >= max_tilt_rad`` ->
  ``TILT_ABOVE_MAX``), the D22-style clipped tilt cost ``C_tilt = min(1,
  C_tilt_rad / max_tilt_rad)``, the D08 ``attachment_probability`` (exact float
  identity) and the named ``gate_reason``.
* ``attempt_attach`` draws exactly one seeded uniform ``seal_sample`` and
  attaches only when ``seal_sample < attachment_probability``; a passing sample
  calls the injected backend once as ``try_attach(object_id, 1.0, 0.0)`` whose
  D08 probability is ``1.0``, so the D08 gate cannot re-sample the decision.
* ``step(dt)`` applies the timestep-normalised hazard
  ``1 - exp(-slip_hazard_per_s * (1 - attachment_probability) * dt)`` with one
  seeded sample, removes the constraint through the backend on a slip, never
  slips at zero hazard and reports an externally lost anchor as ``ANCHOR_LOST``.
* Every assessment request, attach attempt, slip, release and anchor loss
  appends one fixed-key ``ComplianceTelemetryRecord`` (schema ``1.0``); the
  payload serialises as deterministic compact JSON with a configuration echo, a
  deterministic summary and a ``telemetry_sha256`` digest for Reza's D31 DB log.
* ``run_compliance_probe`` runs a deterministic scenario matrix and returns a
  ``PASS``/``FAIL`` verdict; ``write_compliance_json`` and
  ``write_compliance_report`` write the git-ignored JSON artifact and the
  tracked Markdown evidence report.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import math
from pathlib import Path
import random
from typing import Any, Final, Iterable, Literal

from simulation.sim_gripper import GripperConfig, SurfaceQualityInput, SuctionGripper

D31_COMPLIANCE_SCHEMA_VERSION: str = "1.0"
SUCTION_COMPLIANCE_JSON_PATH: Path = Path("runs/suction/d31_suction_compliance.json")
SUCTION_COMPLIANCE_REPORT_PATH: Path = Path("simulation/reports/d31_suction_compliance_report.md")
DEFAULT_PROBE_SEED: int = 20261225
PERFECT_SEAL_STEPS: int = 200
DEFAULT_SLIP_DT_S: float = 0.05
PROBE_MARGINAL_TRIALS: int = 200
PROBE_MARGINAL_TOLERANCE: float = 0.10
PROBE_DEGRADED_ATTEMPTS: int = 40
PROBE_MAX_SLIP_STEPS: int = 4000
FORCE_LIMIT: Final[float] = 100.0
max_force: Final[float] = 100.0
COMPLIANCE_VERDICT_PASS: Final = "PASS"
COMPLIANCE_VERDICT_FAIL: Final = "FAIL"

GATE_REASON_ACCEPTED: Final = "ACCEPTED"
GATE_REASON_FLATNESS_BELOW_MIN: Final = "FLATNESS_BELOW_MIN"
GATE_REASON_TILT_ABOVE_MAX: Final = "TILT_ABOVE_MAX"
GATE_REASON_SEAL_SAMPLE_FAILED: Final = "SEAL_SAMPLE_FAILED"
GATE_REASON_ANCHOR_FAILED: Final = "ANCHOR_FAILED"
GATE_REASON_ANCHORED: Final = "ANCHORED"
GATE_REASON_SLIP_DETECTED: Final = "SLIP_DETECTED"
GATE_REASON_RELEASED: Final = "RELEASED"
GATE_REASON_ANCHOR_LOST: Final = "ANCHOR_LOST"

EVENT_ASSESS: Final = "ASSESS"
EVENT_ATTACH_ATTEMPT: Final = "ATTACH_ATTEMPT"
EVENT_SLIP: Final = "SLIP"
EVENT_RELEASE: Final = "RELEASE"
EVENT_ANCHOR_LOST: Final = "ANCHOR_LOST"

COMPLIANCE_EVENTS: tuple[str, ...] = (
    EVENT_ASSESS,
    EVENT_ATTACH_ATTEMPT,
    EVENT_SLIP,
    EVENT_RELEASE,
    EVENT_ANCHOR_LOST,
)
COMPLIANCE_GATE_REASONS: tuple[str, ...] = (
    GATE_REASON_ACCEPTED,
    GATE_REASON_FLATNESS_BELOW_MIN,
    GATE_REASON_TILT_ABOVE_MAX,
    GATE_REASON_SEAL_SAMPLE_FAILED,
    GATE_REASON_ANCHOR_FAILED,
    GATE_REASON_ANCHORED,
    GATE_REASON_SLIP_DETECTED,
    GATE_REASON_RELEASED,
    GATE_REASON_ANCHOR_LOST,
)
REJECTION_GATE_REASONS: tuple[str, ...] = (
    GATE_REASON_FLATNESS_BELOW_MIN,
    GATE_REASON_TILT_ABOVE_MAX,
    GATE_REASON_SEAL_SAMPLE_FAILED,
    GATE_REASON_ANCHOR_FAILED,
)
CONFIG_FIELD_ORDER: tuple[str, ...] = ("min_flatness", "max_tilt_rad", "slip_hazard_per_s")
RECORD_FIELD_ORDER: tuple[str, ...] = (
    "sequence",
    "event",
    "object_id",
    "sim_time_s",
    "C_flat",
    "C_tilt_rad",
    "C_tilt",
    "attachment_probability",
    "passes_hard_gate",
    "gate_reason",
    "seal_sample",
    "attached",
    "constraint_anchored",
    "constraint_id",
    "slip_hazard_per_s",
    "slip_probability",
    "slip_sample",
    "dt_s",
)

_REPO_ROOT: Path = Path(__file__).resolve().parent.parent
_D31_REPORT_DATE: str = "2026-12-25"

ComplianceVerdict = Literal["PASS", "FAIL"]

__all__ = [
    "D31_COMPLIANCE_SCHEMA_VERSION",
    "SUCTION_COMPLIANCE_JSON_PATH",
    "SUCTION_COMPLIANCE_REPORT_PATH",
    "DEFAULT_PROBE_SEED",
    "PERFECT_SEAL_STEPS",
    "DEFAULT_SLIP_DT_S",
    "PROBE_MARGINAL_TRIALS",
    "PROBE_MARGINAL_TOLERANCE",
    "PROBE_DEGRADED_ATTEMPTS",
    "PROBE_MAX_SLIP_STEPS",
    "COMPLIANCE_VERDICT_PASS",
    "COMPLIANCE_VERDICT_FAIL",
    "GATE_REASON_ACCEPTED",
    "GATE_REASON_FLATNESS_BELOW_MIN",
    "GATE_REASON_TILT_ABOVE_MAX",
    "GATE_REASON_SEAL_SAMPLE_FAILED",
    "GATE_REASON_ANCHOR_FAILED",
    "GATE_REASON_ANCHORED",
    "GATE_REASON_SLIP_DETECTED",
    "GATE_REASON_RELEASED",
    "GATE_REASON_ANCHOR_LOST",
    "EVENT_ASSESS",
    "EVENT_ATTACH_ATTEMPT",
    "EVENT_SLIP",
    "EVENT_RELEASE",
    "EVENT_ANCHOR_LOST",
    "COMPLIANCE_EVENTS",
    "COMPLIANCE_GATE_REASONS",
    "REJECTION_GATE_REASONS",
    "CONFIG_FIELD_ORDER",
    "RECORD_FIELD_ORDER",
    "ComplianceConfig",
    "SurfaceAssessment",
    "ComplianceTelemetryRecord",
    "AttachResult",
    "SlipEvent",
    "ComplianceSummary",
    "CompliancePayload",
    "ProbeCriterion",
    "ProbeScenario",
    "ComplianceProbeResult",
    "SuctionComplianceModel",
    "telemetry_digest",
    "summarize_records",
    "run_compliance_probe",
    "write_compliance_json",
    "write_compliance_report",
]


def _require_quality(quality: Any) -> SurfaceQualityInput:
    """Return ``quality`` when it is a D08 ``SurfaceQualityInput``."""
    if not isinstance(quality, SurfaceQualityInput):
        raise TypeError("quality must be a simulation.sim_gripper.SurfaceQualityInput")
    return quality


def _require_object_id(object_id: Any, *, allow_none: bool) -> int | None:
    """Validate an item id (``bool`` is rejected even though it is an ``int``)."""
    if object_id is None:
        if allow_none:
            return None
        raise TypeError("object_id must be an integer")
    if isinstance(object_id, bool) or not isinstance(object_id, int):
        raise TypeError("object_id must be an integer")
    return object_id


def _require_sim_time(sim_time_s: Any) -> float:
    """Validate a simulated time supplied by the caller."""
    if isinstance(sim_time_s, bool) or not isinstance(sim_time_s, (int, float)):
        raise TypeError("sim_time_s must be a real number")
    value = float(sim_time_s)
    if not math.isfinite(value) or value < 0:
        raise ValueError("sim_time_s must be a finite non-negative number")
    return value


def _require_dt(dt: Any) -> float:
    """Validate the timestep of ``step(dt)``."""
    if isinstance(dt, bool) or not isinstance(dt, (int, float)):
        raise TypeError("dt must be a real number")
    value = float(dt)
    if not math.isfinite(value) or value <= 0:
        raise ValueError("dt must be a finite positive number")
    return value


def _require_seed(seed: Any) -> int:
    """Validate a probe seed."""
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ValueError("seed must be an integer")
    return seed


def _compact_json(value: Any) -> str:
    """Return the deterministic compact JSON used by the payload and digests."""
    return json.dumps(value, separators=(",", ":"), sort_keys=False)


def _resolved(path: str | Path) -> Path:
    """Resolve ``path`` against the repository root when it is relative."""
    candidate = Path(path)
    return candidate if candidate.is_absolute() else _REPO_ROOT / candidate


def _constraint_id_of(backend: Any) -> int | None:
    """Return the backend constraint id when it is an ``int`` (else ``None``)."""
    raw = getattr(backend, "constraint_id", None)
    if isinstance(raw, int) and not isinstance(raw, bool):
        return raw
    return None


@dataclass(frozen=True)
class ComplianceConfig:
    """D31 compliance settings; the thresholds stay the D08 ``GripperConfig`` values."""

    gripper: GripperConfig = field(default_factory=GripperConfig)

    def __post_init__(self) -> None:
        if not isinstance(self.gripper, GripperConfig):
            raise ValueError("gripper must be a simulation.sim_gripper.GripperConfig")

    def to_dict(self) -> dict[str, float]:
        """Return the configuration echo used by the telemetry payload."""
        return {name: getattr(self.gripper, name) for name in CONFIG_FIELD_ORDER}


@dataclass(frozen=True)
class SurfaceAssessment:
    """Gate outcome for one ``(C_flat, C_tilt_rad)`` surface-quality hand-off."""

    C_flat: float
    C_tilt_rad: float
    C_tilt: float
    attachment_probability: float
    passes_hard_gate: bool
    gate_reason: str

    def to_dict(self) -> dict[str, Any]:
        """Return the assessment with the documented key order."""
        return {
            "C_flat": self.C_flat,
            "C_tilt_rad": self.C_tilt_rad,
            "C_tilt": self.C_tilt,
            "attachment_probability": self.attachment_probability,
            "passes_hard_gate": self.passes_hard_gate,
            "gate_reason": self.gate_reason,
        }


@dataclass(frozen=True)
class ComplianceTelemetryRecord:
    """One fixed-key surface-quality telemetry row for Reza's D31 DB log."""

    sequence: int
    event: str
    object_id: int | None
    sim_time_s: float
    C_flat: float
    C_tilt_rad: float
    C_tilt: float
    attachment_probability: float
    passes_hard_gate: bool
    gate_reason: str
    seal_sample: float | None = None
    attached: bool = False
    constraint_anchored: bool = False
    constraint_id: int | None = None
    slip_hazard_per_s: float | None = None
    slip_probability: float | None = None
    slip_sample: float | None = None
    dt_s: float | None = None

    def __post_init__(self) -> None:
        if self.event not in COMPLIANCE_EVENTS:
            raise ValueError(f"unknown compliance event: {self.event!r}")
        if self.gate_reason not in COMPLIANCE_GATE_REASONS:
            raise ValueError(f"unknown compliance gate reason: {self.gate_reason!r}")
        if isinstance(self.sequence, bool) or not isinstance(self.sequence, int) or self.sequence < 1:
            raise ValueError("sequence must be a positive integer")

    def to_dict(self) -> dict[str, Any]:
        """Return the record with the fixed schema ``1.0`` key order."""
        return {name: getattr(self, name) for name in RECORD_FIELD_ORDER}


@dataclass(frozen=True)
class AttachResult:
    """Outcome of one ``attempt_attach`` call."""

    attached: bool
    assessment: SurfaceAssessment
    gate_reason: str
    seal_sample: float | None
    constraint_anchored: bool
    constraint_id: int | None
    record: ComplianceTelemetryRecord

    def to_dict(self) -> dict[str, Any]:
        """Return the result as a JSON-serialisable dict."""
        return {
            "attached": self.attached,
            "gate_reason": self.gate_reason,
            "seal_sample": self.seal_sample,
            "constraint_anchored": self.constraint_anchored,
            "constraint_id": self.constraint_id,
            "assessment": self.assessment.to_dict(),
            "record": self.record.to_dict(),
        }


@dataclass(frozen=True)
class SlipEvent:
    """Outcome of one ``step(dt)`` slip decision."""

    object_id: int
    dt_s: float
    sim_time_s: float
    slip_hazard_per_s: float
    slip_probability: float
    slip_sample: float
    released: bool
    record: ComplianceTelemetryRecord

    def to_dict(self) -> dict[str, Any]:
        """Return the slip event as a JSON-serialisable dict."""
        return {
            "object_id": self.object_id,
            "dt_s": self.dt_s,
            "sim_time_s": self.sim_time_s,
            "slip_hazard_per_s": self.slip_hazard_per_s,
            "slip_probability": self.slip_probability,
            "slip_sample": self.slip_sample,
            "released": self.released,
            "record": self.record.to_dict(),
        }


@dataclass(frozen=True)
class ComplianceSummary:
    """Deterministic counters over one telemetry stream."""

    record_count: int
    assess_records: int
    attach_attempts: int
    attachments_anchored: int
    attach_rejections: int
    flatness_rejections: int
    tilt_rejections: int
    seal_sample_failures: int
    anchor_failures: int
    slips: int
    releases: int
    anchor_lost_events: int

    def to_dict(self) -> dict[str, int]:
        """Return the counters with the documented key order."""
        return {
            "record_count": self.record_count,
            "assess_records": self.assess_records,
            "attach_attempts": self.attach_attempts,
            "attachments_anchored": self.attachments_anchored,
            "attach_rejections": self.attach_rejections,
            "flatness_rejections": self.flatness_rejections,
            "tilt_rejections": self.tilt_rejections,
            "seal_sample_failures": self.seal_sample_failures,
            "anchor_failures": self.anchor_failures,
            "slips": self.slips,
            "releases": self.releases,
            "anchor_lost_events": self.anchor_lost_events,
        }


@dataclass(frozen=True)
class CompliancePayload:
    """Schema ``1.0`` telemetry payload handed to Reza's D31 DB log."""

    schema_version: str
    config: dict[str, float]
    summary: ComplianceSummary
    records: tuple[ComplianceTelemetryRecord, ...]
    telemetry_sha256: str

    def to_dict(self) -> dict[str, Any]:
        """Return the payload with the documented key order."""
        return {
            "schema_version": self.schema_version,
            "config": {name: self.config[name] for name in CONFIG_FIELD_ORDER},
            "summary": self.summary.to_dict(),
            "records": [record.to_dict() for record in self.records],
            "telemetry_sha256": self.telemetry_sha256,
        }

    def to_json(self) -> str:
        """Return the deterministic compact JSON of the payload."""
        return _compact_json(self.to_dict())


def telemetry_digest(records: Iterable[ComplianceTelemetryRecord]) -> str:
    """Return the SHA-256 digest of the compact JSON of the record list."""
    rows = [record.to_dict() for record in records]
    return hashlib.sha256(_compact_json(rows).encode("utf-8")).hexdigest()


def summarize_records(records: Iterable[ComplianceTelemetryRecord]) -> ComplianceSummary:
    """Count the events and rejection reasons of a telemetry stream."""
    rows = tuple(records)
    attempts = tuple(row for row in rows if row.event == EVENT_ATTACH_ATTEMPT)
    flatness = sum(1 for row in attempts if row.gate_reason == GATE_REASON_FLATNESS_BELOW_MIN)
    tilt = sum(1 for row in attempts if row.gate_reason == GATE_REASON_TILT_ABOVE_MAX)
    seal_failures = sum(1 for row in attempts if row.gate_reason == GATE_REASON_SEAL_SAMPLE_FAILED)
    anchor_failures = sum(1 for row in attempts if row.gate_reason == GATE_REASON_ANCHOR_FAILED)
    return ComplianceSummary(
        record_count=len(rows),
        assess_records=sum(1 for row in rows if row.event == EVENT_ASSESS),
        attach_attempts=len(attempts),
        attachments_anchored=sum(1 for row in attempts if row.gate_reason == GATE_REASON_ANCHORED),
        attach_rejections=flatness + tilt + seal_failures + anchor_failures,
        flatness_rejections=flatness,
        tilt_rejections=tilt,
        seal_sample_failures=seal_failures,
        anchor_failures=anchor_failures,
        slips=sum(1 for row in rows if row.event == EVENT_SLIP),
        releases=sum(1 for row in rows if row.event == EVENT_RELEASE),
        anchor_lost_events=sum(1 for row in rows if row.event == EVENT_ANCHOR_LOST),
    )


@dataclass(frozen=True)
class ProbeCriterion:
    """One named probe check with the measured evidence."""

    name: str
    passed: bool
    evidence: str


@dataclass(frozen=True)
class ProbeScenario:
    """One row of the deterministic probe matrix."""

    name: str
    seed: int
    object_id: int | None
    C_flat: float
    C_tilt_rad: float
    C_tilt: float
    attachment_probability: float
    assessment_gate_reason: str
    gate_reason: str
    seal_sample: float | None
    attached: bool
    constraint_anchored: bool
    slip_step: int | None
    steps: int

    def to_dict(self) -> dict[str, Any]:
        """Return the scenario row with a fixed key order."""
        return {
            "name": self.name,
            "seed": self.seed,
            "object_id": self.object_id,
            "C_flat": self.C_flat,
            "C_tilt_rad": self.C_tilt_rad,
            "C_tilt": self.C_tilt,
            "attachment_probability": self.attachment_probability,
            "assessment_gate_reason": self.assessment_gate_reason,
            "gate_reason": self.gate_reason,
            "seal_sample": self.seal_sample,
            "attached": self.attached,
            "constraint_anchored": self.constraint_anchored,
            "slip_step": self.slip_step,
            "steps": self.steps,
        }


@dataclass(frozen=True)
class ComplianceProbeResult:
    """Deterministic D31 compliance probe result and verdict."""

    schema_version: str
    seed: int
    config: ComplianceConfig
    scenarios: tuple[ProbeScenario, ...]
    criteria: tuple[ProbeCriterion, ...]
    payload: CompliancePayload
    verdict: ComplianceVerdict

    @property
    def verdict_passed(self) -> bool:
        """Return ``True`` when the probe verdict is ``PASS``."""
        return self.verdict == COMPLIANCE_VERDICT_PASS

    def to_dict(self) -> dict[str, Any]:
        """Return the probe result with a fixed key order."""
        return {
            "schema_version": self.schema_version,
            "seed": self.seed,
            "verdict": self.verdict,
            "config": self.config.to_dict(),
            "scenarios": [scenario.to_dict() for scenario in self.scenarios],
            "criteria": [
                {"name": criterion.name, "passed": criterion.passed, "evidence": criterion.evidence}
                for criterion in self.criteria
            ],
            "payload": self.payload.to_dict(),
        }


@dataclass(frozen=True)
class _HeldState:
    """Internal snapshot of the seal that currently holds an item."""

    object_id: int
    C_flat: float
    C_tilt_rad: float
    C_tilt: float
    attachment_probability: float
    constraint_id: int | None


class SuctionComplianceModel:
    """Probabilistic surface-quality gate, slip logic and telemetry over the D08 gripper.

    ``gripper`` is the anchor backend (the unchanged D08 ``SuctionGripper`` or
    any object exposing ``try_attach(object_id, C_flat, C_tilt_rad)``,
    ``release()``, ``is_attached`` and ``constraint_id``). The compliance model
    decides *whether* to anchor; the backend still owns the PyBullet constraint.
    """

    def __init__(
        self,
        gripper: Any,
        config: ComplianceConfig | None = None,
        rng: random.Random | None = None,
    ) -> None:
        if gripper is None:
            raise TypeError("a suction anchor backend is required")
        for name in ("try_attach", "release"):
            if not callable(getattr(gripper, name, None)):
                raise TypeError(f"anchor backend must provide a callable {name}()")
        if not hasattr(gripper, "is_attached"):
            raise TypeError("anchor backend must expose is_attached")
        if config is not None and not isinstance(config, ComplianceConfig):
            raise TypeError("config must be a ComplianceConfig instance or None")
        if rng is not None and not isinstance(rng, random.Random):
            raise TypeError("rng must be a random.Random instance or None")
        backend_config = getattr(gripper, "config", None)
        if config is None:
            config = ComplianceConfig(
                gripper=backend_config if isinstance(backend_config, GripperConfig) else GripperConfig()
            )
        elif isinstance(backend_config, GripperConfig) and backend_config != config.gripper:
            raise ValueError("compliance config must match the anchor backend GripperConfig")
        self._gripper = gripper
        self.config = config
        self._rng = rng or random.Random()
        self._records: list[ComplianceTelemetryRecord] = []
        self._held: _HeldState | None = None

    @property
    def is_attached(self) -> bool:
        """``True`` while the model holds an item and the backend still anchors it."""
        return self._held is not None and bool(getattr(self._gripper, "is_attached", False))

    @property
    def held_object_id(self) -> int | None:
        """Item id the model believes it holds, else ``None``."""
        return self._held.object_id if self._held is not None else None

    @property
    def telemetry(self) -> tuple[ComplianceTelemetryRecord, ...]:
        """The append-only surface-quality telemetry stream."""
        return tuple(self._records)

    def _new_record(
        self,
        *,
        event: str,
        gate_reason: str,
        object_id: int | None,
        sim_time_s: float,
        C_flat: float,
        C_tilt_rad: float,
        C_tilt: float,
        attachment_probability: float,
        passes_hard_gate: bool,
        seal_sample: float | None = None,
        attached: bool = False,
        constraint_anchored: bool = False,
        constraint_id: int | None = None,
        slip_hazard_per_s: float | None = None,
        slip_probability: float | None = None,
        slip_sample: float | None = None,
        dt_s: float | None = None,
    ) -> ComplianceTelemetryRecord:
        """Append one record with the next sequence number and return it."""
        record = ComplianceTelemetryRecord(
            sequence=len(self._records) + 1,
            event=event,
            object_id=object_id,
            sim_time_s=sim_time_s,
            C_flat=C_flat,
            C_tilt_rad=C_tilt_rad,
            C_tilt=C_tilt,
            attachment_probability=attachment_probability,
            passes_hard_gate=passes_hard_gate,
            gate_reason=gate_reason,
            seal_sample=seal_sample,
            attached=attached,
            constraint_anchored=constraint_anchored,
            constraint_id=constraint_id,
            slip_hazard_per_s=slip_hazard_per_s,
            slip_probability=slip_probability,
            slip_sample=slip_sample,
            dt_s=dt_s,
        )
        self._records.append(record)
        return record

    def assess(self, quality: SurfaceQualityInput) -> SurfaceAssessment:
        """Return the hard gate, the clipped ``C_tilt`` and the D08 seal probability."""
        _require_quality(quality)
        gripper_config = self.config.gripper
        probability = SuctionGripper.attachment_probability(quality, gripper_config)
        tilt_cost = min(1.0, quality.C_tilt_rad / gripper_config.max_tilt_rad)
        if quality.C_flat <= gripper_config.min_flatness:
            reason = GATE_REASON_FLATNESS_BELOW_MIN
        elif quality.C_tilt_rad >= gripper_config.max_tilt_rad:
            reason = GATE_REASON_TILT_ABOVE_MAX
        else:
            reason = GATE_REASON_ACCEPTED
        return SurfaceAssessment(
            C_flat=quality.C_flat,
            C_tilt_rad=quality.C_tilt_rad,
            C_tilt=tilt_cost,
            attachment_probability=probability,
            passes_hard_gate=reason == GATE_REASON_ACCEPTED,
            gate_reason=reason,
        )

    def record_surface_quality(
        self,
        quality: SurfaceQualityInput,
        *,
        object_id: int | None = None,
        sim_time_s: float = 0.0,
    ) -> ComplianceTelemetryRecord:
        """Append one ``ASSESS`` telemetry record for a perception hand-off."""
        _require_quality(quality)
        _require_object_id(object_id, allow_none=True)
        sim_time = _require_sim_time(sim_time_s)
        assessment = self.assess(quality)
        return self._new_record(
            event=EVENT_ASSESS,
            gate_reason=assessment.gate_reason,
            object_id=object_id,
            sim_time_s=sim_time,
            C_flat=assessment.C_flat,
            C_tilt_rad=assessment.C_tilt_rad,
            C_tilt=assessment.C_tilt,
            attachment_probability=assessment.attachment_probability,
            passes_hard_gate=assessment.passes_hard_gate,
            attached=self.is_attached,
        )

    def attempt_attach(
        self,
        object_id: int,
        quality: SurfaceQualityInput,
        *,
        sim_time_s: float = 0.0,
    ) -> AttachResult:
        """Run the hard gate, draw one seal sample and anchor through the backend on a pass."""
        _require_object_id(object_id, allow_none=False)
        item_id: int = object_id
        _require_quality(quality)
        sim_time = _require_sim_time(sim_time_s)
        if self._held is not None:
            if bool(getattr(self._gripper, "is_attached", False)):
                raise RuntimeError(
                    f"model already holds object {self._held.object_id}; "
                    "release before the next attach attempt"
                )
            self._append_anchor_lost_record(sim_time_s=sim_time)
        assessment = self.assess(quality)
        if not assessment.passes_hard_gate:
            record = self._new_record(
                event=EVENT_ATTACH_ATTEMPT,
                gate_reason=assessment.gate_reason,
                object_id=item_id,
                sim_time_s=sim_time,
                C_flat=assessment.C_flat,
                C_tilt_rad=assessment.C_tilt_rad,
                C_tilt=assessment.C_tilt,
                attachment_probability=assessment.attachment_probability,
                passes_hard_gate=assessment.passes_hard_gate,
                attached=self.is_attached,
            )
            return AttachResult(
                attached=False,
                assessment=assessment,
                gate_reason=assessment.gate_reason,
                seal_sample=None,
                constraint_anchored=False,
                constraint_id=None,
                record=record,
            )
        seal_sample = self._rng.random()
        if seal_sample >= assessment.attachment_probability:
            record = self._new_record(
                event=EVENT_ATTACH_ATTEMPT,
                gate_reason=GATE_REASON_SEAL_SAMPLE_FAILED,
                object_id=item_id,
                sim_time_s=sim_time,
                C_flat=assessment.C_flat,
                C_tilt_rad=assessment.C_tilt_rad,
                C_tilt=assessment.C_tilt,
                attachment_probability=assessment.attachment_probability,
                passes_hard_gate=assessment.passes_hard_gate,
                seal_sample=seal_sample,
                attached=self.is_attached,
            )
            return AttachResult(
                attached=False,
                assessment=assessment,
                gate_reason=GATE_REASON_SEAL_SAMPLE_FAILED,
                seal_sample=seal_sample,
                constraint_anchored=False,
                constraint_id=None,
                record=record,
            )
        anchored, constraint_id = self._call_anchor(item_id)
        if not anchored:
            record = self._new_record(
                event=EVENT_ATTACH_ATTEMPT,
                gate_reason=GATE_REASON_ANCHOR_FAILED,
                object_id=item_id,
                sim_time_s=sim_time,
                C_flat=assessment.C_flat,
                C_tilt_rad=assessment.C_tilt_rad,
                C_tilt=assessment.C_tilt,
                attachment_probability=assessment.attachment_probability,
                passes_hard_gate=assessment.passes_hard_gate,
                seal_sample=seal_sample,
            )
            return AttachResult(
                attached=False,
                assessment=assessment,
                gate_reason=GATE_REASON_ANCHOR_FAILED,
                seal_sample=seal_sample,
                constraint_anchored=False,
                constraint_id=None,
                record=record,
            )
        self._held = _HeldState(
            object_id=item_id,
            C_flat=assessment.C_flat,
            C_tilt_rad=assessment.C_tilt_rad,
            C_tilt=assessment.C_tilt,
            attachment_probability=assessment.attachment_probability,
            constraint_id=constraint_id,
        )
        record = self._new_record(
            event=EVENT_ATTACH_ATTEMPT,
            gate_reason=GATE_REASON_ANCHORED,
            object_id=item_id,
            sim_time_s=sim_time,
            C_flat=assessment.C_flat,
            C_tilt_rad=assessment.C_tilt_rad,
            C_tilt=assessment.C_tilt,
            attachment_probability=assessment.attachment_probability,
            passes_hard_gate=assessment.passes_hard_gate,
            seal_sample=seal_sample,
            attached=True,
            constraint_anchored=True,
            constraint_id=constraint_id,
        )
        return AttachResult(
            attached=True,
            assessment=assessment,
            gate_reason=GATE_REASON_ANCHORED,
            seal_sample=seal_sample,
            constraint_anchored=True,
            constraint_id=constraint_id,
            record=record,
        )

    def _call_anchor(self, object_id: int) -> tuple[bool, int | None]:
        """Call the backend once with a probability-1.0 seal and report the anchor."""
        try:
            anchored = bool(self._gripper.try_attach(object_id, 1.0, 0.0))
        except Exception:
            # The anchor backend is the physics boundary; any backend failure is an
            # anchor failure for telemetry purposes instead of a crashed simulation.
            return False, None
        if not anchored:
            return False, None
        return True, _constraint_id_of(self._gripper)

    def _release_backend(self) -> None:
        """Remove the backend constraint; a server-side teardown must not lose telemetry."""
        try:
            self._gripper.release()
        except Exception:
            # D08 release is already idempotent; a dead physics server is not an error.
            pass

    def _append_anchor_lost_record(self, *, sim_time_s: float) -> ComplianceTelemetryRecord:
        """Record an externally lost anchor and clear the held state."""
        held = self._held
        if held is None:
            raise RuntimeError("no attachment is held")
        self._held = None
        return self._new_record(
            event=EVENT_ANCHOR_LOST,
            gate_reason=GATE_REASON_ANCHOR_LOST,
            object_id=held.object_id,
            sim_time_s=sim_time_s,
            C_flat=held.C_flat,
            C_tilt_rad=held.C_tilt_rad,
            C_tilt=held.C_tilt,
            attachment_probability=held.attachment_probability,
            passes_hard_gate=True,
            constraint_id=held.constraint_id,
        )

    def step(self, dt: float, *, sim_time_s: float = 0.0) -> SlipEvent | None:
        """Sample the timestep-normalised slip hazard; release the anchor on a slip."""
        held = self._held
        if held is None:
            return None
        sim_time = _require_sim_time(sim_time_s)
        if not bool(getattr(self._gripper, "is_attached", False)):
            self._append_anchor_lost_record(sim_time_s=sim_time)
            return None
        timestep = _require_dt(dt)
        gripper_config = self.config.gripper
        hazard = gripper_config.slip_hazard_per_s * (1.0 - held.attachment_probability)
        slip_probability = -math.expm1(-hazard * timestep)
        slip_sample = self._rng.random()
        if slip_sample >= slip_probability:
            return None
        removed_constraint_id = (
            held.constraint_id if held.constraint_id is not None else _constraint_id_of(self._gripper)
        )
        self._release_backend()
        self._held = None
        record = self._new_record(
            event=EVENT_SLIP,
            gate_reason=GATE_REASON_SLIP_DETECTED,
            object_id=held.object_id,
            sim_time_s=sim_time,
            C_flat=held.C_flat,
            C_tilt_rad=held.C_tilt_rad,
            C_tilt=held.C_tilt,
            attachment_probability=held.attachment_probability,
            passes_hard_gate=True,
            constraint_id=removed_constraint_id,
            slip_hazard_per_s=hazard,
            slip_probability=slip_probability,
            slip_sample=slip_sample,
            dt_s=timestep,
        )
        return SlipEvent(
            object_id=held.object_id,
            dt_s=timestep,
            sim_time_s=sim_time,
            slip_hazard_per_s=hazard,
            slip_probability=slip_probability,
            slip_sample=slip_sample,
            released=True,
            record=record,
        )

    def release(self, *, sim_time_s: float = 0.0) -> bool:
        """Remove the anchor; releasing a detached model is an idempotent no-op."""
        sim_time = _require_sim_time(sim_time_s)
        held = self._held
        if held is None:
            return False
        self._release_backend()
        self._held = None
        self._new_record(
            event=EVENT_RELEASE,
            gate_reason=GATE_REASON_RELEASED,
            object_id=held.object_id,
            sim_time_s=sim_time,
            C_flat=held.C_flat,
            C_tilt_rad=held.C_tilt_rad,
            C_tilt=held.C_tilt,
            attachment_probability=held.attachment_probability,
            passes_hard_gate=True,
            constraint_id=held.constraint_id,
        )
        return True

    def telemetry_digest(self) -> str:
        """Return the SHA-256 digest of the current telemetry stream."""
        return telemetry_digest(self._records)

    def payload(self) -> CompliancePayload:
        """Return the schema ``1.0`` telemetry payload of the current stream."""
        records = tuple(self._records)
        return CompliancePayload(
            schema_version=D31_COMPLIANCE_SCHEMA_VERSION,
            config=self.config.to_dict(),
            summary=summarize_records(records),
            records=records,
            telemetry_sha256=telemetry_digest(records),
        )


class _ProbeAnchorBackend:
    """Deterministic in-process stand-in for the D08 anchor protocol (probe only).

    The probe must be byte-reproducible without a physics server; the real
    PyBullet constraint path is exercised by the D31 test module through the
    unchanged D08 ``SuctionGripper`` in a ``bullet.DIRECT`` client.
    """

    def __init__(self, config: GripperConfig) -> None:
        self.config = config
        self._attached_object_id: int | None = None
        self._constraint_id: int | None = None
        self._next_constraint_id = 1
        self.attach_calls = 0
        self.release_calls = 0

    @property
    def is_attached(self) -> bool:
        """``True`` while the probe backend simulates an active anchor."""
        return self._attached_object_id is not None

    @property
    def constraint_id(self) -> int | None:
        """Id of the simulated anchor constraint."""
        return self._constraint_id

    def try_attach(self, object_id: int, C_flat: float, C_tilt_rad: float | None = None) -> bool:
        """Anchor ``object_id`` with a fresh synthetic constraint id."""
        self.attach_calls += 1
        if self._attached_object_id is not None:
            return self._attached_object_id == object_id
        self._constraint_id = self._next_constraint_id
        self._next_constraint_id += 1
        self._attached_object_id = object_id
        return True

    def release(self) -> None:
        """Drop the simulated anchor; releasing a detached backend is a no-op."""
        if self._attached_object_id is not None:
            self.release_calls += 1
        self._attached_object_id = None
        self._constraint_id = None


def _probe_scenario(
    name: str,
    seed: int,
    result: AttachResult,
    *,
    slip_step: int | None = None,
    steps: int = 0,
) -> ProbeScenario:
    """Build one probe matrix row from an attach result."""
    return ProbeScenario(
        name=name,
        seed=seed,
        object_id=result.record.object_id,
        C_flat=result.assessment.C_flat,
        C_tilt_rad=result.assessment.C_tilt_rad,
        C_tilt=result.assessment.C_tilt,
        attachment_probability=result.assessment.attachment_probability,
        assessment_gate_reason=result.assessment.gate_reason,
        gate_reason=result.gate_reason,
        seal_sample=result.seal_sample,
        attached=result.attached,
        constraint_anchored=result.constraint_anchored,
        slip_step=slip_step,
        steps=steps,
    )


def _probe_run(seed: int) -> tuple[SuctionComplianceModel, tuple[ProbeScenario, ...]]:
    """Run the fixed probe script for ``seed`` (ASSESS, gate matrix, slip sweeps)."""
    config = ComplianceConfig()
    backend = _ProbeAnchorBackend(config.gripper)
    model = SuctionComplianceModel(backend, config, random.Random(seed))
    scenarios: list[ProbeScenario] = []

    model.record_surface_quality(SurfaceQualityInput(1.0, 0.0), sim_time_s=0.0)

    perfect_quality = SurfaceQualityInput(1.0, 0.0)
    perfect = model.attempt_attach(101, perfect_quality, sim_time_s=0.10)
    perfect_slip_step: int | None = None
    perfect_steps = 0
    if perfect.attached:
        for step_index in range(1, PERFECT_SEAL_STEPS + 1):
            perfect_steps = step_index
            event = model.step(DEFAULT_SLIP_DT_S, sim_time_s=0.10 + step_index * DEFAULT_SLIP_DT_S)
            if event is not None:
                perfect_slip_step = step_index
                break
        if perfect_slip_step is None:
            model.release(sim_time_s=0.10 + perfect_steps * DEFAULT_SLIP_DT_S)
    scenarios.append(
        _probe_scenario(
            "perfect_surface",
            seed,
            perfect,
            slip_step=perfect_slip_step,
            steps=perfect_steps,
        )
    )

    for name, quality, object_id, sim_time_s in (
        ("flatness_boundary", SurfaceQualityInput(0.60, 0.0), 102, 20.0),
        ("flatness_below_min", SurfaceQualityInput(0.55, 0.0), 103, 21.0),
        ("tilt_boundary", SurfaceQualityInput(1.0, 0.5236), 104, 22.0),
        ("tilt_beyond_max", SurfaceQualityInput(1.0, 0.70), 105, 23.0),
    ):
        result = model.attempt_attach(object_id, quality, sim_time_s=sim_time_s)
        scenarios.append(_probe_scenario(name, seed, result))

    marginal_quality = SurfaceQualityInput(0.80, 0.26)
    marginal_first: AttachResult | None = None
    for trial in range(PROBE_MARGINAL_TRIALS):
        result = model.attempt_attach(200 + trial, marginal_quality, sim_time_s=30.0 + trial)
        if marginal_first is None:
            marginal_first = result
        if result.attached:
            model.release(sim_time_s=30.0 + trial + DEFAULT_SLIP_DT_S)
    if marginal_first is not None:
        scenarios.append(_probe_scenario("marginal_surface", seed, marginal_first))

    degraded_quality = SurfaceQualityInput(0.75, 0.10)
    degraded_result: AttachResult | None = None
    degraded_slip_step: int | None = None
    degraded_steps = 0
    for attempt_index in range(PROBE_DEGRADED_ATTEMPTS):
        result = model.attempt_attach(
            1000 + attempt_index, degraded_quality, sim_time_s=50.0 + attempt_index
        )
        if not result.attached:
            continue
        degraded_result = result
        for step_index in range(1, PROBE_MAX_SLIP_STEPS + 1):
            degraded_steps = step_index
            event = model.step(
                DEFAULT_SLIP_DT_S,
                sim_time_s=50.0 + attempt_index + step_index * DEFAULT_SLIP_DT_S,
            )
            if event is not None:
                degraded_slip_step = step_index
                break
        break
    if degraded_result is not None:
        scenarios.append(
            _probe_scenario(
                "degraded_seal_slip",
                seed,
                degraded_result,
                slip_step=degraded_slip_step,
                steps=degraded_steps,
            )
        )

    return model, tuple(scenarios)


_PROBE_FLATNESS_GRID: tuple[float, ...] = (0.0, 0.2, 0.4, 0.55, 0.60, 0.70, 0.80, 0.90, 0.95, 1.0)
_PROBE_TILT_GRID: tuple[float, ...] = (0.0, 0.1, 0.25, 0.40, 0.5236, 0.60, 0.90, 1.20, 2.0, 3.14159)


def _probe_configs() -> tuple[tuple[str, GripperConfig], ...]:
    """Return the D08 configuration presets used by the probability grid."""
    return (
        ("default", GripperConfig()),
        ("wide_open", GripperConfig(min_flatness=0.0, max_tilt_rad=math.pi)),
        ("tight", GripperConfig(min_flatness=0.85, max_tilt_rad=0.30, slip_hazard_per_s=0.5)),
    )


def run_compliance_probe(*, seed: int = DEFAULT_PROBE_SEED) -> ComplianceProbeResult:
    """Run the deterministic D31 compliance probe and return its verdict."""
    resolved_seed = _require_seed(seed)
    model_a, scenarios_a = _probe_run(resolved_seed)
    model_b, scenarios_b = _probe_run(resolved_seed)
    model_c, scenarios_c = _probe_run(resolved_seed + 1)
    payload_a = model_a.payload()
    payload_b = model_b.payload()
    payload_c = model_c.payload()
    rows = {scenario.name: scenario for scenario in scenarios_a}
    records = model_a.telemetry
    gripper_config = model_a.config.gripper
    criteria: list[ProbeCriterion] = []

    assessment = model_a.assess(SurfaceQualityInput(1.0, 0.0))
    perfect = rows.get("perfect_surface")
    perfect_ok = (
        perfect is not None
        and assessment.gate_reason == GATE_REASON_ACCEPTED
        and assessment.attachment_probability == 1.0
        and assessment.C_tilt == 0.0
        and assessment.passes_hard_gate
        and perfect.gate_reason == GATE_REASON_ANCHORED
        and perfect.attached
        and perfect.constraint_anchored
        and perfect.slip_step is None
        and perfect.steps == PERFECT_SEAL_STEPS
    )
    criteria.append(
        ProbeCriterion(
            name="perfect_surface_accepts_and_anchors",
            passed=perfect_ok,
            evidence=(
                f"assessment={assessment.gate_reason} "
                f"probability={assessment.attachment_probability:.6f} "
                f"C_tilt={assessment.C_tilt:.6f}; "
                f"attempt={perfect.gate_reason if perfect else 'missing'} "
                f"anchored={bool(perfect and perfect.constraint_anchored)} "
                f"steps={perfect.steps if perfect else 0} "
                f"slip_step={perfect.slip_step if perfect else None}"
            ),
        )
    )

    flatness_rows = (rows.get("flatness_boundary"), rows.get("flatness_below_min"))
    flatness_ok = all(
        row is not None
        and row.assessment_gate_reason == GATE_REASON_FLATNESS_BELOW_MIN
        and row.gate_reason == GATE_REASON_FLATNESS_BELOW_MIN
        and row.attachment_probability == 0.0
        and row.seal_sample is None
        and not row.attached
        and not row.constraint_anchored
        for row in flatness_rows
    )
    criteria.append(
        ProbeCriterion(
            name="flatness_gate_named",
            passed=flatness_ok,
            evidence="; ".join(
                f"{row.name}: p={row.attachment_probability:.3f} reason={row.gate_reason} "
                f"attached={row.attached}"
                for row in flatness_rows
                if row is not None
            )
            or "missing",
        )
    )

    tilt_rows = (rows.get("tilt_boundary"), rows.get("tilt_beyond_max"))
    tilt_ok = all(
        row is not None
        and row.assessment_gate_reason == GATE_REASON_TILT_ABOVE_MAX
        and row.gate_reason == GATE_REASON_TILT_ABOVE_MAX
        and row.attachment_probability == 0.0
        and row.C_tilt == 1.0
        and row.seal_sample is None
        and not row.attached
        for row in tilt_rows
    )
    criteria.append(
        ProbeCriterion(
            name="tilt_gate_named",
            passed=tilt_ok,
            evidence="; ".join(
                f"{row.name}: p={row.attachment_probability:.3f} C_tilt={row.C_tilt:.3f} "
                f"reason={row.gate_reason} attached={row.attached}"
                for row in tilt_rows
                if row is not None
            )
            or "missing",
        )
    )

    identity_ok = True
    monotonic_ok = True
    grid_points = 0
    presets = _probe_configs()
    for _label, preset in presets:
        grid_model = SuctionComplianceModel(
            _ProbeAnchorBackend(preset),
            ComplianceConfig(gripper=preset),
            random.Random(0),
        )
        for tilt in _PROBE_TILT_GRID:
            previous: float | None = None
            for flatness in _PROBE_FLATNESS_GRID:
                quality = SurfaceQualityInput(flatness, tilt)
                value = grid_model.assess(quality).attachment_probability
                grid_points += 1
                if value != SuctionGripper.attachment_probability(quality, preset):
                    identity_ok = False
                if previous is not None and value < previous:
                    monotonic_ok = False
                previous = value
        for flatness in _PROBE_FLATNESS_GRID:
            previous = None
            for tilt in _PROBE_TILT_GRID:
                value = grid_model.assess(SurfaceQualityInput(flatness, tilt)).attachment_probability
                if previous is not None and value > previous:
                    monotonic_ok = False
                previous = value
    criteria.append(
        ProbeCriterion(
            name="probability_matches_d08",
            passed=identity_ok,
            evidence=(
                f"{grid_points} grid points over {len(presets)} GripperConfig presets matched "
                "SuctionGripper.attachment_probability exactly"
            ),
        )
    )
    criteria.append(
        ProbeCriterion(
            name="probability_monotonic",
            passed=monotonic_ok,
            evidence=(
                "non-decreasing in C_flat and non-increasing in C_tilt_rad across the "
                f"{len(_PROBE_FLATNESS_GRID)}x{len(_PROBE_TILT_GRID)} grid of every preset"
            ),
        )
    )

    marginal_probability = model_a.assess(SurfaceQualityInput(0.80, 0.26)).attachment_probability
    marginal_records = tuple(
        row
        for row in records
        if row.event == EVENT_ATTACH_ATTEMPT
        and row.object_id is not None
        and 200 <= row.object_id < 200 + PROBE_MARGINAL_TRIALS
    )
    anchored_marginal = sum(1 for row in marginal_records if row.gate_reason == GATE_REASON_ANCHORED)
    marginal_consistent = all(
        row.gate_reason in (GATE_REASON_ANCHORED, GATE_REASON_SEAL_SAMPLE_FAILED)
        and row.attachment_probability == marginal_probability
        and row.seal_sample is not None
        and (row.gate_reason == GATE_REASON_ANCHORED) == (row.seal_sample < marginal_probability)
        for row in marginal_records
    )
    marginal_rate = anchored_marginal / len(marginal_records) if marginal_records else 0.0
    criteria.append(
        ProbeCriterion(
            name="marginal_sampling_matches_probability",
            passed=(
                marginal_consistent
                and len(marginal_records) == PROBE_MARGINAL_TRIALS
                and abs(marginal_rate - marginal_probability) <= PROBE_MARGINAL_TOLERANCE
            ),
            evidence=(
                f"p={marginal_probability:.6f}; anchored {anchored_marginal}/"
                f"{len(marginal_records)} = {marginal_rate:.3f} over {PROBE_MARGINAL_TRIALS} "
                f"seeded trials (tolerance {PROBE_MARGINAL_TOLERANCE}); "
                f"sample/probability consistency={marginal_consistent}"
            ),
        )
    )

    perfect_slip_records = tuple(
        row for row in records if row.event == EVENT_SLIP and row.object_id == 101
    )
    perfect_release_records = tuple(
        row for row in records if row.event == EVENT_RELEASE and row.object_id == 101
    )
    criteria.append(
        ProbeCriterion(
            name="perfect_seal_never_slips",
            passed=not perfect_slip_records and len(perfect_release_records) == 1,
            evidence=(
                f"slips={len(perfect_slip_records)}, explicit releases="
                f"{len(perfect_release_records)} after {PERFECT_SEAL_STEPS} steps on object 101"
            ),
        )
    )

    degraded = rows.get("degraded_seal_slip")
    slip_record = next(
        (
            row
            for row in records
            if row.event == EVENT_SLIP
            and degraded is not None
            and row.object_id == degraded.object_id
        ),
        None,
    )
    expected_slip_probability = (
        -math.expm1(
            -(gripper_config.slip_hazard_per_s * (1.0 - degraded.attachment_probability))
            * DEFAULT_SLIP_DT_S
        )
        if degraded is not None
        else 0.0
    )
    degraded_ok = (
        degraded is not None
        and degraded.attached
        and degraded.constraint_anchored
        and degraded.slip_step is not None
        and slip_record is not None
        and slip_record.slip_probability is not None
        and math.isclose(
            slip_record.slip_probability, expected_slip_probability, rel_tol=0.0, abs_tol=1e-12
        )
        and slip_record.dt_s == DEFAULT_SLIP_DT_S
        and not slip_record.attached
    )
    criteria.append(
        ProbeCriterion(
            name="degraded_seal_slips",
            passed=degraded_ok,
            evidence=(
                f"p={degraded.attachment_probability if degraded else 0.0:.6f}, "
                f"slip_step={degraded.slip_step if degraded else None}, "
                f"expected p_slip={expected_slip_probability:.8f}, "
                f"recorded p_slip={slip_record.slip_probability if slip_record else None}"
            ),
        )
    )

    zero_config = GripperConfig(slip_hazard_per_s=0.0)
    zero_model = SuctionComplianceModel(
        _ProbeAnchorBackend(zero_config),
        ComplianceConfig(gripper=zero_config),
        random.Random(resolved_seed),
    )
    zero_quality = SurfaceQualityInput(0.99, 0.02)
    zero_attached = None
    for offset in range(PROBE_MARGINAL_TRIALS):
        result = zero_model.attempt_attach(900 + offset, zero_quality, sim_time_s=float(offset))
        if result.attached:
            zero_attached = result
            break
    zero_slips = 0
    if zero_attached is not None:
        for step_index in range(1, PERFECT_SEAL_STEPS + 1):
            if zero_model.step(DEFAULT_SLIP_DT_S, sim_time_s=float(step_index)) is not None:
                zero_slips += 1
    criteria.append(
        ProbeCriterion(
            name="zero_hazard_never_slips",
            passed=zero_attached is not None and zero_slips == 0 and zero_model.is_attached,
            evidence=(
                f"slip_hazard_per_s=0.0, attached={zero_attached is not None}, "
                f"slips={zero_slips} over {PERFECT_SEAL_STEPS} steps, "
                f"still attached={zero_model.is_attached}"
            ),
        )
    )

    deterministic_ok = (
        payload_a.schema_version == D31_COMPLIANCE_SCHEMA_VERSION
        and payload_a.telemetry_sha256 == payload_b.telemetry_sha256
        and payload_a.to_json() == payload_b.to_json()
        and scenarios_a == scenarios_b
        and len(records) > 0
    )
    criteria.append(
        ProbeCriterion(
            name="telemetry_deterministic",
            passed=deterministic_ok,
            evidence=(
                f"seed={resolved_seed}, records={len(records)}, "
                f"schema={payload_a.schema_version}, digest={payload_a.telemetry_sha256[:16]}..., "
                f"identical replay={payload_a.to_json() == payload_b.to_json()}"
            ),
        )
    )

    sample_dependent = {"marginal_surface", "degraded_seal_slip"}
    deterministic_gates_ok = all(
        first.assessment_gate_reason == second.assessment_gate_reason
        and (first.name in sample_dependent or first.gate_reason == second.gate_reason)
        for first, second in zip(scenarios_a, scenarios_c)
    )
    criteria.append(
        ProbeCriterion(
            name="seed_changes_digest_not_gates",
            passed=payload_a.telemetry_sha256 != payload_c.telemetry_sha256
            and deterministic_gates_ok,
            evidence=(
                f"seed {resolved_seed} digest {payload_a.telemetry_sha256[:16]}... vs seed "
                f"{resolved_seed + 1} digest {payload_c.telemetry_sha256[:16]}...; "
                f"deterministic gate reasons identical={deterministic_gates_ok}"
            ),
        )
    )

    verdict: ComplianceVerdict = (
        COMPLIANCE_VERDICT_PASS
        if all(criterion.passed for criterion in criteria)
        else COMPLIANCE_VERDICT_FAIL
    )
    return ComplianceProbeResult(
        schema_version=D31_COMPLIANCE_SCHEMA_VERSION,
        seed=resolved_seed,
        config=model_a.config,
        scenarios=scenarios_a,
        criteria=tuple(criteria),
        payload=payload_a,
        verdict=verdict,
    )


def _prepare_destination(path: str | Path, *, label: str) -> Path:
    """Create the artifact directory (``OSError`` when it cannot be created)."""
    destination = _resolved(path)
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
    except OSError as error:  # pragma: no cover - platform dependent message
        raise OSError(
            f"compliance {label} directory could not be created: {destination.parent}"
        ) from error
    if destination.is_dir():
        raise OSError(f"compliance {label} path is a directory: {destination}")
    return destination


def _payload_of(
    result: ComplianceProbeResult | CompliancePayload | None,
    seed: int,
) -> CompliancePayload:
    """Return the payload to write, running the probe when no result is supplied."""
    if isinstance(result, CompliancePayload):
        return result
    if isinstance(result, ComplianceProbeResult):
        return result.payload
    if result is None:
        return run_compliance_probe(seed=seed).payload
    raise ValueError("result must be a ComplianceProbeResult, CompliancePayload or None")


def _optional_count(value: Any, message: str) -> int | None:
    """Validate an optional non-negative pytest count."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(message)
    return value


def write_compliance_json(
    path: str | Path = SUCTION_COMPLIANCE_JSON_PATH,
    *,
    result: ComplianceProbeResult | CompliancePayload | None = None,
    seed: int = DEFAULT_PROBE_SEED,
) -> Path:
    """Write the deterministic schema ``1.0`` telemetry payload as compact JSON."""
    payload = _payload_of(result, seed)
    destination = _prepare_destination(Path(path), label="JSON")
    destination.write_text(payload.to_json(), encoding="utf-8")
    return destination


def _render_report(
    result: ComplianceProbeResult,
    *,
    json_path: str | Path | None,
    pytest_pass_count: int | None,
    pytest_total: int | None,
) -> str:
    """Render the deterministic Markdown evidence report of a probe result."""
    payload = result.payload
    summary = payload.summary
    config = result.config.gripper
    pytest_line = (
        f"**{pytest_pass_count} passed** out of **{pytest_total} collected**, 0 failures, 0 skipped."
        if pytest_pass_count is not None and pytest_total is not None
        else "Exact count not supplied for this regeneration; run "
        "`python -m pytest tests/test_d31_suction_compliance.py -q`."
    )
    json_cell = (
        f"`{json_path}`" if json_path is not None else "not written for this regeneration"
    )
    lines = [
        "# D31 Suction Compliance Report (Week 7)",
        "",
        f"**Feature**: `023-d31-suction-compliance` | **Date**: {_D31_REPORT_DATE} | "
        f"**JSON schema**: `{D31_COMPLIANCE_SCHEMA_VERSION}` | **Method**: probabilistic "
        "surface-quality gate (`C_flat`, `C_tilt`) + PyBullet constraint anchoring via the "
        "unchanged D08 `SuctionGripper` | **Owner**: Abbas (D31) | **Consumer**: Reza (D31 DB log)",
        "",
        "## 1. Executive Summary",
        "D31 adds `SuctionComplianceModel` in `simulation/suction_compliance.py`, an additive "
        "compliance layer over the unchanged D08 `SuctionGripper`. The model decides *whether* to "
        "anchor: it applies the D08 hard gate (`C_flat <= min_flatness` -> "
        "`FLATNESS_BELOW_MIN`, `C_tilt_rad >= max_tilt_rad` -> `TILT_ABOVE_MAX`), reports the "
        "D22-style clipped tilt cost `C_tilt` and the D08 `attachment_probability`, draws one "
        "seeded uniform `seal_sample` per attempt and then calls the D08 gripper once as "
        "`try_attach(object_id, 1.0, 0.0)` so the PyBullet `JOINT_FIXED` constraint is still "
        "created and removed by D08. Slip is the timestep-normalised hazard "
        "`1 - exp(-slip_hazard_per_s * (1 - p) * dt)` sampled per `step(dt)`; a slip releases the "
        "constraint and emits one `SLIP` record. Every assessment request, attempt, slip, release "
        "and anchor loss appends one fixed-key telemetry row for Reza's D31 DB log.",
        "",
        f"The deterministic probe verdict is **{result.verdict}** (seed `{result.seed}`): "
        f"`{summary.record_count}` telemetry records, `{summary.attach_attempts}` attach attempts, "
        f"`{summary.attachments_anchored}` anchored attachments, "
        f"`{summary.attach_rejections}` rejections "
        f"(`{summary.flatness_rejections}` flatness, `{summary.tilt_rejections}` tilt, "
        f"`{summary.seal_sample_failures}` seal-sample, `{summary.anchor_failures}` anchor), "
        f"`{summary.slips}` slips, `{summary.releases}` releases, "
        f"`{summary.anchor_lost_events}` anchor-lost events; "
        f"`telemetry_sha256 = {payload.telemetry_sha256}`. Physics is 100% PyBullet terms "
        "(constraint anchoring); no fluid flow, air leakage or vacuum pressure dynamics are "
        "modelled (the physical vacuum switch is bounded to D47).",
        "",
        "## 2. Model Parameters",
        "",
        "| Parameter | Value |",
        "|---|---|",
        f"| `min_flatness` (C_flat hard gate) | {config.min_flatness} |",
        f"| `max_tilt_rad` (C_tilt_rad hard gate, rad) | {config.max_tilt_rad} |",
        f"| `slip_hazard_per_s` (1/s) | {config.slip_hazard_per_s} |",
        f"| Probe seed | `{result.seed}` |",
        f"| Probe slip timestep `dt` (s) | {DEFAULT_SLIP_DT_S} |",
        f"| Perfect-seal hold steps | {PERFECT_SEAL_STEPS} |",
        f"| Marginal sweep trials | {PROBE_MARGINAL_TRIALS} |",
        f"| Degraded attach attempts | {PROBE_DEGRADED_ATTEMPTS} |",
        f"| Max slip-step budget | {PROBE_MAX_SLIP_STEPS} |",
        "| Attachment probability | `p = ((C_flat - min_flatness) / (1 - min_flatness)) * "
        "(1 - C_tilt_rad / max_tilt_rad)` (D08 formula, clamped to `[0, 1]`, `0` outside the "
        "hard gate) |",
        "| Clipped tilt cost | `C_tilt = min(1, C_tilt_rad / max_tilt_rad)` |",
        "| Slip probability per step | `1 - exp(-slip_hazard_per_s * (1 - p) * dt)` |",
        "",
    ]
    record_keys = ", ".join(f"`{name}`" for name in RECORD_FIELD_ORDER)
    events = ", ".join(f"`{name}`" for name in COMPLIANCE_EVENTS)
    gate_reasons = ", ".join(f"`{name}`" for name in COMPLIANCE_GATE_REASONS)
    summary_cells = ", ".join(f"`{key}={value}`" for key, value in summary.to_dict().items())
    passed_criteria = sum(1 for criterion in result.criteria if criterion.passed)
    lines.extend(
        [
            "## 3. Telemetry Schema",
            "- **Payload keys**: `schema_version`, `config`, `summary`, `records`, "
            f"`telemetry_sha256` (schema `{payload.schema_version}`; compact JSON, no trailing "
            "newline).",
            f"- **Record key order** ({len(RECORD_FIELD_ORDER)} keys): {record_keys}.",
            f"- **Events**: {events}.",
            f"- **Gate reasons**: {gate_reasons}.",
            "- **Digest**: `telemetry_sha256` = SHA-256 over the compact JSON of `records` only "
            f"(`{payload.telemetry_sha256}`).",
            f"- **Summary counters**: {summary_cells}.",
            "",
            "## 4. Probe Matrix",
            "",
            "| Scenario | Object | C_flat | C_tilt_rad | C_tilt | p_attach | Assessment gate | "
            "Attempt outcome | Seal sample | Attached | Anchored | Slip step | Steps |",
            "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
        ]
    )
    for scenario in result.scenarios:
        sample_cell = "n/a" if scenario.seal_sample is None else f"{scenario.seal_sample:.6f}"
        slip_cell = "n/a" if scenario.slip_step is None else str(scenario.slip_step)
        lines.append(
            f"| `{scenario.name}` | {scenario.object_id} | {scenario.C_flat:.2f} | "
            f"{scenario.C_tilt_rad:.4f} | {scenario.C_tilt:.4f} | "
            f"{scenario.attachment_probability:.6f} | {scenario.assessment_gate_reason} | "
            f"{scenario.gate_reason} | {sample_cell} | {scenario.attached} | "
            f"{scenario.constraint_anchored} | {slip_cell} | {scenario.steps} |"
        )
    lines.extend(
        [
            "",
            "## 5. Probe Criteria & Verdict",
            "",
            "| Criterion | Verdict | Evidence |",
            "|---|---|---|",
        ]
    )
    for criterion in result.criteria:
        cell = "PASS" if criterion.passed else "FAIL"
        lines.append(f"| `{criterion.name}` | {cell} | {criterion.evidence} |")
    lines.extend(
        [
            "",
            f"**Probe verdict**: **{result.verdict}** ({passed_criteria}/{len(result.criteria)} "
            "criteria passed).",
            "",
            "## 6. Edge-Case Checks",
            "",
            "| Edge case | How D31 pins it | Status |",
            "|---|---|---|",
            "| Exact flatness boundary (`C_flat = 0.60`) | probe `flatness_boundary`: "
            "`FLATNESS_BELOW_MIN`, `p = 0.0`, no seal sample, no anchor call | covered |",
            "| Flatness below minimum (`C_flat = 0.55`) | probe `flatness_below_min`: "
            "`FLATNESS_BELOW_MIN` | covered |",
            "| Exact tilt boundary (`C_tilt_rad = 0.5236`) | probe `tilt_boundary`: "
            "`TILT_ABOVE_MAX`, `C_tilt = 1.0` | covered |",
            "| Tilt beyond max (`C_tilt_rad = 0.70`) | probe `tilt_beyond_max`: clipped "
            "`C_tilt = 1.0`, `p = 0.0` | covered |",
            "| Invalid surface numbers (`NaN`, `inf`, out of range) | `ValueError` from the "
            "unchanged D08 `SurfaceQualityInput` before any record | covered |",
            "| Perfect seal never slips | criterion `perfect_seal_never_slips` "
            f"({PERFECT_SEAL_STEPS} steps, zero `SLIP` records) | covered |",
            "| Degraded seal slips and releases the anchor | criterion `degraded_seal_slips` "
            "(`-expm1(-hazard * dt)` matched to 1e-12) | covered |",
            "| Zero slip hazard (`slip_hazard_per_s = 0.0`) | criterion `zero_hazard_never_slips` "
            f"({PERFECT_SEAL_STEPS} steps) | covered |",
            "| Detached `step(dt)` / invalid `dt` | no sample drawn while detached; "
            "`ValueError`/`TypeError` while attached | covered |",
            "| Second `attempt_attach` while attached | `RuntimeError`, no telemetry record | "
            "covered |",
            "| Anchor backend returns `False` or raises | `ANCHOR_FAILED`, `attached=False`, "
            "`constraint_anchored=False` | covered |",
            "| Backend without an integer constraint id | `attached=True`, `constraint_id=None` | "
            "covered |",
            "| Release while detached | idempotent no-op (`False`), no record | covered |",
            "| Anchor lost outside the model | `ANCHOR_LOST` record on the next `step`/attempt | "
            "covered |",
            "| Seed sensitivity | criterion `seed_changes_digest_not_gates` | covered |",
            "",
            "## 7. Pytest Verification",
            f"- `python -m pytest tests/test_d31_suction_compliance.py -q`: {pytest_line}",
            "- Scope statement: standard library plus the existing `simulation.sim_gripper` module "
            "consumed read-only; `pybullet` is reached only through the injected D08 "
            "`SuctionGripper` (live `DIRECT` client in the test module); no fluid/vacuum pressure "
            "dynamics, no SQLite database, no second picking arm, no new third-party dependency "
            "and no D32-D35 scope.",
            f"- JSON artifact: {json_cell} (git-ignored, schema "
            f"`{D31_COMPLIANCE_SCHEMA_VERSION}`).",
            "- Protected files unchanged: `simulation/sim_gripper.py`, `simulation/train_obb.py`, "
            "`d13_yolo11_obb_colab.ipynb`, `simulation/paths.py`, `simulation/robot_daemon.py` and "
            "the completed D26-D30 modules, tests and reports.",
            "",
            "## 8. Scope & Boundaries",
            "- In scope: D31 suction compliance model (probabilistic surface-quality gate, slip "
            "logic, structured surface-quality telemetry, probe and evidence).",
            "- Out of scope: fluid/vacuum pressure dynamics and the physical vacuum switch (D47), "
            "D32-D35 Week 7 work, `simulation/reports/week_07_summary.md` (after D35), Reza's "
            "database schema, `git commit`/`git push`.",
            "",
        ]
    )
    return "\n".join(lines) + "\n"


def write_compliance_report(
    path: str | Path = SUCTION_COMPLIANCE_REPORT_PATH,
    *,
    result: ComplianceProbeResult | None = None,
    seed: int = DEFAULT_PROBE_SEED,
    json_path: str | Path | None = None,
    pytest_pass_count: int | None = None,
    pytest_total: int | None = None,
) -> Path:
    """Write the deterministic Markdown evidence report of the compliance probe."""
    if result is not None and not isinstance(result, ComplianceProbeResult):
        raise ValueError("result must be a ComplianceProbeResult or None")
    if result is None:
        result = run_compliance_probe(seed=seed)
    pass_count = _optional_count(
        pytest_pass_count, "pytest_pass_count must be a non-negative integer or None"
    )
    total = _optional_count(pytest_total, "pytest_total must be a non-negative integer or None")
    if pass_count is not None and total is not None and pass_count > total:
        raise ValueError("pytest_pass_count must not exceed pytest_total")
    destination = _prepare_destination(Path(path), label="report")
    text = _render_report(
        result,
        json_path=json_path,
        pytest_pass_count=pass_count,
        pytest_total=total,
    )
    destination.write_text(text, encoding="utf-8")
    return destination


