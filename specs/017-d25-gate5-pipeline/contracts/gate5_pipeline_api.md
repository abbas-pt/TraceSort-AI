# Contract: `simulation/gate5_pipeline.py` Public API (D25)

**Feature**: `017-d25-gate5-pipeline` | **Schema**: `v3.1` | **Owner**: Abbas (D25) | **Consumer**: Reza (Gate 5 evidence, D24 priority queue, D36 telemetry)

## Constants

| Name | Value | Meaning |
|---|---|---|
| `GATE5_SCHEMA_VERSION` | `"3.1"` | schema emitted on every `DeadlineScheduleFrame` |
| `GATE5_FPS_TARGET` | `20.0` | roadmap mid-point throughput target |
| `GATE5_FRAME_BUDGET_MS` | `50.0` | roadmap end-to-end latency budget |
| `GATE5_REPORT_PATH` | `simulation/reports/d25_gate5_report.md` | Gate 5 closure report |
| `GATE5_WEEK_SUMMARY_PATH` | `simulation/reports/week_05_summary.md` | Week 5 summary |
| `DEFAULT_TELEMETRY_PATH` | `runs/gate5/d25_gate5_telemetry.jsonl` | git-ignored default telemetry |

## Types

```python
@dataclass(frozen=True) class ConveyorItemSpec: ...
@dataclass(frozen=True) class Gate5PipelineConfig: ...
@dataclass(frozen=True) class Gate5Calibration: ...
@dataclass(frozen=True) class VisibleItem: ...
@dataclass(frozen=True) class ConveyorScene: ...
@dataclass(frozen=True) class Gate5FrameResult: ...
@dataclass(frozen=True) class Gate5StageStats: ...
@dataclass(frozen=True) class Gate5GateCheck: ...
@dataclass(frozen=True) class Gate5BenchmarkReport: ...   # .to_dict(), .to_json()
```

## Functions

### `calibrate_gate5_scene(config: Gate5PipelineConfig | None = None) -> Gate5Calibration`

Runs D21 calibration once: synthetic ArUco corner observations (sub-pixel noise), `calibrate_homography` with the centred belt rectangle, `fit_conveyor_plane` on an empty-belt depth frame, and D22's `verify_reprojection_grid` audit.

Raises `ValueError` if the camera pose cannot see the marker layout, the plane cannot be fitted, or the reprojection audit is rejected.

### `class Gate5Pipeline`

```python
def __init__(self, config: Gate5PipelineConfig | None = None) -> None
@property
def calibration(self) -> Gate5Calibration
@property
def config(self) -> Gate5PipelineConfig
def run_frame(self, frame_index: int) -> Gate5FrameResult
def reset(self) -> None
```

- `__init__` validates the configuration, calibrates D21 once and constructs the D23 tracker and D24 scheduler.
- `run_frame` renders the scene, then runs D21 -> D22 -> D23 -> D24 exactly once, in that order, and returns the integrated record. A repeated `frame_index` raises `ValueError` (frames must advance monotonically from `0`).
- `reset` recreates the tracker and scheduler so the same pipeline object can rerun the identical stream.

### `run_gate5_benchmark(config: Gate5PipelineConfig | None = None, *, telemetry_path: str | Path | None = None) -> Gate5BenchmarkReport`

Warms up `warmup_frames`, then runs `frame_count` frames, writing one JSONL record per measured frame. Computes the timing statistics, stage statistics, ID-switch count, queue/reject/bypass counts, schema violations and the Gate 5 checks.

Raises `ValueError` for invalid configuration and `OSError` only if the telemetry path cannot be created.

### `write_gate5_report(report, path=GATE5_REPORT_PATH, *, pytest_pass_count: int | None = None, pytest_total: int | None = None) -> Path`

### `write_week5_summary(report, path=GATE5_WEEK_SUMMARY_PATH, *, pytest_pass_count: int | None = None, pytest_total: int | None = None) -> Path`

Both writers render Markdown deterministically from the report (no timestamps beyond the report date), create parent directories, and return the written path.

### `main(argv: Sequence[str] | None = None) -> int`

CLI: `python -m simulation.gate5_pipeline [--frames N] [--telemetry PATH] [--report-dir DIR] [--pytest-pass N --pytest-total N]`. Runs the benchmark, writes both reports, prints a one-line verdict.

## Error contract

| Condition | Behaviour |
|---|---|
| `frame_count < 1`, `frame_period_ms <= 0`, non-finite noise, `candidate_budget` outside `1..9` | `ValueError` from `Gate5PipelineConfig` |
| Empty scenario, duplicate `item_id`, stream outside `0..4`, `lane_y_m` outside the belt, `height_m <= 0` | `ValueError` from `ConveyorItemSpec` / `Gate5PipelineConfig` |
| Marker layout outside the camera field of view or unaccepted calibration | `ValueError` from `calibrate_gate5_scene` |
| Repeated or out-of-order `frame_index` | `ValueError` from `Gate5Pipeline.run_frame` |
| Telemetry directory cannot be created | `OSError` (never silently skipped) |

## Guarantees

- No `D01-D24` module is imported for mutation, monkey-patched or subclassed; every call uses documented public API.
- Every `Gate5FrameResult.schedule` satisfies `schema_version == "3.1"` and `json.loads(json.dumps(schedule.to_dict()))`.
- `Gate5FrameResult.schema_ok` is `True` exactly when the serialization check passed.
- No database is opened, no PyBullet dependency is imported, and no second picking arm is modelled.
