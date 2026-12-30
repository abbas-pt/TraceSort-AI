# Public API Contract: `simulation/pca_grasp.py` (D22)

**Feature**: `014-d22-reprojection-pca-grasp` | **Schema**: v3.1 grasp fields | **Date**: 2026-12-16

The module imports `simulation.rgbd_calibration` (D21), `simulation.contracts` (v3.1) and `simulation.sim_gripper` dependencies read-only. It never imports PyBullet, never writes a database and never mutates a D01-D21 module.

## Constants

```python
D22_SCHEMA_VERSION = "3.1"
NO_VALID_GRASP_CANDIDATE = "NO_VALID_GRASP_CANDIDATE"
BELT_FRAME_ID = "belt_plane_frame"
REPROJECTION_MEAN_LIMIT_MM = 1.0
REPROJECTION_MAX_LIMIT_MM = 2.0
DEFAULT_PAD_DIAMETER_M = 0.020
DEFAULT_WEIGHTS = (0.30, 0.25, 0.15, 0.15, 0.10, 0.05)
```

## Enumerations

```python
class CandidateSource(str, Enum):
    OBB_CENTER = "OBB_CENTER"
    INTERIOR_MASK = "INTERIOR_MASK"

class SelectionStatus(str, Enum):
    SELECTED = "SELECTED"
    REJECTED = "REJECTED"

class FallbackAction(str, Enum):
    RE_EVALUATE_NEXT_FRAME = "RE_EVALUATE_NEXT_FRAME"
    ADJUST_TIMING = "ADJUST_TIMING"
    ROUTE_TO_RESIDUE_BYPASS = "ROUTE_TO_RESIDUE_BYPASS"

class RejectionReason(str, Enum):
    INSUFFICIENT_POINTS = "INSUFFICIENT_POINTS"
    LOW_PAD_COVERAGE = "LOW_PAD_COVERAGE"
    HIGH_NORMAL_VARIANCE = "HIGH_NORMAL_VARIANCE"
    EDGE_MARGIN = "EDGE_MARGIN"
    DISCONTINUITY = "DISCONTINUITY"
    LOW_DEPTH_RELIABILITY = "LOW_DEPTH_RELIABILITY"
    APPROACH_CORRIDOR_BLOCKED = "APPROACH_CORRIDOR_BLOCKED"
    TILT_LIMIT = "TILT_LIMIT"
    INSUFFICIENT_CONTACT_AREA = "INSUFFICIENT_CONTACT_AREA"
    DEGENERATE_LOCAL_SURFACE = "DEGENERATE_LOCAL_SURFACE"
```

## Data classes

- `SuctionGraspConfig(...)` - see `data-model.md`; every field validated in `__post_init__`.
- `ObbFootprint(corners_px)` - four `(u, v)` corners in pixel order; `center_px` property; `from_normalized_corners(corners, width, height)`; `from_mask(mask)`; raises `ValueError` for fewer than four corners, non-finite values or zero area.

## Functions

```python
def build_belt_frame(
    camera: CameraIntrinsics,
    homography: PlanarHomographyCalibration,
    plane: ConveyorPlane,
    belt_length_m: float = 1.8,
    belt_width_m: float = 0.5,
) -> BeltFrame: ...

def verify_reprojection_grid(
    homography: PlanarHomographyCalibration,
    plane: ConveyorPlane,
    camera: CameraIntrinsics,
    grid_size: int = 3,
    belt_length_m: float = 1.8,
    belt_width_m: float = 0.5,
    frame: BeltFrame | None = None,
) -> ReprojectionGridReport: ...

def fit_local_surface(
    points: np.ndarray,
    camera_origin: Sequence[float] = (0.0, 0.0, 0.0),
) -> SurfaceModel: ...

def extract_object_point_cloud(
    object_id: int,
    depth: np.ndarray,
    mask: np.ndarray,
    camera: CameraIntrinsics,
    plane: ConveyorPlane,
    frame: BeltFrame,
    config: SuctionGraspConfig | None = None,
) -> ObjectPointCloud: ...

def recommend_fallback_action(
    *,
    valid_point_count: int,
    valid_depth_ratio: float,
    depth_confidence: float,
    reprojection_accepted: bool,
    ttg_ms: float | None,
    config: SuctionGraspConfig | None = None,
) -> tuple[FallbackAction, str]: ...

class SuctionGraspEngine:
    def __init__(
        self,
        camera: CameraIntrinsics,
        homography: PlanarHomographyCalibration,
        plane: ConveyorPlane,
        config: SuctionGraspConfig | None = None,
        frame: BeltFrame | None = None,
    ) -> None: ...

    def select_grasp(
        self,
        object_id: int,
        depth: np.ndarray,
        mask: np.ndarray,
        obb: ObbFootprint | None = None,
        neighbor_masks: Sequence[np.ndarray] = (),
        ttg_ms: float | None = None,
    ) -> GraspSelection: ...

    def verify_reprojection(self, grid_size: int = 3) -> ReprojectionGridReport: ...

def select_suction_grasp(
    object_id: int,
    depth: np.ndarray,
    mask: np.ndarray,
    camera: CameraIntrinsics,
    homography: PlanarHomographyCalibration,
    plane: ConveyorPlane,
    config: SuctionGraspConfig | None = None,
    obb: ObbFootprint | None = None,
    neighbor_masks: Sequence[np.ndarray] = (),
    ttg_ms: float | None = None,
) -> GraspSelection: ...
```

