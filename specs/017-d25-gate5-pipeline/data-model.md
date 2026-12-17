# Data Model: Task D25 - Mid-Point Integrated Pipeline Run, `>= 20 FPS` Benchmark & Gate 5 Closure

**Feature**: `017-d25-gate5-pipeline` | **Date**: 2026-12-17

All records are frozen dataclasses or plain JSON-native dicts; nothing is persisted to a database.

## Gate5PipelineConfig

| Field | Type | Default | Validation |
|---|---|---|---|
| `frame_count` | `int` | `60` | `>= 1`, else `ValueError` |
| `frame_period_ms` | `float` | `40.0` | `> 0`, finite, else `ValueError` |
| `belt_speed_mps` | `float` | `0.25` | inside `[0.10, 0.50]` (roadmap belt band) |
| `warmup_frames` | `int` | `5` | `>= 0` |
| `depth_noise_m` | `float` | `0.0006` | `>= 0` |
| `candidate_budget` | `int` | `1` | `1 <= budget <= 9` (D22 `SuctionGraspConfig` range) |
| `scenario` | `tuple[ConveyorItemSpec, ...]` | 6-item default scenario | non-empty, unique `item_id`, stream in `0..4` |
| `telemetry_path` | `Path \| None` | `None` (benchmark default) | parent created on write |

Derived: `frame_period_s = frame_period_ms / 1000`.

## ConveyorItemSpec

| Field | Type | Validation |
|---|---|---|
| `item_id` | `int` | `>= 0`, unique in the scenario |
| `operational_stream` | `int` | `0..4` (`0` = residue) |
| `class_id` | `int` | `>= 0` |
| `size_m` | `tuple[float, float]` | both `> 0` (X/Y footprint) |
| `height_m` | `float` | `> 0` (plane-relative top height) |
| `lane_y_m` | `float` | inside `[-0.25, +0.25]` belt width |
| `entry_x_m` | `float` | inside the camera pick zone |
| `entry_frame` | `int` | `>= 0` |
| `low_confidence_frames` | `tuple[int, int]` | inclusive range, or `(-1, -1)` for none |

`low_confidence_frames` drives the ByteTrack stage-2 recovery path: detection confidence is `0.30` inside the window and `0.92` outside it.

## ConveyorScene

| Field | Type | Meaning |
|---|---|---|
| `frame_index` | `int` | frame counter |
| `depth_m` | `np.ndarray (H, W) float32` | metric depth, `0.0` = invalid |
| `masks` | `tuple[np.ndarray bool (H, W), ...]` | per-visible-item silhouette, same order as `items` |
| `items` | `tuple[VisibleItem, ...]` | visible items with ground-truth metric state |
| `corners_px` | `tuple[np.ndarray (4, 2), ...]` | projected top-face corners per visible item |

## VisibleItem

`item_id`, `operational_stream`, `class_id`, `truth_x_m`, `truth_y_m`, `truth_height_m`, `confidence`, `mask_index`, `in_low_confidence_dip`.

## Gate5Calibration

| Field | Type | Meaning |
|---|---|---|
| `camera` | `CameraIntrinsics` | D21 acquisition camera |
| `homography` | `PlanarHomographyCalibration` | D21 pixel -> metric belt `{B}` |
| `plane` | `ConveyorPlane` | D21 calibrated conveyor plane `pi_b` |
| `reprojection` | `ReprojectionGridReport` | D22 grid audit (mean/max mm, accepted) |
| `homography_mean_mm`, `homography_max_mm` | `float` | D21 marker audit errors |
| `plane_rms_mm`, `plane_confidence` | `float` | D21 plane fit quality |

## Gate5FrameResult

| Field | Type | Meaning |
|---|---|---|
| `frame_index` | `int` | frame counter |
| `frame_id` | `str` | `gate5-frame-0000` style id |
| `timestamp_s` | `float` | `frame_index * frame_period_s` |
| `height_estimates` | `tuple[ObjectHeightEstimate, ...]` | D21 output, one per visible item |
| `selections` | `tuple[GraspSelection, ...]` | D22 output, one per operational item |
| `descriptors` | `tuple[GraspPoseDescriptor, ...]` | selected descriptors |
| `detections` | `tuple[dict[str, object], ...]` | D23 detection input |
| `tracked_objects` | `tuple[TrackedObjectState, ...]` | D23 output |
| `schedule` | `DeadlineScheduleFrame` | D24 output, schema `v3.1` |
| `stage_ms` | `dict[str, float]` | `render`, `d21`, `d22`, `d23`, `d24` |
| `frame_ms` | `float` | end-to-end wall clock for the frame |
| `schema_ok` | `bool` | JSON round-trip + `schema_version == "3.1"` |

