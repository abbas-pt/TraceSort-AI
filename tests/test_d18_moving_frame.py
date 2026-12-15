"""D18 — Moving-frame kinematics (dynamic target tracking ``X_B(t)``) suite.

Verifies exact belt-frame prediction, belt-velocity jitter tracking, the D17- and
discharge-bounded interception window, and the Reza D18 handoff contract.
"""

from __future__ import annotations

import json
import math
import time

import numpy as np
import pytest

from simulation import moving_frame as module
from simulation.config import SimulationConfig
from simulation.moving_frame import (
    BELT_DISCHARGE_X_M,
    BELT_ENTRY_X_M,
    BELT_TRANSPORT_AXIS_WORLD,
    BELT_VELOCITY_TOLERANCE_FRACTION,
    DEFAULT_CAPTURE_LATENCY_S,
    DEFAULT_CAPTURE_POSITION_M,
    DEFAULT_PREDICTION_HORIZON_S,
    DEFAULT_PREDICTOR,
    DEFAULT_TARGET_ROTATION_SO3,
    DEFAULT_WINDOW_SAMPLES,
    JITTER_TRACKING_TOLERANCE_M,
    MAX_BELT_SPEED_MPS,
    MIN_BELT_SPEED_MPS,
    NOMINAL_BELT_SPEED_MPS,
    WINDOW_INSET_M,
    BeltVelocityProfile,
    BeltVelocityProfileKind,
    BeltVelocitySample,
    InterceptionWindow,
    InterceptionWindowReason,
    InterceptionWindowSample,
    JitterTrackingReport,
    MovingFramePredictor,
    MovingTargetState,
    WindowBoundary,
    evaluate_jitter_tracking_error,
    find_reachable_interception_window,
    predict_target_pose,
)
from simulation.workspace import (
    DEFAULT_WORKSPACE,
    OPERATIONAL_REACH_RADIUS_M,
    UR5_BASE_WORLD_POSITION_M,
    ReachabilityReason,
    is_target_reachable,
)

BASE = np.asarray(UR5_BASE_WORLD_POSITION_M, dtype=np.float64)
CAPTURE_X = DEFAULT_CAPTURE_POSITION_M[0]
CAPTURE_Y = DEFAULT_CAPTURE_POSITION_M[1]
CAPTURE_Z = DEFAULT_CAPTURE_POSITION_M[2]


def _predictor(
    x0: float = CAPTURE_X,
    speed: float = NOMINAL_BELT_SPEED_MPS,
    *,
    y: float = CAPTURE_Y,
    z: float = CAPTURE_Z,
    **kwargs: object,
) -> MovingFramePredictor:
    return MovingFramePredictor(
        initial_position_m=(x0, y, z),
        nominal_velocity_mps=speed,
        **kwargs,  # type: ignore[arg-type]
    )


def _envelope_low_x(y: float) -> float:
    """Analytic world x where a constant-y line enters the R = 0.85 m envelope."""

    dy = y - BASE[1]
    return float(BASE[0] - math.sqrt(OPERATIONAL_REACH_RADIUS_M**2 - dy**2))


def _percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, math.ceil(fraction * len(ordered)) - 1))
    return ordered[index]


def _simpson_displacement(
    profile: BeltVelocityProfile, start_s: float, end_s: float, steps: int = 20000
) -> float:
    """Independent high-resolution reference integral (Simpson's rule)."""

    step = (end_s - start_s) / float(steps)
    total = 0.0
    for index in range(steps + 1):
        weight = 1 if index in (0, steps) else (4 if index % 2 else 2)
        total += weight * profile.velocity_at(start_s + step * index)
    return total * step / 3.0


def _sinusoid_displacement(
    nominal: float,
    amplitude_fraction: float,
    frequency_hz: float,
    start_s: float,
    end_s: float,
    phase_rad: float = 0.0,
) -> float:
    """Closed-form integral of ``v_nom (1 + a sin(2*pi*f*t + phase))``."""

    omega = 2.0 * math.pi * frequency_hz
    return nominal * (end_s - start_s) + nominal * amplitude_fraction / omega * (
        math.cos(omega * start_s + phase_rad) - math.cos(omega * end_s + phase_rad)
    )


def test_d18_roadmap_constants_and_belt_contract() -> None:
    config = SimulationConfig()

    # Roadmap belt contract: [0.1, 0.5] m/s, nominal 0.25 m/s, +-2% tolerance.
    assert NOMINAL_BELT_SPEED_MPS == 0.25
    assert MIN_BELT_SPEED_MPS == 0.1
    assert MAX_BELT_SPEED_MPS == 0.5
    assert NOMINAL_BELT_SPEED_MPS == config.belt_speed
    assert MIN_BELT_SPEED_MPS < NOMINAL_BELT_SPEED_MPS < MAX_BELT_SPEED_MPS
    assert BELT_VELOCITY_TOLERANCE_FRACTION == 0.02
    assert BELT_VELOCITY_TOLERANCE_FRACTION * NOMINAL_BELT_SPEED_MPS == pytest.approx(
        0.005, abs=1e-12
    )

    # Belt geometry and the +X transport axis in world / {R1} coordinates.
    assert BELT_TRANSPORT_AXIS_WORLD == (1.0, 0.0, 0.0)
    assert BELT_DISCHARGE_X_M == pytest.approx(config.belt_length / 2.0, abs=1e-12)
    assert BELT_DISCHARGE_X_M == 0.90
    assert BELT_ENTRY_X_M == -BELT_DISCHARGE_X_M

    # Latency, horizon, tolerance and window defaults.
    assert DEFAULT_CAPTURE_LATENCY_S == 0.05
    assert DEFAULT_PREDICTION_HORIZON_S == 1.0
    assert JITTER_TRACKING_TOLERANCE_M == pytest.approx(
        BELT_VELOCITY_TOLERANCE_FRACTION * NOMINAL_BELT_SPEED_MPS * 1.0, abs=1e-12
    )
    assert DEFAULT_WINDOW_SAMPLES == 9
    assert 0.0 < WINDOW_INSET_M < 1e-3

    # The documented default predictor captures at the belt start / pick height.
    assert DEFAULT_CAPTURE_POSITION_M == (CAPTURE_X, 0.0, 0.15)
    assert DEFAULT_PREDICTOR.initial_position_m == DEFAULT_CAPTURE_POSITION_M
    assert DEFAULT_PREDICTOR.nominal_velocity_mps == NOMINAL_BELT_SPEED_MPS
    assert DEFAULT_PREDICTOR.latency_s == 0.0
    assert DEFAULT_PREDICTOR.envelope is DEFAULT_WORKSPACE
    assert DEFAULT_PREDICTOR.initial_rotation_so3 == DEFAULT_TARGET_ROTATION_SO3

    # Reason codes are stable, JSON-friendly strings.
    for reason in InterceptionWindowReason:
        assert isinstance(reason, str) and reason.value == reason.name
    for boundary in WindowBoundary:
        assert isinstance(boundary, str) and boundary.value == boundary.name
    for kind in BeltVelocityProfileKind:
        assert isinstance(kind, str) and kind.value == kind.name