## Implementation notes (final design)

- `verify_reprojection_grid` requires the D21 `ConveyorPlane` and `CameraIntrinsics`
  because the audit compares the homography against the metric camera/plane
  geometry (a pure matrix inverse round-trip would be algebraically exact and could
  never fail). A distorted homography therefore displaces the grid samples and is
  rejected.
- `select_grasp` executes stages 1-7 on a mask-bounded object ROI
  (`_roi_bounds` / `_roi_camera`, principal point shifted by the crop offset) and
  shares one median-denoised ROI across stage 2, stage 3 and the pad-disk maps.
- Stage 2 percentiles are computed on the belt-stripped surface cloud (the
  roadmap's top-surface elevation) with the D21
  `ratio * exp(-spread / 0.05)` confidence formula.
- `SuctionGraspConfig.candidate_budget` (default `3`) caps how many of the `3 x 3`
  distance-transform-ranked seeds are evaluated, which is what keeps the per-object
  latency inside `5.0 ms` on a CPU-only laptop.
- `SuctionGraspConfig.min_depth_confidence` defaults to `0.30` because the D21
  spread includes the visible side band of an oblique view.

## Behavioural contract



1. `verify_reprojection_grid` returns `accepted=True` only when `mean_error_mm < 1.0` and `max_error_mm <= 2.0`; the reason string names the failing threshold otherwise.
2. `select_grasp` never raises for an unpickable item: it returns `GraspSelection(status=REJECTED, rejection_code=NO_VALID_GRASP_CANDIDATE)` with a `FallbackAction`.
3. `select_grasp` emits a descriptor only from a candidate that passed all nine criteria; the OBB centre is never a fallback.
4. `GraspPoseDescriptor.to_pick_fields()` returns `grasp_position_mm {x, y, z}`, `grasp_normal {nx, ny, nz}`, `grasp_score`, `contact_coverage`, `surface_flatness`, `edge_distance_mm`, `depth_confidence` and `schema_version = "3.1"` with every value finite and score-like values inside `[0, 1]`.
5. Structural errors (non-finite depth, wrong shape, bad config, malformed OBB, `grid_size < 3`) raise `ValueError` with a message naming the argument.
6. Two calls with identical inputs return identical selections: no randomness, no time-dependent branching.

## Errors

| Condition | Behaviour |
|---|---|
| `depth` shape differs from `camera.width x camera.height` | `ValueError` |
| `mask` shape differs from the depth image | `ValueError` |
| `grid_size < 3` | `ValueError` |
| OBB with fewer than four corners / zero area | `ValueError` |
| `SuctionGraspConfig` field out of range | `ValueError` |
| Degenerate local covariance | candidate rejected, `GraspSelection` returned |
| Nothing passes the filter | `GraspSelection` rejected with a fallback action |

- `BeltFrame(origin_m, x_axis, y_axis, z_axis)` - orthonormal metric belt frame with `camera_to_belt` / `belt_to_camera`.
- `ReprojectionGridReport(grid_size, sample_count, errors_mm, mean_error_mm, max_error_mm, accepted, reason)`.
- `ObjectPointCloud(object_id, points_camera, points_belt, pixels, heights_m, valid_pixel_count, footprint_pixel_count, valid_depth_ratio)`.
- `SurfaceModel(point_count, centroid_m, normal, eigenvalues, flatness, normal_variance_deg, residual_rms_m)`.
- `GraspCandidate(...)` - stage 4/5/6 record with metrics, `score`, `accepted`, `rejection_reasons`.
- `GraspPoseDescriptor(...)` - v3.1 payload with `to_pick_fields()` and `to_dict()`.
- `GraspSelection(...)` - per-object outcome with `to_dict()`.
