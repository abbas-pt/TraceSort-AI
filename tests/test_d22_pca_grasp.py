"""D22 reprojection accuracy audit and 8-stage PCA suction pose selection tests."""

from __future__ import annotations

import functools
import math
import time
from dataclasses import dataclass

import numpy as np
import pytest

from simulation import pca_grasp, rgbd_calibration as calibration_module
from simulation.contracts import GraspNormal, PickAndPlaceCommand, Point3

CAMERA = calibration_module.CameraIntrinsics(
    fx=600.0, fy=600.0, cx=320.0, cy=240.0, width=640, height=480
)
MARKER_SIZE_M = 0.12
MARKER_INSET_M = 0.15
BOX_HEIGHT_M = 0.045
BELT_NORMAL = np.array([0.0, 0.0, 1.0])
#: Host-speed micro-benchmark reference (200 x 3x3 eigh) for the latency budget.
MICRO_REFERENCE_MS = 0.6
NP_EYE = np.eye(3, dtype=np.float64)


def _as_float(value: object) -> float:
    """Return a v3.1 field value as ``float`` for the schema assertions."""
    if not isinstance(value, (int, float, str)):
        raise TypeError(f"expected a numeric field value, got {type(value).__name__}")
    return float(value)


# ---------------------------------------------------------------------------
# Synthetic acquisition geometry
# ---------------------------------------------------------------------------


def _camera_pose() -> tuple[np.ndarray, np.ndarray]:
    """Return ``(R_wc, C_w)``: camera axes in the belt frame and its centre."""
    x_axis = np.array([1.0, 0.0, 0.0])
    z_axis = np.array([0.0, 0.5, -math.sqrt(0.75)])
    z_axis = z_axis / np.linalg.norm(z_axis)
    y_axis = np.cross(z_axis, x_axis)
    y_axis = y_axis / np.linalg.norm(y_axis)
    rotation = np.column_stack((x_axis, y_axis, z_axis))
    centre = np.array([0.9, -0.65, 1.1])
    return rotation, centre


def _project_belt_points(points_belt: np.ndarray) -> np.ndarray:
    """Project belt-frame points to ``(u, v, depth)`` through the test camera."""
    rotation, centre = _camera_pose()
    points = np.asarray(points_belt, dtype=np.float64)
    if points.ndim == 1:
        points = points.reshape(1, -1)
    if points.shape[1] == 2:
        points = np.column_stack((points, np.zeros(points.shape[0])))
    if points.shape[1] != 3:
        raise ValueError("belt points must be (N, 2) or (N, 3)")
    camera_points = (points - centre) @ rotation
    depth = camera_points[:, 2]
    if np.any(depth <= 0.0):
        raise ValueError("belt points must lie in front of the camera")
    u = CAMERA.fx * camera_points[:, 0] / depth + CAMERA.cx
    v = CAMERA.fy * camera_points[:, 1] / depth + CAMERA.cy
    return np.column_stack((u, v, depth))


def _marker_observations(
    layout: tuple[calibration_module.MarkerSpec, ...],
    noise_px: float = 0.08,
    seed: int = 3,
) -> tuple[calibration_module.MarkerCornerObservation, ...]:
    """Explicit marker corner correspondences with sub-pixel detection noise."""
    generator = np.random.default_rng(seed)
    observations: list[calibration_module.MarkerCornerObservation] = []
    for spec in layout:
        projected = _project_belt_points(np.asarray(spec.corners_belt))
        for index in range(4):
            u = float(projected[index, 0] + generator.normal(0.0, noise_px))
            v = float(projected[index, 1] + generator.normal(0.0, noise_px))
            observations.append(
                calibration_module.MarkerCornerObservation(
                    marker_id=spec.marker_id,
                    corner_index=index,
                    image_point=(u, v),
                    belt_point=spec.corners_belt[index],
                )
            )
    return tuple(observations)


