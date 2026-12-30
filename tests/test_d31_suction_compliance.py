"""D31 suction compliance model: gating, slip logic, telemetry, determinism and PyBullet anchoring."""

from __future__ import annotations

import dataclasses
import json
import math
import pathlib
import random

import pybullet as bullet
import pytest

from simulation.sim_gripper import GripperConfig, SurfaceQualityInput, SuctionGripper
from simulation.suction_compliance import (
    COMPLIANCE_EVENTS,
    COMPLIANCE_GATE_REASONS,
    COMPLIANCE_VERDICT_PASS,
    CONFIG_FIELD_ORDER,
    D31_COMPLIANCE_SCHEMA_VERSION,
    DEFAULT_PROBE_SEED,
    DEFAULT_SLIP_DT_S,
    EVENT_ANCHOR_LOST,
    EVENT_ASSESS,
    EVENT_ATTACH_ATTEMPT,
    EVENT_RELEASE,
    EVENT_SLIP,
    GATE_REASON_ACCEPTED,
    GATE_REASON_ANCHORED,
    GATE_REASON_ANCHOR_FAILED,
    GATE_REASON_ANCHOR_LOST,
    GATE_REASON_FLATNESS_BELOW_MIN,
    GATE_REASON_RELEASED,
    GATE_REASON_SEAL_SAMPLE_FAILED,
    GATE_REASON_SLIP_DETECTED,
    GATE_REASON_TILT_ABOVE_MAX,
    PERFECT_SEAL_STEPS,
    RECORD_FIELD_ORDER,
    AttachResult,
    ComplianceConfig,
    ComplianceProbeResult,
    ComplianceTelemetryRecord,
    SlipEvent,
    SuctionComplianceModel,
    run_compliance_probe,
    summarize_records,
    telemetry_digest,
    write_compliance_json,
    write_compliance_report,
)

FLATNESS_GRID = (0.0, 0.2, 0.4, 0.55, 0.60, 0.70, 0.80, 0.90, 0.95, 1.0)
TILT_GRID = (0.0, 0.1, 0.25, 0.40, 0.5236, 0.60, 0.90, 1.20, 2.0, 3.14159)
SUMMARY_KEYS = (
    "record_count",
    "assess_records",
    "attach_attempts",
    "attachments_anchored",
    "attach_rejections",
    "flatness_rejections",
    "tilt_rejections",
    "seal_sample_failures",
    "anchor_failures",
    "slips",
    "releases",
    "anchor_lost_events",
)
PROBE_CRITERIA = (
    "perfect_surface_accepts_and_anchors",
    "flatness_gate_named",
    "tilt_gate_named",
    "probability_matches_d08",
    "probability_monotonic",
    "marginal_sampling_matches_probability",
    "perfect_seal_never_slips",
    "degraded_seal_slips",
    "zero_hazard_never_slips",
    "telemetry_deterministic",
    "seed_changes_digest_not_gates",
)


class StubAnchorBackend:
    """Deterministic in-process stand-in for the D08 anchor protocol."""

    def __init__(
        self,
        config: GripperConfig | None = None,
        *,
        attach_result: bool = True,
        raise_on_attach: bool = False,
        expose_constraint_id: bool = True,
    ) -> None:
        self.config = config
        self.attach_result = attach_result
        self.raise_on_attach = raise_on_attach
        self.expose_constraint_id = expose_constraint_id
        self.attach_calls: list[tuple[int, float, float | None]] = []
        self.release_calls = 0
        self._attached_object_id: int | None = None
        self._constraint_id: int | None = None
        self._next_constraint_id = 1

    @property
    def is_attached(self) -> bool:
        return self._attached_object_id is not None

    @property
    def constraint_id(self) -> int | None:
        return self._constraint_id if self.expose_constraint_id else None

    def try_attach(self, object_id: int, C_flat: float, C_tilt_rad: float | None = None) -> bool:
        self.attach_calls.append((object_id, C_flat, C_tilt_rad))
        if self.raise_on_attach:
            raise RuntimeError("physics backend failure")
        if not self.attach_result:
            return False
        self._constraint_id = self._next_constraint_id
        self._next_constraint_id += 1
        self._attached_object_id = object_id
        return True

    def release(self) -> None:
        if self._attached_object_id is not None:
            self.release_calls += 1
        self._attached_object_id = None
        self._constraint_id = None


def _model(
    seed: int = 7,
    config: ComplianceConfig | None = None,
    backend: StubAnchorBackend | None = None,
) -> tuple[SuctionComplianceModel, StubAnchorBackend]:
    if backend is None:
        backend = StubAnchorBackend(config.gripper if config is not None else None)
    return SuctionComplianceModel(backend, config, random.Random(seed)), backend


def _attaching_model(
    quality: SurfaceQualityInput,
    *,
    config: ComplianceConfig | None = None,
    limit: int = 60,
) -> tuple[SuctionComplianceModel, StubAnchorBackend, AttachResult, int]:
    """Return the first seeded model that anchors ``quality``."""
    for seed in range(limit):
        model, backend = _model(seed=seed, config=config)
        candidate = SurfaceQualityInput(quality.C_flat, quality.C_tilt_rad)
        result = model.attempt_attach(1, candidate, sim_time_s=0.0)
        if result.attached:
            return model, backend, result, seed
    raise AssertionError("no seed attached the surface within the search limit")


def test_compliance_config_echoes_the_d08_gripper_config():
    config = ComplianceConfig()
    assert config.gripper == GripperConfig()
    assert config.to_dict() == {
        "min_flatness": 0.60,
        "max_tilt_rad": 0.5236,
        "slip_hazard_per_s": 0.20,
    }
    assert tuple(config.to_dict()) == CONFIG_FIELD_ORDER
    with pytest.raises(ValueError):
        ComplianceConfig(gripper="not-a-gripper-config")  # type: ignore[arg-type]


