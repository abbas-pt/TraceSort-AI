"""D16 — UR5 numerical damped least-squares (DLS) inverse kinematics.

Self-contained kinematics for the single primary UR5 picking arm. The model
follows the URDF ``tool0`` chain with the roadmap's rounded link parameters:

``d1 = 0.089, a2 = 0.425, a3 = 0.392, d4 = 0.109, d5 = 0.095, d6 = 0.082`` m.

Public API (handoff for Reza's D16 IK pytest suite):

- :data:`UR5_LINK_LENGTHS`, :data:`UR5_JOINT_NAMES`, :data:`UR5_JOINT_LIMITS`
- :func:`forward_kinematics`, :func:`geometric_jacobian`
- :func:`pose_error`, :func:`rotation_matrix_from_quaternion`
- :class:`DLSConfig`, :class:`IKSolution`, :func:`solve_dls_ik`

The solver is kinematics only: it does not step PyBullet, create a physics
client, or write files. Poses are expressed in the UR5 base frame ``{R1}``.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from numbers import Integral
from typing import Final

import numpy as np

__all__ = [
    "DEFAULT_IK_SEED",
    "DLSConfig",
    "IKSolution",
    "UR5_A2",
    "UR5_A3",
    "UR5_D1",
    "UR5_D4",
    "UR5_D5",
    "UR5_D6",
    "UR5_DH_PARAMETERS",
    "UR5_JOINT_LIMITS",
    "UR5_JOINT_LOWER_LIMITS",
    "UR5_JOINT_NAMES",
    "UR5_JOINT_UPPER_LIMITS",
    "UR5_LINK_LENGTHS",
    "forward_kinematics",
    "geometric_jacobian",
    "inverse_kinematics_dls",
    "pose_error",
    "rotation_matrix_from_quaternion",
    "solve_dls_ik",
    "solve_ik",
]

# ---------------------------------------------------------------------------
# Roadmap UR5 kinematic constants (metres)
# ---------------------------------------------------------------------------

UR5_D1: Final = 0.089
UR5_A2: Final = 0.425
UR5_A3: Final = 0.392
UR5_D4: Final = 0.109
UR5_D5: Final = 0.095
UR5_D6: Final = 0.082

UR5_LINK_LENGTHS: Final[dict[str, float]] = {
    "d1": UR5_D1,
    "a2": UR5_A2,
    "a3": UR5_A3,
    "d4": UR5_D4,
    "d5": UR5_D5,
    "d6": UR5_D6,
}
UR5_DH_PARAMETERS: Final[dict[str, float]] = UR5_LINK_LENGTHS

UR5_JOINT_NAMES: Final[tuple[str, ...]] = (
    "shoulder_pan_joint",
    "shoulder_lift_joint",
    "elbow_joint",
    "wrist_1_joint",
    "wrist_2_joint",
    "wrist_3_joint",
)

_PI = math.pi
_TWO_PI = 2.0 * _PI

# Limits match simulation/assets/ur5/ur5.urdf exactly (verified in tests).
UR5_JOINT_LOWER_LIMITS: Final[tuple[float, ...]] = (
    -_TWO_PI,
    -_TWO_PI,
    -_PI,
    -_TWO_PI,
    -_TWO_PI,
    -_TWO_PI,
)
UR5_JOINT_UPPER_LIMITS: Final[tuple[float, ...]] = (
    _TWO_PI,
    _TWO_PI,
    _PI,
    _TWO_PI,
    _TWO_PI,
    _TWO_PI,
)
UR5_JOINT_LIMITS: Final[tuple[tuple[float, float], ...]] = tuple(
    zip(UR5_JOINT_LOWER_LIMITS, UR5_JOINT_UPPER_LIMITS)
)

# Elbow-up, joint-limit-safe seed used when no warm start is supplied. It
# matches the workcell READY posture and is suitable for overhead grasps.
DEFAULT_IK_SEED: Final[tuple[float, ...]] = (0.0, -1.35, 1.55, -1.57, -1.57, 0.0)

# Coarse numerical reach guard: the farthest possible tool0 distance from the
# base when every link is fully extended. This is NOT the D17 R = 0.85 m
# operational envelope; it only short-circuits obviously impossible targets so
# an unreachable query cannot burn the full iteration budget.
_MAX_TOOL_REACH_M: Final[float] = (
    UR5_D1 + UR5_A2 + UR5_A3 + math.hypot(UR5_D4, UR5_D5) + UR5_D6
)


def _rotation_x(angle: float) -> np.ndarray:
    c, s = math.cos(angle), math.sin(angle)
    return np.array([[1.0, 0.0, 0.0], [0.0, c, -s], [0.0, s, c]], dtype=np.float64)


def _rotation_y(angle: float) -> np.ndarray:
    c, s = math.cos(angle), math.sin(angle)
    return np.array([[c, 0.0, s], [0.0, 1.0, 0.0], [-s, 0.0, c]], dtype=np.float64)


def _rotation_z(angle: float) -> np.ndarray:
    c, s = math.cos(angle), math.sin(angle)
    return np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]], dtype=np.float64)


def rpy_to_rotation(roll: float, pitch: float, yaw: float) -> np.ndarray:
    """Return ``Rz(yaw) @ Ry(pitch) @ Rx(roll)`` (URDF fixed-axis RPY)."""
    return _rotation_z(yaw) @ _rotation_y(pitch) @ _rotation_x(roll)


# wrist_3_link -> flange -> tool0 fixed rotations (zero translations).
_TOOL_STATIC_ROTATION: Final[np.ndarray] = (
    _rotation_z(-_PI / 2.0)
    @ _rotation_y(-_PI / 2.0)
    @ _rotation_z(_PI / 2.0)
    @ _rotation_x(_PI / 2.0)
)
_IDENTITY_3: Final[np.ndarray] = np.eye(3, dtype=np.float64)
# Rows of tool0_static^T, used to transform a target tool0 rotation into the
# wrist_3_link frame once per query (inside the solver).
_TOOL_STATIC_TRANSPOSE_ROWS: Final[tuple[tuple[float, ...], ...]] = tuple(
    tuple(float(_TOOL_STATIC_ROTATION[row][column]) for row in range(3))
    for column in range(3)
)

# ---------------------------------------------------------------------------
# Validation and SO(3) helpers
# ---------------------------------------------------------------------------


def _as_joint_vector(
    values: Sequence[float] | np.ndarray, name: str = "joint_positions"
) -> np.ndarray:
    array = np.asarray(values, dtype=np.float64)
    if array.shape != (6,):
        raise ValueError(f"{name} must contain exactly 6 values")
    if not all(math.isfinite(value) for value in array.tolist()):
        raise ValueError(f"{name} must contain only finite values")
    return array


def _as_position(
    values: Sequence[float] | np.ndarray, name: str = "target_position_m"
) -> np.ndarray:
    array = np.asarray(values, dtype=np.float64)
    if array.shape != (3,):
        raise ValueError(f"{name} must contain exactly 3 values")
    if not all(math.isfinite(value) for value in array.tolist()):
        raise ValueError(f"{name} must contain only finite values")
    return array


def rotation_matrix_from_quaternion(
    quaternion: Sequence[float] | np.ndarray,
) -> np.ndarray:
    """Convert a scalar-first ``(w, x, y, z)`` quaternion to a 3x3 rotation.

    The quaternion is normalized before conversion. Raises ``ValueError`` for
    non-finite input or a zero-norm quaternion.
    """

    array = np.asarray(quaternion, dtype=np.float64)
    if array.shape != (4,):
        raise ValueError("quaternion must contain exactly 4 values (w, x, y, z)")
    if not np.all(np.isfinite(array)):
        raise ValueError("quaternion must contain only finite values")
    norm = float(np.linalg.norm(array))
    if norm <= 1e-12:
        raise ValueError("quaternion must have non-zero norm")
    w, x, y, z = (array / norm).tolist()
    return np.array(
        (
            (1.0 - 2.0 * (y * y + z * z), 2.0 * (x * y - z * w), 2.0 * (x * z + y * w)),
            (2.0 * (x * y + z * w), 1.0 - 2.0 * (x * x + z * z), 2.0 * (y * z - x * w)),
            (2.0 * (x * z - y * w), 2.0 * (y * z + x * w), 1.0 - 2.0 * (x * x + y * y)),
        ),
        dtype=np.float64,
    )


def _as_rotation(values: Sequence[float] | np.ndarray) -> np.ndarray:
    array = np.asarray(values, dtype=np.float64)
    if array.shape == (4,):
        array = rotation_matrix_from_quaternion(array)
    elif array.shape != (3, 3):
        raise ValueError(
            "target_rotation_so3 must be a 3x3 matrix or a 4-element quaternion"
        )
    rows = array.tolist()
    if not all(math.isfinite(value) for row in rows for value in row):
        raise ValueError("target_rotation_so3 must contain only finite values")
    columns = [(rows[0][index], rows[1][index], rows[2][index]) for index in range(3)]
    for left in range(3):
        for right in range(left, 3):
            dot = sum(columns[left][axis] * columns[right][axis] for axis in range(3))
            expected = 1.0 if left == right else 0.0
            if abs(dot - expected) > 1e-6:
                raise ValueError(
                    "target_rotation_so3 must be an orthonormal rotation matrix"
                )
    a, b, c = rows[0]
    d, e, f = rows[1]
    g, h, i = rows[2]
    determinant = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)
    if determinant <= 0.0 or abs(determinant - 1.0) > 1e-6:
        raise ValueError("target_rotation_so3 must have determinant +1")
    return array


def _vee(skew: np.ndarray) -> np.ndarray:
    return np.array((skew[2, 1], skew[0, 2], skew[1, 0]), dtype=np.float64)


def _rotation_vector_from_matrix(rotation: np.ndarray) -> np.ndarray:
    """Return the SO(3) log map of ``rotation`` as a base-frame 3-vector."""

    cosine = float(np.clip((np.trace(rotation) - 1.0) * 0.5, -1.0, 1.0))
    skew_vector = _vee(rotation - rotation.T)
    if cosine >= 1.0 - 1e-10:
        # Small angle: 0.5 * vee(R - R^T), accurate to O(theta^3).
        return 0.5 * skew_vector
    angle = math.acos(cosine)
    if angle < _PI - 1e-6:
        return (angle / (2.0 * math.sin(angle))) * skew_vector
    # Near pi: the skew part vanishes; recover the axis from (R + I) / 2.
    _, eigenvectors = np.linalg.eigh((rotation + _IDENTITY_3) * 0.5)
    axis = eigenvectors[:, -1]
    if float(np.linalg.norm(skew_vector)) > 1e-9 and float(axis @ skew_vector) < 0.0:
        axis = -axis
    return angle * axis


def rotation_error(
    current_rotation: np.ndarray, target_rotation: np.ndarray
) -> np.ndarray:
    """Return ``log(R_target @ R_current^T)`` in the base frame."""

    return _rotation_vector_from_matrix(target_rotation @ current_rotation.T)


def pose_error(
    current_position_m: Sequence[float] | np.ndarray,
    current_rotation_so3: Sequence[float] | np.ndarray,
    target_position_m: Sequence[float] | np.ndarray,
    target_rotation_so3: Sequence[float] | np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """Return ``(translation_error_m, orientation_error_rad)`` vectors."""

    current_position = _as_position(current_position_m, "current_position_m")
    target_position = _as_position(target_position_m, "target_position_m")
    current_rotation = _as_rotation(current_rotation_so3)
    target_rotation = _as_rotation(target_rotation_so3)
    return (
        target_position - current_position,
        rotation_error(current_rotation, target_rotation),
    )


# ---------------------------------------------------------------------------
# Forward kinematics and geometric Jacobian
# ---------------------------------------------------------------------------


def _kinematics_core(
    joint_positions: Sequence[float] | np.ndarray, *, with_jacobian: bool
) -> tuple[
    tuple[float, float, float],
    tuple[
        tuple[float, float, float],
        tuple[float, float, float],
        tuple[float, float, float],
    ],
    list[list[float]] | None,
]:
    """Unrolled scalar UR5 FK returning ``(position, R_columns, jacobian)``.

    Scalar arithmetic avoids the ~12 microsecond per-call overhead of BLAS for
    tiny matrices, which is what makes the ``<= 1 ms`` DLS budget reachable.
    ``R_columns`` contains the wrist_3_link rotation as three column tuples; the
    ``tool0`` rotation is ``R_wrist3 @ R_static``.
    """

    # R starts at Rz(pi): the base_link -> base_link_inertia fixed joint.
    r00, r10, r20 = -1.0, 0.0, 0.0
    r01, r11, r21 = 0.0, -1.0, 0.0
    r02, r12, r22 = 0.0, 0.0, 1.0
    px = py = pz = 0.0
    origin_x: list[float] = []
    origin_y: list[float] = []
    origin_z: list[float] = []
    axis_x: list[float] = []
    axis_y: list[float] = []
    axis_z: list[float] = []

    # Joint 1: shoulder_pan, origin (0, 0, d1), F = I.
    origin_x.append(px)
    origin_y.append(py)
    origin_z.append(pz + UR5_D1)
    axis_x.append(r02)
    axis_y.append(r12)
    axis_z.append(r22)
    pz += UR5_D1
    c1 = math.cos(float(joint_positions[0]))
    s1 = math.sin(float(joint_positions[0]))
    n00, n10, n20 = c1 * r00 + s1 * r01, c1 * r10 + s1 * r11, c1 * r20 + s1 * r21
    n01, n11, n21 = c1 * r01 - s1 * r00, c1 * r11 - s1 * r10, c1 * r21 - s1 * r20
    r00, r10, r20, r01, r11, r21 = n00, n10, n20, n01, n11, n21

    # Joint 2: shoulder_lift, origin (0, 0, 0), F = Rx(pi/2) -> j2 = -c1.
    origin_x.append(px)
    origin_y.append(py)
    origin_z.append(pz)
    axis_x.append(-r01)
    axis_y.append(-r11)
    axis_z.append(-r21)
    c2 = math.cos(float(joint_positions[1]))
    s2 = math.sin(float(joint_positions[1]))
    n00, n10, n20 = c2 * r00 + s2 * r02, c2 * r10 + s2 * r12, c2 * r20 + s2 * r22
    n01, n11, n21 = c2 * r02 - s2 * r00, c2 * r12 - s2 * r10, c2 * r22 - s2 * r20
    n02, n12, n22 = -r01, -r11, -r21
    r00, r10, r20, r01, r11, r21, r02, r12, r22 = (
        n00,
        n10,
        n20,
        n01,
        n11,
        n21,
        n02,
        n12,
        n22,
    )

    # Joint 3: elbow, origin (-a2, 0, 0), F = I.
    px -= UR5_A2 * r00
    py -= UR5_A2 * r10
    pz -= UR5_A2 * r20
    origin_x.append(px)
    origin_y.append(py)
    origin_z.append(pz)
    axis_x.append(r02)
    axis_y.append(r12)
    axis_z.append(r22)
    c3 = math.cos(float(joint_positions[2]))
    s3 = math.sin(float(joint_positions[2]))
    n00, n10, n20 = c3 * r00 + s3 * r01, c3 * r10 + s3 * r11, c3 * r20 + s3 * r21
    n01, n11, n21 = c3 * r01 - s3 * r00, c3 * r11 - s3 * r10, c3 * r21 - s3 * r20
    r00, r10, r20, r01, r11, r21 = n00, n10, n20, n01, n11, n21

    # Joint 4: wrist_1, origin (-a3, 0, d4), F = I.
    px += -UR5_A3 * r00 + UR5_D4 * r02
    py += -UR5_A3 * r10 + UR5_D4 * r12
    pz += -UR5_A3 * r20 + UR5_D4 * r22
    origin_x.append(px)
    origin_y.append(py)
    origin_z.append(pz)
    axis_x.append(r02)
    axis_y.append(r12)
    axis_z.append(r22)
    c4 = math.cos(float(joint_positions[3]))
    s4 = math.sin(float(joint_positions[3]))
    n00, n10, n20 = c4 * r00 + s4 * r01, c4 * r10 + s4 * r11, c4 * r20 + s4 * r21
    n01, n11, n21 = c4 * r01 - s4 * r00, c4 * r11 - s4 * r10, c4 * r21 - s4 * r20
    r00, r10, r20, r01, r11, r21 = n00, n10, n20, n01, n11, n21

    # Joint 5: wrist_2, origin (0, -d5, 0), F = Rx(pi/2) -> j2 = -c1.
    px -= UR5_D5 * r01
    py -= UR5_D5 * r11
    pz -= UR5_D5 * r21
    origin_x.append(px)
    origin_y.append(py)
    origin_z.append(pz)
    axis_x.append(-r01)
    axis_y.append(-r11)
    axis_z.append(-r21)
    c5 = math.cos(float(joint_positions[4]))
    s5 = math.sin(float(joint_positions[4]))
    n00, n10, n20 = c5 * r00 + s5 * r02, c5 * r10 + s5 * r12, c5 * r20 + s5 * r22
    n01, n11, n21 = c5 * r02 - s5 * r00, c5 * r12 - s5 * r10, c5 * r22 - s5 * r20
    n02, n12, n22 = -r01, -r11, -r21
    r00, r10, r20, r01, r11, r21, r02, r12, r22 = (
        n00,
        n10,
        n20,
        n01,
        n11,
        n21,
        n02,
        n12,
        n22,
    )

    # Joint 6: wrist_3, origin (0, d6, 0), F = Rx(3*pi/2) -> j2 = c1.
    px += UR5_D6 * r01
    py += UR5_D6 * r11
    pz += UR5_D6 * r21
    origin_x.append(px)
    origin_y.append(py)
    origin_z.append(pz)
    axis_x.append(r01)
    axis_y.append(r11)
    axis_z.append(r21)
    c6 = math.cos(float(joint_positions[5]))
    s6 = math.sin(float(joint_positions[5]))
    n00 = c6 * r00 - s6 * r02
    n10 = c6 * r10 - s6 * r12
    n20 = c6 * r20 - s6 * r22
    n01 = -c6 * r02 - s6 * r00
    n11 = -c6 * r12 - s6 * r10
    n21 = -c6 * r22 - s6 * r20
    n02, n12, n22 = r01, r11, r21
    r00, r10, r20, r01, r11, r21, r02, r12, r22 = (
        n00,
        n10,
        n20,
        n01,
        n11,
        n21,
        n02,
        n12,
        n22,
    )

    position = (px, py, pz)
    columns = ((r00, r10, r20), (r01, r11, r21), (r02, r12, r22))
    if not with_jacobian:
        return position, columns, None

    jacobian = [[0.0] * 6 for _ in range(6)]
    for index in range(6):
        dx = px - origin_x[index]
        dy = py - origin_y[index]
        dz = pz - origin_z[index]
        ax = axis_x[index]
        ay = axis_y[index]
        az = axis_z[index]
        jacobian[0][index] = ay * dz - az * dy
        jacobian[1][index] = az * dx - ax * dz
        jacobian[2][index] = ax * dy - ay * dx
        jacobian[3][index] = ax
        jacobian[4][index] = ay
        jacobian[5][index] = az
    return position, columns, jacobian


def forward_kinematics(
    joint_positions: Sequence[float] | np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """Return the UR5 ``tool0`` pose ``(position_m, rotation_so3)``.

    The pose is expressed in the UR5 base frame ``{R1}``. ``rotation_so3`` is a
    proper 3x3 rotation matrix (``det = +1``).
    """

    position, columns, _ = _kinematics_core(
        _as_joint_vector(joint_positions), with_jacobian=False
    )
    rotation_rows = np.array(
        (
            (columns[0][0], columns[1][0], columns[2][0]),
            (columns[0][1], columns[1][1], columns[2][1]),
            (columns[0][2], columns[1][2], columns[2][2]),
        ),
        dtype=np.float64,
    )
    return np.array(position, dtype=np.float64), rotation_rows @ _TOOL_STATIC_ROTATION


def geometric_jacobian(joint_positions: Sequence[float] | np.ndarray) -> np.ndarray:
    """Return the 6x6 geometric Jacobian in ``[linear; angular]`` row order."""

    _, _, jacobian = _kinematics_core(
        _as_joint_vector(joint_positions), with_jacobian=True
    )
    assert jacobian is not None
    return np.asarray(jacobian, dtype=np.float64)


# ---------------------------------------------------------------------------
# Solver configuration and result contract
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class DLSConfig:
    """Configurable DLS controls. Invalid values raise ``ValueError``."""

    damping: float = 0.02
    damping_min: float = 0.01
    damping_max: float = 0.15
    adaptive_damping: bool = True
    adaptive_gain: float = 0.05
    max_iterations: int = 60
    max_joint_step_rad: float = 0.35
    position_tolerance_m: float = 1e-4
    orientation_tolerance_rad: float = 1e-4

    def __post_init__(self) -> None:
        if not math.isfinite(self.damping) or self.damping <= 0.0:
            raise ValueError("damping must be a finite positive value")
        if not math.isfinite(self.damping_min) or self.damping_min <= 0.0:
            raise ValueError("damping_min must be a finite positive value")
        if not math.isfinite(self.damping_max) or self.damping_max < self.damping_min:
            raise ValueError("damping_max must be finite and >= damping_min")
        if not math.isfinite(self.adaptive_gain) or self.adaptive_gain < 0.0:
            raise ValueError("adaptive_gain must be finite and >= 0")
        if (
            isinstance(self.max_iterations, bool)
            or not isinstance(self.max_iterations, Integral)
            or self.max_iterations < 1
        ):
            raise ValueError("max_iterations must be an integer >= 1")
        if not math.isfinite(self.max_joint_step_rad) or self.max_joint_step_rad <= 0.0:
            raise ValueError("max_joint_step_rad must be a finite positive value")
        if (
            not math.isfinite(self.position_tolerance_m)
            or self.position_tolerance_m <= 0.0
        ):
            raise ValueError("position_tolerance_m must be a finite positive value")
        if (
            not math.isfinite(self.orientation_tolerance_rad)
            or self.orientation_tolerance_rad <= 0.0
        ):
            raise ValueError(
                "orientation_tolerance_rad must be a finite positive value"
            )


@dataclass(frozen=True)
class IKSolution:
    """Result of one DLS IK query. Joint angles are in URDF order (rad)."""

    joint_positions: tuple[float, ...]
    success: bool
    iterations: int
    position_error_m: float
    orientation_error_rad: float
    damping: float
    converged_early: bool


_DEFAULT_CONFIG: Final[DLSConfig] = DLSConfig()


# ---------------------------------------------------------------------------
# Numerical DLS IK
# ---------------------------------------------------------------------------


def _resolve_config(
    config: DLSConfig | None,
    *,
    damping: float | None,
    max_iterations: int | None,
    position_tolerance_m: float | None,
    orientation_tolerance_rad: float | None,
) -> DLSConfig:
    resolved = config if config is not None else _DEFAULT_CONFIG
    if (
        damping is None
        and max_iterations is None
        and position_tolerance_m is None
        and orientation_tolerance_rad is None
    ):
        return resolved
    return DLSConfig(
        damping=resolved.damping if damping is None else damping,
        damping_min=resolved.damping_min,
        damping_max=resolved.damping_max,
        adaptive_damping=resolved.adaptive_damping,
        adaptive_gain=resolved.adaptive_gain,
        max_iterations=resolved.max_iterations
        if max_iterations is None
        else max_iterations,
        max_joint_step_rad=resolved.max_joint_step_rad,
        position_tolerance_m=(
            resolved.position_tolerance_m
            if position_tolerance_m is None
            else position_tolerance_m
        ),
        orientation_tolerance_rad=(
            resolved.orientation_tolerance_rad
            if orientation_tolerance_rad is None
            else orientation_tolerance_rad
        ),
    )


def _effective_damping(config: DLSConfig, error_norm: float) -> float:
    if not config.adaptive_damping:
        return config.damping
    damping = config.damping + config.adaptive_gain * error_norm
    return min(config.damping_max, max(config.damping_min, damping))


def _matmul_rows(
    a: Sequence[Sequence[float]],
    b: Sequence[Sequence[float]],
) -> tuple[
    tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]
]:
    return (
        (
            a[0][0] * b[0][0] + a[0][1] * b[1][0] + a[0][2] * b[2][0],
            a[0][0] * b[0][1] + a[0][1] * b[1][1] + a[0][2] * b[2][1],
            a[0][0] * b[0][2] + a[0][1] * b[1][2] + a[0][2] * b[2][2],
        ),
        (
            a[1][0] * b[0][0] + a[1][1] * b[1][0] + a[1][2] * b[2][0],
            a[1][0] * b[0][1] + a[1][1] * b[1][1] + a[1][2] * b[2][1],
            a[1][0] * b[0][2] + a[1][1] * b[1][2] + a[1][2] * b[2][2],
        ),
        (
            a[2][0] * b[0][0] + a[2][1] * b[1][0] + a[2][2] * b[2][0],
            a[2][0] * b[0][1] + a[2][1] * b[1][1] + a[2][2] * b[2][1],
            a[2][0] * b[0][2] + a[2][1] * b[1][2] + a[2][2] * b[2][2],
        ),
    )


def _rotation_error_columns(
    columns: tuple[
        tuple[float, float, float],
        tuple[float, float, float],
        tuple[float, float, float],
    ],
    target_rows: tuple[
        tuple[float, ...],
        tuple[float, ...],
        tuple[float, ...],
    ],
) -> tuple[float, float, float]:
    """Fast SO(3) log map for ``target @ R(columns)^T`` (scalar path)."""

    c0, c1, c2 = columns
    t0, t1, t2 = target_rows
    re00 = t0[0] * c0[0] + t0[1] * c1[0] + t0[2] * c2[0]
    re01 = t0[0] * c0[1] + t0[1] * c1[1] + t0[2] * c2[1]
    re02 = t0[0] * c0[2] + t0[1] * c1[2] + t0[2] * c2[2]
    re10 = t1[0] * c0[0] + t1[1] * c1[0] + t1[2] * c2[0]
    re11 = t1[0] * c0[1] + t1[1] * c1[1] + t1[2] * c2[1]
    re12 = t1[0] * c0[2] + t1[1] * c1[2] + t1[2] * c2[2]
    re20 = t2[0] * c0[0] + t2[1] * c1[0] + t2[2] * c2[0]
    re21 = t2[0] * c0[1] + t2[1] * c1[1] + t2[2] * c2[1]
    re22 = t2[0] * c0[2] + t2[1] * c1[2] + t2[2] * c2[2]
    cosine = max(-1.0, min(1.0, (re00 + re11 + re22 - 1.0) * 0.5))
    sx = re21 - re12
    sy = re02 - re20
    sz = re10 - re01
    if cosine >= 1.0 - 1e-10:
        return 0.5 * sx, 0.5 * sy, 0.5 * sz
    angle = math.acos(cosine)
    if angle < _PI - 1e-6:
        scale = angle / (2.0 * math.sin(angle))
        return scale * sx, scale * sy, scale * sz
    matrix = np.array(
        ((re00, re01, re02), (re10, re11, re12), (re20, re21, re22)),
        dtype=np.float64,
    )
    vector = _rotation_vector_from_matrix(matrix)
    return float(vector[0]), float(vector[1]), float(vector[2])


def _chol_solve_6x6(a: list[list[float]], rhs: Sequence[float]) -> list[float]:
    """Unrolled Cholesky solve for a 6x6 SPD system (fast scalar path)."""

    l00 = math.sqrt(max(a[0][0], 1e-18))
    l10 = a[1][0] / l00
    l20 = a[2][0] / l00
    l30 = a[3][0] / l00
    l40 = a[4][0] / l00
    l50 = a[5][0] / l00
    l11 = math.sqrt(max(a[1][1] - l10 * l10, 1e-18))
    l21 = (a[2][1] - l20 * l10) / l11
    l31 = (a[3][1] - l30 * l10) / l11
    l41 = (a[4][1] - l40 * l10) / l11
    l51 = (a[5][1] - l50 * l10) / l11
    l22 = math.sqrt(max(a[2][2] - l20 * l20 - l21 * l21, 1e-18))
    l32 = (a[3][2] - l30 * l20 - l31 * l21) / l22
    l42 = (a[4][2] - l40 * l20 - l41 * l21) / l22
    l52 = (a[5][2] - l50 * l20 - l51 * l21) / l22
    l33 = math.sqrt(max(a[3][3] - l30 * l30 - l31 * l31 - l32 * l32, 1e-18))
    l43 = (a[4][3] - l40 * l30 - l41 * l31 - l42 * l32) / l33
    l53 = (a[5][3] - l50 * l30 - l51 * l31 - l52 * l32) / l33
    l44 = math.sqrt(max(a[4][4] - l40 * l40 - l41 * l41 - l42 * l42 - l43 * l43, 1e-18))
    l54 = (a[5][4] - l50 * l40 - l51 * l41 - l52 * l42 - l53 * l43) / l44
    l55 = math.sqrt(
        max(
            a[5][5] - l50 * l50 - l51 * l51 - l52 * l52 - l53 * l53 - l54 * l54,
            1e-18,
        )
    )
    y0 = rhs[0] / l00
    y1 = (rhs[1] - l10 * y0) / l11
    y2 = (rhs[2] - l20 * y0 - l21 * y1) / l22
    y3 = (rhs[3] - l30 * y0 - l31 * y1 - l32 * y2) / l33
    y4 = (rhs[4] - l40 * y0 - l41 * y1 - l42 * y2 - l43 * y3) / l44
    y5 = (rhs[5] - l50 * y0 - l51 * y1 - l52 * y2 - l53 * y3 - l54 * y4) / l55
    x5 = y5 / l55
    x4 = (y4 - l54 * x5) / l44
    x3 = (y3 - l53 * x5 - l43 * x4) / l33
    x2 = (y2 - l52 * x5 - l42 * x4 - l32 * x3) / l22
    x1 = (y1 - l51 * x5 - l41 * x4 - l31 * x3 - l21 * x2) / l11
    x0 = (y0 - l50 * x5 - l40 * x4 - l30 * x3 - l20 * x2 - l10 * x1) / l00
    return [x0, x1, x2, x3, x4, x5]


def solve_dls_ik(
    target_position_m: Sequence[float] | np.ndarray,
    target_rotation_so3: Sequence[float] | np.ndarray,
    q_init: Sequence[float] | np.ndarray | None = None,
    *,
    config: DLSConfig | None = None,
    damping: float | None = None,
    max_iterations: int | None = None,
    position_tolerance_m: float | None = None,
    orientation_tolerance_rad: float | None = None,
) -> IKSolution:
    """Solve full 6-DoF UR5 IK with the damped least-squares iteration.

    Implements ``dq = J.T @ (J @ J.T + lambda^2 * I)^-1 @ e`` with a geometric
    6x6 Jacobian, adaptive/configurable damping, per-iteration step capping,
    joint-limit clamping, and optional warm start ``q_init``. Returns an
    :class:`IKSolution` for every numerically valid input, including unreachable
    targets (``success == False``). Invalid inputs raise ``ValueError``.
    """

    target_position = _as_position(target_position_m)
    target_rotation = _as_rotation(target_rotation_so3)
    resolved = _resolve_config(
        config,
        damping=damping,
        max_iterations=max_iterations,
        position_tolerance_m=position_tolerance_m,
        orientation_tolerance_rad=orientation_tolerance_rad,
    )

    target_rows_input = tuple(tuple(row) for row in target_rotation.tolist())
    target_rows = _matmul_rows(target_rows_input, _TOOL_STATIC_TRANSPOSE_ROWS)
    target_px, target_py, target_pz = target_position.tolist()

    if q_init is None:
        joints = [float(value) for value in DEFAULT_IK_SEED]
    else:
        seed = _as_joint_vector(q_init, "q_init").tolist()
        joints = [
            min(max(float(seed[index]), lower), upper)
            for index, (lower, upper) in enumerate(UR5_JOINT_LIMITS)
        ]

    target_distance = math.sqrt(
        target_px * target_px + target_py * target_py + target_pz * target_pz
    )
    if target_distance > _MAX_TOOL_REACH_M:
        position, columns, _ = _kinematics_core(joints, with_jacobian=False)
        delta_x = target_px - position[0]
        delta_y = target_py - position[1]
        delta_z = target_pz - position[2]
        delta_rx, delta_ry, delta_rz = _rotation_error_columns(columns, target_rows)
        position_error = math.sqrt(
            delta_x * delta_x + delta_y * delta_y + delta_z * delta_z
        )
        orientation_error = math.sqrt(
            delta_rx * delta_rx + delta_ry * delta_ry + delta_rz * delta_rz
        )
        success = (
            position_error <= resolved.position_tolerance_m
            and orientation_error <= resolved.orientation_tolerance_rad
        )
        return IKSolution(
            joint_positions=tuple(joints),
            success=success,
            iterations=0,
            position_error_m=position_error,
            orientation_error_rad=orientation_error,
            damping=float(resolved.damping),
            converged_early=False,
        )

    max_iterations_value = int(resolved.max_iterations)
    position_tolerance = resolved.position_tolerance_m
    orientation_tolerance = resolved.orientation_tolerance_rad
    max_step = resolved.max_joint_step_rad
    best_joints = joints.copy()
    best_score = float("inf")
    stale_iterations = 0
    last_damping = resolved.damping
    iterations = 0
    converged = False
    position_error = float("inf")
    orientation_error = float("inf")

    for _ in range(max_iterations_value):
        position, columns, jacobian = _kinematics_core(joints, with_jacobian=True)
        assert jacobian is not None
        delta_x = target_px - position[0]
        delta_y = target_py - position[1]
        delta_z = target_pz - position[2]
        delta_rx, delta_ry, delta_rz = _rotation_error_columns(columns, target_rows)
        position_error = math.sqrt(
            delta_x * delta_x + delta_y * delta_y + delta_z * delta_z
        )
        orientation_error = math.sqrt(
            delta_rx * delta_rx + delta_ry * delta_ry + delta_rz * delta_rz
        )
        score = math.hypot(position_error, orientation_error)

        if score < best_score:
            best_score = score
            best_joints = joints.copy()
            stale_iterations = 0
        else:
            stale_iterations += 1
            if stale_iterations >= 10:
                break

        if (
            position_error <= position_tolerance
            and orientation_error <= orientation_tolerance
        ):
            converged = True
            break

        last_damping = _effective_damping(resolved, score)
        damping_squared = last_damping * last_damping
        normal_matrix = [[0.0] * 6 for _ in range(6)]
        for row in range(6):
            jacobian_row = jacobian[row]
            matrix_row = normal_matrix[row]
            for column in range(row + 1):
                other = jacobian[column]
                total = (
                    jacobian_row[0] * other[0]
                    + jacobian_row[1] * other[1]
                    + jacobian_row[2] * other[2]
                    + jacobian_row[3] * other[3]
                    + jacobian_row[4] * other[4]
                    + jacobian_row[5] * other[5]
                )
                matrix_row[column] = total
                normal_matrix[column][row] = total
        for index in range(6):
            normal_matrix[index][index] += damping_squared
        correction = _chol_solve_6x6(
            normal_matrix,
            (delta_x, delta_y, delta_z, delta_rx, delta_ry, delta_rz),
        )

        dq = [0.0] * 6
        for index in range(6):
            jacobian_row = jacobian[index]
            value = correction[index]
            dq[0] += jacobian_row[0] * value
            dq[1] += jacobian_row[1] * value
            dq[2] += jacobian_row[2] * value
            dq[3] += jacobian_row[3] * value
            dq[4] += jacobian_row[4] * value
            dq[5] += jacobian_row[5] * value
        largest_step = max(
            abs(dq[0]), abs(dq[1]), abs(dq[2]), abs(dq[3]), abs(dq[4]), abs(dq[5])
        )
        if largest_step > max_step:
            scale = max_step / largest_step
            dq = [value * scale for value in dq]
        joints = [
            min(max(joints[index] + dq[index], lower), upper)
            for index, (lower, upper) in enumerate(UR5_JOINT_LIMITS)
        ]
        iterations += 1

    if not converged:
        joints = best_joints
        position, columns, _ = _kinematics_core(joints, with_jacobian=False)
        delta_x = target_px - position[0]
        delta_y = target_py - position[1]
        delta_z = target_pz - position[2]
        delta_rx, delta_ry, delta_rz = _rotation_error_columns(columns, target_rows)
        position_error = math.sqrt(
            delta_x * delta_x + delta_y * delta_y + delta_z * delta_z
        )
        orientation_error = math.sqrt(
            delta_rx * delta_rx + delta_ry * delta_ry + delta_rz * delta_rz
        )
        converged = (
            position_error <= position_tolerance
            and orientation_error <= orientation_tolerance
        )

    return IKSolution(
        joint_positions=tuple(float(value) for value in joints),
        success=converged,
        iterations=iterations,
        position_error_m=position_error,
        orientation_error_rad=orientation_error,
        damping=float(last_damping),
        converged_early=converged and iterations < max_iterations_value,
    )


# Documented aliases for the handoff contract.
solve_ik = solve_dls_ik
inverse_kinematics_dls = solve_dls_ik
