# Data Model: Task D20 - Dynamic Interception & Final OBB Evaluation (Gate 4)

## Constants

| Constant | Value | Source |
|---|---|---|
| `DYNAMIC_INTERCEPTION_SCHEMA_VERSION` | `"d20.1"` | D20 telemetry/handoff schema |
| `PHYSICS_RATE_HZ` | `240.0` | Roadmap physics rate |
| `TIME_STEP_S` | `1/240` | `SimulationConfig.time_step` |
| `NOMINAL_BELT_SPEED_MPS` | `0.25` | D18 |
| `BELT_JITTER_FRACTION` | `0.02` | Roadmap `+-2%` |
| `CONTACT_TOLERANCE_M` | `0.03` | D20 touch acceptance |
| `MAX_INTERCEPT_X_M` | `0.90` | D18 `BELT_DISCHARGE_X_M` |
| `SUCTION_PAD_RADIUS_M` | `0.018` | D20 pad |
| `SUCTION_PAD_HEIGHT_M` | `0.010` | D20 pad |
| `LIFT_CLEARANCE_M` | `0.12` | D20 lift |
| `TRANSFER_CLEARANCE_M` | `0.12` | D20 lateral transfer above the bin rim |
| `TRANSFER_SETTLE_S` | `0.35` | D20 deposit settle |
| `OBB_SCHEMA_VERSION` | `"d20.1"` | Evaluation report schema |
| `GATE_MAP50_THRESHOLD` | `0.82` | Roadmap Gate 4 |
| `IOU_THRESHOLD` | `0.5` | `mAP@0.5` |
| `AP_INTERPOLATION_POINTS` | `101` | AP integration |
| `DEFAULT_OBB_WEIGHTS` | `D:\TraceSort-Data\models\yolo11n_obb_v34\best.pt` | Real weights |
| `DEFAULT_OBB_DATASET` | `D:\TraceSort-Data\datasets\taco_v34\obb` | OBB dataset root |
| `OBB_CLASS_NAMES` | `("residue_debris", "rigid_plastics", "soft_plastics", "cardboard_paper", "metals")` | 5-stream taxonomy |

## Interception entities

### `InterceptionPhase` (string enum)
`IDLE`, `SETTLING`, `CAPTURED`, `TRACKING`, `CONTACT`, `GRASPED`, `TRANSFERRED`, `DEPOSITED`, `REJECTED`, `MISSED`, `FAILED`. Values equal member names.

### `InterceptionRejectionReason` (string enum)
`TARGET_BEYOND_DISCHARGE`, `TARGET_UNREACHABLE`, `RESIDUE_BYPASS`, `LATE_HORIZON`, `IK_NOT_CONVERGED`, `PLAN_INFEASIBLE`, `MISSED_CONTACT`, `GRASP_FAILED`, `BELT_STALLED`.

### `InterceptionConfig` (frozen)
- `belt_velocity_mps: float = 0.25` - inside `[0.1, 0.5]`.
- `belt_jitter_amplitude_mps: float = 0.0` - `>= 0`; requires `belt_jitter_frequency_hz > 0` when positive.
- `belt_jitter_frequency_hz: float = 0.0` - `>= 0`.
- `belt_jitter_phase_rad: float = 0.0`.
- `contact_tolerance_m: float = 0.03` - `> 0`.
- `capture_x_m: float = -0.30` - inside the belt, upstream of the pick zone.
- `capture_y_m: float = 0.0`; `item_stream_id: int = 1` - `0..4`.
- `t_max_s: float = 6.5`; `settle_s: float = 0.5`; `target_bin: int = 1` - `1..4`.
- `telemetry_path: Path | None = None`; `gui: bool = False`; `seed: int = 0`.
- `to_dict()` returns the JSON-safe configuration.

### `InterceptionPlan` (frozen)
- `feasible: bool`; `reason_code: InterceptionRejectionReason | None`; `detail: str`.
- `window: InterceptionWindow` - D18 record (always present for valid planning).
- `trajectory: QuinticTrajectory | None` - D19 segment when feasible.
- `q_start: tuple[float, ...]`; `intercept_time_s: float`; `intercept_belt_speed_mps: float`.
- `intercept_position_world: tuple[float, float, float]` - item pose at `t*`.
- `grasp_position_world: tuple[float, float, float]` - item top-surface grasp point.
- `terminal_twist: tuple[float, ...] | None`; `terminal_twist_residual: tuple[float, ...] | None`.
- `rejection_reason: str | None` - the D17/D18 reason code string.
- `to_dict()` includes the window, trajectory summary, grasp point and twist.

