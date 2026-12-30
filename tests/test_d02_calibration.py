import pytest

from simulation.calibration import fit_homography, project_point


def test_four_corner_homography_meets_synthetic_reprojection_thresholds() -> None:
    image_points = [(100.0, 100.0), (500.0, 100.0), (500.0, 400.0), (100.0, 400.0)]
    belt_points = [(0.0, 0.0), (1.8, 0.0), (1.8, 0.5), (0.0, 0.5)]

    homography = fit_homography(image_points, belt_points)
    errors_mm = [
        1000
        * sum(
            (actual - expected) ** 2
            for actual, expected in zip(project_point(homography, image), expected_belt)
        )
        ** 0.5
        for image, expected_belt in zip(image_points, belt_points)
    ]

    assert sum(errors_mm) / len(errors_mm) < 1.0
    assert max(errors_mm) <= 2.0


def test_homography_rejects_insufficient_or_degenerate_calibration_points() -> None:
    with pytest.raises(ValueError, match="four image points"):
        fit_homography([(0.0, 0.0)] * 3, [(0.0, 0.0)] * 3)

    collinear = [(0.0, 0.0), (1.0, 0.0), (2.0, 0.0), (3.0, 0.0)]
    with pytest.raises(ValueError, match="stable homography"):
        fit_homography(collinear, collinear)


def test_projection_rejects_points_at_infinity() -> None:
    homography = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (1.0, 0.0, 0.0))
    with pytest.raises(ValueError, match="infinity"):
        project_point(homography, (0.0, 2.0))