@pytest.mark.parametrize("speed", (0.10, 0.25, 0.40, 0.50))
@pytest.mark.parametrize("latency", (0.0, 0.015, 0.05, 0.10))
def test_d18_exact_analytical_prediction(speed: float, latency: float) -> None:
    predictor = _predictor(speed=speed)

    for horizon in (0.0, 0.05, 0.2, 0.4, 1.0):
        advance = horizon + latency
        state = predict_target_pose(predictor, horizon, latency_s=latency)
        expected_x = CAPTURE_X + speed * advance

        # X_B(t) = X_0 + v_b (t - t0) exactly.
        assert state.position_m[0] == pytest.approx(expected_x, abs=1e-12)
        assert state.position_m[1] == CAPTURE_Y
        assert state.position_m[2] == CAPTURE_Z
        assert state.transport_displacement_m == pytest.approx(
            speed * advance, abs=1e-12
        )
        assert state.time_s == pytest.approx(advance, abs=1e-12)
        assert state.elapsed_s == pytest.approx(advance, abs=1e-12)
        assert state.belt_velocity_mps == speed
        assert state.speed_mps == speed
        assert state.end_effector_twist == (speed, 0.0, 0.0, 0.0, 0.0, 0.0)
        assert state.angular_velocity_rad_s == (0.0, 0.0, 0.0)
        assert state.rotation_so3 == DEFAULT_TARGET_ROTATION_SO3
        assert np.allclose(state.rotation_matrix(), np.asarray(DEFAULT_TARGET_ROTATION_SO3))
        assert state.on_belt is True

        # {R1} mapping is a pure base-mount translation (axes stay parallel).
        expected_base = (
            expected_x - BASE[0],
            CAPTURE_Y - BASE[1],
            CAPTURE_Z - BASE[2],
        )
        assert state.position_base_m == pytest.approx(expected_base, abs=1e-12)
        assert state.to_base_frame(UR5_BASE_WORLD_POSITION_M) == pytest.approx(
            expected_base, abs=1e-12
        )

    # The predictor method and the module function agree for the same latency.
    for horizon in (0.1, 0.35):
        method_state = predictor.predict(horizon, latency_s=latency)
        function_state = predict_target_pose(predictor, horizon, latency_s=latency)
        assert method_state.to_dict() == function_state.to_dict()

    # A captured state can be propagated onwards without any predictor object.
    captured = MovingTargetState(
        time_s=0.0,
        position_m=(CAPTURE_X, CAPTURE_Y, CAPTURE_Z),
        linear_velocity_mps=(speed, 0.0, 0.0),
        belt_velocity_mps=speed,
    )
    state_from_state = predict_target_pose(captured, 0.2)
    assert state_from_state.position_m[0] == pytest.approx(
        CAPTURE_X + speed * 0.2, abs=1e-12
    )
    chained = predict_target_pose(state_from_state, 0.3)
    assert chained.position_m[0] == pytest.approx(CAPTURE_X + speed * 0.3, abs=1e-12)


def test_d18_latency_compensation_and_time_inversion() -> None:
    predictor = _predictor(speed=0.25)

    # Explicit latency advances the prediction time and the pose.
    plain = predict_target_pose(predictor, 0.20)
    assert plain.position_m[0] == pytest.approx(-0.65, abs=1e-12)
    assert plain.time_s == pytest.approx(0.20, abs=1e-12)

    compensated = predict_target_pose(
        predictor, 0.20, latency_s=DEFAULT_CAPTURE_LATENCY_S
    )
    assert compensated.position_m[0] == pytest.approx(
        -0.70 + 0.25 * (0.20 + 0.05), abs=1e-12
    )
    assert compensated.time_s == pytest.approx(0.25, abs=1e-12)
    assert compensated.transport_displacement_m == pytest.approx(0.0625, abs=1e-12)

    # A predictor-level latency is the default for the method form.
    latency_predictor = _predictor(speed=0.25, latency_s=0.05)
    assert latency_predictor.predict(0.20).position_m[0] == pytest.approx(
        compensated.position_m[0], abs=1e-12
    )
    assert latency_predictor.predict(0.20, latency_s=0.0).position_m[0] == (
        pytest.approx(plain.position_m[0], abs=1e-12)
    )

    # Latency larger than the horizon still just adds up.
    far = predict_target_pose(predictor, 0.0, latency_s=0.4)
    assert far.position_m[0] == pytest.approx(-0.60, abs=1e-12)
    assert far.time_s == pytest.approx(0.4, abs=1e-12)

    # Exact time inversion: x(t) and t(x) are inverse maps.
    assert predictor.time_at_x_m(-0.45) == pytest.approx(1.0, abs=1e-12)
    assert predictor.time_at_x_m(CAPTURE_X) == pytest.approx(0.0, abs=1e-12)
    assert predictor.belt_exit_time_s() == pytest.approx(6.4, abs=1e-12)
    assert predictor.displacement_m(2.0) == pytest.approx(0.5, abs=1e-12)
    assert predictor.displacement_between_m(1.0, 2.0) == pytest.approx(0.25, abs=1e-12)

    # The exit time is zero once the target is already at the boundary.
    assert _predictor(0.90).belt_exit_time_s() == pytest.approx(0.0, abs=1e-12)

    # Backwards time travel is rejected.
    with pytest.raises(ValueError):
        predictor.predict(-0.1)
    with pytest.raises(ValueError):
        predict_target_pose(predictor, 0.1, latency_s=-0.01)
    with pytest.raises(ValueError):
        predictor.time_at_x_m(CAPTURE_X - 0.05)