def _render_height_field(
    height_field,
    footprint,
    *,
    noise_sigma_m: float = 0.0012,
    seed: int = 11,
    invalid_field=None,
    mask_at_surface: bool = True,
) -> tuple[np.ndarray, np.ndarray]:
    """Ray-cast a belt-frame height field into a metric depth image plus mask.

    ``mask_at_surface=True`` returns the visible surface silhouette (a tight
    detector-style footprint); ``False`` returns the belt-plane footprint, which
    deliberately contains belt pixels for the stage 3 stripping test.
    """
    rotation, centre = _camera_pose()
    rows, columns = np.mgrid[0 : CAMERA.height, 0 : CAMERA.width]
    directions_camera = np.stack(
        (
            (columns - CAMERA.cx) / CAMERA.fx,
            (rows - CAMERA.cy) / CAMERA.fy,
            np.ones_like(columns, dtype=np.float64),
        ),
        axis=-1,
    )
    directions_world = directions_camera @ rotation.T
    vertical = directions_world[..., 2]
    if np.any(np.abs(vertical) < 1e-6):
        raise ValueError("camera rays must not be parallel to the belt plane")
    t_belt = (0.0 - centre[2]) / vertical
    belt_x = centre[0] + t_belt * directions_world[..., 0]
    belt_y = centre[1] + t_belt * directions_world[..., 1]

    t_surface = t_belt.copy()
    for _ in range(8):
        x = centre[0] + t_surface * directions_world[..., 0]
        y = centre[1] + t_surface * directions_world[..., 1]
        t_surface = (height_field(x, y) - centre[2]) / vertical

    if mask_at_surface:
        mask_x = centre[0] + t_surface * directions_world[..., 0]
        mask_y = centre[1] + t_surface * directions_world[..., 1]
        z_surface = centre[2] + t_surface * vertical
        surface_height = height_field(mask_x, mask_y)
        # Keep only self-consistent first-surface hits: a ray that grazes a
        # vertical side oscillates between the two branches and is excluded.
        mask = (
            footprint(mask_x, mask_y)
            & (np.abs(z_surface - surface_height) <= 0.002)
            & (t_surface > 0.0)
            & np.isfinite(t_surface)
        )
    else:
        mask = footprint(belt_x, belt_y) & (t_belt > 0.0) & np.isfinite(t_belt)
    valid = (
        mask
        & np.isfinite(t_surface)
        & (t_surface > CAMERA.min_depth_m)
        & (t_surface < CAMERA.max_depth_m)
    )
    if invalid_field is not None:
        valid = valid & ~invalid_field(belt_x, belt_y)
    generator = np.random.default_rng(seed)
    noisy = t_surface + generator.normal(0.0, noise_sigma_m, t_surface.shape)
    return np.where(valid, noisy, 0.0), mask



# ---------------------------------------------------------------------------
# Calibrated context and scene builders
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Context:
    camera: calibration_module.CameraIntrinsics
    homography: calibration_module.PlanarHomographyCalibration
    plane: calibration_module.ConveyorPlane
    frame: pca_grasp.BeltFrame


@functools.lru_cache(maxsize=1)
def _context() -> _Context:
    """Calibrate D21 once: homography from marker corners, plane from depth."""
    layout = calibration_module.standard_marker_layout(
        marker_size_m=MARKER_SIZE_M, inset_m=MARKER_INSET_M
    )
    homography = calibration_module.calibrate_homography(
        _marker_observations(layout)
    )
    flat = lambda x, y: np.zeros_like(x)  # noqa: E731
    everywhere = lambda x, y: np.ones_like(x, dtype=bool)  # noqa: E731
    empty_depth, _ = _render_height_field(flat, everywhere, mask_at_surface=False)
    plane = calibration_module.fit_conveyor_plane(empty_depth, CAMERA)
    frame = pca_grasp.build_belt_frame(CAMERA, homography, plane)
    return _Context(camera=CAMERA, homography=homography, plane=plane, frame=frame)


def _box_height_field(bounds, height_m: float):
    x_min, x_max, y_min, y_max = bounds

    def height(x: np.ndarray, y: np.ndarray) -> np.ndarray:
        inside = (x >= x_min) & (x <= x_max) & (y >= y_min) & (y <= y_max)
        return np.where(inside, height_m, 0.0)

    return height


def _box_footprint(bounds):
    x_min, x_max, y_min, y_max = bounds

    def footprint(x: np.ndarray, y: np.ndarray) -> np.ndarray:
        return (x >= x_min) & (x <= x_max) & (y >= y_min) & (y <= y_max)

    return footprint


def _obb_pixels(bounds, height_m: float = 0.0) -> pca_grasp.ObbFootprint:
    """Detector-style OBB on the visible surface (projected at ``height_m``)."""
    x_min, x_max, y_min, y_max = bounds
    corners = np.array(
        [
            [x_min, y_min, height_m],
            [x_max, y_min, height_m],
            [x_max, y_max, height_m],
            [x_min, y_max, height_m],
        ]
    )
    projected = _project_belt_points(corners)
    return pca_grasp.ObbFootprint(
        tuple((float(u), float(v)) for u, v in projected[:, :2])
    )


