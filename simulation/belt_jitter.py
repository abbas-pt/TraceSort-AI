"""D18 — Belt velocity jitter generator for conveyor transport simulation.

Produces time-step synchronized belt velocity samples with configurable
Gaussian or uniform velocity perturbation around the nominal belt speed.
The generator is pure kinematics: it never creates a PyBullet client,
steps physics, writes files, or touches a database.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

import numpy as np

from .moving_frame import (
    MAX_BELT_SPEED_MPS,
    MIN_BELT_SPEED_MPS,
    NOMINAL_BELT_SPEED_MPS,
)


class JitterNoiseModel(str, Enum):
    """Noise model for belt velocity perturbation."""

    GAUSSIAN = "gaussian"
    UNIFORM = "uniform"


@dataclass(frozen=True)
class BeltVelocityJitterConfig:
    """Configuration for :class:`BeltVelocityJitter`."""

    nominal_velocity_mps: float = NOMINAL_BELT_SPEED_MPS
    noise_std_mps: float = 0.01
    noise_amplitude_mps: float = 0.01
    noise_model: JitterNoiseModel = JitterNoiseModel.GAUSSIAN
    seed: int | None = None
    min_velocity_mps: float = MIN_BELT_SPEED_MPS
    max_velocity_mps: float = MAX_BELT_SPEED_MPS


class BeltVelocityJitter:
    """Generate time-step synchronized jittered belt velocity.

    Each call to :meth:`velocity_mps` advances the internal clock by
    ``dt_s`` and returns the belt velocity for that time step, with the
    configured noise model applied around the nominal speed. Output is
    clamped to ``[min_velocity_mps, max_velocity_mps]`` so the belt never
    leaves the D18 operational envelope.
    """

    def __init__(self, config: BeltVelocityJitterConfig | None = None) -> None:
        self.config = config or BeltVelocityJitterConfig()
        self._rng = np.random.default_rng(self.config.seed)
        self._step = 0
        self._t_s = 0.0

    @property
    def step(self) -> int:
        """Number of velocity samples produced so far."""
        return self._step

    @property
    def t_s(self) -> float:
        """Elapsed simulation time in seconds."""
        return self._t_s

    def velocity_mps(self, dt_s: float) -> float:
        """Return the jittered belt velocity for the next time step."""
        if dt_s <= 0.0:
            raise ValueError("dt_s must be positive")
        self._t_s += dt_s
        self._step += 1

        noise = self._draw_noise()
        raw = self.config.nominal_velocity_mps + noise
        return float(
            min(max(raw, self.config.min_velocity_mps), self.config.max_velocity_mps)
        )

    def _draw_noise(self) -> float:
        if self.config.noise_model is JitterNoiseModel.GAUSSIAN:
            return float(self._rng.normal(loc=0.0, scale=self.config.noise_std_mps))
        return float(
            self._rng.uniform(
                low=-self.config.noise_amplitude_mps,
                high=self.config.noise_amplitude_mps,
            )
        )

    def sample(self, dt_s: float) -> dict:
        """Return a timestamped velocity sample dict."""
        v = self.velocity_mps(dt_s)
        return {
            "step": self._step,
            "t_s": self._t_s,
            "velocity_mps": v,
        }

    def reset(self) -> None:
        """Reset the generator to its initial state."""
        self._step = 0
        self._t_s = 0.0
        self._rng = np.random.default_rng(self.config.seed)