def test_d18_jitter_profiles_integrate_exactly() -> None:
    # --- bounded sinusoidal profile: closed form, bounds, reference integral ---
    nominal, amplitude, frequency, phase = 0.25, 0.02, 1.5, 0.37
    sine = BeltVelocityProfile.sinusoidal(
        nominal, amplitude_fraction=amplitude, frequency_hz=frequency, phase_rad=phase
    )
    assert sine.kind is BeltVelocityProfileKind.SINUSOIDAL
    assert sine.is_constant() is False
    assert sine.velocity_bounds() == pytest.approx(
        (nominal * (1.0 - amplitude), nominal * (1.0 + amplitude)), abs=1e-12
    )
    assert sine.deviation_fraction() == pytest.approx(amplitude, abs=1e-12)

    sampled_speeds = [sine.velocity_at(2.0 * index / 3999.0) for index in range(4000)]
    assert min(sampled_speeds) >= nominal * (1.0 - amplitude) - 1e-12
    assert max(sampled_speeds) <= nominal * (1.0 + amplitude) + 1e-12

    for end in (0.1, 0.25, 0.5, 1.0):
        analytic = sine.displacement_between(0.0, end)
        closed_form = _sinusoid_displacement(
            nominal, amplitude, frequency, 0.0, end, phase
        )
        assert analytic == pytest.approx(closed_form, abs=1e-15)
        assert analytic == pytest.approx(_simpson_displacement(sine, 0.0, end), abs=1e-9)
    assert sine.displacement_between(0.3, 0.7) == pytest.approx(
        -sine.displacement_between(0.7, 0.3), abs=1e-15
    )

    # --- sampled profile: exact trapezoidal area plus endpoint hold ---
    ramp = BeltVelocityProfile.from_samples(
        [(0.0, 0.25), (0.2, 0.30), (0.4, 0.20)], nominal_velocity_mps=0.25
    )
    assert ramp.kind is BeltVelocityProfileKind.SAMPLED
    assert ramp.displacement_between(0.0, 0.4) == pytest.approx(0.105, abs=1e-15)
    assert ramp.displacement_between(0.0, 0.1) == pytest.approx(0.02625, abs=1e-15)
    assert ramp.displacement_between(0.4, 0.6) == pytest.approx(0.04, abs=1e-15)
    assert ramp.displacement_between(-0.2, 0.0) == pytest.approx(0.05, abs=1e-15)
    assert ramp.velocity_at(0.3) == pytest.approx(0.25, abs=1e-15)
    assert ramp.velocity_at(-1.0) == pytest.approx(0.25, abs=1e-15)
    assert ramp.velocity_at(5.0) == pytest.approx(0.20, abs=1e-15)
    assert ramp.velocity_bounds() == pytest.approx((0.20, 0.30), abs=1e-15)
    assert ramp.time_for_displacement(
        0.02625, start_time_s=0.0, max_elapsed_s=1.0
    ) == pytest.approx(0.1, abs=1e-9)
    assert (
        ramp.time_for_displacement(10.0, start_time_s=0.0, max_elapsed_s=1.0) is None
    )

    # --- deterministic bounded stochastic jitter ---
    first = BeltVelocityProfile.jittered(
        0.25, amplitude_fraction=0.02, sample_interval_s=0.004, duration_s=0.2, seed=7
    )
    second = BeltVelocityProfile.jittered(
        0.25, amplitude_fraction=0.02, sample_interval_s=0.004, duration_s=0.2, seed=7
    )
    assert first == second
    assert len(first.samples) == 51
    bounds = first.velocity_bounds()
    assert 0.245 - 1e-12 <= bounds[0] <= 0.255 + 1e-12
    assert 0.245 - 1e-12 <= bounds[1] <= 0.255 + 1e-12
    assert bounds[1] - bounds[0] > 0.005
    assert first.deviation_fraction() <= 0.02 + 1e-12
    other = BeltVelocityProfile.jittered(
        0.25, amplitude_fraction=0.02, sample_interval_s=0.004, duration_s=0.2, seed=8
    )
    assert other != first

    # A jittered predictor integrates its samples exactly.
    jittered_predictor = _predictor(
        speed=0.25, velocity_samples=first.samples
    )
    state = jittered_predictor.predict(0.2)
    assert state.position_m[0] == pytest.approx(
        CAPTURE_X + first.displacement_between(0.0, 0.2), abs=1e-12
    )
    assert state.belt_velocity_mps == first.velocity_at(0.2)