def _box_scene(
    centre_xy: tuple[float, float] = (0.95, 0.25),
    size_m: tuple[float, float] = (0.12, 0.12),
    height_m: float = BOX_HEIGHT_M,
    mask_padding_m: float = 0.0,
    seed: int = 11,
):
    """Return ``(depth, mask, obb)`` for a flat box on the belt."""
    half_x = size_m[0] / 2.0
    half_y = size_m[1] / 2.0
    bounds = (
        centre_xy[0] - half_x,
        centre_xy[0] + half_x,
        centre_xy[1] - half_y,
        centre_xy[1] + half_y,
    )
    padded = (
        bounds[0] - mask_padding_m,
        bounds[1] + mask_padding_m,
        bounds[2] - mask_padding_m,
        bounds[3] + mask_padding_m,
    )
    depth, mask = _render_height_field(
        _box_height_field(bounds, height_m),
        _box_footprint(padded if mask_padding_m > 0.0 else bounds),
        seed=seed,
        mask_at_surface=mask_padding_m <= 0.0,
    )
    return depth, mask, pca_grasp.ObbFootprint.from_mask(mask)


def _angle_deg(first: np.ndarray, second: np.ndarray) -> float:
    first_unit = first / np.linalg.norm(first)
    second_unit = second / np.linalg.norm(second)
    return math.degrees(
        math.acos(float(np.clip(np.dot(first_unit, second_unit), -1.0, 1.0)))
    )


# ---------------------------------------------------------------------------
# Defect scenes: hole, step/seam, crease, ramp and narrow strip
# ---------------------------------------------------------------------------


def _hole_box_scene(
    centre_xy: tuple[float, float] = (0.95, 0.25),
    size_m: tuple[float, float] = (0.12, 0.12),
    hole_radius_m: float = 0.020,
    height_m: float = BOX_HEIGHT_M,
    seed: int = 21,
):
    """Flat box with a centred depth hole (invalid sensor data)."""
    half_x = size_m[0] / 2.0
    half_y = size_m[1] / 2.0
    bounds = (
        centre_xy[0] - half_x,
        centre_xy[0] + half_x,
        centre_xy[1] - half_y,
        centre_xy[1] + half_y,
    )

    def hole(x: np.ndarray, y: np.ndarray) -> np.ndarray:
        return (
            np.square(x - centre_xy[0]) + np.square(y - centre_xy[1])
        ) <= hole_radius_m * hole_radius_m

    depth, mask = _render_height_field(
        _box_height_field(bounds, height_m),
        _box_footprint(bounds),
        seed=seed,
        invalid_field=hole,
    )
    return depth, mask, pca_grasp.ObbFootprint.from_mask(mask)


def _step_box_scene(
    centre_xy: tuple[float, float] = (0.95, 0.25),
    size_m: tuple[float, float] = (0.12, 0.12),
    step_m: float = 0.006,
    height_m: float = BOX_HEIGHT_M,
    seed: int = 31,
):
    """Flat box split by a sharp seam with a millimetre-scale step."""
    half_x = size_m[0] / 2.0
    half_y = size_m[1] / 2.0
    seam_x = centre_xy[0]
    bounds = (
        centre_xy[0] - half_x,
        centre_xy[0] + half_x,
        centre_xy[1] - half_y,
        centre_xy[1] + half_y,
    )

    def height(x: np.ndarray, y: np.ndarray) -> np.ndarray:
        inside = (
            (x >= bounds[0])
            & (x <= bounds[1])
            & (y >= bounds[2])
            & (y <= bounds[3])
        )
        level = height_m + np.where(x >= seam_x, step_m, 0.0)
        return np.where(inside, level, 0.0)

    depth, mask = _render_height_field(height, _box_footprint(bounds), seed=seed)
    return depth, mask, pca_grasp.ObbFootprint.from_mask(mask)


def _crease_box_scene(
    centre_xy: tuple[float, float] = (0.95, 0.25),
    size_m: tuple[float, float] = (0.12, 0.12),
    fold_deg: float = 15.0,
    ridge_height_m: float = 0.045,
    seed: int = 41,
):
    """Roof-shaped crease: two facets meeting at ``fold_deg`` from horizontal."""
    half_x = size_m[0] / 2.0
    half_y = size_m[1] / 2.0
    ridge_x = centre_xy[0]
    slope = math.tan(math.radians(fold_deg))
    bounds = (
        centre_xy[0] - half_x,
        centre_xy[0] + half_x,
        centre_xy[1] - half_y,
        centre_xy[1] + half_y,
    )

    def height(x: np.ndarray, y: np.ndarray) -> np.ndarray:
        inside = (
            (x >= bounds[0])
            & (x <= bounds[1])
            & (y >= bounds[2])
            & (y <= bounds[3])
        )
        level = ridge_height_m - slope * np.abs(x - ridge_x)
        return np.where(inside, np.clip(level, 0.0, None), 0.0)

    depth, mask = _render_height_field(height, _box_footprint(bounds), seed=seed)
    return depth, mask, pca_grasp.ObbFootprint.from_mask(mask)


