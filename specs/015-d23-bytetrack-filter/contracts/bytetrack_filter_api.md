# API Contract: Task D23 - ByteTrack Multi-Object State Filter & Metric Conveyor Tracking

**Module**: `simulation/bytetrack_filter.py` | **Feature**: `015-d23-bytetrack-filter`

## Public names

```python
DEFAULT_TAU_HIGH: float = 0.50
DEFAULT_TAU_LOW: float = 0.15
DEFAULT_MAX_TIME_LOST: int = 30
NOMINAL_BELT_SPEED_MPS: float = 0.25
DISCHARGE_BOUNDARY_M: float = 0.90
STAGE1_GATING_M: float = 0.35
STAGE2_GATING_M: float = 0.25

@dataclass(frozen=True)
class TrackedObjectState:
    track_id: int
    class_id: int
    operational_stream: int
    confidence: float
    position_mm: dict[str, float]        # {"x": mm, "y": mm, "z": mm}
    velocity_mps: dict[str, float]       # {"vx": m/s, "vy": m/s}
    obb_theta_rad: float
    track_age_frames: int
    hits: int
    time_since_update_frames: int
    state: str                           # "NEW" | "TRACKED" | "LOST"
    grasp_descriptor: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]: ...

class ByteTrackConveyorTracker:
    def __init__(
        self,
        homography_calibration: PlanarHomographyCalibration,
        tau_high: float = DEFAULT_TAU_HIGH,
        tau_low: float = DEFAULT_TAU_LOW,
        max_time_lost: int = DEFAULT_MAX_TIME_LOST,
        nominal_belt_speed_mps: float = NOMINAL_BELT_SPEED_MPS,
        discharge_boundary_m: float = DISCHARGE_BOUNDARY_M,
    ) -> None: ...

    def update(
        self,
        detections: Sequence[dict[str, Any]],
        timestamp_ms: float,
    ) -> list[TrackedObjectState]: ...

    @property
    def track_count(self) -> int: ...
```

## Detection input contract

Each detection is a mapping. Supported location shapes (first match wins):

1. `"corners"`: four `[u, v]` pixel corners (OBB polygon order).
2. `"box"`: `[u_min, v_min, u_max, v_max]` axis-aligned box.
3. `"u"`/`"v"` or `"cx"`/`"cy"`: a single pixel centre.

Recognised metadata keys: `confidence` (required in practice; absent means `0.0` and the detection is dropped), `class_id`, `stream_id` or `operational_stream`, `obb_theta_rad` or `theta`, `z_m` or `z`, `grasp_descriptor`.

## `update` semantics

- Advances every live track by the timestamp delta (fallback `1/30 s` when the delta is not positive), buckets the detections by confidence, projects them to `(X_B, Y_B)`, runs stage 1 then stage 2, mints ids for unmatched high-confidence detections, marks unmatched tracks `LOST`, retires `REMOVED` tracks (`time_since_update_frames > max_time_lost` or `X_B > 0.90 m`) and returns the surviving tracks in creation order.
- Returns `[]` when no track survives.
- Never mutates the caller's detection dicts and never mutates the calibration.

## Error contract

| Condition | Result |
|---|---|
| `homography_calibration` is not a `PlanarHomographyCalibration` | `ValueError` |
| `not (0 <= tau_low < tau_high <= 1)` | `ValueError` |
| `max_time_lost < 0` | `ValueError` |
| `nominal_belt_speed_mps < 0` | `ValueError` |
| `discharge_boundary_m <= 0` | `ValueError` |
| Empty `detections` list | valid, ages existing tracks |
| Detection below `tau_low` | silently ignored |
| Detection beyond `X_B > 0.90 m` | accepted, then retired on the same frame |

## Guarantees

- `track_id` is a positive, monotonically minted integer that never changes for a live track.
- `to_dict()` output is JSON-serializable (`int`, `float`, `str`, `dict`, `None` only) and uses millimetres for positions and `m/s` for velocities.
- A warmed frame with 10 live tracks completes in `< 2.0 ms` (verified in `tests/test_d23_bytetrack_filter.py::test_d23_association_and_update_latency_under_2ms`).
- The module does not import PyBullet, does not create a database and does not modify D01-D22 modules.