def test_d18_jitter_tracking_error_report() -> None:
    # +-2% amplitude at 0.25 Hz over a 1 s horizon: the nominal prediction drifts.
    jittered = _predictor(
        speed=0.25, jitter_amplitude_m_s=0.005, jitter_frequency_hz=0.25
    )
    report = evaluate_jitter_tracking_error(jittered.profile(), horizon_s=1.0)
    assert isinstance(report, JitterTrackingReport)
    assert report.nominal_max_error_m == pytest.approx(0.0031831, abs=1e-7)
    assert report.nominal_final_error_m == pytest.approx(0.0031831, abs=1e-7)
    assert report.compensated_max_error_m < 1e-5
    assert report.compensated_final_error_m < 1e-5
    assert report.improvement_ratio > 1000.0
    assert report.mean_velocity_mps == pytest.approx(0.2531831, abs=1e-6)
    assert report.minimum_velocity_mps == pytest.approx(0.25, abs=1e-9)
    assert report.maximum_velocity_mps == pytest.approx(0.255, abs=1e-9)
    assert report.jitter_amplitude_m_s == pytest.approx(0.005, abs=1e-9)
    assert report.jitter_frequency_hz == pytest.approx(0.25, abs=1e-12)
    assert report.max_relative_velocity_error == pytest.approx(0.02, abs=1e-9)
    assert report.velocity_tolerance_fraction == BELT_VELOCITY_TOLERANCE_FRACTION
    assert report.tolerance_m == JITTER_TRACKING_TOLERANCE_M
    assert report.velocity_within_tolerance is True
    assert report.within_tolerance is True
    assert report.nominal_within_tolerance is True
    assert report.sample_count == 51
    assert report.measurement_rate_hz == 100.0

    # A faster oscillation keeps both predictions inside the tolerance band, but
    # the compensated one stays orders of magnitude more accurate.
    fast = evaluate_jitter_tracking_error(
        BeltVelocityProfile.sinusoidal(0.25, amplitude_fraction=0.02, frequency_hz=2.0),
        horizon_s=1.0,
    )
    assert fast.compensated_max_error_m < 1e-5
    assert fast.improvement_ratio > 100.0

    # Out-of-contract jitter is flagged instead of silently accepted.
    wide = evaluate_jitter_tracking_error(
        BeltVelocityProfile.sinusoidal(0.25, amplitude_fraction=0.05, frequency_hz=0.25),
        horizon_s=1.0,
    )
    assert wide.velocity_within_tolerance is False
    assert wide.max_relative_velocity_error == pytest.approx(0.05, abs=1e-9)
    assert wide.relative_velocity_deviation == pytest.approx(0.05, abs=1e-12)

    # A sampled (piecewise-linear) truth: nominal error grows, compensated does not.
    sampled = BeltVelocityProfile.from_samples(
        [(0.0, 0.25), (0.25, 0.30), (0.5, 0.25)], nominal_velocity_mps=0.25
    )
    sampled_report = evaluate_jitter_tracking_error(sampled, horizon_s=0.5)
    assert sampled_report.nominal_final_error_m == pytest.approx(0.0125, abs=1e-6)
    assert sampled_report.compensated_max_error_m < 1e-5
    assert sampled_report.improvement_ratio > 100.0
    # The nominal-only prediction drifts 12.5 mm (beyond the 5 mm tolerance),
    # while the measured-velocity integration stays well inside it.
    assert sampled_report.nominal_within_tolerance is False
    assert sampled_report.within_tolerance is True

    # The report is deterministic and JSON-serializable.
    repeat = evaluate_jitter_tracking_error(jittered.profile(), horizon_s=1.0)
    assert repeat.to_dict() == report.to_dict()
    payload = json.loads(json.dumps(report.to_dict()))
    assert payload["nominal_max_error_m"] == pytest.approx(
        report.nominal_max_error_m, abs=1e-12
    )
    assert payload["within_tolerance"] is True

    # The report also accepts a predictor and honours an explicit latency.
    from_predictor = evaluate_jitter_tracking_error(
        jittered, horizon_s=0.5, latency_s=0.05
    )
    assert from_predictor.latency_s == pytest.approx(0.05, abs=1e-12)
    assert from_predictor.horizon_s == pytest.approx(0.5, abs=1e-12)
    assert from_predictor.compensated_max_error_m < 1e-5


