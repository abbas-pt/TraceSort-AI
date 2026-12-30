"""D21 ArUco planar homography and RGB-D conveyor plane calibration tests."""

from __future__ import annotations

import json
import math
import time

import cv2
import numpy as np
import pytest

from simulation import rgbd_calibration as calibration_module

ARUCO_WIDTH = 1600
ARUCO_HEIGHT = 900
MARKER_SIZE_M = 0.12
CAMERA = calibration_module.CameraIntrinsics(
    fx=600.0, fy=600.0, cx=320.0, cy=240.0, width=640, height=480
)


def _render_aruco_scene(
    layout: tuple[calibration_module.MarkerSpec, ...],
    width: int = ARUCO_WIDTH,
    height: int = ARUCO_HEIGHT,
    noise_sigma: float = 1.0,
    seed: int = 7,
) -> tuple[np.ndarray, np.ndarray]:
    """Render the four belt markers through a known belt-to-pixel homography."""
    scene = np.full((height, width, 3), 35, np.uint8)
    source = np.array(
        [[0.0, 0.0], [1.8, 0.0], [1.8, 0.5], [0.0, 0.5]], np.float32
    )
    destination = np.array(
        [[80, 90], [1520, 140], [1400, 820], [200, 760]], np.float32
    )
    belt_to_pixel = cv2.getPerspectiveTransform(source, destination)
    cv2.fillConvexPoly(scene, destination.astype(np.int32), (95, 95, 95))

    dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
    patch_size = 320
    marker_pixels = 240
    half_patch = MARKER_SIZE_M * (patch_size / marker_pixels) / 2.0
    patch_corners = np.array(
        [
            [0, 0],
            [patch_size, 0],
            [patch_size, patch_size],
            [0, patch_size],
        ],
        np.float32,
    )
    for spec in layout:
        patch = np.full((patch_size, patch_size), 255, np.uint8)
        marker = cv2.aruco.generateImageMarker(
            dictionary, spec.marker_id, marker_pixels
        )
        inset = (patch_size - marker_pixels) // 2
        patch[inset : inset + marker_pixels, inset : inset + marker_pixels] = marker
        patch_bgr = cv2.cvtColor(patch, cv2.COLOR_GRAY2BGR)
        center_x = sum(point[0] for point in spec.corners_belt) / 4.0
        center_y = sum(point[1] for point in spec.corners_belt) / 4.0
        patch_belt = np.array(
            [
                [center_x - half_patch, center_y - half_patch],
                [center_x + half_patch, center_y - half_patch],
                [center_x + half_patch, center_y + half_patch],
                [center_x - half_patch, center_y + half_patch],
            ],
            np.float32,
        )
        patch_to_belt = cv2.getPerspectiveTransform(patch_corners, patch_belt)
        matrix = np.asarray(belt_to_pixel @ patch_to_belt, dtype=np.float64)
        warped = cv2.warpPerspective(patch_bgr, matrix, (width, height))
        mask = cv2.warpPerspective(
            np.full((patch_size, patch_size), 255, np.uint8),
            matrix,
            (width, height),
        )
        scene[mask > 0] = warped[mask > 0]

    rng = np.random.default_rng(seed)
    noisy = scene.astype(np.float64) + rng.normal(0.0, noise_sigma, scene.shape)
    return np.clip(noisy, 0.0, 255.0).astype(np.uint8), belt_to_pixel


def _standard_layout() -> tuple[calibration_module.MarkerSpec, ...]:
    return calibration_module.standard_marker_layout(
        marker_size_m=MARKER_SIZE_M, inset_m=0.15
    )


def _ground_truth_plane() -> tuple[np.ndarray, float]:
    normal = np.array([0.0, 0.35, 1.0], dtype=np.float64)
    normal = normal / np.linalg.norm(normal)
    point = np.array([0.0, 0.0, 1.2], dtype=np.float64)
    return normal, float(-normal @ point)


