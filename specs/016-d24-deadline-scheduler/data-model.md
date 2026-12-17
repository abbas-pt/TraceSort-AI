# Data Model: Task D24 - Deadline Schedule Records

**Feature**: `016-d24-deadline-scheduler` | **Date**: 2026-12-17

All records are frozen dataclasses with `__post_init__` validation and a `to_dict()` returning only JSON-native types (`str`, `int`, `float`, `bool`, `list`, `dict`, `None`).

## Constants

| Constant | Value | Source |
|---|---|---|
| `D24_SCHEMA_VERSION` | `"3.1"` | Roadmap command contract |
| `NOMINAL_BELT_SPEED_MPS` | `0.25` | D18 `NOMINAL_BELT_SPEED_MPS` |
| `MIN_BELT_SPEED_MPS` / `MAX_BELT_SPEED_MPS` | `0.1` / `0.5` | D18 |
| `BELT_DISCHARGE_X_M` | `0.90` | D18 `BELT_DISCHARGE_X_M` |
| `OPERATIONAL_REACH_RADIUS_M` | `0.85` | D17 |
| `BELT_WIDTH_M` | `0.5` | D17 |
| `DEFAULT_EXECUTION_TIME_MIN_MS` | `250.0` | D24 initial default (`T_exec_min`) |
| `DEFAULT_SAFETY_MARGIN_MS` | `100.0` | D24 initial default (`T_margin`) |
| `DEFAULT_URGENCY_HORIZON_MS` | `2000.0` | D24 initial default |
| `DEFAULT_DEADLINE_WEIGHT` | `0.70` | D24 initial default |
| `DEFAULT_GRASP_WEIGHT` | `0.20` | D24 initial default |
| `DEFAULT_DEPTH_WEIGHT` | `0.10` | D24 initial default |
| `DEFAULT_VELOCITY_EPSILON_MPS` | `1e-3` | Stall/reversal floor |

## Enumerations

`ScheduleRejectionReason(str, Enum)`:

| Value | Meaning |
|---|---|
| `BYPASS_RESIDUE` | Stream 0 residue, routed away from the picking queue |
| `DEADLINE_MISSED` | `slack_ms < 0` |
| `BEYOND_DISCHARGE` | `X_B > X_exit` |
| `OUT_OF_WORKSPACE` | `Y_B` outside the belt width or laterally beyond `R` |
| `NO_VALID_GRASP` | No usable D22 3D grasp descriptor |

## DeadlineSchedulerConfig

| Field | Type | Validation | Default |
|---|---|---|---|
| `nominal_belt_speed_mps` | float | finite, `> 0`, inside `[0.1, 0.5]` | `0.25` |
| `velocity_epsilon_mps` | float | finite, `> 0` | `1e-3` |
| `min_effective_velocity_mps` | float | finite, `> 0`, `<= max` | `0.1` |
| `max_effective_velocity_mps` | float | finite, `>= min`, `<= 0.5` | `0.5` |
| `execution_time_min_ms` | float | finite, `>= 0` | `250.0` |
| `safety_margin_ms` | float | finite, `>= 0` | `100.0` |
| `urgency_horizon_ms` | float | finite, `> 0` | `2000.0` |
| `deadline_weight` | float | finite, `>= 0` | `0.70` |
| `grasp_weight` | float | finite, `>= 0` | `0.20` |
| `depth_weight` | float | finite, `>= 0` | `0.10` |
| `belt_half_width_m` | float | finite, `> 0` | `0.25` |
| `discharge_x_m` | float | finite, `> 0` | `0.90` |
| `reach_radius_m` | float | finite, `> 0` | `0.85` |
| `base_position_m` | tuple[float, float, float] | 3 finite floats | `(0.48, -0.37, 0.10)` |

Extra rules: `deadline_weight + grasp_weight + depth_weight > 0`; `min_effective_velocity_mps <= nominal <= max_effective_velocity_mps`.

## Exact formulas

Given a `TrackedObjectState`:

```text
X_B = position_mm.x / 1000
Y_B = position_mm.y / 1000
Z   = position_mm.z / 1000
v_x = velocity_mps.vx

dy = Y_B - base_y
radial = hypot(X_B - base_x, dy)
lateral_reachable = (|Y_B| <= belt_half_width) and (|dy| <= reach_radius)

if |dy| <= reach_radius:
    x_high = base_x + sqrt(reach_radius^2 - dy^2)
else:
    x_high = -inf
X_exit = min(x_high, discharge_x_m)

dX_rem = X_exit - X_B

v_eff_raw = v_x if v_x > velocity_epsilon else nominal_belt_speed
v_eff = clamp(v_eff_raw, min_effective_velocity, max_effective_velocity)

ttg_ms   = 1000 * max(dX_rem, 0) / v_eff
slack_ms = ttg_ms - execution_time_min_ms - safety_margin_ms
time_to_grasp_ms = ttg_ms
```