@pytest.mark.parametrize("speed", (0.10, 0.25, 0.40, 0.50))
def test_d18_interception_window_combines_d17_and_discharge(speed: float) -> None:
    predictor = _predictor(speed=speed)
    reach_low = _envelope_low_x(CAPTURE_Y)
    exit_time = (BELT_DISCHARGE_X_M - CAPTURE_X) / speed
    horizon = 6.5
    window = find_reachable_interception_window(predictor, t_max_s=horizon)

    assert isinstance(window, InterceptionWindow)
    assert window.feasible is True
    assert window.rejected is False
    assert window.reason_code is InterceptionWindowReason.INTERCEPTABLE
    assert window.window_count == 1

    # Entry: the exact instant the target crosses into R = 0.85 m (+1 um inset).
    expected_start = (reach_low + WINDOW_INSET_M - CAPTURE_X) / speed
    assert window.start_time_s is not None
    assert window.start_time_s == pytest.approx(expected_start, abs=1e-6)
    assert window.envelope_entry_time_s == pytest.approx(expected_start, abs=1e-6)
    assert window.start_x_m == pytest.approx(reach_low + WINDOW_INSET_M, abs=1e-9)
    assert window.duration_s == pytest.approx(
        window.end_time_s - window.start_time_s
    )

    # Exit: the belt discharge boundary, or the horizon when it binds first.
    assert window.end_time_s is not None
    if exit_time < horizon:
        expected_end = (BELT_DISCHARGE_X_M - WINDOW_INSET_M - CAPTURE_X) / speed
        assert window.end_time_s == pytest.approx(expected_end, abs=1e-6)
        assert window.end_x_m == pytest.approx(BELT_DISCHARGE_X_M - WINDOW_INSET_M, abs=1e-9)
        assert window.exit_boundary is WindowBoundary.DISCHARGE
        assert window.belt_exit_time_s == pytest.approx(exit_time, abs=1e-6)
    else:
        assert window.end_time_s == pytest.approx(horizon, abs=1e-12)
        assert window.exit_boundary is WindowBoundary.HORIZON
        assert window.belt_exit_time_s == pytest.approx(exit_time, abs=1e-6)

    assert window.intercept_time_s == pytest.approx(
        0.5 * (window.start_time_s + window.end_time_s), abs=1e-12
    )
    assert window.command_deadline_s == pytest.approx(window.start_time_s, abs=1e-12)
    assert window.feasible_ranges_s == ((window.start_time_s, window.end_time_s),)
    assert window.ik_verified is False and window.ik_result is None
    assert window.blocking_reason is None

    # Diagnostic samples reproduce the D17 geometric verdict exactly.
    assert len(window.samples) == DEFAULT_WINDOW_SAMPLES
    assert window.samples[0].time_s == pytest.approx(window.start_time_s, abs=1e-12)
    assert window.samples[-1].time_s == pytest.approx(window.end_time_s, abs=1e-12)
    for index, sample in enumerate(window.samples):
        assert isinstance(sample, InterceptionWindowSample)
        result = is_target_reachable(sample.position_m, verify_ik=False)
        assert sample.reachable is True, (index, sample.reason_code)
        assert sample.reason_code is ReachabilityReason.REACHABLE
        assert sample.reachable == result.reachable
        assert sample.reason_code is result.reason_code
        assert sample.radial_distance_m == pytest.approx(
            result.radial_distance_m, abs=1e-12
        )
        expected_x = CAPTURE_X + speed * sample.time_s
        assert sample.position_m[0] == pytest.approx(expected_x, abs=1e-9)
        assert sample.position_m[1] == CAPTURE_Y
        assert sample.position_m[2] == CAPTURE_Z
        assert sample.position_base_m[0] == pytest.approx(
            expected_x - BASE[0], abs=1e-9
        )

    # Just outside the reported entry the D17 envelope rejects the pose again.
    outside_x = window.start_x_m - 0.002
    outside = is_target_reachable((outside_x, CAPTURE_Y, CAPTURE_Z), verify_ik=False)
    assert outside.reachable is False
    assert outside.reason_code is ReachabilityReason.OUTSIDE_ENVELOPE_RADIUS

    # The nominal aim point is a genuinely reachable D17 pose (with DLS IK).
    assert window.intercept_state is not None
    aim = is_target_reachable(window.intercept_state.position_m)
    assert aim.reachable is True
    assert aim.ik_verified is True

    # The predicted exit pose has left the belt.
    assert window.end_state is not None
    if exit_time < horizon:
        assert window.end_state.on_belt is True
        beyond = predict_target_pose(predictor, window.end_time_s + 0.5)
        assert beyond.on_belt is False


def test_d18_window_reason_codes_and_boundaries() -> None:
    # Already discharged: the target's centre is past x = 0.90 m.
    gone = find_reachable_interception_window(_predictor(0.95), t_max_s=2.0)
    assert gone.rejected is True
    assert gone.reason_code is InterceptionWindowReason.BELT_EXIT_BOUNDARY
    assert gone.start_time_s is None and gone.end_time_s is None
    assert gone.start_state is None and gone.end_state is None
    assert gone.exit_boundary is WindowBoundary.NONE
    assert gone.window_count == 0
    assert gone.ik_verified is False
    assert len(gone.samples) == DEFAULT_WINDOW_SAMPLES
    assert gone.blocking_reason is ReachabilityReason.RESIDUE_DISCHARGE_KEEPOUT
    assert gone.samples[0].reason_code is ReachabilityReason.RESIDUE_DISCHARGE_KEEPOUT

    # Off the reachable belt band: no x along the transport line is reachable.
    off_lane = find_reachable_interception_window(_predictor(y=0.50), t_max_s=2.0)
    assert off_lane.reason_code is InterceptionWindowReason.OUTSIDE_WORKSPACE_ENVELOPE
    assert off_lane.blocking_reason is ReachabilityReason.OUTSIDE_ENVELOPE_RADIUS
    assert off_lane.belt_exit_time_s == pytest.approx(6.4, abs=1e-6)
    assert all(sample.reachable is False for sample in off_lane.samples)

    # The requested window closes before the target can enter the envelope.
    early = find_reachable_interception_window(_predictor(), t_max_s=0.5)
    assert early.reason_code is InterceptionWindowReason.OUTSIDE_TIME_WINDOW
    assert early.blocking_reason is ReachabilityReason.OUTSIDE_ENVELOPE_RADIUS
    assert early.belt_exit_time_s == pytest.approx(6.4, abs=1e-6)
    assert early.start_time_s is None and early.end_time_s is None

    # A narrow reachable band: unreachable inside 1 s, reachable inside 6.5 s.
    narrow = _predictor(y=0.45)
    assert (
        find_reachable_interception_window(narrow, t_max_s=1.0).reason_code
        is InterceptionWindowReason.OUTSIDE_TIME_WINDOW
    )
    window = find_reachable_interception_window(narrow, t_max_s=6.5)
    assert window.feasible is True
    assert window.window_count == 1
    band_low = _envelope_low_x(0.45)
    dy = 0.45 - BASE[1]
    band_high = float(BASE[0] + math.sqrt(OPERATIONAL_REACH_RADIUS_M**2 - dy**2))
    assert window.start_x_m == pytest.approx(band_low + WINDOW_INSET_M, abs=1e-9)
    assert window.start_time_s == pytest.approx(
        (band_low + WINDOW_INSET_M - CAPTURE_X) / 0.25, abs=1e-6
    )
    assert window.end_x_m == pytest.approx(band_high - WINDOW_INSET_M, abs=1e-9)
    assert window.exit_boundary is WindowBoundary.ENVELOPE
    assert all(sample.reachable is True for sample in window.samples)