def _render_plane_depth(
    normal: np.ndarray,
    offset: float,
    noise_sigma_m: float = 0.0015,
    seed: int = 11,
    box_height_m: float = 0.0,
    box_bounds: tuple[int, int, int, int] | None = None,
) -> np.ndarray:
    rows, columns = np.mgrid[0 : CAMERA.height, 0 : CAMERA.width]
    directions = np.stack(
        (
            (columns - CAMERA.cx) / CAMERA.fx,
            (rows - CAMERA.cy) / CAMERA.fy,
            np.ones_like(columns, dtype=np.float64),
        ),
        axis=-1,
    )
    denominator = directions @ normal
    with np.errstate(divide="ignore", invalid="ignore"):
        depth = -offset / denominator
        if box_height_m > 0.0:
            if box_bounds is None:
                raise ValueError("box_bounds are required for a box")
            row_start, row_stop, column_start, column_stop = box_bounds
            top_depth = -(offset + box_height_m) / denominator
            depth[row_start:row_stop, column_start:column_stop] = top_depth[
                row_start:row_stop, column_start:column_stop
            ]
    valid = (
        np.isfinite(depth)
        & (depth > CAMERA.min_depth_m)
        & (depth < CAMERA.max_depth_m)
    )
    rng = np.random.default_rng(seed)
    noisy = depth + rng.normal(0.0, noise_sigma_m, depth.shape)
    return np.where(valid, noisy, 0.0).astype(np.float64)


def _calibrated_fixture() -> tuple[
    calibration_module.PlanarHomographyCalibration,
    calibration_module.ConveyorPlane,
]:
    layout = _standard_layout()
    image, _ = _render_aruco_scene(layout)
    calibration = calibration_module.calibrate_from_aruco(image, layout)
    normal, offset = _ground_truth_plane()
    plane = calibration_module.fit_conveyor_plane(
        _render_plane_depth(normal, offset), CAMERA
    )
    return calibration, plane


def test_d21_synthetic_aruco_calibration_meets_appendix_i1_thresholds() -> None:
    layout = _standard_layout()
    image, _ = _render_aruco_scene(layout)
    observations = calibration_module.detect_aruco_corners(image, layout)

    assert len(observations) == 16
    assert {observation.marker_id for observation in observations} == {0, 1, 2, 3}

    calibration = calibration_module.calibrate_from_aruco(image, layout)
    assert calibration.audit.accepted, calibration.audit.reason
    assert calibration.audit.mean_error_mm < 1.0
    assert calibration.audit.max_error_mm <= 2.0
    assert calibration.audit.reason == "accepted"
    assert calibration.correspondence_count == 16
    assert all(error < 2.0 for error in calibration.audit.errors_mm)

    explicit = calibration_module.calibrate_homography(observations)
    assert explicit.audit.accepted, explicit.audit.reason
    assert explicit.audit.mean_error_mm == pytest.approx(
        calibration.audit.mean_error_mm, abs=1e-12
    )
    assert (
        calibration.belt_corners
        == ((0.0, 0.0), (1.8, 0.0), (1.8, 0.5), (0.0, 0.5))
    )