Invariants: `len(selections) == number of operational visible items`; queue and rejection `track_id` sets are disjoint (enforced by D24); `frame_id` matches `DeadlineScheduleFrame.frame_id`.

## Gate5StageStats

`stage` (`"d21" | "d22" | "d23" | "d24" | "render"`), `samples`, `total_ms`, `mean_ms`, `median_ms`.

## Gate5BenchmarkReport

| Field | Type | Meaning |
|---|---|---|
| `frame_count` | `int` | measured frames (excluding warm-up) |
| `frame_ms_mean`, `frame_ms_median`, `frame_ms_p25`, `frame_ms_p95`, `frame_ms_max` | `float` | timing statistics |
| `fps_mean`, `fps_median` | `float` | derived throughput |
| `stage_stats` | `tuple[Gate5StageStats, ...]` | per-stage cost |
| `track_ids` | `tuple[int, ...]` | every id ever emitted, sorted |
| `id_switches` | `int` | identity switches observed (must be `0`) |
| `descriptor_count` | `int` | D22 descriptors produced |
| `queued_total`, `rejected_total`, `bypassed_total` | `int` | D24 counters |
| `residue_track_ids` | `tuple[int, ...]` | Stream 0 track ids seen |
| `rejected_reasons` | `tuple[str, ...]` | sorted distinct reason codes |
| `schema_violations` | `int` | frames failing the `v3.1` JSON check |
| `dip_track_id`, `dip_frames` | `int`, `tuple[int, int]` | occlusion-dip evidence |
| `dip_stable` | `bool` | the dipped id survived the dip window |
| `gate_checks` | `tuple[Gate5GateCheck, ...]` | named verdicts |

## JSONL telemetry record

```json
{
  "frame_index": 0,
  "frame_id": "gate5-frame-0000",
  "timestamp_s": 0.0,
  "frame_ms": 21.4,
  "stage_ms": {"render": 6.2, "d21": 2.1, "d22": 9.8, "d23": 0.9, "d24": 0.4},
  "tracked_ids": [1, 2, 3, 4],
  "queue_length": 4,
  "queue_track_ids": [1, 2, 3, 4],
  "rejected_count": 2,
  "bypassed_track_ids": [5, 6],
  "rejected_reasons": ["BYPASS_RESIDUE"],
  "descriptor_count": 4,
  "schema_ok": true
}
```

Validation rules: `frame_index` strictly increasing by 1; `tracked_ids` sorted; no Stream 0 id may appear in `queue_track_ids`; `schema_ok` must be `true`; each record must round-trip through `json.loads(json.dumps(record))`.

## State transitions

- Item lifecycle: `not visible` -> D21 height + D22 grasp -> D23 `NEW` -> `TRACKED` (`LOST` while the confidence dip is below `tau_high` but above `tau_low`) -> `LOST` after leaving the camera field of view -> `REMOVED` by D23 when `time_since_update_frames > 30` or `X_B > 0.90 m`.
- Scheduler lifecycle per frame: `tracked state` -> deadline (`ttg_ms`, `slack_ms`) -> gating (`BYPASS_RESIDUE`, `DEADLINE_MISSED`, `BEYOND_DISCHARGE`, `OUT_OF_WORKSPACE`, `NO_VALID_GRASP`) -> ranked `ScheduledCandidate` queue.

| `gate5_passed` | `bool` | all blocking checks pass |
| `telemetry_path` | `str` | where the JSONL landed |

## Gate5GateCheck

`name` (`throughput`, `id_stability`, `residue_bypass`, `schema_v31`, `stage_coverage`), `passed` (`bool`), `measured` (`float`), `threshold` (`float`), `note` (`str`).