Deadline-from-D18-window conversion (`InterceptionWindow`):

```text
ttg_ms   = 1000 * max(window.end_time_s, 0)                          # absolute elapsed exit time
slack_ms = ttg_ms - execution_time_min_ms - safety_margin_ms
command_deadline_ms = 1000 * window.command_deadline_s              # diagnostic only
```

The scheduler reports `ttg_ms = 1000 * max(window.end_time_s, 0)` because window times are elapsed seconds from the capture state, so the exit occurs at that elapsed time.

## Composite urgency

```text
deadline_urgency = clamp01(1 - slack_ms / urgency_horizon_ms)
weight_sum       = deadline_weight + grasp_weight + depth_weight
urgency_score    = clamp01((deadline_weight * deadline_urgency
                          + grasp_weight * grasp_score
                          + depth_weight * depth_confidence) / weight_sum)
sort_key         = (-urgency_score, ttg_ms, track_id)
```

## Descriptor extraction

From `TrackedObjectState.grasp_descriptor` (a mapping or an object with `to_pick_fields()`):

- `grasp_score` (required, finite, clamped/validated into `[0, 1]`)
- `depth_confidence` (default `1.0`, validated into `[0, 1]`)
- `grasp_position_mm` (optional mapping `{x, y, z}`; default = the tracked `position_mm`)
- `grasp_normal` (optional mapping `{nx, ny, nz}`; default = `(0, 0, 1)`)
- A missing descriptor or a descriptor without a finite `grasp_score` is `NO_VALID_GRASP`.

## InterceptionDeadline

| Field | Type | Notes |
|---|---|---|
| `track_id` | int | D23 identity |
| `x_b_m`, `y_b_m`, `z_m` | float | Metric belt position |
| `measured_velocity_x_mps` | float | Kalman `v_x` |
| `effective_velocity_mps` | float | Safeguarded/clamped velocity |
| `x_exit_m` | float | Downstream reachability exit |
| `delta_x_rem_m` | float | `X_exit - X_B` (may be negative) |
| `ttg_ms` | float | `>= 0`, raw time to exit |
| `slack_ms` | float | May be negative |
| `time_to_grasp_ms` | property | Alias of `ttg_ms` |
| `radial_distance_m` | float | D17 radial distance |
| `lateral_reachable` | bool | `Y_B`/radial gate |

## ScheduledCandidate

| Field | Type | Notes |
|---|---|---|
| `rank` | int | `1..N` after sorting |
| `track_id` | int | identity |
| `operational_stream` | int | `1..4` |
| `ttg_ms`, `slack_ms` | float | deadline fields |
| `urgency_score` | float | bounded `[0, 1]` |
| `grasp_position_mm` | dict `{x,y,z}` | finite millimetres |
| `grasp_normal` | dict `{nx,ny,nz}` | unit normal |
| `grasp_score`, `depth_confidence` | float | `[0, 1]` |
| `class_id`, `confidence` | int/float | diagnostics |
| `x_b_m`, `y_b_m`, `z_m`, `x_exit_m`, `delta_x_rem_m` | float | diagnostics |
| `measured_velocity_x_mps`, `effective_velocity_mps` | float | diagnostics |

## RejectedTrack

| Field | Type | Notes |
|---|---|---|
| `track_id` | int | identity |
| `operational_stream` | int | stream id |
| `reason` | `ScheduleRejectionReason` | structured code |
| `ttg_ms`, `slack_ms` | float or null | `null` only when the descriptor gate fails before scoring |
| `x_b_m`, `y_b_m`, `x_exit_m` | float | diagnostics |
| `detail` | str | human-readable explanation |

## DeadlineScheduleFrame

| Field | Type | Notes |
|---|---|---|
| `frame_id` | str | non-empty frame identifier |
| `timestamp_s` | float | finite, `>= 0` |
| `ordered_queue` | tuple[ScheduledCandidate, ...] | ranked feasible picks |
| `rejected_tracks` | tuple[RejectedTrack, ...] | every non-queued track |
| `schema_version` | str | fixed `"3.1"` |
| `bypassed_tracks` | property | residue subset of `rejected_tracks` |
| `queue_length` | property | `len(ordered_queue)` |

`to_dict()` emits `schema_version`, `frame_id`, `timestamp_s`, `ordered_queue` (list of candidate dicts), `rejected_tracks` (list), `bypassed_tracks` (list), `queue_length`, `rejected_count`, `bypassed_count`. `to_json(indent=None)` returns `json.dumps(self.to_dict(), indent=indent, sort_keys=False)`.

## Determinism guarantees

- Tracks are processed in input order for deadline computation.
- Candidates are sorted with the total-order key `(-urgency_score, ttg_ms, track_id)`, which is unique for distinct `track_id` values.
- Rejected tracks preserve input order and are never re-sorted.
- Duplicate `track_id` values raise `ValueError`.