def test_d18_window_ik_gate_and_equivalent_inputs() -> None:
    predictor = _predictor()
    plain = find_reachable_interception_window(predictor, t_max_s=6.5)
    verified = find_reachable_interception_window(predictor, t_max_s=6.5, verify_ik=True)

    assert verified.feasible is True
    assert verified.ik_verified is True
    assert verified.ik_result is not None
    assert verified.ik_result.reachable is True
    assert verified.ik_result.ik_verified is True
    assert verified.start_time_s == pytest.approx(
        verified.envelope_entry_time_s, abs=1e-6
    )
    assert verified.to_dict()["ik_result"] is not None
    assert plain.ik_verified is False and plain.ik_result is None

    # A captured state is accepted anywhere a predictor is.
    captured = MovingTargetState(
        time_s=0.0,
        position_m=(CAPTURE_X, CAPTURE_Y, CAPTURE_Z),
        linear_velocity_mps=(0.25, 0.0, 0.0),
        belt_velocity_mps=0.25,
    )
    from_state = find_reachable_interception_window(captured, t_max_s=6.5)
    assert from_state.to_dict() == plain.to_dict()

    # Off-lane targets still return a structured reason with the IK gate enabled.
    off_lane = find_reachable_interception_window(
        _predictor(y=0.50), t_max_s=2.0, verify_ik=True
    )
    assert off_lane.reason_code is InterceptionWindowReason.OUTSIDE_WORKSPACE_ENVELOPE

    # Determinism: repeated queries are field-identical.
    assert (
        find_reachable_interception_window(predictor, t_max_s=6.5).to_dict()
        == plain.to_dict()
    )
    payload = json.loads(json.dumps(plain.to_dict()))
    assert payload["reason_code"] == "INTERCEPTABLE"
    assert payload["exit_boundary"] == "DISCHARGE"
    assert isinstance(payload["samples"], list) and len(payload["samples"]) == 9


def test_d18_window_samples_match_d17_static_verdicts() -> None:
    # Dense equivalence proof: the window's per-sample verdicts reproduce the D17
    # geometric verdict for every lane/height/time combination exercised here.
    lanes = (
        (0.0, CAPTURE_Z),
        (-0.20, CAPTURE_Z),
        (0.24, CAPTURE_Z),
        (0.45, CAPTURE_Z),
        (0.52, CAPTURE_Z),
        (0.0, 0.11),
        (0.0, 0.30),
        (-0.37, 0.30),
        (-0.74, 0.13),
    )
    checked = 0
    for lane_y, lane_z in lanes:
        predictor = _predictor(y=lane_y, z=lane_z)
        for horizon in (0.6, 3.0, 7.0):
            window = find_reachable_interception_window(
                predictor, t_max_s=horizon, samples=7
            )
            for sample in window.samples:
                result = is_target_reachable(sample.position_m, verify_ik=False)
                assert sample.reachable == result.reachable, (
                    lane_y,
                    lane_z,
                    horizon,
                    sample.position_m,
                    sample.reason_code,
                    result.reason_code,
                )
                assert sample.reason_code is result.reason_code
                assert sample.radial_distance_m == pytest.approx(
                    result.radial_distance_m, abs=1e-12
                )
                checked += 1
    assert checked >= 20 * len(lanes) // 2