def test_model_requires_a_complete_anchor_backend_and_typed_arguments():
    class IncompleteBackend:
        def try_attach(self, object_id, C_flat, C_tilt_rad=None):
            return True

    with pytest.raises(TypeError):
        SuctionComplianceModel(None)
    with pytest.raises(TypeError):
        SuctionComplianceModel(IncompleteBackend())
    with pytest.raises(TypeError):
        SuctionComplianceModel(StubAnchorBackend(), config="not-a-config")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        SuctionComplianceModel(StubAnchorBackend(), rng=123)  # type: ignore[arg-type]


def test_model_rejects_a_backend_whose_gripper_config_disagrees():
    backend = StubAnchorBackend(GripperConfig(min_flatness=0.70))
    with pytest.raises(ValueError):
        SuctionComplianceModel(backend, ComplianceConfig())
    matching = SuctionComplianceModel(backend, ComplianceConfig(GripperConfig(min_flatness=0.70)))
    assert matching.config.gripper.min_flatness == pytest.approx(0.70)


def test_model_defaults_to_the_backend_gripper_config():
    config = GripperConfig(min_flatness=0.75, max_tilt_rad=0.40, slip_hazard_per_s=0.5)
    model = SuctionComplianceModel(StubAnchorBackend(config), rng=random.Random(1))
    assert model.config.gripper == config


def test_assess_accepts_perfect_surface_with_unit_probability():
    model, _ = _model()
    assessment = model.assess(SurfaceQualityInput(1.0, 0.0))
    assert assessment.gate_reason == GATE_REASON_ACCEPTED
    assert assessment.passes_hard_gate is True
    assert assessment.attachment_probability == 1.0
    assert assessment.C_flat == 1.0
    assert assessment.C_tilt_rad == 0.0
    assert assessment.C_tilt == 0.0
    assert model.telemetry == ()


def test_assess_reports_the_clipped_tilt_cost():
    model, _ = _model()
    inside = model.assess(SurfaceQualityInput(0.90, 0.25))
    assert inside.C_tilt == pytest.approx(0.25 / 0.5236)
    assert inside.gate_reason == GATE_REASON_ACCEPTED
    assert model.assess(SurfaceQualityInput(0.90, 0.5236)).C_tilt == 1.0
    assert model.assess(SurfaceQualityInput(0.90, 0.70)).C_tilt == 1.0
    assert model.assess(SurfaceQualityInput(0.90, math.pi)).C_tilt == 1.0


@pytest.mark.parametrize("flatness", [0.60, 0.55, 0.0])
def test_assess_rejects_flatness_at_or_below_the_minimum(flatness):
    model, _ = _model()
    assessment = model.assess(SurfaceQualityInput(flatness, 0.0))
    assert assessment.gate_reason == GATE_REASON_FLATNESS_BELOW_MIN
    assert assessment.passes_hard_gate is False
    assert assessment.attachment_probability == 0.0


@pytest.mark.parametrize("tilt", [0.5236, 0.70, 1.57, math.pi])
def test_assess_rejects_tilt_at_or_above_the_maximum(tilt):
    model, _ = _model()
    assessment = model.assess(SurfaceQualityInput(1.0, tilt))
    assert assessment.gate_reason == GATE_REASON_TILT_ABOVE_MAX
    assert assessment.passes_hard_gate is False
    assert assessment.attachment_probability == 0.0


def test_assess_reports_flatness_first_when_both_limits_fail():
    model, _ = _model()
    assessment = model.assess(SurfaceQualityInput(0.50, 0.70))
    assert assessment.gate_reason == GATE_REASON_FLATNESS_BELOW_MIN
    assert assessment.passes_hard_gate is False
    assert assessment.attachment_probability == 0.0


def test_attachment_probability_matches_the_d08_static_formula_exactly():
    configs = (
        GripperConfig(),
        GripperConfig(min_flatness=0.0, max_tilt_rad=math.pi),
        GripperConfig(min_flatness=0.85, max_tilt_rad=0.30, slip_hazard_per_s=0.5),
    )
    for gripper_config in configs:
        model, _ = _model(config=ComplianceConfig(gripper=gripper_config))
        for flatness in FLATNESS_GRID:
            for tilt in TILT_GRID:
                quality = SurfaceQualityInput(flatness, tilt)
                expected = SuctionGripper.attachment_probability(quality, gripper_config)
                assert model.assess(quality).attachment_probability == expected


def test_attachment_probability_is_monotonic_in_flatness_and_tilt():
    model, _ = _model()
    for tilt in (0.0, 0.2, 0.4):
        values = [
            model.assess(SurfaceQualityInput(flatness, tilt)).attachment_probability
            for flatness in (0.60, 0.61, 0.75, 0.90, 1.0)
        ]
        assert values == sorted(values)
    for flatness in (0.70, 0.85, 1.0):
        values = [
            model.assess(SurfaceQualityInput(flatness, tilt)).attachment_probability
            for tilt in (0.0, 0.1, 0.3, 0.50, 0.5236, 0.90)
        ]
        assert values == sorted(values, reverse=True)


@pytest.mark.parametrize(
    ("flatness", "tilt"),
    [(math.nan, 0.0), (0.5, math.inf), (-0.1, 0.0), (0.8, math.pi + 0.01)],
)
def test_invalid_surface_quality_numbers_raise_value_error(flatness, tilt):
    model, _ = _model()
    with pytest.raises(ValueError):
        model.assess(SurfaceQualityInput(flatness, tilt))
    assert model.telemetry == ()


