# Public API Contract: `simulation.deadline_scheduler` (Task D24)

**Version**: D24 / schema v3.1 | **Date**: 2026-12-17

## Module exports

```python
D24_SCHEMA_VERSION: Final[str] = "3.1"
DEFAULT_EXECUTION_TIME_MIN_MS: Final[float] = 250.0
DEFAULT_SAFETY_MARGIN_MS: Final[float] = 100.0
DEFAULT_URGENCY_HORIZON_MS: Final[float] = 2000.0
DEFAULT_DEADLINE_WEIGHT: Final[float] = 0.70
DEFAULT_GRASP_WEIGHT: Final[float] = 0.20
DEFAULT_DEPTH_WEIGHT: Final[float] = 0.10
DEFAULT_VELOCITY_EPSILON_MPS: Final[float] = 1e-3

class ScheduleRejectionReason(str, Enum): ...
@dataclass(frozen=True) class DeadlineSchedulerConfig: ...
@dataclass(frozen=True) class InterceptionDeadline: ...
@dataclass(frozen=True) class ScheduledCandidate: ...
@dataclass(frozen=True) class RejectedTrack: ...
@dataclass(frozen=True) class DeadlineScheduleFrame: ...
class DeadlineScheduler: ...

def schedule_deadlines(
    tracked_objects: Sequence[TrackedObjectState],
    *,
    frame_id: str,
    timestamp_s: float,
    config: DeadlineSchedulerConfig | None = None,
) -> DeadlineScheduleFrame: ...
```

## `DeadlineScheduler`

```python
DeadlineScheduler(config: DeadlineSchedulerConfig | None = None)
```

| Method | Returns | Description |
|---|---|---|
| `compute_deadline(state)` | `InterceptionDeadline` | Analytic `dX_rem`, `ttg_ms`, `slack_ms` for one D23 state |
| `score_candidate(deadline, grasp_score, depth_confidence)` | `float` | Bounded composite urgency in `[0, 1]` |
| `deadline_from_window(window, *, track_id=0)` | `InterceptionDeadline` | D18 `InterceptionWindow` -> deadline conversion |
| `schedule_frame(frame_id, timestamp_s, tracked_objects)` | `DeadlineScheduleFrame` | Full gating + ranking + payload |
| `update(...)` | `DeadlineScheduleFrame` | Alias of `schedule_frame` |

## `DeadlineScheduleFrame`

| Member | Type | Contract |
|---|---|---|
| `frame_id` | `str` | non-empty |
| `timestamp_s` | `float` | finite, `>= 0` |
| `ordered_queue` | `tuple[ScheduledCandidate, ...]` | ranked feasible streams 1-4 |
| `rejected_tracks` | `tuple[RejectedTrack, ...]` | every non-queued track |
| `schema_version` | `str` | `"3.1"` |
| `to_dict()` | `dict[str, object]` | JSON-native payload |
| `to_json(indent=None)` | `str` | `json.dumps(to_dict())` |

Queued candidate keys: `rank`, `track_id`, `class_id`, `operational_stream`, `confidence`, `ttg_ms`, `time_to_grasp_ms`, `slack_ms`, `urgency_score`, `grasp_position_mm {x,y,z}`, `grasp_normal {nx,ny,nz}`, `grasp_score`, `depth_confidence`, `x_b_m`, `y_b_m`, `z_m`, `x_exit_m`, `delta_x_rem_m`, `measured_velocity_x_mps`, `effective_velocity_mps`.

Rejected track keys: `track_id`, `operational_stream`, `reason`, `ttg_ms`, `slack_ms`, `x_b_m`, `y_b_m`, `x_exit_m`, `detail`.

## Error contract

| Condition | Exception |
|---|---|
| `tracked_objects` is not an iterable of `TrackedObjectState` | `ValueError` |
| Duplicate `track_id` in one frame | `ValueError` |
| `frame_id` empty/not a string | `ValueError` |
| `timestamp_s` non-finite or negative | `ValueError` |
| Any configuration field outside its documented bounds | `ValueError` |
| `window` is not an `InterceptionWindow` | `ValueError` |

A valid track that is not pickable is **never** an exception: it appears in `rejected_tracks` with a structured reason code.

## Determinism

`schedule_frame` is a pure function of `(frame_id, timestamp_s, tracked_objects, config)`. The queue sort key is `(-urgency_score, ttg_ms, track_id)`; `to_json()` is byte-identical across repeated calls with identical inputs.