def test_d18_invalid_inputs_raise_value_error() -> None:
    predictor = _predictor()
    samples = (BeltVelocitySample(0.0, 0.25), BeltVelocitySample(0.1, 0.26))

    # Target-state validation.
    with pytest.raises(ValueError):
        MovingTargetState(time_s=0.0, position_m=(float("nan"), 0.0, 0.15))
    with pytest.raises(ValueError):
        MovingTargetState(time_s=0.0, position_m=(0.0, 0.15))  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        MovingTargetState(
            time_s=0.0, position_m=(0.0, 0.0, 0.15), rotation_so3=np.ones((3, 3))
        )
    with pytest.raises(ValueError):
        MovingTargetState(
            time_s=0.0, position_m=(0.0, 0.0, 0.15), rotation_so3=(0.0, 0.0, 0.0, 0.0)
        )
    with pytest.raises(ValueError):
        MovingTargetState(
            time_s=0.0,
            position_m=(0.0, 0.0, 0.15),
            linear_velocity_mps=(0.25, 0.01, 0.0),
            belt_velocity_mps=0.25,
        )
    with pytest.raises(ValueError):
        MovingTargetState(
            time_s=0.0,
            position_m=(0.0, 0.0, 0.15),
            linear_velocity_mps=(0.60, 0.0, 0.0),
            belt_velocity_mps=0.60,
        )
    with pytest.raises(ValueError):
        MovingTargetState(
            time_s=0.0,
            position_m=(0.0, 0.0, 0.15),
            linear_velocity_mps=(0.25, 0.0, 0.0),
            belt_velocity_mps=0.30,
        )
    with pytest.raises(ValueError):
        MovingTargetState(
            time_s=0.0, position_m=(0.0, 0.0, 0.15), transport_displacement_m=-0.1
        )
    with pytest.raises(ValueError):
        MovingTargetState(time_s=0.0, position_m=(0.0, 0.0, 0.15), elapsed_s=-0.1)

    # Predictor validation.
    with pytest.raises(ValueError):
        MovingFramePredictor(initial_position_m=(0.0, 0.15))  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        MovingFramePredictor(
            initial_position_m=(0.0, 0.0, 0.15), nominal_velocity_mps=0.05
        )
    with pytest.raises(ValueError):
        MovingFramePredictor(
            initial_position_m=(0.0, 0.0, 0.15), nominal_velocity_mps=0.55
        )
    with pytest.raises(ValueError):
        MovingFramePredictor(
            initial_position_m=(0.0, 0.0, 0.15), jitter_amplitude_m_s=0.005
        )
    with pytest.raises(ValueError):
        MovingFramePredictor(
            initial_position_m=(0.0, 0.0, 0.15),
            velocity_samples=samples,
            jitter_amplitude_m_s=0.005,
            jitter_frequency_hz=2.0,
        )
    with pytest.raises(ValueError):
        MovingFramePredictor(initial_position_m=(0.0, 0.0, 0.15), latency_s=-0.1)
    with pytest.raises(ValueError):
        MovingFramePredictor(initial_position_m=(0.0, 0.0, 0.15), horizon_s=0.0)
    with pytest.raises(ValueError):
        MovingFramePredictor(initial_position_m=(0.0, 0.0, 0.15), window_samples=1)
    with pytest.raises(ValueError):
        MovingFramePredictor(
            initial_position_m=(0.0, 0.0, 0.15),
            envelope="nope",  # type: ignore[arg-type]
        )

    # Profile validation.
    with pytest.raises(ValueError):
        BeltVelocitySample(float("nan"), 0.25)
    with pytest.raises(ValueError):
        BeltVelocitySample(0.0, -0.1)
    with pytest.raises(ValueError):
        BeltVelocityProfile.from_samples([(0.0, 0.25)])
    with pytest.raises(ValueError):
        BeltVelocityProfile.from_samples([(0.2, 0.25), (0.1, 0.26)])
    with pytest.raises(ValueError):
        BeltVelocityProfile.from_samples([(0.0, 0.05), (0.1, 0.26)])
    with pytest.raises(ValueError):
        BeltVelocityProfile.sinusoidal(0.25, amplitude_fraction=0.0)
    with pytest.raises(ValueError):
        BeltVelocityProfile(
            kind=BeltVelocityProfileKind.CONSTANT, amplitude_fraction=0.01
        )
    with pytest.raises(ValueError):
        BeltVelocityProfile(
            kind=BeltVelocityProfileKind.SINUSOIDAL,
            amplitude_fraction=0.02,
            frequency_hz=1.0,
            samples=samples,
        )
    with pytest.raises(ValueError):
        BeltVelocityProfile.jittered(0.25, amplitude_fraction=0.0)
    with pytest.raises(ValueError):
        BeltVelocityProfile.jittered(0.25, sample_interval_s=0.0)
    with pytest.raises(ValueError):
        BeltVelocityProfile.jittered(0.25, duration_s=0.0)
    with pytest.raises(ValueError):
        BeltVelocityProfile.jittered(0.25, seed=1.5)  # type: ignore[arg-type]

    # Query-time validation (ordinary rejections never raise).
    with pytest.raises(ValueError):
        predictor.find_interception_window(t_max_s=0.0)
    with pytest.raises(ValueError):
        predictor.find_interception_window(t_min_s=-0.1)
    with pytest.raises(ValueError):
        predictor.find_interception_window(t_max_s=1.0, samples=1)
    with pytest.raises(ValueError):
        predictor.find_interception_window(
            t_max_s=1.0, verify_ik=1  # type: ignore[arg-type]
        )
    with pytest.raises(ValueError):
        predict_target_pose(None, 0.1)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        predict_target_pose(predictor, float("nan"))

    # Jitter-report validation.
    with pytest.raises(ValueError):
        evaluate_jitter_tracking_error(predictor.profile(), horizon_s=0.0)
    with pytest.raises(ValueError):
        evaluate_jitter_tracking_error(predictor.profile(), sample_count=1)
    with pytest.raises(ValueError):
        evaluate_jitter_tracking_error(predictor.profile(), measurement_rate_hz=0.0)
    with pytest.raises(ValueError):
        evaluate_jitter_tracking_error(predictor.profile(), latency_s=-1.0)
    with pytest.raises(ValueError):
        evaluate_jitter_tracking_error(predictor.profile(), nominal_velocity_mps=0.90)
    with pytest.raises(ValueError):
        evaluate_jitter_tracking_error(predictor.profile(), tolerance_m=-1.0)
    with pytest.raises(ValueError):
        evaluate_jitter_tracking_error("nope")  # type: ignore[arg-type]

    # Result-record invariants.
    with pytest.raises(ValueError):
        InterceptionWindow(
            feasible=True, reason_code=InterceptionWindowReason.INTERCEPTABLE
        )
    with pytest.raises(ValueError):
        InterceptionWindow(
            feasible=True, reason_code=InterceptionWindowReason.BELT_EXIT_BOUNDARY
        )
    with pytest.raises(ValueError):
        InterceptionWindow(
            feasible=False,
            reason_code=InterceptionWindowReason.BELT_EXIT_BOUNDARY,
            start_time_s=0.0,
        )
    with pytest.raises(ValueError):
        InterceptionWindowSample(
            time_s=0.0,
            position_m=(0.0, 0.0, 0.15),
            position_base_m=(0.0, 0.0, 0.0),
            radial_distance_m=0.1,
            reachable=True,
            reason_code=ReachabilityReason.OUTSIDE_ENVELOPE_RADIUS,
        )