def test_assess_rejects_non_surface_quality_inputs():
    model, _ = _model()
    with pytest.raises(TypeError):
        model.assess((1.0, 0.0))  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        model.assess(None)  # type: ignore[arg-type]


def test_attempt_attach_anchors_a_perfect_surface_through_the_probability_one_hook():
    model, backend = _model(seed=3)
    result = model.attempt_attach(42, SurfaceQualityInput(1.0, 0.0), sim_time_s=0.5)
    assert isinstance(result, AttachResult)
    assert result.attached is True
    assert result.constraint_anchored is True
    assert result.gate_reason == GATE_REASON_ANCHORED
    assert result.constraint_id == 1
    assert result.assessment.gate_reason == GATE_REASON_ACCEPTED
    assert result.seal_sample is not None and 0.0 <= result.seal_sample < 1.0
    assert backend.attach_calls == [(42, 1.0, 0.0)]
    assert model.is_attached is True
    assert model.held_object_id == 42
    record = result.record
    assert record.sequence == 1
    assert record.event == EVENT_ATTACH_ATTEMPT
    assert record.object_id == 42
    assert record.sim_time_s == 0.5
    assert record.gate_reason == GATE_REASON_ANCHORED
    assert record.attached is True
    assert record.constraint_anchored is True
    assert record.constraint_id == 1
    assert record.seal_sample == result.seal_sample
    assert record.attachment_probability == 1.0
    assert record.passes_hard_gate is True


def test_hard_gate_rejection_skips_the_sample_and_the_backend():
    model, backend = _model(seed=5)
    result = model.attempt_attach(43, SurfaceQualityInput(0.60, 0.0), sim_time_s=1.0)
    assert result.attached is False
    assert result.constraint_anchored is False
    assert result.gate_reason == GATE_REASON_FLATNESS_BELOW_MIN
    assert result.seal_sample is None
    assert result.constraint_id is None
    assert backend.attach_calls == []
    assert result.record.gate_reason == GATE_REASON_FLATNESS_BELOW_MIN
    assert result.record.seal_sample is None
    assert result.record.attached is False
    assert result.record.passes_hard_gate is False
    assert model.is_attached is False
    assert len(model.telemetry) == 1


def test_hard_gate_rejection_does_not_consume_the_rng():
    quality = SurfaceQualityInput(0.80, 0.26)
    model_a, _ = _model(seed=11)
    model_b, _ = _model(seed=11)
    model_b.attempt_attach(1, SurfaceQualityInput(0.55, 0.0))
    assert (
        model_a.attempt_attach(2, quality).seal_sample
        == model_b.attempt_attach(2, quality).seal_sample
    )


def test_seal_sample_failure_records_the_sample_and_the_probability():
    quality = SurfaceQualityInput(0.80, 0.26)
    chosen = None
    for seed in range(60):
        model, backend = _model(seed=seed)
        result = model.attempt_attach(7, quality, sim_time_s=2.5)
        if not result.attached:
            chosen = (model, backend, result)
            break
    assert chosen is not None
    model, backend, result = chosen
    assert result.gate_reason == GATE_REASON_SEAL_SAMPLE_FAILED
    assert result.constraint_anchored is False
    assert result.seal_sample is not None
    assert result.seal_sample >= result.assessment.attachment_probability
    assert backend.attach_calls == []
    assert model.is_attached is False
    record = result.record
    assert record.gate_reason == GATE_REASON_SEAL_SAMPLE_FAILED
    assert record.seal_sample == result.seal_sample
    assert record.attachment_probability == result.assessment.attachment_probability
    assert record.passes_hard_gate is True
    assert record.attached is False
    assert record.constraint_anchored is False


def test_anchor_failure_is_reported_as_anchor_failed():
    backend = StubAnchorBackend(attach_result=False)
    model = SuctionComplianceModel(backend, None, random.Random(2))
    result = model.attempt_attach(8, SurfaceQualityInput(1.0, 0.0))
    assert result.attached is False
    assert result.constraint_anchored is False
    assert result.gate_reason == GATE_REASON_ANCHOR_FAILED
    assert result.constraint_id is None
    assert result.seal_sample is not None
    assert len(backend.attach_calls) == 1
    assert model.is_attached is False
    assert result.record.gate_reason == GATE_REASON_ANCHOR_FAILED
    assert result.record.constraint_anchored is False


def test_backend_exception_is_reported_as_anchor_failed():
    backend = StubAnchorBackend(raise_on_attach=True)
    model = SuctionComplianceModel(backend, None, random.Random(2))
    result = model.attempt_attach(9, SurfaceQualityInput(1.0, 0.0))
    assert result.attached is False
    assert result.gate_reason == GATE_REASON_ANCHOR_FAILED
    assert result.record.gate_reason == GATE_REASON_ANCHOR_FAILED
    assert model.is_attached is False


def test_backend_without_a_constraint_id_still_records_the_attachment():
    backend = StubAnchorBackend(expose_constraint_id=False)
    model = SuctionComplianceModel(backend, None, random.Random(2))
    result = model.attempt_attach(10, SurfaceQualityInput(1.0, 0.0))
    assert result.attached is True
    assert result.constraint_id is None
    assert result.record.attached is True
    assert result.record.constraint_anchored is True
    assert result.record.constraint_id is None
    assert model.is_attached is True


def test_attempt_attach_while_attached_raises_and_records_nothing():
    model, backend = _model(seed=1)
    assert model.attempt_attach(20, SurfaceQualityInput(1.0, 0.0)).attached
    count = len(model.telemetry)
    with pytest.raises(RuntimeError):
        model.attempt_attach(21, SurfaceQualityInput(1.0, 0.0))
    assert len(model.telemetry) == count
    assert len(backend.attach_calls) == 1
    assert model.held_object_id == 20


