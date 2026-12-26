"""Planar pixel-to-belt calibration and plane-relative depth helpers."""

from __future__ import annotations


def _solve_linear_system(matrix: list[list[float]], values: list[float]) -> list[float]:
    size = len(values)
    augmented = [row[:] + [value] for row, value in zip(matrix, values)]
    for column in range(size):
        pivot = max(range(column, size), key=lambda row: abs(augmented[row][column]))
        if abs(augmented[pivot][column]) < 1e-12:
            raise ValueError("calibration points do not define a stable homography")
        augmented[column], augmented[pivot] = augmented[pivot], augmented[column]
        divisor = augmented[column][column]
        augmented[column] = [value / divisor for value in augmented[column]]
        for row in range(size):
            if row == column:
                continue
            factor = augmented[row][column]
            augmented[row] = [
                current - factor * pivot_value
                for current, pivot_value in zip(augmented[row], augmented[column])
            ]
    return [augmented[row][-1] for row in range(size)]


def fit_homography(
    image_points: list[tuple[float, float]], belt_points: list[tuple[float, float]]
) -> tuple[tuple[float, float, float], ...]:
    """Fit H from four image/belt point pairs, with H[2][2] fixed to one."""
    if len(image_points) != 4 or len(belt_points) != 4:
        raise ValueError("four image points and four belt points are required")
    rows: list[list[float]] = []
    values: list[float] = []
    for (u, v), (x, y) in zip(image_points, belt_points):
        rows.append([u, v, 1, 0, 0, 0, -x * u, -x * v])
        values.append(x)
        rows.append([0, 0, 0, u, v, 1, -y * u, -y * v])
        values.append(y)
    h = _solve_linear_system(rows, values)
    return ((h[0], h[1], h[2]), (h[3], h[4], h[5]), (h[6], h[7], 1.0))


def project_point(
    homography: tuple[tuple[float, float, float], ...],
    point: tuple[float, float],
) -> tuple[float, float]:
    u, v = point
    x = homography[0][0] * u + homography[0][1] * v + homography[0][2]
    y = homography[1][0] * u + homography[1][1] * v + homography[1][2]
    w = homography[2][0] * u + homography[2][1] * v + homography[2][2]
    if abs(w) < 1e-12:
        raise ValueError("point projects to infinity")
    return x / w, y / w


def plane_relative_height(
    point: tuple[float, float, float], plane: tuple[float, float, float, float]
) -> float:
    a, b, c, d = plane
    denominator = (a * a + b * b + c * c) ** 0.5
    if denominator == 0:
        raise ValueError("plane normal cannot be zero")
    x, y, z = point
    return abs(a * x + b * y + c * z + d) / denominator
