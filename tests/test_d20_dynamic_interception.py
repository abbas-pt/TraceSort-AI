"""D20 - Dynamic interception & final OBB evaluation verification suite.

Covers the closed-loop D18 -> D17 -> D16 -> D19 interception trial in headless
PyBullet (nominal and belt-jitter), structured rejection of unreachable/
late-horizon/residue targets with JSONL logging, the rotated-IoU OBB
`mAP@0.5` harness, the Gate 4 decision logic and the deterministic report
artifacts.
"""

from __future__ import annotations

from dataclasses import replace as dc_replace
import json
from pathlib import Path
from typing import Any

import pytest

from simulation import dynamic_interception as di
from simulation import eval_obb_final as ev
from simulation.ik_dls import DEFAULT_IK_SEED, geometric_jacobian
from simulation.paths import data_path
from simulation.moving_frame import (
    BELT_DISCHARGE_X_M,
    MAX_BELT_SPEED_MPS,
    MIN_BELT_SPEED_MPS,
    NOMINAL_BELT_SPEED_MPS,
    MovingFramePredictor,
)


def _config(tmp_path: Path, **overrides: object) -> di.InterceptionConfig:
    defaults: dict[str, Any] = {
        "capture_x_m": -0.30,
        "settle_s": 0.10,
        "telemetry_path": tmp_path / "d20_telemetry.jsonl",
    }
    defaults.update(overrides)
    return di.InterceptionConfig(**defaults)


def _box(
    class_id: int,
    center_x: float = 0.3,
    center_y: float = 0.4,
    width: float = 0.10,
    height: float = 0.08,
    *,
    confidence: float = 1.0,
) -> ev.ObbBox:
    corners = (
        center_x - width / 2.0,
        center_y - height / 2.0,
        center_x + width / 2.0,
        center_y - height / 2.0,
        center_x + width / 2.0,
        center_y + height / 2.0,
        center_x - width / 2.0,
        center_y + height / 2.0,
    )
    return ev.ObbBox(class_id, corners, confidence)


def _perfect_samples() -> tuple[ev.ObbEvaluationSample, ...]:
    return (
        ev.ObbEvaluationSample(
            image="a.jpg",
            ground_truths=(_box(1, 0.2, 0.2), _box(2, 0.6, 0.3)),
            predictions=(
                _box(1, 0.2, 0.2, confidence=0.91),
                _box(2, 0.6, 0.3, confidence=0.83),
            ),
        ),
        ev.ObbEvaluationSample(
            image="b.jpg",
            ground_truths=(_box(0, 0.4, 0.5),),
            predictions=(_box(0, 0.4, 0.5, confidence=0.88),),
        ),
    )


def _real_weights_report() -> ev.ObbEvaluationReport:
    report = ev.evaluate_obb_samples(_perfect_samples())
    return dc_replace(
        report,
        is_mock=False,
        provenance="yolo11n_obb_v34_weights",
        weights_path=str(data_path("models", "yolo11n_obb_v34", "best.pt")),
        dataset_path=str(data_path("datasets", "taco_v34", "obb")),
    )


def _trial_payload() -> dict[str, object]:
    return {
        "success": True,
        "phase": "DEPOSITED",
        "contact_time_s": 2.0416666666666665,
        "min_distance_m": 0.0031,
        "contact_x_m": 0.1848,
        "pad_contact_points": 2,
        "grasp_acquired": True,
        "deposited": True,
        "target_bin": 1,
        "belt_command_min_mps": 0.245,
        "belt_command_max_mps": 0.255,
        "jitter_success": True,
        "jitter_min_distance_m": 0.0045,
        "jitter_belt_min_mps": 0.245,
        "jitter_belt_max_mps": 0.255,
        "telemetry_path": "simulation/reports/d20_trial.jsonl",
    }