def test_attempt_attach_and_record_validate_inputs_without_appending_records():
    model, backend = _model()
    quality = SurfaceQualityInput(1.0, 0.0)
    with pytest.raises(TypeError):
        model.attempt_attach("1", quality)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        model.attempt_attach(True, quality)
    with pytest.raises(TypeError):
        model.attempt_attach(1, (1.0, 0.0))  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        model.attempt_attach(1, quality, sim_time_s=-1.0)
    with pytest.raises(ValueError):
        model.attempt_attach(1, quality, sim_time_s=math.nan)
    with pytest.raises(TypeError):
        model.attempt_attach(1, quality, sim_time_s="0")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        model.record_surface_quality("nope")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        model.record_surface_quality(quality, object_id="7")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        model.record_surface_quality(quality, sim_time_s=math.inf)
    assert model.telemetry == ()
    assert backend.attach_calls == []


def test_record_surface_quality_appends_one_assess_record():
    model, _ = _model()
    record = model.record_surface_quality(
        SurfaceQualityInput(0.80, 0.26), object_id=5, sim_time_s=2.0
    )
    assert record == model.telemetry[0]
    assert record.sequence == 1
    assert record.event == EVENT_ASSESS
    assert record.object_id == 5
    assert record.sim_time_s == 2.0
    assert record.gate_reason == GATE_REASON_ACCEPTED
    assert record.passes_hard_gate is True
    assert record.seal_sample is None
    assert record.constraint_anchored is False
    assert record.constraint_id is None
    assert record.slip_hazard_per_s is None
    assert record.slip_probability is None
    assert record.slip_sample is None
    assert record.dt_s is None
    assert record.attached is False
    assert model.attempt_attach(6, SurfaceQualityInput(1.0, 0.0)).attached
    held = model.record_surface_quality(SurfaceQualityInput(1.0, 0.0))
    assert held.sequence == 3
    assert held.attached is True
    assert held.event == EVENT_ASSESS


def test_telemetry_records_use_the_fixed_key_order_and_monotonic_sequence():
    model, _ = _model(seed=9)
    model.attempt_attach(1, SurfaceQualityInput(0.55, 0.0))
    model.attempt_attach(2, SurfaceQualityInput(1.0, 0.0))
    records = model.telemetry
    assert [row.sequence for row in records] == [1, 2]
    assert len(RECORD_FIELD_ORDER) == 18
    for row in records:
        assert tuple(row.to_dict()) == RECORD_FIELD_ORDER
        assert row.event in COMPLIANCE_EVENTS
        assert row.gate_reason in COMPLIANCE_GATE_REASONS


def test_telemetry_record_rejects_unknown_events_reasons_and_sequences():
    base = {
        "sequence": 1,
        "event": EVENT_ASSESS,
        "object_id": None,
        "sim_time_s": 0.0,
        "C_flat": 1.0,
        "C_tilt_rad": 0.0,
        "C_tilt": 0.0,
        "attachment_probability": 1.0,
        "passes_hard_gate": True,
        "gate_reason": GATE_REASON_ACCEPTED,
    }
    assert ComplianceTelemetryRecord(**base).sequence == 1
    with pytest.raises(ValueError):
        ComplianceTelemetryRecord(**{**base, "event": "NOPE"})
    with pytest.raises(ValueError):
        ComplianceTelemetryRecord(**{**base, "gate_reason": "NOPE"})
    with pytest.raises(ValueError):
        ComplianceTelemetryRecord(**{**base, "sequence": 0})


def test_perfect_seal_never_slips_over_many_steps():
    model, backend = _model(seed=4)
    assert model.attempt_attach(12, SurfaceQualityInput(1.0, 0.0)).attached
    for step_index in range(1, PERFECT_SEAL_STEPS + 1):
        assert model.step(DEFAULT_SLIP_DT_S, sim_time_s=step_index * DEFAULT_SLIP_DT_S) is None
    assert model.is_attached is True
    assert backend.release_calls == 0
    assert [row.event for row in model.telemetry] == [EVENT_ATTACH_ATTEMPT]


def test_degraded_seal_slips_on_the_predicted_step():
    quality = SurfaceQualityInput(0.75, 0.10)
    model, backend, attach, seed = _attaching_model(quality)
    probability = attach.assessment.attachment_probability
    hazard = 0.20 * (1.0 - probability)
    slip_probability = -math.expm1(-hazard * DEFAULT_SLIP_DT_S)
    replay = random.Random(seed)
    assert replay.random() == attach.seal_sample
    expected_step = None
    for step_index in range(1, 5000):
        if replay.random() < slip_probability:
            expected_step = step_index
            break
    assert expected_step is not None
    event = None
    actual_step = None
    for step_index in range(1, expected_step + 1):
        event = model.step(DEFAULT_SLIP_DT_S, sim_time_s=step_index * DEFAULT_SLIP_DT_S)
        if event is not None:
            actual_step = step_index
            break
    assert actual_step == expected_step
    assert isinstance(event, SlipEvent)
    assert event.object_id == 1
    assert event.dt_s == DEFAULT_SLIP_DT_S
    assert event.slip_hazard_per_s == hazard
    assert event.slip_probability == slip_probability
    assert event.slip_sample < slip_probability
    assert event.released is True
    assert model.is_attached is False
    assert model.held_object_id is None
    assert backend.release_calls == 1
    slip_rows = [row for row in model.telemetry if row.event == EVENT_SLIP]
    assert len(slip_rows) == 1
    row = slip_rows[0]
    assert row.gate_reason == GATE_REASON_SLIP_DETECTED
    assert row.object_id == 1
    assert row.C_flat == quality.C_flat
    assert row.slip_hazard_per_s == hazard
    assert row.slip_probability == slip_probability
    assert row.slip_sample == event.slip_sample
    assert row.dt_s == DEFAULT_SLIP_DT_S
    assert row.constraint_id == attach.constraint_id
    assert row.attached is False
    assert row.constraint_anchored is False