def _ramp_scene(
    centre_xy: tuple[float, float] = (0.95, 0.25),
    size_m: tuple[float, float] = (0.10, 0.10),
    slope_deg: float = 20.0,
    base_height_m: float = 0.020,
    seed: int = 51,
):
    """Known-angle ramp used to validate the PCA normal to ground truth."""
    half_x = size_m[0] / 2.0
    half_y = size_m[1] / 2.0
    slope = math.tan(math.radians(slope_deg))
    bounds = (
        centre_xy[0] - half_x,
        centre_xy[0] + half_x,
        centre_xy[1] - half_y,
        centre_xy[1] + half_y,
    )

    def height(x: np.ndarray, y: np.ndarray) -> np.ndarray:
        inside = (
            (x >= bounds[0])
            & (x <= bounds[1])
            & (y >= bounds[2])
            & (y <= bounds[3])
        )
        level = base_height_m + slope * (x - bounds[0])
        return np.where(inside, level, 0.0)

    depth, mask = _render_height_field(height, _box_footprint(bounds), seed=seed)
    return depth, mask, pca_grasp.ObbFootprint.from_mask(mask)


def _strip_scene(
    centre_xy: tuple[float, float] = (0.95, 0.25),
    size_m: tuple[float, float] = (0.12, 0.026),
    height_m: float = 0.010,
    seed: int = 61,
):
    """Narrow strip: too thin for the pad edge margin on the short axis."""
    half_x = size_m[0] / 2.0
    half_y = size_m[1] / 2.0
    bounds = (
        centre_xy[0] - half_x,
        centre_xy[0] + half_x,
        centre_xy[1] - half_y,
        centre_xy[1] + half_y,
    )
    depth, mask = _render_height_field(
        _box_height_field(bounds, height_m), _box_footprint(bounds), seed=seed
    )
    return depth, mask, pca_grasp.ObbFootprint.from_mask(mask)


# ---------------------------------------------------------------------------
# US1: reprojection accuracy audit
# ---------------------------------------------------------------------------


def test_d22_reprojection_grid_meets_accuracy_gate() -> None:
    context = _context()
    assert context.homography.audit.accepted, context.homography.audit.reason

    report = pca_grasp.verify_reprojection_grid(
        context.homography, context.plane, context.camera, grid_size=3
    )
    assert report.sample_count == 9
    assert report.grid_size == 3
    assert report.accepted, report.reason
    assert report.mean_error_mm < 1.0
    assert report.max_error_mm <= 2.0
    assert all(value >= 0.0 for value in report.errors_mm)

    wide = pca_grasp.verify_reprojection_grid(
        context.homography, context.plane, context.camera, grid_size=5
    )
    assert wide.sample_count == 25
    assert wide.accepted, wide.reason
    assert wide.mean_error_mm < 1.0
    assert wide.max_error_mm <= pca_grasp.REPROJECTION_MAX_LIMIT_MM

    rows = list(context.homography.homography)
    distorted = calibration_module.PlanarHomographyCalibration(
        homography=(
            (rows[0][0] * 1.05, rows[0][1], rows[0][2]),
            (rows[1][0], rows[1][1] * 1.05, rows[1][2]),
            (rows[2][0], rows[2][1], rows[2][2]),
        ),
        belt_corners=context.homography.belt_corners,
        audit=context.homography.audit,
        correspondence_count=context.homography.correspondence_count,
    )
    rejected = pca_grasp.verify_reprojection_grid(
        distorted, context.plane, context.camera, grid_size=3
    )
    assert not rejected.accepted
    assert "exceeds" in rejected.reason

    engine = pca_grasp.SuctionGraspEngine(context.camera, distorted, context.plane)
    depth, mask, obb = _box_scene()
    selection = engine.select_grasp(1, depth, mask, obb=obb, ttg_ms=420.0)
    assert selection.status is pca_grasp.SelectionStatus.REJECTED
    assert selection.descriptor is None
    assert selection.rejection_code == pca_grasp.REJECTION_CODE_REPROJECTION
    assert selection.fallback_action is pca_grasp.FallbackAction.RE_EVALUATE_NEXT_FRAME
    assert not selection.reprojection.accepted

    with pytest.raises(ValueError):
        pca_grasp.verify_reprojection_grid(
            context.homography, context.plane, context.camera, grid_size=2
        )