def test_d20_roadmap_constants_and_public_api() -> None:
    assert di.DYNAMIC_INTERCEPTION_SCHEMA_VERSION == "d20.1"
    assert di.PHYSICS_RATE_HZ == pytest.approx(240.0)
    assert di.TIME_STEP_S == pytest.approx(1.0 / 240.0)
    assert di.CONTACT_TOLERANCE_M == pytest.approx(0.03)
    assert di.MAX_INTERCEPT_X_M == pytest.approx(BELT_DISCHARGE_X_M)
    assert di.MAX_INTERCEPT_X_M == pytest.approx(0.90)
    assert di.SUCTION_PAD_RADIUS_M > 0.0
    assert di.SUCTION_PAD_HEIGHT_M > 0.0
    assert di.LIFT_CLEARANCE_M > 0.0
    assert di.TRANSFER_SETTLE_S > 0.0
    required = {
        "DynamicInterceptionController",
        "InterceptionConfig",
        "InterceptionPhase",
        "InterceptionPlan",
        "InterceptionRejectionReason",
        "InterceptionResult",
        "InterceptionTelemetryRecord",
        "make_predictor",
        "plan_dynamic_interception",
        "write_telemetry_jsonl",
    }
    assert required <= set(di.__all__)
    defaults = di.DEFAULT_INTERCEPTION_CONFIG
    assert defaults.belt_velocity_mps == pytest.approx(NOMINAL_BELT_SPEED_MPS)
    assert MIN_BELT_SPEED_MPS <= defaults.belt_velocity_mps <= MAX_BELT_SPEED_MPS


def test_d20_plan_uses_d18_window_and_jacobian_mapped_terminal_velocity() -> None:
    config = _config(Path("."))
    predictor = di.make_predictor(config)
    controller = di.DynamicInterceptionController(config=config)
    plan = controller.plan(predictor, DEFAULT_IK_SEED)
    assert plan.feasible is True
    assert plan.reason_code is None
    assert plan.trajectory is not None
    window = plan.window
    assert window.feasible is True
    start_time = window.start_time_s
    end_time = window.end_time_s
    assert start_time is not None and end_time is not None
    assert start_time <= plan.intercept_time_s <= end_time
    assert plan.intercept_belt_speed_mps == pytest.approx(
        NOMINAL_BELT_SPEED_MPS, abs=1e-9
    )
    assert plan.terminal_twist == pytest.approx(
        (NOMINAL_BELT_SPEED_MPS, 0.0, 0.0, 0.0, 0.0, 0.0), abs=1e-9
    )
    residual = plan.terminal_twist_residual
    assert residual is not None
    assert max(abs(value) for value in residual) < 1e-4
    assert plan.grasp_position_world[2] > plan.intercept_position_world[2]

    trajectory = plan.trajectory
    terminal_velocity = trajectory.terminal_velocity_rad_s
    jacobian = geometric_jacobian(trajectory.position_at(trajectory.duration_s))
    recovered = jacobian @ terminal_velocity
    assert recovered.shape == (6,)
    assert recovered[0] == pytest.approx(NOMINAL_BELT_SPEED_MPS, abs=1e-4)
    assert max(abs(value) for value in recovered[1:]) < 1e-4

    payload = plan.to_dict()
    json.dumps(payload, sort_keys=True)
    assert payload["schema_version"] == "d20.1"
    assert payload["feasible"] is True


def test_d20_plan_only_cli_writes_result_json(tmp_path: Path) -> None:
    path = tmp_path / "plan.json"
    exit_code = di.main(
        ["--plan-only", "--capture-x", "-0.30", "--result-json", str(path)]
    )
    assert exit_code == 0
    assert path.is_file()
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["feasible"] is True
    assert payload["schema_version"] == "d20.1"


def test_d20_target_beyond_discharge_is_rejected() -> None:
    config = _config(Path("."))
    predictor = MovingFramePredictor(
        initial_position_m=(0.95, 0.0, 0.15),
        nominal_velocity_mps=NOMINAL_BELT_SPEED_MPS,
    )
    plan = di.plan_dynamic_interception(predictor, DEFAULT_IK_SEED, config=config)
    assert plan.feasible is False
    assert plan.reason_code is di.InterceptionRejectionReason.TARGET_BEYOND_DISCHARGE
    assert plan.trajectory is None
    assert "discharge" in plan.detail.lower()
    assert plan.rejection_reason is not None