def test_zero_hazard_configuration_never_slips():
    config = ComplianceConfig(gripper=GripperConfig(slip_hazard_per_s=0.0))
    model, backend, attach, _ = _attaching_model(SurfaceQualityInput(0.99, 0.02), config=config)
    assert attach.assessment.attachment_probability < 1.0
    for step_index in range(1, PERFECT_SEAL_STEPS + 1):
        assert model.step(DEFAULT_SLIP_DT_S, sim_time_s=float(step_index)) is None
    assert model.is_attached is True
    assert backend.release_calls == 0


def test_step_when_detached_returns_none_without_consuming_the_rng():
    model_a, _ = _model(seed=17)
    model_b, _ = _model(seed=17)
    assert model_a.step(0.05) is None
    assert model_a.step(0.05, sim_time_s=3.0) is None
    assert model_a.step(0.0) is None
    assert model_a.step(-1.0) is None
    assert model_a.telemetry == ()
    model_a.attempt_attach(1, SurfaceQualityInput(0.80, 0.26))
    model_b.attempt_attach(1, SurfaceQualityInput(0.80, 0.26))
    assert model_a.telemetry[-1].seal_sample == model_b.telemetry[-1].seal_sample


@pytest.mark.parametrize("dt", [0.0, -0.1, math.nan, math.inf])
def test_step_validates_dt_while_attached(dt):
    model, _ = _model(seed=2)
    assert model.attempt_attach(15, SurfaceQualityInput(1.0, 0.0)).attached
    with pytest.raises(ValueError):
        model.step(dt)
    assert model.is_attached is True
    assert len(model.telemetry) == 1


def test_step_rejects_non_numeric_dt_and_negative_sim_time():
    model, _ = _model(seed=2)
    assert model.attempt_attach(15, SurfaceQualityInput(1.0, 0.0)).attached
    with pytest.raises(TypeError):
        model.step("0.05")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        model.step(0.05, sim_time_s=-1.0)
    assert model.is_attached is True


def test_external_release_is_detected_as_anchor_lost():
    model, backend = _model(seed=6)
    attach = model.attempt_attach(16, SurfaceQualityInput(1.0, 0.0))
    assert attach.attached
    backend.release()
    assert model.is_attached is False
    assert model.held_object_id == 16
    assert model.step(0.05, sim_time_s=1.0) is None
    lost = [row for row in model.telemetry if row.event == EVENT_ANCHOR_LOST]
    assert len(lost) == 1
    row = lost[0]
    assert row.gate_reason == GATE_REASON_ANCHOR_LOST
    assert row.object_id == 16
    assert row.constraint_id == attach.constraint_id
    assert row.attached is False
    assert row.sequence == 2
    assert model.held_object_id is None
    assert model.step(0.05, sim_time_s=2.0) is None
    assert [item.event for item in model.telemetry] == [EVENT_ATTACH_ATTEMPT, EVENT_ANCHOR_LOST]


def test_attempt_after_an_external_loss_records_the_loss_then_the_attempt():
    model, backend = _model(seed=6)
    assert model.attempt_attach(17, SurfaceQualityInput(1.0, 0.0)).attached
    backend.release()
    result = model.attempt_attach(18, SurfaceQualityInput(1.0, 0.0))
    assert result.attached is True
    assert [row.event for row in model.telemetry] == [
        EVENT_ATTACH_ATTEMPT,
        EVENT_ANCHOR_LOST,
        EVENT_ATTACH_ATTEMPT,
    ]
    assert [row.sequence for row in model.telemetry] == [1, 2, 3]
    assert model.held_object_id == 18


def test_release_is_idempotent_and_records_exactly_once():
    model, backend = _model(seed=8)
    assert model.release() is False
    assert model.telemetry == ()
    assert model.attempt_attach(19, SurfaceQualityInput(1.0, 0.0)).attached
    assert model.release(sim_time_s=4.0) is True
    assert model.release() is False
    rows = [row for row in model.telemetry if row.event == EVENT_RELEASE]
    assert len(rows) == 1
    assert rows[0].gate_reason == GATE_REASON_RELEASED
    assert rows[0].object_id == 19
    assert rows[0].sim_time_s == 4.0
    assert rows[0].attached is False
    assert rows[0].constraint_id == 1
    assert rows[0].sequence == 2
    assert model.is_attached is False
    assert model.held_object_id is None
    assert backend.release_calls == 1


def test_tiny_timestep_never_slips():
    model, backend, _, _ = _attaching_model(SurfaceQualityInput(0.75, 0.10))
    for _ in range(50):
        assert model.step(1e-12) is None
    assert model.is_attached is True
    assert backend.release_calls == 0