# ---------------------------------------------------------------------------
# US2: PCA normal, plane-relative height and belt stripping
# ---------------------------------------------------------------------------


def test_d22_pca_normal_and_height_recover_flat_box_and_ramp() -> None:
    context = _context()
    depth, mask, obb = _box_scene()
    selection = pca_grasp.select_suction_grasp(
        1,
        depth,
        mask,
        context.camera,
        context.homography,
        context.plane,
        obb=obb,
        ttg_ms=420.0,
    )
    assert selection.status is pca_grasp.SelectionStatus.SELECTED
    descriptor = selection.descriptor
    assert descriptor is not None
    assert descriptor.frame_id == pca_grasp.BELT_FRAME_ID
    assert _angle_deg(np.asarray(descriptor.grasp_normal), BELT_NORMAL) < 2.0
    assert descriptor.grasp_position_mm[2] == pytest.approx(
        BOX_HEIGHT_M * 1000.0, abs=5.0
    )
    assert abs(selection.top_surface_height_m - BOX_HEIGHT_M) < 0.005
    assert 0.0 <= descriptor.grasp_score <= 1.0
    assert descriptor.contact_coverage >= 0.9
    assert descriptor.surface_flatness > 0.5
    assert descriptor.edge_distance_mm > 0.0
    assert 0.0 <= descriptor.depth_confidence <= 1.0

    ramp_depth, ramp_mask, _ = _ramp_scene()
    cloud = pca_grasp.extract_object_point_cloud(
        2, ramp_depth, ramp_mask, context.camera, context.plane, context.frame
    )
    assert cloud.point_count > 50
    belt_points = cloud.points_belt
    window = (np.abs(belt_points[:, 0] - 0.95) <= 0.020) & (
        np.abs(belt_points[:, 1] - 0.25) <= 0.020
    )
    assert int(np.count_nonzero(window)) > 30
    surface = pca_grasp.fit_local_surface(cloud.points_camera[window])
    fitted_belt_normal = context.frame.as_matrix() @ np.asarray(surface.normal)
    slope = math.tan(math.radians(20.0))
    expected = np.array([-slope, 0.0, 1.0])
    assert _angle_deg(fitted_belt_normal, expected) < 2.0
    assert surface.flatness > 0.5
    assert surface.normal_variance_deg < 12.0
    assert surface.point_count == int(np.count_nonzero(window))


def test_d22_stage3_strips_belt_points_and_respects_window() -> None:
    context = _context()
    config = pca_grasp.SuctionGraspConfig()
    depth, mask, _ = _box_scene(mask_padding_m=0.02)
    cloud = pca_grasp.extract_object_point_cloud(
        1, depth, mask, context.camera, context.plane, context.frame, config
    )
    assert cloud.footprint_pixel_count == int(np.count_nonzero(mask))
    assert 0 < cloud.point_count < cloud.footprint_pixel_count
    assert np.all(cloud.heights_m > config.min_height_m)
    assert abs(float(np.median(cloud.heights_m)) - BOX_HEIGHT_M) < 0.005
    assert 0.0 < cloud.valid_depth_ratio <= 1.0

    rows, columns = np.nonzero(mask)
    depths = depth[mask]
    valid = depths > 0.0
    points = context.camera.back_project_batch(
        columns[valid].astype(np.float64),
        rows[valid].astype(np.float64),
        depths[valid],
    )
    all_heights = context.plane.height_of_points(points)
    belt_like = int(np.count_nonzero(all_heights <= config.min_height_m))
    kept = int(np.count_nonzero(all_heights > config.min_height_m))
    assert belt_like > 0
    assert abs(kept - cloud.point_count) <= 0.05 * kept + 5

    assert config.neighborhood_diameter_m >= config.pad_diameter_m
    assert config.neighborhood_radius_m >= config.pad_diameter_m / 2.0
    assert config.edge_margin_mm == pytest.approx(
        max(config.edge_margin_factor * config.pad_diameter_m, 0.001 * config.min_edge_margin_mm)
        * 1000.0
    )
    with pytest.raises(ValueError):
        pca_grasp.SuctionGraspConfig(neighborhood_radius_m=0.005)
    with pytest.raises(ValueError):
        pca_grasp.SuctionGraspConfig(height_percentile=80.0)
    with pytest.raises(ValueError):
        pca_grasp.SuctionGraspConfig(weights=(0.5, 0.5))
    with pytest.raises(ValueError):
        pca_grasp.extract_object_point_cloud(
            1, depth[:, :-1], mask, context.camera, context.plane, context.frame
        )
    with pytest.raises(ValueError):
        pca_grasp.ObbFootprint(((0.0, 0.0), (1.0, 0.0), (0.0, 0.0), (1.0, 0.0)))


