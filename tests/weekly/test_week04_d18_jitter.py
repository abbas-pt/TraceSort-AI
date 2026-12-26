"""D18 — Belt velocity jitter generator validation (Reza workstream).

Validates noise bounds, mean convergence, and temporal continuity of
:class:`simulation.belt_jitter.BeltVelocityJitter`.
"""

from __future__ import annotations

import pytest

from simulation.belt_jitter import (
    BeltVelocityJitter,
    BeltVelocityJitterConfig,
    JitterNoiseModel,
)

NOMINAL = 0.25
MIN_SPEED = 0.1
MAX_SPEED = 0.5


def _collect_velocities(
    config: BeltVelocityJitterConfig, n_steps: int, dt_s: float
) -> list[float]:
    jitter = BeltVelocityJitter(config)
    return [jitter.velocity_mps(dt_s) for _ in range(n_steps)]


@pytest.mark.week4
def test_gaussian_jitter_stays_within_belt_envelope() -> None:
    """Jittered velocities must never leave [MIN_SPEED, MAX_SPEED]."""
    config = BeltVelocityJitterConfig(
        nominal_velocity_mps=NOMINAL,
        noise_std_mps=0.20,
        noise_model=JitterNoiseModel.GAUSSIAN,
        seed=42,
    )
    velocities = _collect_velocities(config, 2000, 0.01)
    assert all(MIN_SPEED <= v <= MAX_SPEED for v in velocities)


@pytest.mark.week4
def test_uniform_jitter_stays_within_amplitude() -> None:
    """Uniform jitter must stay within nominal +/- amplitude."""
    amplitude = 0.04
    config = BeltVelocityJitterConfig(
        nominal_velocity_mps=NOMINAL,
        noise_amplitude_mps=amplitude,
        noise_model=JitterNoiseModel.UNIFORM,
        seed=42,
    )
    velocities = _collect_velocities(config, 2000, 0.01)
    assert all(NOMINAL - amplitude <= v <= NOMINAL + amplitude for v in velocities)


@pytest.mark.week4
def test_jitter_mean_converges_to_nominal() -> None:
    """With zero-mean noise, the sample mean converges to nominal speed."""
    config = BeltVelocityJitterConfig(
        nominal_velocity_mps=NOMINAL,
        noise_std_mps=0.05,
        noise_model=JitterNoiseModel.GAUSSIAN,
        seed=7,
    )
    velocities = _collect_velocities(config, 10000, 0.001)
    mean = sum(velocities) / len(velocities)
    assert abs(mean - NOMINAL) < 0.005


@pytest.mark.week4
def test_jitter_temporal_continuity() -> None:
    """Consecutive time-step velocities must not jump discontinuously."""
    config = BeltVelocityJitterConfig(
        nominal_velocity_mps=NOMINAL,
        noise_std_mps=0.01,
        noise_model=JitterNoiseModel.GAUSSIAN,
        seed=11,
    )
    jitter = BeltVelocityJitter(config)
    prev = jitter.velocity_mps(0.01)
    for _ in range(200):
        curr = jitter.velocity_mps(0.01)
        assert abs(curr - prev) < 0.10
        prev = curr


@pytest.mark.week4
def test_jitter_is_deterministic_with_seed() -> None:
    """Same seed must produce identical velocity sequences."""
    config = BeltVelocityJitterConfig(seed=123, noise_std_mps=0.05)
    a = _collect_velocities(config, 100, 0.01)
    b = _collect_velocities(config, 100, 0.01)
    assert a == b


@pytest.mark.week4
def test_jitter_reset_restores_initial_state() -> None:
    """reset() must restore step count and elapsed time to zero."""
    config = BeltVelocityJitterConfig(seed=99, noise_std_mps=0.05)
    jitter = BeltVelocityJitter(config)
    jitter.velocity_mps(0.01)
    assert jitter.step == 1
    assert jitter.t_s == 0.01

    jitter.reset()
    assert jitter.step == 0
    assert jitter.t_s == 0.0

    # After reset, the sequence should be reproducible from the start.
    first_after_reset = jitter.velocity_mps(0.01)
    first_original = BeltVelocityJitter(config).velocity_mps(0.01)
    assert first_after_reset == first_original


@pytest.mark.week4
def test_jitter_rejects_non_positive_dt() -> None:
    """velocity_mps must raise for non-positive dt_s."""
    jitter = BeltVelocityJitter()
    with pytest.raises(ValueError):
        jitter.velocity_mps(0.0)
    with pytest.raises(ValueError):
        jitter.velocity_mps(-0.01)


@pytest.mark.week4
def test_jitter_defaults_to_nominal_speed() -> None:
    """Default config uses the D18 nominal belt speed of 0.25 m/s."""
    jitter = BeltVelocityJitter(BeltVelocityJitterConfig(noise_std_mps=0.0, seed=1))
    v = jitter.velocity_mps(0.01)
    assert v == NOMINAL