def test_summary_counts_match_the_records():
    model, _ = _model(seed=13)
    model.record_surface_quality(SurfaceQualityInput(1.0, 0.0))
    model.attempt_attach(1, SurfaceQualityInput(0.55, 0.0))
    model.attempt_attach(2, SurfaceQualityInput(1.0, 0.70))
    low_probability = SurfaceQualityInput(0.601, 0.0)
    result = None
    for offset in range(50):
        result = model.attempt_attach(10 + offset, low_probability)
        if result.attached:
            model.release()
            continue
        break
    assert result is not None
    assert result.gate_reason == GATE_REASON_SEAL_SAMPLE_FAILED
    assert model.attempt_attach(3, SurfaceQualityInput(1.0, 0.0)).attached
    assert model.release() is True
    slip_quality = SurfaceQualityInput(0.75, 0.10)
    slipped = False
    for attempt_index in range(20):
        attach = model.attempt_attach(60 + attempt_index, slip_quality)
        if not attach.attached:
            continue
        for step_index in range(1, 5000):
            if model.step(DEFAULT_SLIP_DT_S, sim_time_s=float(step_index)) is not None:
                slipped = True
                break
        break
    assert slipped is True

    records = model.telemetry
    summary = summarize_records(records)
    attempts = [row for row in records if row.event == EVENT_ATTACH_ATTEMPT]
    seal_failures = sum(
        1 for row in attempts if row.gate_reason == GATE_REASON_SEAL_SAMPLE_FAILED
    )
    assert seal_failures >= 1
    assert summary.record_count == len(records)
    assert summary.assess_records == 1
    assert summary.attach_attempts == len(attempts)
    assert summary.attachments_anchored == sum(
        1 for row in attempts if row.gate_reason == GATE_REASON_ANCHORED
    )
    assert summary.flatness_rejections == 1
    assert summary.tilt_rejections == 1
    assert summary.seal_sample_failures == seal_failures
    assert summary.anchor_failures == 0
    assert summary.attach_rejections == 2 + seal_failures
    assert summary.attach_rejections == (
        summary.flatness_rejections
        + summary.tilt_rejections
        + summary.seal_sample_failures
        + summary.anchor_failures
    )
    assert summary.slips == 1
    assert summary.releases == sum(1 for row in records if row.event == EVENT_RELEASE)
    assert summary.releases >= 1
    assert summary.anchor_lost_events == 0
    assert tuple(summary.to_dict()) == SUMMARY_KEYS
    assert model.payload().summary == summary


def _replay_script(seed: int) -> SuctionComplianceModel:
    model, _ = _model(seed=seed)
    model.record_surface_quality(SurfaceQualityInput(1.0, 0.0), sim_time_s=0.0)
    model.attempt_attach(1, SurfaceQualityInput(0.80, 0.26), sim_time_s=0.1)
    for step_index in range(1, 101):
        model.step(DEFAULT_SLIP_DT_S, sim_time_s=0.1 + step_index * DEFAULT_SLIP_DT_S)
    model.release(sim_time_s=20.0)
    model.attempt_attach(2, SurfaceQualityInput(0.55, 0.0), sim_time_s=21.0)
    model.record_surface_quality(SurfaceQualityInput(1.0, 0.70), object_id=3, sim_time_s=22.0)
    return model


def test_payload_is_byte_identical_for_the_same_seed_and_script():
    first = _replay_script(19)
    second = _replay_script(19)
    assert first.payload().to_json() == second.payload().to_json()
    assert first.telemetry_digest() == second.telemetry_digest()
    assert first.payload().telemetry_sha256 == telemetry_digest(first.telemetry)
    assert first.payload().records == first.telemetry
    assert first.payload().to_dict()["summary"] == summarize_records(first.telemetry).to_dict()


def test_seed_changes_the_digest_but_not_the_hard_gate_reasons():
    first = _replay_script(19)
    other = _replay_script(20)
    assert first.telemetry_digest() != other.telemetry_digest()
    hard_first = [row.gate_reason for row in first.telemetry if row.passes_hard_gate is False]
    hard_other = [row.gate_reason for row in other.telemetry if row.passes_hard_gate is False]
    assert hard_first == hard_other == [GATE_REASON_FLATNESS_BELOW_MIN, GATE_REASON_TILT_ABOVE_MAX]
    assert [row.event for row in first.telemetry] == [row.event for row in other.telemetry]


def test_payload_json_is_compact_and_schema_versioned():
    model = _replay_script(19)
    payload = model.payload()
    text = payload.to_json()
    assert payload.schema_version == D31_COMPLIANCE_SCHEMA_VERSION == "1.0"
    assert text == json.dumps(payload.to_dict(), separators=(",", ":"), sort_keys=False)
    assert " " not in text
    assert json.loads(text) == payload.to_dict()
    assert tuple(payload.to_dict()) == (
        "schema_version",
        "config",
        "summary",
        "records",
        "telemetry_sha256",
    )
    assert tuple(payload.to_dict()["config"]) == CONFIG_FIELD_ORDER
    assert len(payload.records) == len(payload.to_dict()["records"])


def test_empty_telemetry_payload_is_consistent():
    model, _ = _model()
    payload = model.payload()
    assert payload.records == ()
    assert payload.summary.record_count == 0
    assert payload.summary.attach_rejections == 0
    assert payload.summary.to_dict()["slips"] == 0
    assert payload.telemetry_sha256 == telemetry_digest(())
    assert payload.to_dict()["records"] == []
    assert json.loads(payload.to_json())["telemetry_sha256"] == payload.telemetry_sha256


@pytest.fixture(scope="module")
def probe_result() -> ComplianceProbeResult:
    return run_compliance_probe()


def test_probe_verdict_and_criteria_are_pass(probe_result):
    assert isinstance(probe_result, ComplianceProbeResult)
    assert probe_result.verdict == COMPLIANCE_VERDICT_PASS
    assert probe_result.verdict_passed is True
    assert probe_result.schema_version == D31_COMPLIANCE_SCHEMA_VERSION
    assert probe_result.seed == DEFAULT_PROBE_SEED
    assert [criterion.name for criterion in probe_result.criteria] == list(PROBE_CRITERIA)
    assert all(criterion.passed for criterion in probe_result.criteria)
    assert probe_result.payload.summary.record_count == len(probe_result.payload.records)
    assert probe_result.payload.summary.attachments_anchored > 0
    assert probe_result.payload.summary.flatness_rejections >= 1
    assert probe_result.payload.summary.tilt_rejections >= 1
    assert probe_result.payload.summary.slips >= 1