### `InterceptionTelemetryRecord` (frozen, JSONL line)
`step`, `time_s`, `phase`, `belt_command_mps`, `item_position_m`, `item_velocity_mps`, `end_effector_position_m`, `target_position_m`, `distance_m`, `contact`, `attached`, `pad_contact_points`. `to_dict()`.

### `InterceptionResult` (frozen)
`success`, `phase`, `reason_code`, `detail`, `plan`, `telemetry` (tuple), `telemetry_path`, `min_distance_m`, `contact_time_s`, `contact_x_m`, `pad_contact_points`, `grasp_acquired`, `deposited`, `target_bin`, `belt_command_min_mps`, `belt_command_max_mps`, `steps`, `to_dict()` (telemetry summarized, full rows live in the JSONL file).

### `DynamicInterceptionController` (frozen)
`config: InterceptionConfig`, `envelope: WorkspaceEnvelope = DEFAULT_WORKSPACE`, `planner: QuinticPlanner = DEFAULT_PLANNER`, `grasp_flatness: float = 1.0`, `grasp_tilt_rad: float = 0.0`.
- `plan(predictor, q_start, *, duration_s=None) -> InterceptionPlan`
- `run(*, gui=None) -> InterceptionResult` - builds the headless workcell, places the item, plans and executes, then closes the workcell.

## Evaluation entities

### `ObbBox` (frozen)
`class_id: int` (`0..4`), `corners: tuple[float, ...]` (8 normalized values), `confidence: float` in `(0, 1]` (1.0 for ground truth). Raises `ValueError` for wrong length, non-finite or non-positive confidence.

### `ObbEvaluationSample` (frozen)
`image: str`, `ground_truths: tuple[ObbBox, ...]`, `predictions: tuple[ObbBox, ...]`. `to_dict()`.

### `ClassAveragePrecision` (frozen)
`class_id`, `class_name`, `average_precision: float | None`, `ground_truth_count`, `prediction_count`, `true_positives`, `false_positives`. `to_dict()`.

### `ObbEvaluationReport` (frozen)
`schema_version`, `iou_threshold`, `class_names`, `per_class: tuple[ClassAveragePrecision, ...]`, `overall_map: float`, `sample_count`, `ground_truth_count`, `prediction_count`, `is_mock: bool`, `provenance: str`, `weights_path: str | None`, `dataset_path: str | None`, `to_dict()`.

### `GateCheck` (frozen)
`threshold`, `measured_map`, `accuracy_passed`, `provenance_passed`, `passed`, `detail`, `to_dict()`.

### `PytestEvidence` (frozen)
`passed: int`, `failed: int`, `skipped: int`, `command: str`, `to_dict()`.

## Validation rules

- All numeric fields must be finite; booleans are not numbers.
- Belt speeds and jitter sample values stay inside `[0.1, 0.5] m/s`.
- `capture_x_m` must lie on the belt; `target_bin` in `1..4`; `item_stream_id` in `0..4`.
- `contact_tolerance_m > 0`; `t_max_s > 0`; `settle_s >= 0`.
- Telemetry paths are `Path` or `None`; writing failures propagate as `OSError`.
- `ObbBox.confidence` must be in `(0, 1]`; corner coordinates finite.
- Report counts are non-negative integers; `overall_map` in `[0, 1]`.

## Persistence

- Runtime telemetry JSONL (one JSON object per line) either at the configured
  `telemetry_path` or under `D:\TraceSort-Data\runs\d20_interception\` for trials.
- `simulation/reports/d20_gate4_report.md` and `simulation/reports/week_04_summary.md` - deterministic Markdown.
- Evaluation reports are returned as `ObbEvaluationReport` and can be serialized with `json.dumps(report.to_dict(), sort_keys=True)`.
- **No SQLite database is created or opened by D20.**