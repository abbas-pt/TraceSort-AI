"""D01 Planar Homography Calibration and Pixel-to-Conveyor Projection.

Provides 3x3 planar homography fitting and `pixel_to_conveyor` mapping returning `(X, Y, 0.0)`.
"""

from __future__ import annotations

from typing import Final, Sequence
from simulation.calibration import fit_homography, project_point

__all__ = [
    "fit_homography",
    "project_point",
    "pixel_to_conveyor",
]


def pixel_to_conveyor(
    homography: Sequence[Sequence[float]],
    pixel: tuple[float, float],
) -> tuple[float, float, float]:
    """Map a 2D image pixel `(u, v)` to metric conveyor coordinates `(X, Y, 0.0)` using H."""
    if len(homography) != 3:
        raise ValueError("homography must have 3 rows")
    rows: list[tuple[float, float, float]] = []
    for row in homography:
        if len(row) != 3:
            raise ValueError("homography rows must have 3 columns")
        rows.append((float(row[0]), float(row[1]), float(row[2])))
    h_tuple = (rows[0], rows[1], rows[2])
    x, y = project_point(h_tuple, pixel)
    return (float(x), float(y), 0.0)