# ---------------------------------------------------------------------------
# US3: nine-point rejection filter and stage 8 fallback
# ---------------------------------------------------------------------------


def _winner(selection: pca_grasp.GraspSelection) -> pca_grasp.GraspCandidate:
    accepted = [candidate for candidate in selection.candidates if candidate.accepted]
    assert accepted, "a selected object must carry an accepted candidate"
    return max(accepted, key=lambda candidate: candidate.score)


def _near_centre(
    selection: pca_grasp.GraspSelection, centre: tuple[float, float], tolerance: float = 4.0
) -> list[pca_grasp.GraspCandidate]:
    return [
        candidate
        for candidate in selection.candidates
        if math.hypot(candidate.pixel[0] - centre[0], candidate.pixel[1] - centre[1])
        <= tolerance
    ]


def test_d22_rejection_filter_selects_offcentre_or_rejects() -> None:
    context = _context()
    engine = pca_grasp.SuctionGraspEngine(
        context.camera, context.homography, context.plane
    )

    # (a) OBB centre lands on a depth hole: move to an off-centre flat candidate.
    depth, mask, obb = _hole_box_scene()
    hole = engine.select_grasp(1, depth, mask, obb=obb, ttg_ms=420.0)
    assert hole.status is pca_grasp.SelectionStatus.SELECTED
    chosen = _winner(hole)
    centre = obb.center_px
    assert chosen.source is pca_grasp.CandidateSource.INTERIOR_MASK
    assert math.hypot(
        chosen.pixel[0] - centre[0], chosen.pixel[1] - centre[1]
    ) > 4.0
    assert all(
        candidate.contact_coverage >= 0.55
        for candidate in hole.candidates
        if candidate.accepted
    )
    for candidate in _near_centre(hole, centre):
        assert not candidate.accepted

    # (b) OBB centre lands on a seam with a 6 mm step.
    depth, mask, obb = _step_box_scene()
    seam = engine.select_grasp(2, depth, mask, obb=obb, ttg_ms=420.0)
    assert all(
        candidate.height_spread_mm <= 4.0
        for candidate in seam.candidates
        if candidate.accepted
    )
    assert any(
        pca_grasp.RejectionReason.DISCONTINUITY in candidate.rejection_reasons
        for candidate in seam.candidates
    )
    if seam.status is pca_grasp.SelectionStatus.SELECTED:
        assert _winner(seam).source is pca_grasp.CandidateSource.INTERIOR_MASK

    # (c) OBB centre lands on a steep crease.
    depth, mask, obb = _crease_box_scene()
    crease = engine.select_grasp(3, depth, mask, obb=obb, ttg_ms=420.0)
    assert all(
        candidate.normal_variance_deg <= 12.0 and candidate.height_spread_mm <= 4.0
        for candidate in crease.candidates
        if candidate.accepted
    )
    assert any(
        pca_grasp.RejectionReason.HIGH_NORMAL_VARIANCE
        in candidate.rejection_reasons
        or pca_grasp.RejectionReason.DISCONTINUITY in candidate.rejection_reasons
        for candidate in crease.candidates
    )
    if crease.status is pca_grasp.SelectionStatus.SELECTED:
        assert _winner(crease).source is pca_grasp.CandidateSource.INTERIOR_MASK
    else:
        assert crease.rejection_code == pca_grasp.NO_VALID_GRASP_CANDIDATE

    # (d) Narrow strip: the pad edge margin cannot be met anywhere.
    depth, mask, obb = _strip_scene()
    strip = engine.select_grasp(4, depth, mask, obb=obb, ttg_ms=80.0)
    assert strip.status is pca_grasp.SelectionStatus.REJECTED
    assert strip.descriptor is None
    assert strip.rejection_code == pca_grasp.NO_VALID_GRASP_CANDIDATE
    assert strip.fallback_action is pca_grasp.FallbackAction.ROUTE_TO_RESIDUE_BYPASS
    assert strip.candidates
    assert all(not candidate.accepted for candidate in strip.candidates)
    assert any(
        pca_grasp.RejectionReason.EDGE_MARGIN in candidate.rejection_reasons
        for candidate in strip.candidates
    )
    assert strip.to_dict()["descriptor"] is None