def test_probe_scenarios_cover_the_documented_matrix(probe_result):
    assert [scenario.name for scenario in probe_result.scenarios] == [
        "perfect_surface",
        "flatness_boundary",
        "flatness_below_min",
        "tilt_boundary",
        "tilt_beyond_max",
        "marginal_surface",
        "degraded_seal_slip",
    ]
    perfect = probe_result.scenarios[0]
    assert perfect.attachment_probability == 1.0
    assert perfect.gate_reason == GATE_REASON_ANCHORED
    assert perfect.attached is True
    assert perfect.constraint_anchored is True
    assert perfect.slip_step is None
    assert perfect.steps == PERFECT_SEAL_STEPS
    for row in probe_result.scenarios[1:5]:
        assert row.attached is False
        assert row.seal_sample is None
        assert row.C_tilt == 1.0 if row.name.startswith("tilt_") else row.C_tilt == pytest.approx(0.0)
    marginal = probe_result.scenarios[5]
    assert marginal.assessment_gate_reason == GATE_REASON_ACCEPTED
    assert marginal.gate_reason in (GATE_REASON_ANCHORED, GATE_REASON_SEAL_SAMPLE_FAILED)
    degraded = probe_result.scenarios[6]
    assert degraded.attached is True
    assert degraded.slip_step is not None and degraded.slip_step >= 1
    assert degraded.steps == degraded.slip_step


def test_probe_is_deterministic_across_runs():
    first = run_compliance_probe()
    second = run_compliance_probe()
    assert first.payload.to_json() == second.payload.to_json()
    assert first.payload.telemetry_sha256 == second.payload.telemetry_sha256
    assert first.scenarios == second.scenarios
    assert first.criteria == second.criteria
    assert first.to_dict() == second.to_dict()


def test_probe_rejects_a_non_integer_seed():
    with pytest.raises(ValueError):
        run_compliance_probe(seed="2026")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        run_compliance_probe(seed=True)


def test_write_compliance_json_and_report_are_deterministic(tmp_path, probe_result):
    json_path = tmp_path / "d31_suction_compliance.json"
    report_path = tmp_path / "d31_suction_compliance_report.md"
    assert write_compliance_json(json_path, result=probe_result) == json_path
    again_json = write_compliance_json(tmp_path / "again.json", result=probe_result)
    text_json = json_path.read_text(encoding="utf-8")
    assert text_json == again_json.read_text(encoding="utf-8")
    assert text_json == probe_result.payload.to_json()
    assert json.loads(text_json)["schema_version"] == D31_COMPLIANCE_SCHEMA_VERSION

    assert (
        write_compliance_report(
            report_path,
            result=probe_result,
            json_path=json_path,
            pytest_pass_count=42,
            pytest_total=42,
        )
        == report_path
    )
    again_report = write_compliance_report(
        tmp_path / "again.md",
        result=probe_result,
        json_path=json_path,
        pytest_pass_count=42,
        pytest_total=42,
    )
    text_report = report_path.read_text(encoding="utf-8")
    assert text_report == again_report.read_text(encoding="utf-8")
    assert "**42 passed** out of **42 collected**, 0 failures, 0 skipped." in text_report


def test_report_contains_schema_parameters_and_verdict(tmp_path, probe_result):
    report_path = write_compliance_report(tmp_path / "report.md", result=probe_result)
    text = report_path.read_text(encoding="utf-8")
    assert "# D31 Suction Compliance Report (Week 7)" in text
    for section in (
        "## 1. Executive Summary",
        "## 2. Model Parameters",
        "## 3. Telemetry Schema",
        "## 4. Probe Matrix",
        "## 5. Probe Criteria & Verdict",
        "## 6. Edge-Case Checks",
        "## 7. Pytest Verification",
        "## 8. Scope & Boundaries",
    ):
        assert section in text
    assert f"**Probe verdict**: **{probe_result.verdict}**" in text
    assert probe_result.payload.telemetry_sha256 in text
    assert "`FLATNESS_BELOW_MIN`" in text
    assert "`TILT_ABOVE_MAX`" in text
    assert "`C_flat`" in text and "`C_tilt`" in text
    assert "Exact count not supplied for this regeneration" in text
    for scenario in probe_result.scenarios:
        assert f"`{scenario.name}`" in text
    for key in RECORD_FIELD_ORDER:
        assert f"`{key}`" in text


def test_writers_reject_directories_and_invalid_counts(tmp_path, probe_result):
    directory = tmp_path / "as_directory"
    directory.mkdir()
    with pytest.raises(OSError):
        write_compliance_json(directory, result=probe_result)
    with pytest.raises(OSError):
        write_compliance_report(directory, result=probe_result)
    with pytest.raises(ValueError):
        write_compliance_report(tmp_path / "bad.md", result=probe_result, pytest_pass_count=-1)
    with pytest.raises(ValueError):
        write_compliance_report(
            tmp_path / "bad.md", result=probe_result, pytest_pass_count=5, pytest_total=3
        )
    with pytest.raises(ValueError):
        write_compliance_json(tmp_path / "bad.json", result="not-a-result")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        write_compliance_report(tmp_path / "bad.md", result="not-a-result")  # type: ignore[arg-type]


def test_write_compliance_json_accepts_a_payload_directly(tmp_path, probe_result):
    path = write_compliance_json(tmp_path / "payload.json", result=probe_result.payload)
    assert path.read_text(encoding="utf-8") == probe_result.payload.to_json()