def test_d20_unreachable_target_is_rejected_with_d17_reason() -> None:
    config = _config(Path("."))
    predictor = MovingFramePredictor(
        initial_position_m=(-0.30, 0.9, 0.15),
        nominal_velocity_mps=NOMINAL_BELT_SPEED_MPS,
    )
    plan = di.plan_dynamic_interception(predictor, DEFAULT_IK_SEED, config=config)
    assert plan.feasible is False
    assert plan.reason_code is di.InterceptionRejectionReason.TARGET_UNREACHABLE
    assert plan.trajectory is None
    assert plan.window.reason_code.value == "OUTSIDE_WORKSPACE_ENVELOPE"
    assert plan.rejection_reason == "OUTSIDE_WORKSPACE_ENVELOPE"


def test_d20_residue_stream_is_bypassed() -> None:
    config = _config(Path("."), item_stream_id=0)
    predictor = di.make_predictor(config)
    plan = di.plan_dynamic_interception(predictor, DEFAULT_IK_SEED, config=config)
    assert plan.feasible is False
    assert plan.reason_code is di.InterceptionRejectionReason.RESIDUE_BYPASS
    assert plan.rejection_reason == "RESIDUE_BYPASS"
    assert plan.trajectory is None


def test_d20_late_horizon_is_rejected() -> None:
    config = _config(Path("."), t_max_s=0.02)
    predictor = MovingFramePredictor(
        initial_position_m=(-0.30, 0.0, 0.15),
        nominal_velocity_mps=NOMINAL_BELT_SPEED_MPS,
        horizon_s=0.02,
    )
    plan = di.plan_dynamic_interception(predictor, DEFAULT_IK_SEED, config=config)
    assert plan.feasible is False
    assert plan.reason_code is di.InterceptionRejectionReason.LATE_HORIZON
    assert plan.window.reason_code.value == "OUTSIDE_TIME_WINDOW"
    assert plan.trajectory is None


def test_d20_infeasible_quintic_horizon_is_rejected_not_stretched() -> None:
    config = _config(Path("."))
    predictor = di.make_predictor(config)
    plan = di.plan_dynamic_interception(
        predictor, DEFAULT_IK_SEED, config=config, duration_s=0.15
    )
    assert plan.feasible is False
    assert plan.reason_code is di.InterceptionRejectionReason.PLAN_INFEASIBLE
    assert plan.trajectory is None
    assert plan.detail
    assert plan.intercept_time_s == pytest.approx(0.15)


