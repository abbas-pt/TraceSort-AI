"""D18 — Moving-frame kinematics: dynamic belt-target tracking ``X_B(t)``.

The conveyor transports every item along ``+X`` at the belt speed
``v_b in [0.1, 0.5] m/s`` (nominal ``0.25 m/s``, tolerance ``+-2%``).  The UR5
base frame ``{R1}`` is mounted at world ``(0.48, -0.37, 0.10)`` with axes
parallel to the world axes, so the transport axis, the SO(3) grasp rotation and
the 6-vector end-effector twist are identical in both frames; poses convert by
subtracting the base mount.

The belt coordinate is the exact integral

    ``X_B(t) = X_0 + integral_{t0}^{t} v_b(tau) dtau``

with the nominal closed form ``X_B(t) = X_0 + v_b (t - t0)``.  The integral is
analytic per profile kind — constant, piecewise-linear ``v_b(t)`` samples, or a
bounded sinusoid — so Reza's D18 belt-velocity jitter tests get a compensated
prediction instead of a nominal-speed extrapolation.  Every predicted state
carries the full 6-DoF grasp pose, the belt speed at the predicted time and the
twist ``v_EE = [v_b, 0, 0, 0, 0, 0]^T`` that D19's Jacobian velocity boundary
matching needs.

The interception window search intersects the predicted trajectory with the D17
workspace envelope (``R = 0.85 m``, ``0.12 m`` base dead zone, belt-plane
clearance, 25 keep-out volumes) and the belt discharge boundary
``x <= 0.90 m``.  Because lateral offset and grasp height are constant under
belt transport, D17 feasibility reduces to an exact one-dimensional interval in
``x``, which is then inverted to time through the monotone displacement.  The
reported boundaries and every diagnostic sample are backed by the D17 filter.

Public API (handoff for Reza's D18 belt-velocity jitter seam):

- :data:`NOMINAL_BELT_SPEED_MPS`, :data:`MIN_BELT_SPEED_MPS`,
  :data:`MAX_BELT_SPEED_MPS`, :data:`BELT_VELOCITY_TOLERANCE_FRACTION`
- :data:`BELT_TRANSPORT_AXIS_WORLD`, :data:`BELT_ENTRY_X_M`,
  :data:`BELT_DISCHARGE_X_M`, :data:`DEFAULT_CAPTURE_LATENCY_S`
- :class:`BeltVelocitySample`, :class:`BeltVelocityProfile`,
  :class:`BeltVelocityProfileKind`
- :class:`MovingTargetState`, :class:`MovingFramePredictor`
- :class:`InterceptionWindow`, :class:`InterceptionWindowSample`,
  :class:`InterceptionWindowReason`, :class:`WindowBoundary`
- :class:`JitterTrackingReport`
- :func:`predict_target_pose`, :func:`find_reachable_interception_window`,
  :func:`evaluate_jitter_tracking_error`

The module is pure kinematics: it never creates a PyBullet client, steps physics,
writes files, or touches a database.
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import Enum
import math
from numbers import Integral
from typing import Final

import numpy as np

from .ik_dls import rotation_matrix_from_quaternion
from .workspace import (
    BELT_LENGTH_M,
    BELT_THICKNESS_M,
    BELT_WIDTH_M,
    CONVEYOR_PICK_HEIGHT_M,
    DEFAULT_TARGET_ROTATION_SO3,
    DEFAULT_WORKSPACE,
    MIN_TARGET_HEIGHT_M,
    OPERATIONAL_REACH_RADIUS_M,
    UR5_BASE_WORLD_POSITION_M,
    ReachabilityReason,
    ReachabilityResult,
    WorkspaceEnvelope,
    is_target_reachable,
)

Mat3 = tuple[
    tuple[float, float, float],
    tuple[float, float, float],
    tuple[float, float, float],
]

__all__ = [
    "BELT_DISCHARGE_X_M",
    "BELT_ENTRY_X_M",
    "BELT_LENGTH_M",
    "BELT_THICKNESS_M",
    "BELT_TRANSPORT_AXIS_WORLD",
    "BELT_VELOCITY_TOLERANCE_FRACTION",
    "BELT_WIDTH_M",
    "DEFAULT_CAPTURE_LATENCY_S",
    "DEFAULT_CAPTURE_POSITION_M",
    "DEFAULT_PREDICTION_HORIZON_S",
    "DEFAULT_PREDICTOR",
    "DEFAULT_TARGET_ROTATION_SO3",
    "DEFAULT_WINDOW_SAMPLES",
    "JITTER_TRACKING_TOLERANCE_M",
    "MAX_BELT_SPEED_MPS",
    "MIN_BELT_SPEED_MPS",
    "MIN_TARGET_HEIGHT_M",
    "NOMINAL_BELT_SPEED_MPS",
    "OPERATIONAL_REACH_RADIUS_M",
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
]

# ---------------------------------------------------------------------------
# Belt contract constants
# ---------------------------------------------------------------------------

#: Roadmap nominal belt speed (m/s).
NOMINAL_BELT_SPEED_MPS: Final[float] = 0.25
#: Roadmap operational belt-speed band (m/s), inclusive.
MIN_BELT_SPEED_MPS: Final[float] = 0.1
MAX_BELT_SPEED_MPS: Final[float] = 0.5
#: Roadmap belt-speed tolerance (+-2% of nominal = +-0.005 m/s).
BELT_VELOCITY_TOLERANCE_FRACTION: Final[float] = 0.02

#: Conveyor transport axis in the world frame ({R1} axes are parallel).
BELT_TRANSPORT_AXIS_WORLD: Final[tuple[float, float, float]] = (1.0, 0.0, 0.0)

#: Belt-end discharge boundary: an item past x = 0.90 m is out of picking scope.
BELT_DISCHARGE_X_M: Final[float] = BELT_LENGTH_M / 2.0
#: Upstream belt entry.
BELT_ENTRY_X_M: Final[float] = -BELT_DISCHARGE_X_M

#: Capture-to-actuation latency default = roadmap end-to-end budget (<= 50 ms).
DEFAULT_CAPTURE_LATENCY_S: Final[float] = 0.05
#: Default prediction horizon / window length (s).
DEFAULT_PREDICTION_HORIZON_S: Final[float] = 1.0
#: Documented tracking tolerance: 2% of the 0.25 m nominal 1 s travel.
JITTER_TRACKING_TOLERANCE_M: Final[float] = 0.005
#: Default number of D17 diagnostic samples per window query.
DEFAULT_WINDOW_SAMPLES: Final[int] = 9
#: Window inset keeping every reported pose strictly inside the D17 feasible set.
WINDOW_INSET_M: Final[float] = 1e-6

#: Documented default capture pose: belt start x, belt centreline, pick height.
DEFAULT_CAPTURE_POSITION_M: Final[tuple[float, float, float]] = (
    -0.70,  # config.SimulationConfig.item_start_x
    0.0,
    CONVEYOR_PICK_HEIGHT_M,
)

_GEOMETRY_EPSILON_M: Final[float] = 1e-9
_TIME_EPSILON_S: Final[float] = 1e-12
_DEFAULT_MEASUREMENT_RATE_HZ: Final[float] = 100.0
_MAX_PROFILE_SAMPLES: Final[int] = 20000


# ---------------------------------------------------------------------------
# Input validation
# ---------------------------------------------------------------------------


def _as_float(value: object, name: str) -> float:
    """Return ``value`` as a finite float, else raise ``ValueError``."""

    if isinstance(value, bool):
        raise ValueError(f"{name} must be a finite number")
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError) as error:
        raise ValueError(f"{name} must be a finite number") from error
    if not math.isfinite(number):
        raise ValueError(f"{name} must be a finite number")
    return number


def _as_point3(
    values: Sequence[float] | np.ndarray, name: str
) -> tuple[float, float, float]:
    """Validate a length-3 finite vector and return it as floats."""

    try:
        items = tuple(values)
    except TypeError as error:
        raise ValueError(f"{name} must be a 3-element sequence") from error
    if len(items) != 3:
        raise ValueError(f"{name} must contain exactly 3 values")
    x = _as_float(items[0], name)
    y = _as_float(items[1], name)
    z = _as_float(items[2], name)
    return x, y, z


def _as_belt_speed(value: object, name: str) -> float:
    """Validate a belt speed against the roadmap ``[0.1, 0.5] m/s`` band."""

    speed = _as_float(value, name)
    if not MIN_BELT_SPEED_MPS <= speed <= MAX_BELT_SPEED_MPS:
        raise ValueError(
            f"{name} must be inside the belt-speed band "
            f"[{MIN_BELT_SPEED_MPS}, {MAX_BELT_SPEED_MPS}] m/s"
        )
    return speed


def _as_rotation_so3(values: Sequence[float] | np.ndarray) -> Mat3:
    """Validate an SO(3) rotation (3x3 matrix or scalar-first quaternion)."""

    try:
        array = np.asarray(values, dtype=np.float64)
    except (TypeError, ValueError) as error:
        raise ValueError(
            "rotation_so3 must be a 3x3 matrix or a 4-element quaternion"
        ) from error
    if array.shape == (4,):
        array = rotation_matrix_from_quaternion(array)
    elif array.shape != (3, 3):
        raise ValueError(
            "rotation_so3 must be a 3x3 matrix or a 4-element quaternion"
        )
    if not bool(np.all(np.isfinite(array))):
        raise ValueError("rotation_so3 must contain only finite values")
    if not bool(np.allclose(array @ array.T, np.eye(3), atol=1e-6)):
        raise ValueError("rotation_so3 must be an orthonormal rotation matrix")
    determinant = float(np.linalg.det(array))
    if determinant <= 0.0 or abs(determinant - 1.0) > 1e-6:
        raise ValueError("rotation_so3 must have determinant +1")
    rows = array.tolist()
    return (
        (float(rows[0][0]), float(rows[0][1]), float(rows[0][2])),
        (float(rows[1][0]), float(rows[1][1]), float(rows[1][2])),
        (float(rows[2][0]), float(rows[2][1]), float(rows[2][2])),
    )


def _as_sample_count(value: object, name: str = "samples") -> int:
    """Validate a positive integer sample count."""

    if isinstance(value, bool) or not isinstance(value, Integral):
        raise ValueError(f"{name} must be an integer >= 2")
    count = int(value)
    if count < 2:
        raise ValueError(f"{name} must be an integer >= 2")
    return count


def _subtract_interval(
    intervals: Sequence[tuple[float, float]], low: float, high: float
) -> list[tuple[float, float]]:
    """Remove the inclusive ``[low, high]`` span from ``intervals``."""

    result: list[tuple[float, float]] = []
    for item_low, item_high in intervals:
        if high <= item_low or low >= item_high:
            result.append((item_low, item_high))
            continue
        if item_low < low:
            result.append((item_low, low))
        if high < item_high:
            result.append((high, item_high))
    return result


# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------


class BeltVelocityProfileKind(str, Enum):
    """Supported belt-velocity profile kinds (string values for JSON logs)."""

    CONSTANT = "CONSTANT"
    SAMPLED = "SAMPLED"
    SINUSOIDAL = "SINUSOIDAL"


class InterceptionWindowReason(str, Enum):
    """Structured D18 interception-window outcomes."""

    INTERCEPTABLE = "INTERCEPTABLE"
    BELT_EXIT_BOUNDARY = "BELT_EXIT_BOUNDARY"
    OUTSIDE_WORKSPACE_ENVELOPE = "OUTSIDE_WORKSPACE_ENVELOPE"
    OUTSIDE_TIME_WINDOW = "OUTSIDE_TIME_WINDOW"
    IK_NOT_CONVERGED = "IK_NOT_CONVERGED"


class WindowBoundary(str, Enum):
    """What closed the reported window on the late side."""

    HORIZON = "HORIZON"
    DISCHARGE = "DISCHARGE"
    ENVELOPE = "ENVELOPE"
    OBSTACLE = "OBSTACLE"
    NONE = "NONE"


# ---------------------------------------------------------------------------
# Belt velocity samples and profiles
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class BeltVelocitySample:
    """One timestamped belt-speed measurement (``v_b(t)``)."""

    time_s: float
    velocity_mps: float

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "time_s", _as_float(self.time_s, "BeltVelocitySample.time_s")
        )
        velocity = _as_float(self.velocity_mps, "BeltVelocitySample.velocity_mps")
        if velocity < 0.0:
            raise ValueError("BeltVelocitySample.velocity_mps must be >= 0")
        object.__setattr__(self, "velocity_mps", velocity)

    def to_dict(self) -> dict[str, float]:
        """Return a JSON-serializable snapshot."""

        return {"time_s": self.time_s, "velocity_mps": self.velocity_mps}


def _as_samples(
    samples: Sequence[BeltVelocitySample | Sequence[float]],
) -> tuple[BeltVelocitySample, ...]:
    """Normalize sample records or ``(time, velocity)`` pairs."""

    parsed: list[BeltVelocitySample] = []
    try:
        iterator = iter(samples)
    except TypeError as error:
        raise ValueError(
            "samples must be an iterable of BeltVelocitySample records"
        ) from error
    for item in iterator:
        if isinstance(item, BeltVelocitySample):
            parsed.append(item)
            continue
        try:
            pair = tuple(item)
        except TypeError as error:
            raise ValueError(
                "each sample must be a BeltVelocitySample or a (time, velocity) pair"
            ) from error
        if len(pair) != 2:
            raise ValueError(
                "each sample must be a BeltVelocitySample or a (time, velocity) pair"
            )
        parsed.append(BeltVelocitySample(pair[0], pair[1]))
    if len(parsed) < 2:
        raise ValueError("a sampled profile requires at least two samples")
    for previous, current in zip(parsed, parsed[1:]):
        if current.time_s <= previous.time_s:
            raise ValueError("sample timestamps must be strictly increasing")
    for sample in parsed:
        if not MIN_BELT_SPEED_MPS <= sample.velocity_mps <= MAX_BELT_SPEED_MPS:
            raise ValueError(
                "sample velocities must stay inside the belt-speed band "
                f"[{MIN_BELT_SPEED_MPS}, {MAX_BELT_SPEED_MPS}] m/s"
            )
    return tuple(parsed)


@dataclass(frozen=True)
class BeltVelocityProfile:
    """Belt-speed profile with an exact displacement integral.

    Three kinds are supported: ``CONSTANT``, ``SAMPLED`` (piecewise-linear through
    :class:`BeltVelocitySample` knots, endpoint hold outside the sampled span) and
    ``SINUSOIDAL`` (``nominal * (1 + amplitude * sin(2*pi*f*t + phase))``).
    Every speed stays inside the roadmap ``[0.1, 0.5] m/s`` band, so the
    displacement is strictly increasing and time inversion is well posed.
    """

    nominal_velocity_mps: float = NOMINAL_BELT_SPEED_MPS
    kind: BeltVelocityProfileKind = BeltVelocityProfileKind.CONSTANT
    samples: tuple[BeltVelocitySample, ...] = ()
    amplitude_fraction: float = 0.0
    frequency_hz: float = 0.0
    phase_rad: float = 0.0
    _knot_times: tuple[float, ...] = field(
        default=(), init=False, repr=False, compare=False
    )
    _knot_offsets: tuple[float, ...] = field(
        default=(), init=False, repr=False, compare=False
    )

    def __post_init__(self) -> None:
        nominal = _as_belt_speed(
            self.nominal_velocity_mps, "BeltVelocityProfile.nominal_velocity_mps"
        )
        if not isinstance(self.kind, BeltVelocityProfileKind):
            raise ValueError(
                "BeltVelocityProfile.kind must be a BeltVelocityProfileKind"
            )
        amplitude = _as_float(
            self.amplitude_fraction, "BeltVelocityProfile.amplitude_fraction"
        )
        frequency = _as_float(self.frequency_hz, "BeltVelocityProfile.frequency_hz")
        phase = _as_float(self.phase_rad, "BeltVelocityProfile.phase_rad")
        if amplitude < 0.0 or amplitude >= 1.0:
            raise ValueError(
                "BeltVelocityProfile.amplitude_fraction must be inside [0, 1)"
            )
        if frequency < 0.0:
            raise ValueError("BeltVelocityProfile.frequency_hz must be >= 0")
        if self.kind is BeltVelocityProfileKind.SINUSOIDAL:
            if amplitude <= 0.0:
                raise ValueError("SINUSOIDAL profiles require amplitude_fraction > 0")
            if frequency <= 0.0:
                raise ValueError("SINUSOIDAL profiles require frequency_hz > 0")
            if tuple(self.samples):
                raise ValueError("SINUSOIDAL profiles must not carry samples")
            if not (
                MIN_BELT_SPEED_MPS
                <= nominal * (1.0 - amplitude)
                <= MAX_BELT_SPEED_MPS
                and MIN_BELT_SPEED_MPS
                <= nominal * (1.0 + amplitude)
                <= MAX_BELT_SPEED_MPS
            ):
                raise ValueError(
                    "sinusoidal jitter must stay inside the belt-speed band "
                    f"[{MIN_BELT_SPEED_MPS}, {MAX_BELT_SPEED_MPS}] m/s"
                )
        else:
            if amplitude or frequency or phase:
                raise ValueError(
                    "only SINUSOIDAL profiles may set amplitude/frequency/phase"
                )
            if self.kind is BeltVelocityProfileKind.CONSTANT:
                if tuple(self.samples):
                    raise ValueError("CONSTANT profiles must not carry samples")
            else:
                samples = _as_samples(self.samples)
                times = tuple(sample.time_s for sample in samples)
                offsets = [0.0]
                for index in range(1, len(samples)):
                    span = times[index] - times[index - 1]
                    offsets.append(
                        offsets[-1]
                        + 0.5
                        * (
                            samples[index - 1].velocity_mps
                            + samples[index].velocity_mps
                        )
                        * span
                    )
                object.__setattr__(self, "_knot_times", times)
                object.__setattr__(self, "_knot_offsets", tuple(offsets))
                object.__setattr__(self, "samples", samples)
        object.__setattr__(self, "nominal_velocity_mps", nominal)
        object.__setattr__(self, "amplitude_fraction", amplitude)
        object.__setattr__(self, "frequency_hz", frequency)
        object.__setattr__(self, "phase_rad", phase)

    # -- constructors -----------------------------------------------------

    @classmethod
    def constant(cls, velocity_mps: float = NOMINAL_BELT_SPEED_MPS) -> "BeltVelocityProfile":
        """Return a constant-speed profile (nominal or measured)."""

        return cls(nominal_velocity_mps=velocity_mps)

    @classmethod
    def from_samples(
        cls,
        samples: Sequence[BeltVelocitySample | Sequence[float]],
        *,
        nominal_velocity_mps: float | None = None,
    ) -> "BeltVelocityProfile":
        """Return a piecewise-linear profile through ``v_b(t)`` samples.

        When ``nominal_velocity_mps`` is omitted the arithmetic mean of the sample
        speeds is used as the nominal comparison baseline.
        """

        parsed = _as_samples(samples)
        nominal = (
            sum(sample.velocity_mps for sample in parsed) / len(parsed)
            if nominal_velocity_mps is None
            else nominal_velocity_mps
        )
        return cls(
            nominal_velocity_mps=nominal,
            kind=BeltVelocityProfileKind.SAMPLED,
            samples=parsed,
        )

    @classmethod
    def sinusoidal(
        cls,
        nominal_velocity_mps: float = NOMINAL_BELT_SPEED_MPS,
        *,
        amplitude_fraction: float = BELT_VELOCITY_TOLERANCE_FRACTION,
        frequency_hz: float = 2.0,
        phase_rad: float = 0.0,
    ) -> "BeltVelocityProfile":
        """Return a bounded sinusoidal jitter profile."""

        return cls(
            nominal_velocity_mps=nominal_velocity_mps,
            kind=BeltVelocityProfileKind.SINUSOIDAL,
            amplitude_fraction=amplitude_fraction,
            frequency_hz=frequency_hz,
            phase_rad=phase_rad,
        )

    @classmethod
    def jittered(
        cls,
        nominal_velocity_mps: float = NOMINAL_BELT_SPEED_MPS,
        *,
        amplitude_fraction: float = BELT_VELOCITY_TOLERANCE_FRACTION,
        sample_interval_s: float = 0.004,
        duration_s: float = 1.0,
        seed: int = 0,
    ) -> "BeltVelocityProfile":
        """Return a deterministic, bounded stochastic jitter profile.

        Speeds are drawn uniformly from ``nominal * (1 +- amplitude_fraction)`` at
        ``sample_interval_s`` spacing with a zero-order hold between knots, so the
        profile is reproducible for a given ``seed`` and never leaves the
        ``+-amplitude_fraction`` band.
        """

        nominal = _as_belt_speed(nominal_velocity_mps, "nominal_velocity_mps")
        amplitude = _as_float(amplitude_fraction, "amplitude_fraction")
        if amplitude <= 0.0 or amplitude >= 1.0:
            raise ValueError("amplitude_fraction must be inside (0, 1)")
        interval = _as_float(sample_interval_s, "sample_interval_s")
        if interval <= 0.0:
            raise ValueError("sample_interval_s must be finite and > 0")
        duration = _as_float(duration_s, "duration_s")
        if duration <= 0.0:
            raise ValueError("duration_s must be finite and > 0")
        if isinstance(seed, bool) or not isinstance(seed, Integral):
            raise ValueError("seed must be an integer")
        count = int(math.floor(duration / interval)) + 1
        if count < 2:
            raise ValueError("duration_s must span at least two sample intervals")
        if count > _MAX_PROFILE_SAMPLES:
            raise ValueError(
                "the requested jitter profile exceeds the maximum sample count"
            )
        low = nominal * (1.0 - amplitude)
        high = nominal * (1.0 + amplitude)
        generator = np.random.default_rng(int(seed))
        draws = generator.uniform(low, high, size=count)
        samples = tuple(
            BeltVelocitySample(float(index) * interval, float(draws[index]))
            for index in range(count)
        )
        return cls(
            nominal_velocity_mps=nominal,
            kind=BeltVelocityProfileKind.SAMPLED,
            samples=samples,
        )

    # -- kinematics -------------------------------------------------------

    def is_constant(self) -> bool:
        """Return ``True`` when the profile is a single constant speed."""

        return self.kind is BeltVelocityProfileKind.CONSTANT

    def velocity_at(self, time_s: float) -> float:
        """Return ``v_b(t)`` for the profile (m/s)."""

        time = _as_float(time_s, "time_s")
        if self.kind is BeltVelocityProfileKind.CONSTANT:
            return self.nominal_velocity_mps
        if self.kind is BeltVelocityProfileKind.SINUSOIDAL:
            omega = 2.0 * math.pi * self.frequency_hz
            return self.nominal_velocity_mps * (
                1.0 + self.amplitude_fraction * math.sin(omega * time + self.phase_rad)
            )
        times = self._knot_times
        samples = self.samples
        if time <= times[0]:
            return samples[0].velocity_mps
        if time >= times[-1]:
            return samples[-1].velocity_mps
        index = bisect_right(times, time) - 1
        start = times[index]
        span = times[index + 1] - start
        start_speed = samples[index].velocity_mps
        end_speed = samples[index + 1].velocity_mps
        return start_speed + (end_speed - start_speed) * ((time - start) / span)

    def _cumulative_offset_m(self, time_s: float) -> float:
        """Return ``integral_{t_first}^{t} v_b(tau) dtau`` for a sampled profile."""

        times = self._knot_times
        samples = self.samples
        offsets = self._knot_offsets
        if time_s <= times[0]:
            return samples[0].velocity_mps * (time_s - times[0])
        if time_s >= times[-1]:
            return offsets[-1] + samples[-1].velocity_mps * (time_s - times[-1])
        index = bisect_right(times, time_s) - 1
        start = times[index]
        span = times[index + 1] - start
        start_speed = samples[index].velocity_mps
        slope = (samples[index + 1].velocity_mps - start_speed) / span
        elapsed = time_s - start
        return (
            offsets[index] + start_speed * elapsed + 0.5 * slope * elapsed * elapsed
        )

    def displacement_between(self, start_s: float, end_s: float) -> float:
        """Return the exact belt displacement ``integral v_b dtau`` (m)."""

        start = _as_float(start_s, "start_s")
        end = _as_float(end_s, "end_s")
        if end < start:
            return -self.displacement_between(end, start)
        if end == start:
            return 0.0
        if self.kind is BeltVelocityProfileKind.CONSTANT:
            return self.nominal_velocity_mps * (end - start)
        if self.kind is BeltVelocityProfileKind.SINUSOIDAL:
            omega = 2.0 * math.pi * self.frequency_hz
            drift = self.nominal_velocity_mps * (end - start)
            ripple = (
                self.nominal_velocity_mps
                * self.amplitude_fraction
                / omega
                * (
                    math.cos(omega * start + self.phase_rad)
                    - math.cos(omega * end + self.phase_rad)
                )
            )
            return drift + ripple
        return self._cumulative_offset_m(end) - self._cumulative_offset_m(start)

    def time_for_displacement(
        self,
        delta_m: float,
        *,
        start_time_s: float,
        max_elapsed_s: float,
    ) -> float | None:
        """Return the elapsed time needed to travel ``delta_m``, or ``None``.

        Exact for constant profiles and bisection-converged (``1e-12 s``) for
        sampled and sinusoidal profiles. ``None`` means the displacement is not
        reached inside ``max_elapsed_s``.
        """

        delta = _as_float(delta_m, "delta_m")
        start = _as_float(start_time_s, "start_time_s")
        limit = _as_float(max_elapsed_s, "max_elapsed_s")
        if delta < 0.0:
            raise ValueError("delta_m must be >= 0")
        if limit < 0.0:
            raise ValueError("max_elapsed_s must be >= 0")
        if delta == 0.0:
            return 0.0
        if self.kind is BeltVelocityProfileKind.CONSTANT:
            elapsed = delta / self.nominal_velocity_mps
            return elapsed if elapsed <= limit + _TIME_EPSILON_S else None
        if self.displacement_between(start, start + limit) < delta - 1e-15:
            return None
        low = 0.0
        high = limit
        for _ in range(80):
            if high - low <= _TIME_EPSILON_S:
                break
            middle = 0.5 * (low + high)
            if self.displacement_between(start, start + middle) < delta:
                low = middle
            else:
                high = middle
        return high

    def velocity_bounds(self) -> tuple[float, float]:
        """Return the minimum and maximum modelled speed (m/s)."""

        if self.kind is BeltVelocityProfileKind.CONSTANT:
            return self.nominal_velocity_mps, self.nominal_velocity_mps
        if self.kind is BeltVelocityProfileKind.SINUSOIDAL:
            band = self.nominal_velocity_mps * self.amplitude_fraction
            return (self.nominal_velocity_mps - band, self.nominal_velocity_mps + band)
        speeds = [sample.velocity_mps for sample in self.samples]
        return min(speeds), max(speeds)

    def deviation_fraction(self) -> float:
        """Return ``max |v_b(t) - nominal| / nominal`` for the profile."""

        if self.kind is BeltVelocityProfileKind.CONSTANT:
            return 0.0
        if self.kind is BeltVelocityProfileKind.SINUSOIDAL:
            return self.amplitude_fraction
        nominal = self.nominal_velocity_mps
        return max(
            abs(sample.velocity_mps - nominal) / nominal for sample in self.samples
        )

    def to_dict(self) -> dict[str, object]:
        """Return a JSON-serializable snapshot of the profile."""

        minimum, maximum = self.velocity_bounds()
        return {
            "kind": self.kind.value,
            "nominal_velocity_mps": self.nominal_velocity_mps,
            "amplitude_fraction": self.amplitude_fraction,
            "frequency_hz": self.frequency_hz,
            "phase_rad": self.phase_rad,
            "sample_count": len(self.samples),
            "minimum_velocity_mps": minimum,
            "maximum_velocity_mps": maximum,
            "deviation_fraction": self.deviation_fraction(),
        }


# ---------------------------------------------------------------------------
# Target state
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class MovingTargetState:
    """Full 6-DoF state of a belt-transported target at one instant.

    ``position_m`` and ``rotation_so3`` are the world-frame grasp pose;
    ``position_base_m`` is the same pose in the UR5 base frame ``{R1}``.
    ``end_effector_twist`` is the ``v_EE = [v_b, 0, 0, 0, 0, 0]^T`` twist that
    D19 uses as its Jacobian velocity boundary condition.
    """

    time_s: float
    position_m: tuple[float, float, float]
    rotation_so3: Mat3 = (
        (1.0, 0.0, 0.0),
        (0.0, -1.0, 0.0),
        (0.0, 0.0, -1.0),
    )
    linear_velocity_mps: tuple[float, float, float] = (
        NOMINAL_BELT_SPEED_MPS,
        0.0,
        0.0,
    )
    angular_velocity_rad_s: tuple[float, float, float] = (0.0, 0.0, 0.0)
    belt_velocity_mps: float = NOMINAL_BELT_SPEED_MPS
    transport_displacement_m: float = 0.0
    elapsed_s: float = 0.0
    base_position_m: tuple[float, float, float] = UR5_BASE_WORLD_POSITION_M

    def __post_init__(self) -> None:
        object.__setattr__(self, "time_s", _as_float(self.time_s, "time_s"))
        object.__setattr__(
            self, "position_m", _as_point3(self.position_m, "position_m")
        )
        object.__setattr__(
            self,
            "base_position_m",
            _as_point3(self.base_position_m, "base_position_m"),
        )
        object.__setattr__(self, "rotation_so3", _as_rotation_so3(self.rotation_so3))
        velocity = _as_point3(self.linear_velocity_mps, "linear_velocity_mps")
        if abs(velocity[1]) > _GEOMETRY_EPSILON_M or abs(velocity[2]) > _GEOMETRY_EPSILON_M:
            raise ValueError(
                "linear_velocity_mps must be aligned with the belt transport axis +X"
            )
        belt_speed = _as_belt_speed(velocity[0], "linear_velocity_mps[0]")
        object.__setattr__(
            self,
            "linear_velocity_mps",
            (belt_speed, 0.0, 0.0),
        )
        object.__setattr__(
            self,
            "angular_velocity_rad_s",
            _as_point3(self.angular_velocity_rad_s, "angular_velocity_rad_s"),
        )
        speed = _as_float(self.belt_velocity_mps, "belt_velocity_mps")
        if abs(speed - belt_speed) > _GEOMETRY_EPSILON_M:
            raise ValueError(
                "belt_velocity_mps must equal linear_velocity_mps[0]"
            )
        object.__setattr__(self, "belt_velocity_mps", speed)
        travel = _as_float(self.transport_displacement_m, "transport_displacement_m")
        if travel < 0.0:
            raise ValueError("transport_displacement_m must be >= 0")
        object.__setattr__(self, "transport_displacement_m", travel)
        elapsed = _as_float(self.elapsed_s, "elapsed_s")
        if elapsed < 0.0:
            raise ValueError("elapsed_s must be >= 0")
        object.__setattr__(self, "elapsed_s", elapsed)

    # -- derived quantities ----------------------------------------------

    @classmethod
    def _validated(
        cls,
        *,
        time_s: float,
        position_m: tuple[float, float, float],
        rotation_so3: Mat3,
        linear_velocity_mps: tuple[float, float, float],
        angular_velocity_rad_s: tuple[float, float, float],
        belt_velocity_mps: float,
        transport_displacement_m: float,
        elapsed_s: float,
        base_position_m: tuple[float, float, float],
    ) -> "MovingTargetState":
        """Build a state from already-validated components (hot path only).

        The caller (``MovingFramePredictor.predict``) guarantees every invariant
        that :meth:`__post_init__` checks: finite floats, an SO(3) rotation taken
        from an already-validated predictor, ``+X``-aligned velocity inside the
        belt band, and non-negative displacement/elapsed values. This avoids
        re-running the NumPy SO(3) checks for every predicted pose.
        """

        state = object.__new__(cls)
        object.__setattr__(state, "time_s", time_s)
        object.__setattr__(state, "position_m", position_m)
        object.__setattr__(state, "rotation_so3", rotation_so3)
        object.__setattr__(state, "linear_velocity_mps", linear_velocity_mps)
        object.__setattr__(state, "angular_velocity_rad_s", angular_velocity_rad_s)
        object.__setattr__(state, "belt_velocity_mps", belt_velocity_mps)
        object.__setattr__(state, "transport_displacement_m", transport_displacement_m)
        object.__setattr__(state, "elapsed_s", elapsed_s)
        object.__setattr__(state, "base_position_m", base_position_m)
        return state

    @property
    def position_base_m(self) -> tuple[float, float, float]:
        """Return the target position in the UR5 base frame ``{R1}``."""

        base_x, base_y, base_z = self.base_position_m
        x, y, z = self.position_m
        return (x - base_x, y - base_y, z - base_z)

    @property
    def speed_mps(self) -> float:
        """Return the target linear speed (m/s)."""

        return self.belt_velocity_mps

    @property
    def end_effector_twist(self) -> tuple[float, float, float, float, float, float]:
        """Return ``v_EE = [v_b, 0, 0, 0, 0, 0]^T`` in ``{R1}``/world coordinates."""

        vx, vy, vz = self.linear_velocity_mps
        wx, wy, wz = self.angular_velocity_rad_s
        return (vx, vy, vz, wx, wy, wz)

    @property
    def on_belt(self) -> bool:
        """Return ``True`` when the pose still lies on the conveyor belt."""

        x, y, _ = self.position_m
        return (
            BELT_ENTRY_X_M - _GEOMETRY_EPSILON_M
            <= x
            <= BELT_DISCHARGE_X_M + _GEOMETRY_EPSILON_M
            and abs(y) <= BELT_WIDTH_M / 2.0 + _GEOMETRY_EPSILON_M
        )

    def rotation_matrix(self) -> np.ndarray:
        """Return the grasp rotation as a 3x3 ``numpy`` array."""

        return np.asarray(self.rotation_so3, dtype=np.float64)

    def to_base_frame(
        self, base_position_m: Sequence[float] | np.ndarray
    ) -> tuple[float, float, float]:
        """Return the target position in an explicit base frame."""

        base_x, base_y, base_z = _as_point3(base_position_m, "base_position_m")
        x, y, z = self.position_m
        return (x - base_x, y - base_y, z - base_z)

    def to_dict(self) -> dict[str, object]:
        """Return a JSON-serializable snapshot of the state."""

        return {
            "time_s": self.time_s,
            "elapsed_s": self.elapsed_s,
            "position_m": list(self.position_m),
            "position_base_m": list(self.position_base_m),
            "rotation_so3": [list(row) for row in self.rotation_so3],
            "linear_velocity_mps": list(self.linear_velocity_mps),
            "angular_velocity_rad_s": list(self.angular_velocity_rad_s),
            "end_effector_twist": list(self.end_effector_twist),
            "belt_velocity_mps": self.belt_velocity_mps,
            "transport_displacement_m": self.transport_displacement_m,
            "on_belt": self.on_belt,
        }


# ---------------------------------------------------------------------------
# Interception-window records
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class InterceptionWindowSample:
    """One D17-backed diagnostic sample of a predicted interception window."""

    time_s: float
    position_m: tuple[float, float, float]
    position_base_m: tuple[float, float, float]
    radial_distance_m: float
    reachable: bool
    reason_code: ReachabilityReason

    def __post_init__(self) -> None:
        object.__setattr__(self, "time_s", _as_float(self.time_s, "time_s"))
        object.__setattr__(
            self, "position_m", _as_point3(self.position_m, "position_m")
        )
        object.__setattr__(
            self,
            "position_base_m",
            _as_point3(self.position_base_m, "position_base_m"),
        )
        radial = _as_float(self.radial_distance_m, "radial_distance_m")
        if radial < 0.0:
            raise ValueError("radial_distance_m must be >= 0")
        object.__setattr__(self, "radial_distance_m", radial)
        if not isinstance(self.reachable, bool):
            raise ValueError("reachable must be a bool")
        if not isinstance(self.reason_code, ReachabilityReason):
            raise ValueError("reason_code must be a ReachabilityReason")
        if self.reachable != (self.reason_code is ReachabilityReason.REACHABLE):
            raise ValueError("reachable must agree with reason_code REACHABLE")

    def to_dict(self) -> dict[str, object]:
        """Return a JSON-serializable snapshot of the sample."""

        return {
            "time_s": self.time_s,
            "position_m": list(self.position_m),
            "position_base_m": list(self.position_base_m),
            "radial_distance_m": self.radial_distance_m,
            "reachable": self.reachable,
            "reason_code": self.reason_code.value,
        }

    @classmethod
    def _validated(
        cls,
        *,
        time_s: float,
        position_m: tuple[float, float, float],
        position_base_m: tuple[float, float, float],
        radial_distance_m: float,
        reason_code: ReachabilityReason,
    ) -> "InterceptionWindowSample":
        """Build a sample from validated geometry (diagnostic hot path)."""

        sample = object.__new__(cls)
        object.__setattr__(sample, "time_s", time_s)
        object.__setattr__(sample, "position_m", position_m)
        object.__setattr__(sample, "position_base_m", position_base_m)
        object.__setattr__(sample, "radial_distance_m", radial_distance_m)
        object.__setattr__(
            sample, "reachable", reason_code is ReachabilityReason.REACHABLE
        )
        object.__setattr__(sample, "reason_code", reason_code)
        return sample


@dataclass(frozen=True)
class InterceptionWindow:
    """Result of a moving-frame interception-window query.

    ``start_time_s`` / ``end_time_s`` / ``intercept_time_s`` are elapsed seconds
    from the capture state. Every diagnostic sample carries the D17 geometric
    verdict for its predicted pose, so the window is independently auditable.
    """

    feasible: bool
    reason_code: InterceptionWindowReason
    start_time_s: float | None = None
    end_time_s: float | None = None
    duration_s: float = 0.0
    start_x_m: float | None = None
    end_x_m: float | None = None
    intercept_time_s: float | None = None
    start_state: MovingTargetState | None = None
    end_state: MovingTargetState | None = None
    intercept_state: MovingTargetState | None = None
    command_deadline_s: float | None = None
    belt_exit_time_s: float | None = None
    envelope_entry_time_s: float | None = None
    window_count: int = 0
    feasible_ranges_s: tuple[tuple[float, float], ...] = ()
    samples: tuple[InterceptionWindowSample, ...] = ()
    exit_boundary: WindowBoundary = WindowBoundary.NONE
    ik_verified: bool = False
    ik_result: ReachabilityResult | None = None
    blocking_reason: ReachabilityReason | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.feasible, bool):
            raise ValueError("InterceptionWindow.feasible must be a bool")
        if not isinstance(self.reason_code, InterceptionWindowReason):
            raise ValueError(
                "InterceptionWindow.reason_code must be an InterceptionWindowReason"
            )
        if self.feasible != (
            self.reason_code is InterceptionWindowReason.INTERCEPTABLE
        ):
            raise ValueError(
                "InterceptionWindow.feasible must agree with reason_code INTERCEPTABLE"
            )
        duration = _as_float(self.duration_s, "duration_s")
        if duration < 0.0:
            raise ValueError("InterceptionWindow.duration_s must be >= 0")
        object.__setattr__(self, "duration_s", duration)
        if isinstance(self.window_count, bool) or not isinstance(
            self.window_count, Integral
        ):
            raise ValueError("InterceptionWindow.window_count must be an integer >= 0")
        if int(self.window_count) < 0:
            raise ValueError("InterceptionWindow.window_count must be an integer >= 0")
        object.__setattr__(self, "window_count", int(self.window_count))
        if not isinstance(self.exit_boundary, WindowBoundary):
            raise ValueError("exit_boundary must be a WindowBoundary")
        if not isinstance(self.ik_verified, bool):
            raise ValueError("InterceptionWindow.ik_verified must be a bool")
        if self.ik_verified and not self.feasible:
            raise ValueError("InterceptionWindow.ik_verified requires a feasible window")
        if self.ik_result is not None and not isinstance(
            self.ik_result, ReachabilityResult
        ):
            raise ValueError("InterceptionWindow.ik_result must be a ReachabilityResult")
        if self.blocking_reason is not None and not isinstance(
            self.blocking_reason, ReachabilityReason
        ):
            raise ValueError(
                "InterceptionWindow.blocking_reason must be a ReachabilityReason"
            )
        ranges = tuple(
            (_as_float(span[0], "feasible_ranges_s"), _as_float(span[1], "feasible_ranges_s"))
            for span in self.feasible_ranges_s
        )
        object.__setattr__(self, "feasible_ranges_s", ranges)
        samples = tuple(self.samples)
        if not all(isinstance(sample, InterceptionWindowSample) for sample in samples):
            raise ValueError(
                "InterceptionWindow.samples must be InterceptionWindowSample records"
            )
        object.__setattr__(self, "samples", samples)
        time_fields = (
            ("start_time_s", self.start_time_s),
            ("end_time_s", self.end_time_s),
            ("intercept_time_s", self.intercept_time_s),
            ("command_deadline_s", self.command_deadline_s),
        )
        for name, value in time_fields:
            if value is None:
                continue
            object.__setattr__(self, name, _as_float(value, name))
        if self.feasible:
            if self.start_time_s is None or self.end_time_s is None:
                raise ValueError(
                    "a feasible window requires start_time_s and end_time_s"
                )
            if self.end_time_s < self.start_time_s:
                raise ValueError(
                    "InterceptionWindow.end_time_s must not precede start_time_s"
                )
            if self.start_state is None or self.end_state is None:
                raise ValueError(
                    "a feasible window requires start_state and end_state"
                )
        else:
            if self.start_time_s is not None or self.end_time_s is not None:
                raise ValueError(
                    "an infeasible window must not report start/end times"
                )

    @property
    def rejected(self) -> bool:
        """Return ``True`` when no feasible interception window exists."""

        return not self.feasible

    def to_dict(self) -> dict[str, object]:
        """Return a JSON-serializable snapshot of the window."""

        return {
            "feasible": self.feasible,
            "reason_code": self.reason_code.value,
            "start_time_s": self.start_time_s,
            "end_time_s": self.end_time_s,
            "duration_s": self.duration_s,
            "start_x_m": self.start_x_m,
            "end_x_m": self.end_x_m,
            "intercept_time_s": self.intercept_time_s,
            "command_deadline_s": self.command_deadline_s,
            "belt_exit_time_s": self.belt_exit_time_s,
            "envelope_entry_time_s": self.envelope_entry_time_s,
            "window_count": self.window_count,
            "feasible_ranges_s": [list(span) for span in self.feasible_ranges_s],
            "exit_boundary": self.exit_boundary.value,
            "ik_verified": self.ik_verified,
            "blocking_reason": (
                None if self.blocking_reason is None else self.blocking_reason.value
            ),
            "intercept_state": (
                None if self.intercept_state is None else self.intercept_state.to_dict()
            ),
            "ik_result": None if self.ik_result is None else self.ik_result.to_dict(),
            "samples": [sample.to_dict() for sample in self.samples],
        }


@dataclass(frozen=True)
class JitterTrackingReport:
    """Nominal-versus-compensated tracking error under belt-velocity jitter.

    ``*_error_m`` values are position errors along the transport axis, measured
    against the exact profile integral. ``compensated`` integrates measured
    ``v_b(t)`` samples; ``nominal`` extrapolates the nominal speed.
    """

    horizon_s: float
    latency_s: float
    sample_count: int
    measurement_rate_hz: float
    nominal_velocity_mps: float
    jitter_amplitude_m_s: float
    jitter_frequency_hz: float
    relative_velocity_deviation: float
    minimum_velocity_mps: float
    maximum_velocity_mps: float
    mean_velocity_mps: float
    max_relative_velocity_error: float
    velocity_tolerance_fraction: float
    tolerance_m: float
    nominal_max_error_m: float
    nominal_mean_error_m: float
    nominal_final_error_m: float
    compensated_max_error_m: float
    compensated_mean_error_m: float
    compensated_final_error_m: float
    improvement_ratio: float
    velocity_within_tolerance: bool
    nominal_within_tolerance: bool
    within_tolerance: bool

    def __post_init__(self) -> None:
        for name in (
            "horizon_s",
            "latency_s",
            "measurement_rate_hz",
            "nominal_velocity_mps",
            "jitter_amplitude_m_s",
            "jitter_frequency_hz",
            "relative_velocity_deviation",
            "minimum_velocity_mps",
            "maximum_velocity_mps",
            "mean_velocity_mps",
            "max_relative_velocity_error",
            "velocity_tolerance_fraction",
            "tolerance_m",
            "nominal_max_error_m",
            "nominal_mean_error_m",
            "nominal_final_error_m",
            "compensated_max_error_m",
            "compensated_mean_error_m",
            "compensated_final_error_m",
            "improvement_ratio",
        ):
            value = _as_float(getattr(self, name), name)
            if value < 0.0:
                raise ValueError(f"JitterTrackingReport.{name} must be >= 0")
            object.__setattr__(self, name, value)
        if isinstance(self.sample_count, bool) or not isinstance(
            self.sample_count, Integral
        ):
            raise ValueError("JitterTrackingReport.sample_count must be an integer >= 2")
        if int(self.sample_count) < 2:
            raise ValueError("JitterTrackingReport.sample_count must be an integer >= 2")
        object.__setattr__(self, "sample_count", int(self.sample_count))
        if not isinstance(self.velocity_within_tolerance, bool):
            raise ValueError("velocity_within_tolerance must be a bool")
        if not isinstance(self.nominal_within_tolerance, bool):
            raise ValueError("nominal_within_tolerance must be a bool")
        if not isinstance(self.within_tolerance, bool):
            raise ValueError("within_tolerance must be a bool")

    def to_dict(self) -> dict[str, object]:
        """Return a JSON-serializable snapshot of the report."""

        return {
            "horizon_s": self.horizon_s,
            "latency_s": self.latency_s,
            "sample_count": self.sample_count,
            "measurement_rate_hz": self.measurement_rate_hz,
            "nominal_velocity_mps": self.nominal_velocity_mps,
            "jitter_amplitude_m_s": self.jitter_amplitude_m_s,
            "jitter_frequency_hz": self.jitter_frequency_hz,
            "relative_velocity_deviation": self.relative_velocity_deviation,
            "minimum_velocity_mps": self.minimum_velocity_mps,
            "maximum_velocity_mps": self.maximum_velocity_mps,
            "mean_velocity_mps": self.mean_velocity_mps,
            "max_relative_velocity_error": self.max_relative_velocity_error,
            "velocity_tolerance_fraction": self.velocity_tolerance_fraction,
            "tolerance_m": self.tolerance_m,
            "nominal_max_error_m": self.nominal_max_error_m,
            "nominal_mean_error_m": self.nominal_mean_error_m,
            "nominal_final_error_m": self.nominal_final_error_m,
            "compensated_max_error_m": self.compensated_max_error_m,
            "compensated_mean_error_m": self.compensated_mean_error_m,
            "compensated_final_error_m": self.compensated_final_error_m,
            "improvement_ratio": self.improvement_ratio,
            "velocity_within_tolerance": self.velocity_within_tolerance,
            "nominal_within_tolerance": self.nominal_within_tolerance,
            "within_tolerance": self.within_tolerance,
        }


# ---------------------------------------------------------------------------
# Moving-frame predictor
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class MovingFramePredictor:
    """Moving-frame target predictor for the single primary UR5 picking arm.

    The capture pose (``initial_position_m`` at ``initial_time_s``) plus the
    belt-speed profile define the whole trajectory: transport is a pure
    translation along ``+X`` with the grasp orientation held constant. The D17
    ``envelope`` supplies the reachability geometry used by the window search.

    ``latency_s`` is the capture-to-actuation advance applied by :meth:`predict`
    and :meth:`find_interception_window` when their explicit argument is omitted.
    It defaults to ``0.0`` (pure kinematics); set it to
    :data:`DEFAULT_CAPTURE_LATENCY_S` to compensate the roadmap's ``50 ms``
    end-to-end budget automatically.
    """

    initial_position_m: tuple[float, float, float]
    initial_time_s: float = 0.0
    nominal_velocity_mps: float = NOMINAL_BELT_SPEED_MPS
    initial_rotation_so3: Mat3 = DEFAULT_TARGET_ROTATION_SO3
    velocity_samples: tuple[BeltVelocitySample, ...] = ()
    jitter_amplitude_m_s: float = 0.0
    jitter_frequency_hz: float = 0.0
    jitter_phase_rad: float = 0.0
    envelope: WorkspaceEnvelope = DEFAULT_WORKSPACE
    latency_s: float = 0.0
    horizon_s: float = DEFAULT_PREDICTION_HORIZON_S
    window_samples: int = DEFAULT_WINDOW_SAMPLES
    _profile: BeltVelocityProfile = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "initial_position_m",
            _as_point3(self.initial_position_m, "initial_position_m"),
        )
        object.__setattr__(
            self, "initial_time_s", _as_float(self.initial_time_s, "initial_time_s")
        )
        nominal = _as_belt_speed(self.nominal_velocity_mps, "nominal_velocity_mps")
        object.__setattr__(self, "nominal_velocity_mps", nominal)
        object.__setattr__(
            self,
            "initial_rotation_so3",
            _as_rotation_so3(self.initial_rotation_so3),
        )
        if not isinstance(self.envelope, WorkspaceEnvelope):
            raise ValueError("envelope must be a WorkspaceEnvelope")
        latency = _as_float(self.latency_s, "latency_s")
        if latency < 0.0:
            raise ValueError("latency_s must be >= 0")
        object.__setattr__(self, "latency_s", latency)
        horizon = _as_float(self.horizon_s, "horizon_s")
        if horizon <= 0.0:
            raise ValueError("horizon_s must be > 0")
        object.__setattr__(self, "horizon_s", horizon)
        object.__setattr__(
            self, "window_samples", _as_sample_count(self.window_samples, "window_samples")
        )
        samples = tuple(self.velocity_samples)
        if samples and not all(
            isinstance(sample, BeltVelocitySample) for sample in samples
        ):
            raise ValueError(
                "velocity_samples must be BeltVelocitySample records"
            )
        object.__setattr__(self, "velocity_samples", samples)
        amplitude = _as_float(self.jitter_amplitude_m_s, "jitter_amplitude_m_s")
        frequency = _as_float(self.jitter_frequency_hz, "jitter_frequency_hz")
        phase = _as_float(self.jitter_phase_rad, "jitter_phase_rad")
        if amplitude < 0.0:
            raise ValueError("jitter_amplitude_m_s must be >= 0")
        if frequency < 0.0:
            raise ValueError("jitter_frequency_hz must be >= 0")
        if amplitude > 0.0 and frequency <= 0.0:
            raise ValueError("jitter_amplitude_m_s requires jitter_frequency_hz > 0")
        if samples and amplitude > 0.0:
            raise ValueError(
                "use either velocity_samples or sinusoidal jitter, not both"
            )
        object.__setattr__(self, "jitter_amplitude_m_s", amplitude)
        object.__setattr__(self, "jitter_frequency_hz", frequency)
        object.__setattr__(self, "jitter_phase_rad", phase)
        object.__setattr__(self, "_profile", self._build_profile())

    # -- profile and kinematics ------------------------------------------

    def _build_profile(self) -> BeltVelocityProfile:
        """Return the belt-speed profile implied by this predictor."""

        if self.velocity_samples:
            return BeltVelocityProfile.from_samples(
                self.velocity_samples,
                nominal_velocity_mps=self.nominal_velocity_mps,
            )
        if self.jitter_amplitude_m_s > 0.0:
            return BeltVelocityProfile.sinusoidal(
                self.nominal_velocity_mps,
                amplitude_fraction=self.jitter_amplitude_m_s / self.nominal_velocity_mps,
                frequency_hz=self.jitter_frequency_hz,
                phase_rad=self.jitter_phase_rad,
            )
        return BeltVelocityProfile.constant(self.nominal_velocity_mps)

    def profile(self) -> BeltVelocityProfile:
        """Return the belt-speed profile governing the prediction."""

        return self._profile

    def velocity_at(self, time_s: float) -> float:
        """Return the belt speed at ``time_s`` (m/s)."""

        return self._profile.velocity_at(time_s)

    def displacement_m(self, time_s: float) -> float:
        """Return ``X_B(t) - X_0`` (m)."""

        return self._profile.displacement_between(self.initial_time_s, time_s)

    def displacement_between_m(self, start_s: float, end_s: float) -> float:
        """Return the belt displacement between two absolute times (m)."""

        return self._profile.displacement_between(start_s, end_s)

    def time_at_x_m(self, x_m: float) -> float:
        """Return the absolute time at which the target reaches ``x_m``.

        Raises ``ValueError`` when ``x_m`` is behind the capture position; the
        belt only transports forward, so the destination must lie at or ahead.
        """

        target = _as_float(x_m, "x_m")
        delta = target - self.initial_position_m[0]
        if delta < -_GEOMETRY_EPSILON_M:
            raise ValueError("x_m must be at or ahead of the initial target position")
        if delta <= 0.0:
            return self.initial_time_s
        elapsed = self._profile.time_for_displacement(
            delta,
            start_time_s=self.initial_time_s,
            max_elapsed_s=delta / MIN_BELT_SPEED_MPS + 1.0,
        )
        if elapsed is None:
            raise RuntimeError("belt profile cannot reach the requested x position")
        return self.initial_time_s + elapsed

    def belt_exit_time_s(self) -> float:
        """Return the absolute time at which the target reaches ``x = 0.90 m``."""

        if (
            self.initial_position_m[0]
            >= BELT_DISCHARGE_X_M - _GEOMETRY_EPSILON_M
        ):
            return self.initial_time_s
        return self.time_at_x_m(BELT_DISCHARGE_X_M)

    # -- prediction -------------------------------------------------------

    def predict(
        self, time_s: float, *, latency_s: float | None = None
    ) -> MovingTargetState:
        """Return the predicted target state at ``time_s + latency_s``.

        ``time_s`` is an absolute time on the target's clock, ``latency_s`` is the
        capture-to-actuation advance (``None`` uses :attr:`latency_s`), and the
        returned state reports the compensated timestamp ``time_s + latency_s``.
        """

        target = _as_float(time_s, "time_s")
        latency = (
            self.latency_s
            if latency_s is None
            else _as_float(latency_s, "latency_s")
        )
        if latency < 0.0:
            raise ValueError("latency_s must be >= 0")
        arrival = target + latency
        if arrival < self.initial_time_s - _TIME_EPSILON_S:
            raise ValueError("time_s + latency_s must not precede the capture time")
        profile = self._profile
        travel = profile.displacement_between(self.initial_time_s, arrival)
        if travel < 0.0:
            travel = 0.0
        speed = profile.velocity_at(arrival)
        return MovingTargetState._validated(
            time_s=arrival,
            position_m=(
                self.initial_position_m[0] + travel,
                self.initial_position_m[1],
                self.initial_position_m[2],
            ),
            rotation_so3=self.initial_rotation_so3,
            linear_velocity_mps=(speed, 0.0, 0.0),
            angular_velocity_rad_s=(0.0, 0.0, 0.0),
            belt_velocity_mps=speed,
            transport_displacement_m=travel,
            elapsed_s=max(0.0, arrival - self.initial_time_s),
            base_position_m=self.envelope.base_position_m,
        )

    # -- reachability geometry -------------------------------------------

    def _elapsed_to_x(self, x_m: float, max_elapsed_s: float) -> float | None:
        """Return the elapsed time to reach ``x_m``, or ``None`` if unreachable."""

        delta = x_m - self.initial_position_m[0]
        if delta <= 0.0:
            return 0.0
        return self._profile.time_for_displacement(
            delta,
            start_time_s=self.initial_time_s,
            max_elapsed_s=max_elapsed_s,
        )

    def _feasible_x_segments(
        self, y: float, z: float
    ) -> tuple[tuple[tuple[float, float], ...], float, float]:
        """Return the D17-feasible ``x`` intervals for a constant ``(y, z)`` line.

        Because belt transport leaves ``y`` and ``z`` unchanged, the D17 stages
        collapse to one dimension: the floor and belt-clearance stages become
        constant verdicts, the radial envelope becomes an ``x`` interval around the
        base column, the dead zone becomes a central excluded interval, and each
        keep-out box whose clearance-inflated ``y``/``z`` ranges contain the target
        contributes an excluded ``x`` interval.
        """

        envelope = self.envelope
        base_x, base_y, _ = envelope.base_position_m
        radius = envelope.operational_radius_m
        if z < 0.0:
            return (), 0.0, 0.0
        if z < envelope.minimum_target_height_m - _GEOMETRY_EPSILON_M:
            return (), 0.0, 0.0
        dy = y - base_y
        if abs(dy) > radius + _GEOMETRY_EPSILON_M:
            return (), 0.0, 0.0
        reach_low = base_x - math.sqrt(max(radius * radius - dy * dy, 0.0))
        reach_high = base_x + math.sqrt(max(radius * radius - dy * dy, 0.0))
        low = max(reach_low, BELT_ENTRY_X_M)
        high = min(reach_high, BELT_DISCHARGE_X_M)
        if high <= low:
            return (), reach_low, reach_high
        segments: list[tuple[float, float]] = [(low, high)]
        dead_zone = envelope.inner_dead_zone_radius_m
        if abs(dy) < dead_zone - _GEOMETRY_EPSILON_M:
            half_dead = math.sqrt(max(dead_zone * dead_zone - dy * dy, 0.0))
            segments = _subtract_interval(segments, base_x - half_dead, base_x + half_dead)
        for obstacle in envelope.obstacles:
            margin = obstacle.clearance_m
            minimum = obstacle.minimum_m
            maximum = obstacle.maximum_m
            if (
                minimum[1] - margin <= y <= maximum[1] + margin
                and minimum[2] - margin <= z <= maximum[2] + margin
            ):
                segments = _subtract_interval(
                    segments, minimum[0] - margin, maximum[0] + margin
                )
            if not segments:
                break
        return tuple(segments), reach_low, reach_high

    @staticmethod
    def _classify_high(high: float, reach_high: float) -> WindowBoundary:
        """Classify what limits the late side of a feasible ``x`` interval."""

        if abs(high - BELT_DISCHARGE_X_M) <= 1e-12:
            return WindowBoundary.DISCHARGE
        if abs(high - reach_high) <= 1e-12:
            return WindowBoundary.ENVELOPE
        return WindowBoundary.OBSTACLE

    # -- window helpers ---------------------------------------------------

    def _state_at_elapsed(self, elapsed_s: float) -> MovingTargetState:
        """Return the predicted state ``elapsed_s`` seconds after the capture."""

        return self.predict(self.initial_time_s + elapsed_s, latency_s=0.0)

    @staticmethod
    def _even_times(start_s: float, end_s: float, count: int) -> list[float]:
        """Return ``count`` evenly spaced elapsed times on ``[start_s, end_s]``."""

        if end_s <= start_s:
            return [start_s]
        step = (end_s - start_s) / float(count - 1)
        return [start_s + step * index for index in range(count)]

    def _probe_reason(self, elapsed_s: float) -> ReachabilityReason | None:
        """Return the D17 rejection code at ``elapsed_s`` (``None`` if reachable)."""

        x = self._belt_x_at(elapsed_s)
        _, y, z = self.initial_position_m
        reason = self._classify_x(x, y, z)
        if reason is ReachabilityReason.REACHABLE:
            return None
        return reason

    def _belt_x_at(self, elapsed_s: float) -> float:
        """Return the world ``x`` reached ``elapsed_s`` seconds after capture."""

        return self.initial_position_m[0] + self._profile.displacement_between(
            self.initial_time_s, self.initial_time_s + elapsed_s
        )

    def _classify_x(self, x: float, y: float, z: float) -> ReachabilityReason:
        """Return the D17 geometric verdict for a pose on the transport line.

        This is the same fixed stage order as ``WorkspaceEnvelope`` (floor →
        keep-out volumes → outer envelope → base dead zone → belt-plane
        clearance) evaluated with plain float comparisons, so the per-sample
        verdict matches ``is_target_reachable(..., verify_ik=False)`` without the
        per-call input validation that dominates the D17 result-building path.
        """

        envelope = self.envelope
        if z < 0.0:
            return ReachabilityReason.BELOW_FLOOR
        for obstacle in envelope.obstacles:
            margin = obstacle.clearance_m
            minimum = obstacle.minimum_m
            maximum = obstacle.maximum_m
            if (
                minimum[0] - margin <= x <= maximum[0] + margin
                and minimum[1] - margin <= y <= maximum[1] + margin
                and minimum[2] - margin <= z <= maximum[2] + margin
            ):
                return obstacle.reason_code
        base_x, base_y, _ = envelope.base_position_m
        radial = math.hypot(x - base_x, y - base_y)
        if radial > envelope.operational_radius_m + _GEOMETRY_EPSILON_M:
            return ReachabilityReason.OUTSIDE_ENVELOPE_RADIUS
        if radial < envelope.inner_dead_zone_radius_m - _GEOMETRY_EPSILON_M:
            return ReachabilityReason.INSIDE_BASE_DEAD_ZONE
        if z < envelope.minimum_target_height_m - _GEOMETRY_EPSILON_M:
            return ReachabilityReason.BELOW_BELT_PLANE
        return ReachabilityReason.REACHABLE

    def _make_sample(self, elapsed_s: float) -> InterceptionWindowSample:
        """Evaluate one D17-equivalent diagnostic sample at ``elapsed_s``."""

        x = self._belt_x_at(elapsed_s)
        _, y, z = self.initial_position_m
        base_x, base_y, base_z = self.envelope.base_position_m
        return InterceptionWindowSample._validated(
            time_s=elapsed_s,
            position_m=(x, y, z),
            position_base_m=(x - base_x, y - base_y, z - base_z),
            radial_distance_m=math.hypot(x - base_x, y - base_y),
            reason_code=self._classify_x(x, y, z),
        )

    def _infeasible_window(
        self,
        reason: InterceptionWindowReason,
        probe_start_s: float,
        probe_end_s: float,
        count: int,
        exit_elapsed_s: float | None,
        blocking_reason: ReachabilityReason | None,
    ) -> InterceptionWindow:
        """Build a "not feasible" window record with a diagnostic trace."""

        stop = max(probe_start_s, probe_end_s)
        samples = tuple(
            self._make_sample(elapsed)
            for elapsed in self._even_times(probe_start_s, stop, count)
        )
        return InterceptionWindow(
            feasible=False,
            reason_code=reason,
            samples=samples,
            exit_boundary=WindowBoundary.NONE,
            belt_exit_time_s=(
                None if exit_elapsed_s is None else max(0.0, exit_elapsed_s)
            ),
            blocking_reason=blocking_reason,
        )

    def _verify_start(
        self, start_s: float, end_s: float, count: int
    ) -> tuple[float | None, MovingTargetState | None, ReachabilityResult | None]:
        """Return the earliest IK-verified pose inside the window (or ``None``)."""

        last: ReachabilityResult | None = None
        for elapsed in self._even_times(start_s, end_s, count):
            state = self._state_at_elapsed(elapsed)
            result = is_target_reachable(
                state.position_m,
                state.rotation_so3,
                verify_ik=True,
                workspace=self.envelope,
            )
            if result.reachable:
                return elapsed, state, result
            last = result
        return None, None, last

    # -- public window search ---------------------------------------------

    def find_interception_window(
        self,
        *,
        t_min_s: float | None = None,
        t_max_s: float | None = None,
        latency_s: float | None = None,
        verify_ik: bool = False,
        samples: int | None = None,
    ) -> InterceptionWindow:
        """Return the reachable interception window for this target.

        ``t_min_s`` / ``t_max_s`` are elapsed seconds from the capture state
        (defaults ``0.0`` and :attr:`horizon_s`). The search intersects the exact
        D17 feasible ``x`` interval with the belt discharge boundary
        ``x <= 0.90 m``, converted to times through the monotone belt
        displacement. With ``verify_ik=True`` the earliest pose is additionally
        checked with the D17 joint-limit + DLS IK gate, so ``start_time_s`` may
        move later than the geometric start recorded in ``feasible_ranges_s``.
        """

        start = 0.0 if t_min_s is None else _as_float(t_min_s, "t_min_s")
        end = self.horizon_s if t_max_s is None else _as_float(t_max_s, "t_max_s")
        latency = (
            self.latency_s
            if latency_s is None
            else _as_float(latency_s, "latency_s")
        )
        if latency < 0.0:
            raise ValueError("latency_s must be >= 0")
        if start < 0.0:
            raise ValueError("t_min_s must be >= 0")
        if end <= start:
            raise ValueError("t_max_s must be greater than t_min_s")
        count = (
            self.window_samples
            if samples is None
            else _as_sample_count(samples, "samples")
        )
        if not isinstance(verify_ik, bool):
            raise ValueError("verify_ik must be a bool")

        x0, y0, z0 = self.initial_position_m
        exit_elapsed = max(0.0, self.belt_exit_time_s() - self.initial_time_s)
        if x0 >= BELT_DISCHARGE_X_M - _GEOMETRY_EPSILON_M:
            return self._infeasible_window(
                InterceptionWindowReason.BELT_EXIT_BOUNDARY,
                start,
                end,
                count,
                0.0,
                self._probe_reason(start),
            )

        segments, _, reach_high = self._feasible_x_segments(y0, z0)
        probe_end = max(start, min(end, exit_elapsed))
        if not segments or x0 > reach_high + _GEOMETRY_EPSILON_M:
            return self._infeasible_window(
                InterceptionWindowReason.OUTSIDE_WORKSPACE_ENVELOPE,
                start,
                probe_end,
                count,
                exit_elapsed,
                self._probe_reason(start),
            )

        ranges: list[tuple[float, float]] = []
        entries: list[float] = []
        boundaries: list[WindowBoundary] = []
        for low, high in segments:
            low_in = max(low + WINDOW_INSET_M, x0)
            high_in = min(high - WINDOW_INSET_M, BELT_DISCHARGE_X_M)
            if high_in <= low_in:
                continue
            enter = 0.0 if low_in <= x0 else self._elapsed_to_x(low_in, end)
            if enter is None:
                continue
            leave = self._elapsed_to_x(high_in, end)
            if leave is None:
                leave = end
            start_time = max(start, enter)
            stop_time = min(end, leave)
            if exit_elapsed is not None:
                stop_time = min(stop_time, exit_elapsed)
            if stop_time <= start_time + _TIME_EPSILON_S:
                continue
            ranges.append((start_time, stop_time))
            entries.append(enter)
            boundaries.append(
                self._classify_high(high, reach_high)
                if leave < end - _TIME_EPSILON_S
                else WindowBoundary.HORIZON
            )

        if not ranges:
            return self._infeasible_window(
                InterceptionWindowReason.OUTSIDE_TIME_WINDOW,
                start,
                probe_end,
                count,
                exit_elapsed,
                self._probe_reason(end),
            )

        start_time, stop_time = ranges[0]
        start_state = self._state_at_elapsed(start_time)
        ik_verified = False
        ik_result: ReachabilityResult | None = None
        if verify_ik:
            verified_time, verified_state, verified_result = self._verify_start(
                start_time, stop_time, count
            )
            if verified_time is None or verified_state is None:
                return self._infeasible_window(
                    InterceptionWindowReason.IK_NOT_CONVERGED,
                    start,
                    probe_end,
                    count,
                    exit_elapsed,
                    None if verified_result is None else verified_result.reason_code,
                )
            start_time = verified_time
            start_state = verified_state
            ik_verified = True
            ik_result = verified_result
        if stop_time <= start_time + _TIME_EPSILON_S:
            return self._infeasible_window(
                InterceptionWindowReason.IK_NOT_CONVERGED,
                start,
                probe_end,
                count,
                exit_elapsed,
                None,
            )
        intercept_time = 0.5 * (start_time + stop_time)
        end_state = self._state_at_elapsed(stop_time)
        intercept_state = self._state_at_elapsed(intercept_time)
        samples_out = tuple(
            self._make_sample(elapsed)
            for elapsed in self._even_times(start_time, stop_time, count)
        )
        return InterceptionWindow(
            feasible=True,
            reason_code=InterceptionWindowReason.INTERCEPTABLE,
            start_time_s=start_time,
            end_time_s=stop_time,
            duration_s=stop_time - start_time,
            start_x_m=start_state.position_m[0],
            end_x_m=end_state.position_m[0],
            intercept_time_s=intercept_time,
            start_state=start_state,
            end_state=end_state,
            intercept_state=intercept_state,
            command_deadline_s=start_time - latency,
            belt_exit_time_s=exit_elapsed,
            envelope_entry_time_s=entries[0],
            window_count=len(ranges),
            feasible_ranges_s=tuple(ranges),
            samples=samples_out,
            exit_boundary=boundaries[0],
            ik_verified=ik_verified,
            ik_result=ik_result,
        )


# ---------------------------------------------------------------------------
# Module-level (default) API
# ---------------------------------------------------------------------------

#: Documented default predictor: belt start, centreline, D17 pick height.
DEFAULT_PREDICTOR: Final[MovingFramePredictor] = MovingFramePredictor(
    initial_position_m=DEFAULT_CAPTURE_POSITION_M
)


def _as_predictor(
    target: MovingFramePredictor | MovingTargetState | None,
) -> MovingFramePredictor:
    """Normalize a predictor or a captured state to a predictor."""

    if isinstance(target, MovingFramePredictor):
        return target
    if isinstance(target, MovingTargetState):
        envelope = (
            DEFAULT_WORKSPACE
            if target.base_position_m == UR5_BASE_WORLD_POSITION_M
            else WorkspaceEnvelope(base_position_m=target.base_position_m)
        )
        return MovingFramePredictor(
            initial_position_m=target.position_m,
            initial_time_s=target.time_s,
            nominal_velocity_mps=target.belt_velocity_mps,
            initial_rotation_so3=target.rotation_so3,
            envelope=envelope,
        )
    raise ValueError(
        "target must be a MovingFramePredictor or a MovingTargetState"
    )


def predict_target_pose(
    target: MovingFramePredictor | MovingTargetState,
    time_s: float,
    *,
    latency_s: float = 0.0,
) -> MovingTargetState:
    """Predict the moving target pose at ``time_s + latency_s``.

    ``target`` is either a configured :class:`MovingFramePredictor` or a captured
    :class:`MovingTargetState` (which is wrapped in a predictor using its measured
    belt speed). ``time_s`` is an absolute time on the target clock and
    ``latency_s`` is the capture-to-actuation advance. Returns the full 6-DoF
    predicted state, including the ``{R1}`` pose and the ``v_EE`` twist.
    """

    return _as_predictor(target).predict(time_s, latency_s=latency_s)


def find_reachable_interception_window(
    target: MovingFramePredictor | MovingTargetState,
    *,
    t_min_s: float | None = None,
    t_max_s: float | None = None,
    latency_s: float | None = None,
    verify_ik: bool = False,
    samples: int | None = None,
) -> InterceptionWindow:
    """Return the D17- and discharge-bounded interception window for ``target``.

    ``t_min_s`` / ``t_max_s`` are elapsed seconds from the capture state. The
    default path is geometric and stays inside the `0.5 ms` budget;
    ``verify_ik=True`` adds the D17 joint-limit + DLS IK gate on the earliest
    candidate pose (and walks inward if that pose is infeasible).
    """

    return _as_predictor(target).find_interception_window(
        t_min_s=t_min_s,
        t_max_s=t_max_s,
        latency_s=latency_s,
        verify_ik=verify_ik,
        samples=samples,
    )


def evaluate_jitter_tracking_error(
    profile: BeltVelocityProfile | MovingFramePredictor,
    *,
    horizon_s: float | None = None,
    latency_s: float = 0.0,
    nominal_velocity_mps: float | None = None,
    tolerance_m: float | None = None,
    sample_count: int = 51,
    measurement_rate_hz: float = _DEFAULT_MEASUREMENT_RATE_HZ,
) -> JitterTrackingReport:
    """Compare nominal-speed and profile-integrated predictions under jitter.

    The profile integral is the ground truth. The *nominal* prediction is
    ``v_nominal * t``; the *compensated* prediction integrates measured ``v_b(t)``
    samples at ``measurement_rate_hz``. The report also checks the measured speed
    deviation against the roadmap ``+-2%`` belt contract.
    """

    if isinstance(profile, MovingFramePredictor):
        belt = profile.profile()
    elif isinstance(profile, BeltVelocityProfile):
        belt = profile
    else:
        raise ValueError(
            "profile must be a BeltVelocityProfile or a MovingFramePredictor"
        )
    horizon = (
        DEFAULT_PREDICTION_HORIZON_S
        if horizon_s is None
        else _as_float(horizon_s, "horizon_s")
    )
    if horizon <= 0.0:
        raise ValueError("horizon_s must be > 0")
    latency = _as_float(latency_s, "latency_s")
    if latency < 0.0:
        raise ValueError("latency_s must be >= 0")
    nominal = (
        belt.nominal_velocity_mps
        if nominal_velocity_mps is None
        else _as_belt_speed(nominal_velocity_mps, "nominal_velocity_mps")
    )
    tolerance = (
        JITTER_TRACKING_TOLERANCE_M
        if tolerance_m is None
        else _as_float(tolerance_m, "tolerance_m")
    )
    if tolerance < 0.0:
        raise ValueError("tolerance_m must be >= 0")
    count = _as_sample_count(sample_count, "sample_count")
    rate = _as_float(measurement_rate_hz, "measurement_rate_hz")
    if rate <= 0.0:
        raise ValueError("measurement_rate_hz must be > 0")
    span = horizon + latency
    measured_count = int(math.floor(span * rate)) + 1
    if measured_count > _MAX_PROFILE_SAMPLES:
        raise ValueError(
            "measurement_rate_hz * (horizon_s + latency_s) is too large"
        )
    if measured_count < 2:
        raise ValueError(
            "measurement_rate_hz is too low to sample the requested span"
        )

    truth_times = [span * index / float(count - 1) for index in range(count)]
    truth = [belt.displacement_between(0.0, time) for time in truth_times]
    nominal_curve = [nominal * time for time in truth_times]
    measured_samples = tuple(
        BeltVelocitySample(float(index) / rate, belt.velocity_at(float(index) / rate))
        for index in range(measured_count)
    )
    measured_profile = BeltVelocityProfile.from_samples(
        measured_samples, nominal_velocity_mps=nominal
    )
    compensated = [
        measured_profile.displacement_between(0.0, time) for time in truth_times
    ]
    nominal_errors = [
        abs(nominal_value - truth_value)
        for nominal_value, truth_value in zip(nominal_curve, truth)
    ]
    compensated_errors = [
        abs(compensated_value - truth_value)
        for compensated_value, truth_value in zip(compensated, truth)
    ]
    speeds = [belt.velocity_at(time) for time in truth_times]
    relative_speeds = [abs(speed - nominal) / nominal for speed in speeds]
    lower, upper = belt.velocity_bounds()
    nominal_max = max(nominal_errors)
    compensated_max = max(compensated_errors)
    return JitterTrackingReport(
        horizon_s=horizon,
        latency_s=latency,
        sample_count=count,
        measurement_rate_hz=rate,
        nominal_velocity_mps=nominal,
        jitter_amplitude_m_s=0.5 * (upper - lower),
        jitter_frequency_hz=belt.frequency_hz,
        relative_velocity_deviation=belt.deviation_fraction(),
        minimum_velocity_mps=min(speeds),
        maximum_velocity_mps=max(speeds),
        mean_velocity_mps=truth[-1] / truth_times[-1] if truth_times[-1] > 0 else 0.0,
        max_relative_velocity_error=max(relative_speeds),
        velocity_tolerance_fraction=BELT_VELOCITY_TOLERANCE_FRACTION,
        tolerance_m=tolerance,
        nominal_max_error_m=nominal_max,
        nominal_mean_error_m=sum(nominal_errors) / len(nominal_errors),
        nominal_final_error_m=nominal_errors[-1],
        compensated_max_error_m=compensated_max,
        compensated_mean_error_m=sum(compensated_errors) / len(compensated_errors),
        compensated_final_error_m=compensated_errors[-1],
        improvement_ratio=nominal_max / max(compensated_max, 1e-12),
        velocity_within_tolerance=(
            max(relative_speeds) <= BELT_VELOCITY_TOLERANCE_FRACTION + 1e-12
        ),
        nominal_within_tolerance=nominal_max <= tolerance,
        within_tolerance=compensated_max <= tolerance,
    )




