def test_d18_prediction_and_window_latency_budgets() -> None:
    speeds = (0.10, 0.25, 0.40, 0.50)
    predictors = [
        _predictor(-0.70 + 0.05 * index, speed=speed)
        for index, speed in enumerate(speeds)
    ]

    # --- prediction: < 0.5 ms mean/p50/p95 -------------------------------
    for predictor in predictors:
        predict_target_pose(predictor, 0.1)
    prediction_latencies: list[float] = []
    for _ in range(40):
        for predictor in predictors:
            for horizon in (0.05, 0.5, 1.0):
                start = time.perf_counter()
                predict_target_pose(predictor, horizon)
                prediction_latencies.append((time.perf_counter() - start) * 1e3)
    prediction_mean = sum(prediction_latencies) / len(prediction_latencies)
    assert prediction_mean < 0.5, f"prediction mean {prediction_mean:.4f} ms"
    assert _percentile(prediction_latencies, 0.50) < 0.5
    # A single OS preemption can inflate one microsecond-scale sample; the 95th
    # percentile is the documented budget metric (see the D17 audit note).
    assert _percentile(prediction_latencies, 0.95) < 0.5

    # --- interception window: < 0.5 ms per query ------------------------
    # The window query is a ~0.1 ms operation on a quiet machine, so Windows
    # scheduler hitches can dominate individual samples. As in the D17 audit,
    # each configuration is timed 5 times and represented by its clean-slice
    # minimum; the mean and worst of those minima must stay below 0.5 ms.
    configs = [
        (predictor, horizon)
        for predictor in predictors
        for horizon in (1.0, 3.0, 6.5)
    ]
    for predictor, horizon in configs:
        find_reachable_interception_window(predictor, t_max_s=horizon)
    per_config_minima: list[float] = []
    for predictor, horizon in configs:
        samples: list[float] = []
        for _ in range(5):
            start = time.perf_counter()
            find_reachable_interception_window(predictor, t_max_s=horizon)
            samples.append((time.perf_counter() - start) * 1e3)
        per_config_minima.append(min(samples))
    window_mean = sum(per_config_minima) / len(per_config_minima)
    assert window_mean < 0.5, f"window mean {window_mean:.4f} ms"
    assert max(per_config_minima) < 0.5, f"window max {max(per_config_minima):.4f} ms"

    # --- jittered profile prediction stays inside the same budget --------
    jittered = _predictor(
        speed=0.25, jitter_amplitude_m_s=0.005, jitter_frequency_hz=2.0
    )
    predict_target_pose(jittered, 0.1)
    jitter_latencies: list[float] = []
    for _ in range(100):
        start = time.perf_counter()
        predict_target_pose(jittered, 0.5)
        jitter_latencies.append((time.perf_counter() - start) * 1e3)
    assert sum(jitter_latencies) / len(jitter_latencies) < 0.5
    assert _percentile(jitter_latencies, 0.95) < 0.5


def test_d18_public_contract_and_purity() -> None:
    documented = {
        "BELT_DISCHARGE_X_M",
        "BELT_ENTRY_X_M",
        "BELT_TRANSPORT_AXIS_WORLD",
        "BELT_VELOCITY_TOLERANCE_FRACTION",
        "DEFAULT_CAPTURE_LATENCY_S",
        "DEFAULT_CAPTURE_POSITION_M",
        "DEFAULT_PREDICTION_HORIZON_S",
        "DEFAULT_PREDICTOR",
        "DEFAULT_WINDOW_SAMPLES",
        "JITTER_TRACKING_TOLERANCE_M",
        "MAX_BELT_SPEED_MPS",
        "MIN_BELT_SPEED_MPS",
        "NOMINAL_BELT_SPEED_MPS",
        "UR5_BASE_WORLD_POSITION_M",
        "WINDOW_INSET_M",
        "BeltVelocityProfile",
        "BeltVelocityProfileKind",
        "BeltVelocitySample",
        "InterceptionWindow",
        "InterceptionWindowReason",
        "InterceptionWindowSample",
        "JitterTrackingReport",
        "MovingFramePredictor",
        "MovingTargetState",
        "WindowBoundary",
        "evaluate_jitter_tracking_error",
        "find_reachable_interception_window",
        "predict_target_pose",
    }
    assert documented <= set(module.__all__)
    for name in documented:
        assert hasattr(module, name), name

    # Pure kinematics: no PyBullet client, database, or workcell import.
    for forbidden in ("bullet", "pybullet", "sqlite3", "world"):
        assert forbidden not in module.__dict__

    # The documented default predictor is ready to use.
    state = predict_target_pose(DEFAULT_PREDICTOR, 0.4)
    assert state.position_m[0] == pytest.approx(CAPTURE_X + 0.25 * 0.4, abs=1e-12)
    assert state.position_m[1] == CAPTURE_Y
    assert state.position_m[2] == CAPTURE_Z

    # The state payload is JSON-serializable with the documented fields.
    payload = json.loads(json.dumps(state.to_dict()))
    assert payload["end_effector_twist"] == [0.25, 0.0, 0.0, 0.0, 0.0, 0.0]
    assert payload["position_base_m"][0] == pytest.approx(
        state.position_m[0] - BASE[0], abs=1e-12
    )
    assert payload["on_belt"] is True
    assert payload["rotation_so3"] == [list(row) for row in DEFAULT_TARGET_ROTATION_SO3]

    # The profile payload is JSON-serializable too.
    profile_payload = json.loads(
        json.dumps(BeltVelocityProfile.sinusoidal(0.25).to_dict())
    )
    assert profile_payload["kind"] == "SINUSOIDAL"
    assert profile_payload["sample_count"] == 0

    # Determinism: identical queries produce identical payloads.
    first = predict_target_pose(DEFAULT_PREDICTOR, 0.75)
    second = predict_target_pose(DEFAULT_PREDICTOR, 0.75)
    assert first.to_dict() == second.to_dict()
    assert first == second