def test_d21_noisy_and_degenerate_calibrations_are_rejected() -> None:
    layout = _standard_layout()
    image, _ = _render_aruco_scene(layout)
    observations = calibration_module.detect_aruco_corners(image, layout)

    noisy: list[calibration_module.MarkerCornerObservation] = []
    for index, observation in enumerate(observations):
        offset_x = 2.0 if index % 2 == 0 else -2.0
        offset_y = 2.0 if (index // 2) % 2 == 0 else -2.0
        noisy.append(
            calibration_module.MarkerCornerObservation(
                marker_id=observation.marker_id,
                corner_index=observation.corner_index,
                image_point=(
                    observation.image_point[0] + offset_x,
                    observation.image_point[1] + offset_y,
                ),
                belt_point=observation.belt_point,
            )
        )
    rejected = calibration_module.calibrate_homography(noisy)
    assert rejected.audit.accepted is False
    assert "exceeds" in rejected.audit.reason
    assert (
        rejected.audit.mean_error_mm >= 1.0
        or rejected.audit.max_error_mm > 2.0
    )

    with pytest.raises(ValueError, match="at least four"):
        calibration_module.calibrate_homography(observations[:3])

    collinear = [(0.0, 0.0), (1.0, 0.0), (2.0, 0.0), (3.0, 0.0)]
    with pytest.raises(ValueError, match="stable homography"):
        calibration_module.estimate_homography(collinear, collinear)

    blank = np.zeros((480, 640, 3), np.uint8)
    with pytest.raises(ValueError, match="at least four"):
        calibration_module.calibrate_from_aruco(blank, layout)

    with pytest.raises(ValueError, match="unsupported ArUco dictionary"):
        calibration_module.detect_aruco_corners(image, layout, "DICT_UNKNOWN")


def test_d21_pixel_belt_mapping_round_trips_without_height() -> None:
    calibration, _ = _calibrated_fixture()
    pixels = np.array(
        [[400.0, 300.0], [800.0, 450.0], [1200.0, 600.0], [300.0, 700.0]]
    )
    belt = calibration.pixel_to_belt_batch(pixels)
    assert belt.shape == (4, 2)
    assert np.all(np.isfinite(belt))

    recovered = np.array(
        [calibration.belt_to_pixel(x, y) for x, y in belt], dtype=np.float64
    )
    round_trip = np.linalg.norm(recovered - pixels, axis=1)
    assert float(np.max(round_trip)) < 0.5

    single = calibration.pixel_to_belt(800.0, 450.0)
    assert len(single) == 2
    assert math.isclose(single[0], float(belt[1, 0]), abs_tol=1e-12)
    assert math.isclose(single[1], float(belt[1, 1]), abs_tol=1e-12)
    assert not hasattr(calibration, "pixel_to_height")

    with pytest.raises(ValueError, match="finite"):
        calibration.pixel_to_belt_batch(np.array([[0.0, math.nan]]))

    singular = calibration_module.PlanarHomographyCalibration(
        homography=((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (1.0, 0.0, 0.0)),
        belt_corners=calibration.belt_corners,
        audit=calibration.audit,
        correspondence_count=16,
    )
    with pytest.raises(ValueError, match="infinity"):
        singular.pixel_to_belt(0.0, 2.0)
    with pytest.raises(ValueError, match="singular"):
        singular.belt_to_pixel(0.5, 0.5)


def test_d21_plane_fit_matches_tilted_camera_ground_truth() -> None:
    normal, offset = _ground_truth_plane()
    depth = _render_plane_depth(normal, offset, noise_sigma_m=0.002, seed=13)
    plane = calibration_module.fit_conveyor_plane(depth, CAMERA)

    magnitude = math.sqrt(plane.a**2 + plane.b**2 + plane.c**2)
    assert math.isclose(magnitude, 1.0, abs_tol=1e-9)
    cosine = float(
        np.clip(abs(np.dot(normal, np.array(plane.unit_normal()))), -1.0, 1.0)
    )
    angle_degrees = math.degrees(math.acos(cosine))
    assert angle_degrees <= 2.0
    assert plane.height_of_point((0.0, 0.0, 1.2)) <= 0.005
    assert 0.0 <= plane.inlier_ratio <= 1.0
    assert 0 < plane.inlier_count <= plane.sample_count
    assert plane.inlier_ratio == pytest.approx(
        plane.inlier_count / plane.sample_count, abs=1e-12
    )
    assert plane.rms_error_m < 0.01
    assert plane.confidence > 0.5

    points, valid = calibration_module.back_project_depth(depth, CAMERA)
    assert points.shape[1] == 3
    assert points.shape[0] == int(np.count_nonzero(valid))
    assert np.all(np.isfinite(points))
    assert np.all(points[:, 2] > 0.0)

    with pytest.raises(ValueError, match="valid depth samples"):
        calibration_module.fit_conveyor_plane(np.zeros_like(depth), CAMERA)
    with pytest.raises(ValueError, match="does not match camera shape"):
        calibration_module.fit_conveyor_plane(np.zeros((10, 10)), CAMERA)
    with pytest.raises(ValueError, match="focal lengths"):
        calibration_module.CameraIntrinsics(
            fx=0.0, fy=600.0, cx=320.0, cy=240.0, width=640, height=480
        )
    with pytest.raises(ValueError, match="unit normal"):
        calibration_module.ConveyorPlane(
            a=0.0,
            b=0.0,
            c=2.0,
            d=-1.0,
            inlier_count=1,
            sample_count=1,
            inlier_ratio=1.0,
            rms_error_m=0.0,
            confidence=1.0,
        )


def test_d21_plane_relative_height_recovers_known_boxes() -> None:
    calibration, plane = _calibrated_fixture()
    normal, offset = _ground_truth_plane()
    box_height = 0.04
    bounds = (180, 300, 240, 400)
    depth = _render_plane_depth(
        normal,
        offset,
        seed=17,
        box_height_m=box_height,
        box_bounds=bounds,
    )
    mask = np.zeros((CAMERA.height, CAMERA.width), dtype=bool)
    mask[bounds[0] : bounds[1], bounds[2] : bounds[3]] = True

    estimate = calibration_module.estimate_object_height(
        object_id=7,
        depth=depth,
        intrinsics=CAMERA,
        plane=plane,
        mask=mask,
        homography=calibration,
        percentile=95.0,
    )
    assert estimate.object_id == 7
    assert abs(estimate.estimated_height_m - box_height) <= 0.005
    assert abs(estimate.top_surface_height_m - box_height) <= 0.005
    assert estimate.valid_depth_ratio == pytest.approx(1.0)
    assert 0.0 <= estimate.depth_confidence <= 1.0
    assert estimate.low_confidence is False
    assert estimate.valid_point_count > 0
    x_m = estimate.x_m
    y_m = estimate.y_m
    assert x_m is not None and y_m is not None
    assert 0.0 <= x_m <= 1.8
    assert 0.0 <= y_m <= 0.5
    for value in (
        estimate.estimated_height_m,
        estimate.top_surface_height_m,
        estimate.depth_confidence,
        estimate.valid_depth_ratio,
        x_m,
        y_m,
    ):
        assert math.isfinite(value)

    ground_truth = calibration_module.ConveyorPlane(
        a=float(normal[0]),
        b=float(normal[1]),
        c=float(normal[2]),
        d=offset,
        inlier_count=1000,
        sample_count=1000,
        inlier_ratio=1.0,
        rms_error_m=0.0,
        confidence=1.0,
    )
    belt_point = np.array([0.0, 0.0, 1.2])
    top_point = belt_point - box_height * normal
    assert ground_truth.height_of_point(tuple(top_point)) == pytest.approx(
        box_height, abs=1e-12
    )
    assert ground_truth.height_of_points(np.array([top_point]))[0] == pytest.approx(
        box_height, abs=1e-12
    )


def test_d21_low_confidence_depth_is_flagged_and_finite() -> None:
    _, plane = _calibrated_fixture()
    normal, offset = _ground_truth_plane()
    depth = _render_plane_depth(
        normal,
        offset,
        seed=23,
        box_height_m=0.04,
        box_bounds=(180, 300, 240, 400),
    )
    estimates: dict[float, calibration_module.ObjectHeightEstimate] = {}
    for coverage in (0.05, 0.40, 1.0):
        rng = np.random.default_rng(41)
        keep = rng.random(depth.shape) < coverage
        sparse = np.where(keep, depth, 0.0)
        estimate = calibration_module.estimate_object_height(
            object_id=11,
            depth=sparse,
            intrinsics=CAMERA,
            plane=plane,
            percentile=95.0,
        )
        estimates[coverage] = estimate
        assert estimate.valid_depth_ratio <= coverage + 1e-9
        assert 0.0 <= estimate.valid_depth_ratio <= 1.0
        assert 0.0 <= estimate.depth_confidence <= 1.0
        assert estimate.estimated_height_m >= 0.0
        assert estimate.top_surface_height_m >= 0.0
        assert math.isfinite(estimate.estimated_height_m)
        assert math.isfinite(estimate.top_surface_height_m)
        assert math.isfinite(estimate.depth_confidence)
        assert math.isfinite(estimate.valid_depth_ratio)

    assert estimates[1.0].valid_depth_ratio == pytest.approx(1.0, abs=1e-9)
    assert estimates[1.0].low_confidence is False
    assert estimates[0.40].low_confidence is True
    assert estimates[0.05].low_confidence is True
    assert estimates[0.05].depth_confidence <= estimates[0.40].depth_confidence
    assert estimates[0.05].depth_confidence <= estimates[1.0].depth_confidence


def test_d21_empty_depth_returns_zero_fallback() -> None:
    _, plane = _calibrated_fixture()
    zero = np.zeros((CAMERA.height, CAMERA.width), dtype=np.float64)
    estimate = calibration_module.estimate_object_height(
        object_id=3,
        depth=zero,
        intrinsics=CAMERA,
        plane=plane,
        percentile=92.5,
    )
    assert estimate.estimated_height_m == 0.0
    assert estimate.top_surface_height_m == 0.0
    assert estimate.depth_confidence == 0.0
    assert estimate.valid_depth_ratio == 0.0
    assert estimate.low_confidence is True
    assert estimate.valid_point_count == 0
    assert estimate.percentile == 92.5
    assert estimate.x_m is None and estimate.y_m is None

    for invalid in (np.full_like(zero, np.nan), np.full_like(zero, np.inf)):
        fallback = calibration_module.estimate_object_height(
            object_id=4,
            depth=invalid,
            intrinsics=CAMERA,
            plane=plane,
        )
        assert fallback.estimated_height_m == 0.0
        assert fallback.valid_depth_ratio == 0.0
        assert fallback.low_confidence is True
        assert math.isfinite(fallback.top_surface_height_m)

    with pytest.raises(ValueError, match="percentile"):
        calibration_module.estimate_object_height(
            object_id=5,
            depth=zero,
            intrinsics=CAMERA,
            plane=plane,
            percentile=101.0,
        )
    with pytest.raises(ValueError, match="min_valid_depth_ratio"):
        calibration_module.estimate_object_height(
            object_id=6,
            depth=zero,
            intrinsics=CAMERA,
            plane=plane,
            min_valid_depth_ratio=1.5,
        )


def test_d21_artifact_export_is_deterministic_and_round_trips() -> None:
    calibration, plane = _calibrated_fixture()
    engine = calibration_module.RGBDCalibrationEngine(
        camera=CAMERA,
        homography=calibration,
        plane=plane,
        calibration_id="belt-rgbd-2026-12-16",
        created_utc="2026-12-16T00:00:00Z",
    )
    artifact = engine.build_artifact()
    json_first = artifact.to_json()
    json_second = engine.build_artifact().to_json()
    yaml_first = artifact.to_yaml()
    yaml_second = engine.build_artifact().to_yaml()
    assert json_first == json_second
    assert yaml_first == yaml_second
    assert json_first.startswith('{\n  "schema_version"')
    assert yaml_first.startswith('schema_version: "1.0"')
    assert "nan" not in json_first.lower()
    assert "infinity" not in json_first.lower()

    payload = json.loads(json_first)
    assert payload["schema_version"] == "1.0"
    assert payload["calibration_id"] == "belt-rgbd-2026-12-16"
    assert payload["created_utc"] == "2026-12-16T00:00:00Z"
    assert payload["camera"]["fx"] == pytest.approx(CAMERA.fx)
    assert set(payload["homography"]) == {
        f"h{row}{column}" for row in range(3) for column in range(3)
    }
    assert payload["belt_corners"][0] == [0.0, 0.0]
    assert payload["plane"]["a"] == pytest.approx(plane.a, abs=1e-12)
    assert payload["reprojection"]["accepted"] is True
    assert payload["reprojection"]["correspondence_count"] == 16
    assert payload["reprojection"]["mean_error_mm"] == pytest.approx(
        calibration.audit.mean_error_mm, abs=1e-12
    )

    restored = calibration_module.CalibrationArtifact.from_json(json_first)
    assert restored.homography == artifact.homography
    assert restored.belt_corners == artifact.belt_corners
    assert restored.camera == artifact.camera
    assert restored.plane.a == pytest.approx(artifact.plane.a, abs=1e-12)
    assert restored.plane.inlier_count == artifact.plane.inlier_count
    assert restored.audit.mean_error_mm == pytest.approx(
        artifact.audit.mean_error_mm, abs=1e-12
    )
    assert restored.audit.accepted is True

    try:
        import yaml  # type: ignore[import-not-found]
    except ImportError:
        pass
    else:
        parsed = yaml.safe_load(yaml_first)
        assert parsed["schema_version"] == "1.0"

    rejected_audit = calibration_module.HomographyAudit(
        errors_mm=(5.0,),
        mean_error_mm=5.0,
        max_error_mm=5.0,
        rms_pixel_error=5.0,
        accepted=False,
        reason="max reprojection error 5.000 mm exceeds 2.0 mm",
    )
    rejected = calibration_module.PlanarHomographyCalibration(
        homography=calibration.homography,
        belt_corners=calibration.belt_corners,
        audit=rejected_audit,
        correspondence_count=16,
    )
    with pytest.raises(ValueError, match="not accepted"):
        calibration_module.RGBDCalibrationEngine(
            CAMERA, rejected, plane, "rejected-calibration"
        )


def test_d21_warmed_projection_latency_is_under_two_milliseconds() -> None:
    calibration, plane = _calibrated_fixture()
    engine = calibration_module.RGBDCalibrationEngine(
        camera=CAMERA,
        homography=calibration,
        plane=plane,
        calibration_id="belt-rgbd-2026-12-16",
    )
    pixels = np.random.default_rng(29).uniform(
        low=[250.0, 150.0], high=[1350.0, 750.0], size=(1000, 2)
    )
    warmed: np.ndarray = np.empty((0, 2), dtype=np.float64)
    for _ in range(5):
        warmed = engine.pixel_to_belt_batch(pixels)
    assert warmed.shape == (1000, 2)
    assert np.all(np.isfinite(warmed))

    frames = 50
    started = time.perf_counter()
    batch = warmed
    for _ in range(frames):
        batch = engine.pixel_to_belt_batch(pixels)
    elapsed_ms = (time.perf_counter() - started) * 1000.0 / frames

    assert elapsed_ms < 2.0
    assert np.all(np.isfinite(batch))
    assert engine.plane_height((0.0, 0.0, 1.2)) >= 0.0
    assert math.isfinite(engine.plane_height((0.0, 0.0, 1.2)))