def test_d22_fallback_actions_and_empty_frame_are_structured() -> None:
    config = pca_grasp.SuctionGraspConfig()
    action, reason = pca_grasp.recommend_fallback_action(
        valid_point_count=0,
        valid_depth_ratio=0.0,
        depth_confidence=0.0,
        reprojection_accepted=True,
        ttg_ms=420.0,
        config=config,
    )
    assert action is pca_grasp.FallbackAction.RE_EVALUATE_NEXT_FRAME
    assert reason

    action, _ = pca_grasp.recommend_fallback_action(
        valid_point_count=800,
        valid_depth_ratio=0.95,
        depth_confidence=0.9,
        reprojection_accepted=True,
        ttg_ms=420.0,
    )
    assert action is pca_grasp.FallbackAction.ADJUST_TIMING

    action, _ = pca_grasp.recommend_fallback_action(
        valid_point_count=800,
        valid_depth_ratio=0.95,
        depth_confidence=0.9,
        reprojection_accepted=True,
        ttg_ms=None,
    )
    assert action is pca_grasp.FallbackAction.ADJUST_TIMING

    action, _ = pca_grasp.recommend_fallback_action(
        valid_point_count=800,
        valid_depth_ratio=0.95,
        depth_confidence=0.9,
        reprojection_accepted=True,
        ttg_ms=40.0,
    )
    assert action is pca_grasp.FallbackAction.ROUTE_TO_RESIDUE_BYPASS

    action, _ = pca_grasp.recommend_fallback_action(
        valid_point_count=800,
        valid_depth_ratio=0.95,
        depth_confidence=0.9,
        reprojection_accepted=False,
        ttg_ms=420.0,
    )
    assert action is pca_grasp.FallbackAction.RE_EVALUATE_NEXT_FRAME

    with pytest.raises(ValueError):
        pca_grasp.recommend_fallback_action(
            valid_point_count=-1,
            valid_depth_ratio=0.9,
            depth_confidence=0.9,
            reprojection_accepted=True,
            ttg_ms=420.0,
        )

    context = _context()
    engine = pca_grasp.SuctionGraspEngine(
        context.camera, context.homography, context.plane
    )
    depth, mask, obb = _box_scene()

    empty_depth = np.zeros_like(depth)
    empty = engine.select_grasp(9, empty_depth, mask, obb=obb, ttg_ms=420.0)
    assert empty.status is pca_grasp.SelectionStatus.REJECTED
    assert empty.descriptor is None
    assert empty.rejection_code == pca_grasp.NO_VALID_GRASP_CANDIDATE
    assert empty.fallback_action is pca_grasp.FallbackAction.RE_EVALUATE_NEXT_FRAME
    assert empty.candidates == ()
    assert empty.valid_depth_ratio == 0.0
    assert empty.depth_confidence == 0.0

    empty_mask = np.zeros_like(mask)
    no_footprint = engine.select_grasp(10, depth, empty_mask, ttg_ms=420.0)
    assert no_footprint.status is pca_grasp.SelectionStatus.REJECTED
    assert no_footprint.rejection_code == pca_grasp.NO_VALID_GRASP_CANDIDATE
    assert no_footprint.fallback_action is pca_grasp.FallbackAction.ROUTE_TO_RESIDUE_BYPASS

    blocked = engine.select_grasp(
        11, depth, mask, obb=obb, neighbor_masks=(mask,), ttg_ms=420.0
    )
    assert blocked.status is pca_grasp.SelectionStatus.REJECTED
    assert blocked.rejection_code == pca_grasp.NO_VALID_GRASP_CANDIDATE
    assert blocked.candidates
    assert all(
        pca_grasp.RejectionReason.APPROACH_CORRIDOR_BLOCKED
        in candidate.rejection_reasons
        for candidate in blocked.candidates
    )

    with pytest.raises(ValueError):
        engine.select_grasp(12, depth, None, ttg_ms=420.0)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        engine.select_grasp(-1, depth, mask)
    with pytest.raises(ValueError):
        engine.select_grasp(13, depth, mask, neighbor_masks=(np.zeros((2, 2), bool),))


# ---------------------------------------------------------------------------
# US4: schema v3.1 compatibility and latency budget
# ---------------------------------------------------------------------------