@pytest.fixture
def physics_client():
    client_id = bullet.connect(bullet.DIRECT)
    assert client_id >= 0
    bullet.setGravity(0, 0, -9.81, physicsClientId=client_id)
    bullet.setTimeStep(1 / 240, physicsClientId=client_id)
    yield client_id
    if bullet.isConnected(client_id):
        bullet.disconnect(physicsClientId=client_id)


def _create_tool_and_item(client_id):
    tool = bullet.createMultiBody(baseMass=0, basePosition=(0, 0, 0), physicsClientId=client_id)
    shape = bullet.createCollisionShape(
        bullet.GEOM_BOX, halfExtents=(0.03, 0.03, 0.03), physicsClientId=client_id
    )
    item = bullet.createMultiBody(
        baseMass=0.2,
        baseCollisionShapeIndex=shape,
        basePosition=(0.20, 0, 0),
        physicsClientId=client_id,
    )
    return tool, item


def test_model_anchors_a_real_d08_constraint_in_a_direct_client(physics_client):
    tool, item = _create_tool_and_item(physics_client)
    gripper = SuctionGripper(physics_client, tool, -1, rng=random.Random(7))
    model = SuctionComplianceModel(gripper, rng=random.Random(11))
    assert model.config.gripper == GripperConfig()
    result = model.attempt_attach(item, SurfaceQualityInput(1.0, 0.0), sim_time_s=0.0)
    assert result.attached is True
    assert result.constraint_anchored is True
    assert isinstance(result.constraint_id, int)
    assert result.constraint_id == gripper.constraint_id
    assert bullet.getNumConstraints(physicsClientId=physics_client) == 1
    assert model.is_attached is True
    assert result.record.constraint_id == result.constraint_id
    assert result.record.constraint_anchored is True
    bullet.resetBasePositionAndOrientation(
        tool,
        (0.5, 0, 0),
        bullet.getQuaternionFromEuler((0, 0, math.pi / 2)),
        physicsClientId=physics_client,
    )
    for _ in range(120):
        bullet.stepSimulation(physicsClientId=physics_client)
    position, _ = bullet.getBasePositionAndOrientation(item, physicsClientId=physics_client)
    assert position[0] == pytest.approx(0.5, abs=0.05)
    assert position[1] == pytest.approx(0.20, abs=0.05)


def test_model_release_removes_the_pybullet_constraint(physics_client):
    tool, item = _create_tool_and_item(physics_client)
    gripper = SuctionGripper(physics_client, tool, -1, rng=random.Random(7))
    model = SuctionComplianceModel(gripper, rng=random.Random(11))
    assert model.attempt_attach(item, SurfaceQualityInput(1.0, 0.0)).attached
    assert bullet.getNumConstraints(physicsClientId=physics_client) == 1
    assert model.release() is True
    assert bullet.getNumConstraints(physicsClientId=physics_client) == 0
    assert gripper.is_attached is False
    assert model.is_attached is False
    assert [row.event for row in model.telemetry] == [EVENT_ATTACH_ATTEMPT, EVENT_RELEASE]


def test_slip_on_the_real_d08_gripper_removes_the_pybullet_constraint(physics_client):
    tool, item = _create_tool_and_item(physics_client)
    gripper = SuctionGripper(physics_client, tool, -1, rng=random.Random(7))
    quality = SurfaceQualityInput(0.75, 0.10)
    attach = None
    model = None
    for seed in range(60):
        model = SuctionComplianceModel(gripper, rng=random.Random(seed))
        attach = model.attempt_attach(item, quality, sim_time_s=0.0)
        if attach.attached:
            break
    assert model is not None and attach is not None
    assert attach.attached is True
    assert bullet.getNumConstraints(physicsClientId=physics_client) == 1
    slipped = None
    for step_index in range(1, 5000):
        slipped = model.step(DEFAULT_SLIP_DT_S, sim_time_s=float(step_index))
        if slipped is not None:
            break
    assert slipped is not None
    assert slipped.released is True
    assert slipped.record.constraint_id == attach.constraint_id
    assert bullet.getNumConstraints(physicsClientId=physics_client) == 0
    assert gripper.is_attached is False
    assert model.is_attached is False
    assert slipped.record.gate_reason == GATE_REASON_SLIP_DETECTED


def test_d08_suction_gripper_contract_is_unchanged():
    assert [field.name for field in dataclasses.fields(GripperConfig)] == [
        "min_flatness",
        "max_tilt_rad",
        "slip_hazard_per_s",
    ]
    assert [field.name for field in dataclasses.fields(SurfaceQualityInput)] == [
        "C_flat",
        "C_tilt_rad",
    ]
    for name in ("try_attach", "step", "release", "attachment_probability"):
        assert callable(getattr(SuctionGripper, name))
    config = GripperConfig()
    assert SuctionGripper.attachment_probability(
        SurfaceQualityInput(0.80, 0.0), config
    ) == pytest.approx((0.80 - 0.60) / (1.0 - 0.60))
    assert SuctionGripper.attachment_probability(SurfaceQualityInput(0.60, 0.0), config) == 0.0
    assert SuctionGripper.attachment_probability(SurfaceQualityInput(1.0, 0.5236), config) == 0.0


def test_module_stays_stdlib_plus_d08_without_pybullet_or_protected_imports():
    import simulation.suction_compliance as module

    source = pathlib.Path(module.__file__).read_text(encoding="utf-8")
    assert "import pybullet" not in source
    assert "from pybullet" not in source
    assert "from simulation.paths" not in source
    assert "simulation.robot_daemon" not in source
    assert "sqlite3" not in source
    assert "from simulation.sim_gripper import" in source
