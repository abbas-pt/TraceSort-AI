# Data Model: Task D23 - ByteTrack Multi-Object State Filter & Metric Conveyor Tracking

**Feature**: `015-d23-bytetrack-filter` | **Phase 1 output**

## Entities

### `TrackedObjectState` (frozen dataclass, JSON-serializable, schema v3.1-ready)

| Field | Type | Unit / Domain | Validation |
|---|---|---|---|
| `track_id` | `int` | `>= 1`, persistent for the life of the item | minted only for an unmatched high-confidence detection |
| `class_id` | `int` | `>= 0` from the detection | passed through |
| `operational_stream` | `int` | `0..4` (`0` = residue) | from `operational_stream` or `stream_id` |
| `confidence` | `float` | `[0, 1]` | from the latest measurement |
| `position_mm` | `dict[str, float]` | `x`, `y`, `z` in millimetres | `x = X_B * 1000`, `y = Y_B * 1000`, `z = Z * 1000` |
| `velocity_mps` | `dict[str, float]` | `vx`, `vy` in `m/s` | Kalman velocity state |
| `obb_theta_rad` | `float` | radians | from the OBB detection |
| `track_age_frames` | `int` | `>= 1` | incremented every frame |
| `hits` | `int` | `>= 1` | incremented on every correction |
| `time_since_update_frames` | `int` | `>= 0` | `0` on the corrected frame |
| `state` | `str` | `NEW`, `TRACKED`, `LOST` | never `REMOVED` (removed tracks are not emitted) |
| `grasp_descriptor` | `dict \| None` | D22 descriptor | optional passthrough |

`to_dict()` returns only `int`, `float`, `str`, `dict` values so `json.dumps` always succeeds.

### `ByteTrackConveyorTracker`

- Configuration: `homography_calibration: PlanarHomographyCalibration`, `tau_high = 0.50`, `tau_low = 0.15`, `max_time_lost = 30`, `nominal_belt_speed_mps = 0.25`, `discharge_boundary_m = 0.90`.
- Validation (`ValueError`): not a `PlanarHomographyCalibration`; `not 0 <= tau_low < tau_high <= 1`; `max_time_lost < 0`; `nominal_belt_speed_mps < 0`; `discharge_boundary_m <= 0`.
- State: `_track_id` counter starting at `1`, live `_Tracklet` list, `_last_timestamp_ms`.

### `_Tracklet` (internal mutable state)

| Field | Meaning |
|---|---|
| `track_id`, `class_id`, `operational_stream`, `confidence` | identity + latest measurement metadata |
| `x_b`, `y_b` | Kalman position on the belt (metres) |
| `v_x`, `v_y` | Kalman velocity (m/s) |
| `var_x`, `var_y` | per-axis covariance `[p00, p01, p11]` |
| `track_age_frames`, `hits`, `time_since_update_frames` | lifecycle counters |
| `state` | `NEW` / `TRACKED` / `LOST` / `REMOVED` |
| `obb_theta_rad`, `z_m`, `grasp_descriptor`, `corners_px` | pose, plane-relative height, descriptor, latest pixel polygon |

## Metric and Kalman formulas

Projection (D21):

```text
[c_x, c_y, 1]^T ~ H @ [u, v, 1]^T   (per corner)
X_B = mean(c_x over 4 corners)      Y_B = mean(c_y over 4 corners)
```

Prediction, per axis (constant velocity, `q_p` position noise, `q_v` velocity noise):

```text
p  <- p + v * dt
p00 <- p00 + dt * (2*p01 + dt*p11) + q_p
p01 <- p01 + dt * p11
p11 <- p11 + q_v
v   <- v + alpha * (v_prior - v)      # alpha = 0.05, v_prior = v_b for X, 0 for Y
```

Correction, per axis with measurement `z` and measurement noise `r`:

```text
S      = p00 + r
k_pos  = p00 / S
k_vel  = p01 / S
innov  = z - p
p     += k_pos * innov
v     += k_vel * innov
p00   <- (1 - k_pos) * p00
p01   <- (1 - k_pos) * p01
p11   <- p11 - k_vel * p01         (p01 = pre-update value)
```

Association cost (stage 1 and stage 2):

```text
cost[i, j] = || [T_i.X_B, T_i.Y_B] - [D_j.X_B, D_j.Y_B] ||_2
stage_1 gate = 0.35 m ; stage_2 gate = 0.25 m
```

Lifecycle:

```text
time_since_update_frames > max_time_lost      -> REMOVED
X_B > discharge_boundary_m (0.90 m)           -> REMOVED
state = NEW (first frame) | TRACKED (measured) | LOST (missed)
```

## Determinism / serialization rules

- Emission order is track creation order, and `track_id` is monotonic, so two runs on identical inputs produce identical record sequences.
- All floats are finite: positions/velocities come from validated homography outputs and bounded Kalman arithmetic; `z` is a direct detection field.
- `to_dict()` is the only serialization path; `TrackedObjectState` itself stays frozen and side-effect free.