def test_d22_descriptor_matches_v31_schema_and_latency_budget() -> None:
    context = _context()
    depth, mask, obb = _box_scene()
    engine = pca_grasp.SuctionGraspEngine(
        context.camera, context.homography, context.plane
    )
    selection = engine.select_grasp(1, depth, mask, obb=obb, ttg_ms=420.0)
    assert selection.status is pca_grasp.SelectionStatus.SELECTED
    descriptor = selection.descriptor
    assert descriptor is not None

    fields = descriptor.to_pick_fields()
    assert fields["schema_version"] == "3.1"
    position = fields["grasp_position_mm"]
    normal = fields["grasp_normal"]
    assert isinstance(position, dict) and set(position) == {"x", "y", "z"}
    assert isinstance(normal, dict) and set(normal) == {"nx", "ny", "nz"}
    for value in list(position.values()) + list(normal.values()):
        assert math.isfinite(_as_float(value))
    for name in (
        "grasp_score",
        "contact_coverage",
        "surface_flatness",
        "depth_confidence",
    ):
        value = _as_float(fields[name])
        assert 0.0 <= value <= 1.0
    assert _as_float(fields["edge_distance_mm"]) >= 0.0
    normal_values = np.asarray(list(normal.values()), dtype=np.float64)
    assert abs(float(np.linalg.norm(normal_values)) - 1.0) < 1e-6

    command = PickAndPlaceCommand(
        command_id="d22-0001",
        track_id=1,
        target_bin=1,
        operational_stream="rigid_plastics",
        grasp_position_mm=Point3(**position),  # type: ignore[arg-type]
        grasp_normal=GraspNormal(**normal),  # type: ignore[arg-type]
        obb_theta_rad=0.0,
        grasp_score=_as_float(fields["grasp_score"]),
        contact_coverage=_as_float(fields["contact_coverage"]),
        surface_flatness=_as_float(fields["surface_flatness"]),
        edge_distance_mm=_as_float(fields["edge_distance_mm"]),
        depth_confidence=_as_float(fields["depth_confidence"]),
        trigger_timestamp_ms=0,
        ttg_ms=420.0,
        confidence=0.93,
    )
    command.validate()
    payload = command.to_payload()
    assert payload["schema_version"] == "3.1"
    assert payload["action"] == "PICK_AND_PLACE"

    corners = obb.as_array()
    normalised = tuple(
        float(value)
        for value in (corners / np.array([CAMERA.width, CAMERA.height])).reshape(-1)
    )
    rebuilt = pca_grasp.ObbFootprint.from_normalized_corners(
        normalised, CAMERA.width, CAMERA.height
    )
    assert rebuilt.center_px == pytest.approx(obb.center_px, abs=1e-6)
    assert rebuilt.to_dict()["area_px"] == pytest.approx(obb.area_px, rel=1e-6)

    for _ in range(2):
        engine.select_grasp(1, depth, mask, obb=obb, ttg_ms=420.0)
    runs = 25
    samples: list[float] = []
    repeated = selection
    for _ in range(runs):
        start = time.perf_counter()
        repeated = engine.select_grasp(1, depth, mask, obb=obb, ttg_ms=420.0)
        samples.append((time.perf_counter() - start) * 1000.0)
    samples.sort()
    best_ms = samples[0]
    # Host calibration: this laptop's small-array NumPy cost varies by 2-3x with
    # background load (VS Code, Defender, PyBullet GUI), so the wall-clock budget
    # is scaled by a measured micro-benchmark. A fixed 200 x 3x3 eigh loop takes
    # ~0.6 ms on an idle machine; the allowance grows only if the host is slower.
    micro_samples: list[float] = []
    for _ in range(3):
        micro_start = time.perf_counter()
        for _ in range(200):
            np.linalg.eigh(NP_EYE)
        micro_samples.append((time.perf_counter() - micro_start) * 1000.0)
    micro_ms = min(micro_samples)
    host_factor = max(1.0, micro_ms / MICRO_REFERENCE_MS)
    allowance_ms = 5.0 * host_factor
    assert repeated.status is pca_grasp.SelectionStatus.SELECTED
    assert repeated.descriptor is not None
    assert repeated.descriptor.grasp_position_mm == pytest.approx(
        descriptor.grasp_position_mm
    )
    assert best_ms < allowance_ms, (
        f"per-object grasp selection took {best_ms:.3f} ms "
        f"(allowance {allowance_ms:.3f} ms, host factor {host_factor:.2f})"
    )


# @@APPEND@@