def test_d20_invalid_inputs_raise_value_error(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        di.InterceptionConfig(belt_velocity_mps=0.05)
    with pytest.raises(ValueError):
        di.InterceptionConfig(belt_jitter_amplitude_mps=0.005)  # missing frequency
    with pytest.raises(ValueError):
        di.InterceptionConfig(belt_velocity_mps=0.25, belt_jitter_amplitude_mps=0.30)
    with pytest.raises(ValueError):
        di.InterceptionConfig(contact_tolerance_m=0.0)
    with pytest.raises(ValueError):
        di.InterceptionConfig(target_bin=5)
    with pytest.raises(ValueError):
        di.InterceptionConfig(capture_x_m=1.4)
    config = _config(tmp_path)
    with pytest.raises(ValueError):
        di.make_predictor(config, initial_position_m=(0.0, 0.0))  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        di.plan_dynamic_interception("nope", DEFAULT_IK_SEED)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        di.plan_dynamic_interception(di.make_predictor(config), (0.0, 0.0))
    with pytest.raises(ValueError):
        di.write_telemetry_jsonl(42, tmp_path / "x.jsonl")


def test_d20_rejection_is_logged_without_arm_motion(tmp_path: Path) -> None:
    config = _config(tmp_path, item_stream_id=0)
    controller = di.DynamicInterceptionController(config=config)
    result = controller.run()
    assert result.success is False
    assert result.phase is di.InterceptionPhase.REJECTED
    assert result.reason_code is di.InterceptionRejectionReason.RESIDUE_BYPASS
    assert result.telemetry == ()
    assert result.telemetry_path is not None
    assert result.telemetry_path.is_file()
    lines = result.telemetry_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    record = json.loads(lines[0])
    assert record["event"] == "rejection"
    assert record["plan"]["reason_code"] == "RESIDUE_BYPASS"
    assert list(tmp_path.glob("*.db")) == []


def test_d20_nominal_trial_touches_grasps_and_deposits(tmp_path: Path) -> None:
    config = _config(tmp_path)
    result = di.DynamicInterceptionController(config=config).run()
    assert result.success is True, result.detail
    assert result.phase is di.InterceptionPhase.DEPOSITED
    assert result.reason_code is None
    assert result.plan.feasible is True
    contact_time = result.contact_time_s
    assert contact_time is not None and contact_time > 0.0
    contact_x = result.contact_x_m
    assert contact_x is not None
    assert contact_x <= di.MAX_INTERCEPT_X_M
    min_distance = result.min_distance_m
    assert min_distance is not None
    assert min_distance <= config.contact_tolerance_m
    assert result.pad_contact_points >= 1
    assert result.grasp_acquired is True
    assert result.deposited is True
    assert result.target_bin == config.target_bin
    belt_min = result.belt_command_min_mps
    belt_max = result.belt_command_max_mps
    assert belt_min is not None and belt_max is not None
    assert belt_min > 0.0
    assert MIN_BELT_SPEED_MPS <= belt_min
    assert belt_max <= MAX_BELT_SPEED_MPS
    assert result.steps == len(result.telemetry)
    telemetry_path = result.telemetry_path
    assert telemetry_path is not None and telemetry_path.is_file()

    lines = telemetry_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == len(result.telemetry) + 1
    first = json.loads(lines[0])
    assert first["phase"] == "TRACKING"
    assert first["belt_command_mps"] > 0.0
    final = json.loads(lines[-1])
    assert final["event"] == "result"
    assert final["summary"]["success"] is True
    assert final["summary"]["deposited"] is True
    contacts = [record for record in result.telemetry if record.contact]
    assert contacts
    assert any(record.pad_contact_points >= 1 for record in result.telemetry)
    assert list(tmp_path.glob("*.db")) == []


def test_d20_belt_jitter_trial_touches_and_deposits(tmp_path: Path) -> None:
    config = _config(
        tmp_path,
        belt_jitter_amplitude_mps=0.005,
        belt_jitter_frequency_hz=1.0,
    )
    result = di.DynamicInterceptionController(config=config).run()
    assert result.success is True, result.detail
    assert result.deposited is True
    assert result.grasp_acquired is True
    min_distance = result.min_distance_m
    assert min_distance is not None
    assert min_distance <= config.contact_tolerance_m
    assert result.pad_contact_points >= 1
    belt_min = result.belt_command_min_mps
    belt_max = result.belt_command_max_mps
    assert belt_min is not None and belt_max is not None
    assert belt_min >= 0.245 - 1e-6
    assert belt_max <= 0.255 + 1e-6
    assert result.plan.intercept_belt_speed_mps >= MIN_BELT_SPEED_MPS
    assert result.plan.intercept_belt_speed_mps <= MAX_BELT_SPEED_MPS
    telemetry_path = result.telemetry_path
    assert telemetry_path is not None and telemetry_path.is_file()


def test_d20_rotated_iou_geometry() -> None:
    first = _box(0, 0.3, 0.4)
    assert ev.rotated_iou(first, first) == pytest.approx(1.0)
    shifted = _box(0, 0.35, 0.4)
    assert ev.rotated_iou(first, shifted) == pytest.approx(1.0 / 3.0, abs=1e-9)
    disjoint = _box(0, 0.8, 0.8)
    assert ev.rotated_iou(first, disjoint) == pytest.approx(0.0)
    rotated = _box(0, 0.3, 0.4, 0.10, 0.10)
    assert 0.0 < ev.rotated_iou(first, rotated) < 1.0
    with pytest.raises(ValueError):
        ev.rotated_iou(first, "nope")  # type: ignore[arg-type]


def test_d20_perfect_predictions_give_map_of_one() -> None:
    report = ev.evaluate_obb_samples(_perfect_samples())
    assert report.schema_version == "d20.1"
    assert report.iou_threshold == pytest.approx(0.5)
    assert report.overall_map == pytest.approx(1.0)
    assert report.sample_count == 2
    assert report.ground_truth_count == 3
    assert report.prediction_count == 3
    assert report.is_mock is False
    for item in report.per_class:
        if item.ground_truth_count:
            assert item.average_precision == pytest.approx(1.0)
            assert item.true_positives == item.ground_truth_count
        else:
            assert item.average_precision is None
    payload = report.to_dict()
    assert json.loads(json.dumps(payload, sort_keys=True)) == payload
    repeat = ev.evaluate_obb_samples(_perfect_samples())
    assert repeat.to_dict() == payload


def test_d20_wrong_class_and_duplicate_predictions_reduce_ap() -> None:
    ground_truths = tuple(box for sample in _perfect_samples() for box in sample.ground_truths)
    wrong = tuple(
        _box((box.class_id + 1) % 5, 0.9, 0.9, confidence=0.9) for box in ground_truths
    )
    report = ev.evaluate_obb_predictions(
        {"a.jpg": ground_truths[:2], "b.jpg": ground_truths[2:]},
        {"a.jpg": wrong[:2], "b.jpg": wrong[2:]},
    )
    assert report.overall_map == pytest.approx(0.0)
    assert sum(item.true_positives for item in report.per_class) == 0

    duplicated = ev.evaluate_obb_predictions(
        {"dup.jpg": (_box(1, 0.3, 0.3), _box(1, 0.7, 0.7))},
        {
            "dup.jpg": (
                _box(1, 0.3, 0.3, confidence=0.95),
                _box(1, 0.3, 0.3, confidence=0.80),
            )
        },
    )
    class_one = duplicated.per_class[1]
    assert class_one.true_positives == 1
    assert class_one.false_positives == 1
    class_one_ap = class_one.average_precision
    assert class_one_ap is not None
    assert class_one_ap < 1.0


def test_d20_gate_logic_accuracy_and_provenance() -> None:
    report = _real_weights_report()
    gate = ev.verify_gate(report)
    assert gate.accuracy_passed is True
    assert gate.provenance_passed is True
    assert gate.passed is True
    assert gate.measured_map == pytest.approx(1.0)
    assert gate.threshold == pytest.approx(0.82)

    low = dc_replace(report, overall_map=0.50)
    low_gate = ev.verify_gate(low)
    assert low_gate.accuracy_passed is False
    assert low_gate.passed is False
    assert "shortfall" in low_gate.detail

    exactly = dc_replace(report, overall_map=0.82)
    assert ev.verify_gate(exactly).passed is True

    mock = dc_replace(
        report, is_mock=True, provenance="deterministic_harness_fallback"
    )
    mock_gate = ev.verify_gate(mock)
    assert mock_gate.accuracy_passed is True
    assert mock_gate.provenance_passed is False
    assert mock_gate.passed is False
    assert ev.verify_gate(mock, require_real_weights=False).passed is True


def test_d20_deterministic_fallback_is_mock_and_reproducible() -> None:
    report = ev.build_deterministic_evaluation(seed=0)
    assert report.is_mock is True
    assert report.provenance == "deterministic_harness_fallback"
    assert report.weights_path is None
    assert report.dataset_path is None
    assert report.overall_map >= ev.GATE_MAP50_THRESHOLD
    assert report.sample_count == 8
    assert report.ground_truth_count == 16
    repeat = ev.build_deterministic_evaluation(seed=0)
    assert repeat.to_dict() == report.to_dict()
    gate = ev.verify_gate(report)
    assert gate.provenance_passed is False
    assert gate.passed is False


def test_d20_label_loader_and_validation(tmp_path: Path) -> None:
    label = tmp_path / "sample.txt"
    label.write_text(
        "1 0.1 0.1 0.3 0.1 0.3 0.3 0.1 0.3\n"
        "3 0.5 0.5 0.7 0.5 0.7 0.7 0.5 0.7\n",
        encoding="utf-8",
    )
    boxes = ev.load_obb_label_file(label)
    assert [box.class_id for box in boxes] == [1, 3]
    assert all(box.confidence == pytest.approx(1.0) for box in boxes)
    assert len(boxes[0].corners) == 8

    bad = tmp_path / "bad.txt"
    bad.write_text("1 0.1 0.1 0.3\n", encoding="utf-8")
    with pytest.raises(ValueError):
        ev.load_obb_label_file(bad)
    unknown = tmp_path / "unknown.txt"
    unknown.write_text("9 0.1 0.1 0.3 0.1 0.3 0.3 0.1 0.3\n", encoding="utf-8")
    with pytest.raises(ValueError):
        ev.load_obb_label_file(unknown)


def test_d20_report_artifacts_are_complete_and_deterministic(tmp_path: Path) -> None:
    report = _real_weights_report()
    gate = ev.verify_gate(report)
    evidence = ev.PytestEvidence(
        passed=229, failed=0, command="python -m pytest -q"
    )

    gate_path = tmp_path / "d20_gate4_report.md"
    ev.write_gate4_report(
        gate_path,
        report=report,
        gate=gate,
        interception=_trial_payload(),
        pytest_evidence=evidence,
        notes=("Harness verified against the trained YOLO11n-OBB checkpoint.",),
    )
    text = gate_path.read_text(encoding="utf-8")
    assert "# D20 Gate 4 Report" in text
    assert "## Gate 4 criteria" in text
    assert "`mAP@0.5`" in text or "mAP@0.5" in text
    assert "100.00%" in text
    assert "82.00%" in text
    assert "PASS" in text
    assert "Moving-box interception evidence" in text
    assert "pad_contact_points" not in text  # rendered row, not raw JSON
    assert "Suction-pad contact points | 2" in text
    assert "Jitter trial success | True" in text
    assert "229 passed" in text
    assert "0.0031" in text
    assert "## Handoff to Reza" in text

    repeat_path = tmp_path / "d20_gate4_report_repeat.md"
    ev.write_gate4_report(
        repeat_path,
        report=report,
        gate=gate,
        interception=_trial_payload(),
        pytest_evidence=evidence,
        notes=("Harness verified against the trained YOLO11n-OBB checkpoint.",),
    )
    assert gate_path.read_bytes() == repeat_path.read_bytes()

    summary_path = tmp_path / "week_04_summary.md"
    ev.write_week4_summary(
        summary_path,
        report=report,
        gate=gate,
        interception=_trial_payload(),
        pytest_evidence=evidence,
    )
    summary = summary_path.read_text(encoding="utf-8")
    assert "# Week 4 Summary" in summary
    assert "## 1. Completed Deliverables" in summary
    assert "## 2. Exact pytest Pass Count" in summary
    assert "## 3. Contracts & Artifacts Ready for Handoff to Reza" in summary
    assert "## 4. Open Boundaries Deferred to Subsequent Weeks" in summary
    assert "**229 tests passing**" in summary
    assert "mAP@0.5" in summary
    assert "D16" in summary and "D17" in summary and "D18" in summary
    assert "D19" in summary and "D20" in summary
    assert "ByteTrack" in summary

    summary_repeat = tmp_path / "week_04_summary_repeat.md"
    ev.write_week4_summary(
        summary_repeat,
        report=report,
        gate=gate,
        interception=_trial_payload(),
        pytest_evidence=evidence,
    )
    assert summary_path.read_bytes() == summary_repeat.read_bytes()
    assert list(tmp_path.glob("*.db")) == []


def test_d20_report_writers_reject_bad_inputs(tmp_path: Path) -> None:
    report = _real_weights_report()
    gate = ev.verify_gate(report)
    with pytest.raises(ValueError):
        ev.write_gate4_report(tmp_path / "x.md", report="nope", gate=gate)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        ev.write_week4_summary(tmp_path / "y.md", report=report, gate="nope")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        ev.write_gate4_report(
            tmp_path / "z.md", report=report, gate=gate, interception=object()
        )


def test_d20_writer_reports_real_accuracy_shortfall(tmp_path: Path) -> None:
    report = dc_replace(_real_weights_report(), overall_map=0.25)
    gate = ev.verify_gate(report)
    assert gate.passed is False
    path = tmp_path / "d20_gate4_report.md"
    ev.write_gate4_report(
        path,
        report=report,
        gate=gate,
        interception=_trial_payload(),
        pytest_evidence=ev.PytestEvidence(passed=229),
    )
    text = path.read_text(encoding="utf-8")
    assert "25.00%" in text
    assert "FAIL" in text
    assert "shortfall" in text
    assert "accuracy gate passed" not in text
