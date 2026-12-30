# Contract: D20 Dynamic Interception & Final OBB Evaluation API (Gate 4)

**Modules**: `simulation.dynamic_interception`, `simulation.eval_obb_final`
**Stability**: Public for Reza's Gate 4 review and for later trial weeks (D41-D45). Private helpers are prefixed with `_`.

## `simulation.dynamic_interception` - constants

```python
DYNAMIC_INTERCEPTION_SCHEMA_VERSION: str   # "d20.1"
PHYSICS_RATE_HZ: float                     # 240.0
TIME_STEP_S: float                         # 1/240
NOMINAL_BELT_SPEED_MPS: float              # 0.25 (D18 re-export)
BELT_JITTER_FRACTION: float                # 0.02
CONTACT_TOLERANCE_M: float                 # 0.03
MAX_INTERCEPT_X_M: float                   # 0.90
SUCTION_PAD_RADIUS_M: float                # 0.018
SUCTION_PAD_HEIGHT_M: float                # 0.010
LIFT_CLEARANCE_M: float                    # 0.12
TRANSFER_SETTLE_S: float                   # 0.35
DEFAULT_INTERCEPTION_CONFIG: InterceptionConfig
```

## `simulation.dynamic_interception` - types

### `InterceptionPhase` (string enum)
`IDLE`, `SETTLING`, `CAPTURED`, `TRACKING`, `CONTACT`, `GRASPED`, `TRANSFERRED`, `DEPOSITED`, `REJECTED`, `MISSED`, `FAILED`.

### `InterceptionRejectionReason` (string enum)
`TARGET_BEYOND_DISCHARGE`, `TARGET_UNREACHABLE`, `RESIDUE_BYPASS`, `LATE_HORIZON`, `IK_NOT_CONVERGED`, `PLAN_INFEASIBLE`, `MISSED_CONTACT`, `GRASP_FAILED`, `BELT_STALLED`.

### `InterceptionConfig(...)`
Frozen; see `data-model.md`. `to_dict()`.

### `InterceptionPlan`
Frozen; `feasible`, `reason_code`, `detail`, `window`, `trajectory`, `q_start`, `intercept_time_s`, `intercept_belt_speed_mps`, `intercept_position_world`, `grasp_position_world`, `terminal_twist`, `terminal_twist_residual`, `rejection_reason`, `to_dict()`.

### `InterceptionTelemetryRecord`
Frozen; `step`, `time_s`, `phase`, `belt_command_mps`, `item_position_m`, `item_velocity_mps`, `end_effector_position_m`, `target_position_m`, `distance_m`, `contact`, `attached`, `pad_contact_points`, `to_dict()`.

### `InterceptionResult`
Frozen; `success`, `phase`, `reason_code`, `detail`, `plan`, `telemetry`, `telemetry_path`, `min_distance_m`, `contact_time_s`, `contact_x_m`, `pad_contact_points`, `grasp_acquired`, `deposited`, `target_bin`, `belt_command_min_mps`, `belt_command_max_mps`, `steps`, `to_dict()`.

### `DynamicInterceptionController(config=..., envelope=DEFAULT_WORKSPACE, planner=DEFAULT_PLANNER, grasp_flatness=1.0, grasp_tilt_rad=0.0)`

```python
controller.plan(predictor, q_start, *, duration_s=None) -> InterceptionPlan
controller.run(*, gui=None) -> InterceptionResult
```

- `predictor`: D18 `MovingFramePredictor`; the controller reads the window, the predicted pose, the belt speed and the jitter profile from it.
- `plan` never touches PyBullet; it returns a structured rejection when the request is valid but impossible.
- `run` creates a headless workcell (`gui=False` unless overridden), settles the arm, places the box at `capture_x_m`, plans, executes, grasps, transfers, deposits, writes JSONL telemetry and closes the workcell. It returns a rejection result when planning fails and performs no arm motion.

## `simulation.dynamic_interception` - functions

```python
make_predictor(config, *, initial_position_m=None) -> MovingFramePredictor
plan_dynamic_interception(predictor, q_start, *, config=None, envelope=None,
                          planner=None, duration_s=None) -> InterceptionPlan
write_telemetry_jsonl(records, path) -> Path
```

`make_predictor` builds the D18 predictor from the config (nominal speed, jitter, capture pose, horizon) so callers do not duplicate the profile wiring.

## `simulation.eval_obb_final` - constants

```python
OBB_SCHEMA_VERSION: str        # "d20.1"
GATE_MAP50_THRESHOLD: float    # 0.82
IOU_THRESHOLD: float           # 0.5
AP_INTERPOLATION_POINTS: int   # 101
OBB_CLASS_NAMES: tuple[str, ...]
DEFAULT_OBB_WEIGHTS: Path
DEFAULT_OBB_DATASET: Path
```

## `simulation.eval_obb_final` - types

### `ObbBox(class_id, corners, confidence=1.0)`
Frozen; 8 normalized corner values; `polygon() -> tuple[tuple[float, float], ...]`; `to_dict()`.

### `ObbEvaluationSample(image, ground_truths, predictions)`
Frozen; `to_dict()`.

### `ClassAveragePrecision`
Frozen; `class_id`, `class_name`, `average_precision`, `ground_truth_count`, `prediction_count`, `true_positives`, `false_positives`, `to_dict()`.

### `ObbEvaluationReport`
Frozen; `schema_version`, `iou_threshold`, `class_names`, `per_class`, `overall_map`, `sample_count`, `ground_truth_count`, `prediction_count`, `is_mock`, `provenance`, `weights_path`, `dataset_path`, `to_dict()`.

### `GateCheck`
Frozen; `threshold`, `measured_map`, `accuracy_passed`, `provenance_passed`, `passed`, `detail`, `to_dict()`.

### `PytestEvidence(passed, failed=0, skipped=0, command="")`
Frozen; `to_dict()`.

## `simulation.eval_obb_final` - functions

```python
rotated_iou(first: ObbBox, second: ObbBox) -> float
evaluate_obb_samples(samples, *, class_names=OBB_CLASS_NAMES, iou_threshold=0.5) -> ObbEvaluationReport
evaluate_obb_predictions(ground_truths: dict[str, tuple[ObbBox, ...]],
                         predictions: dict[str, tuple[ObbBox, ...]], *,
                         class_names=..., iou_threshold=0.5) -> ObbEvaluationReport
verify_gate(report, *, threshold=0.82, require_real_weights=True) -> GateCheck
load_obb_label_file(path, *, class_names=...) -> tuple[ObbBox, ...]
run_real_evaluation(weights_path=..., dataset_root=..., *, split="val", conf=0.01,
                    iou=0.45, imgsz=320, device="cpu", max_images=None) -> ObbEvaluationReport
build_deterministic_evaluation(*, seed=0) -> ObbEvaluationReport
run_final_evaluation(*, allow_mock_fallback=True, ...) -> ObbEvaluationReport
write_gate4_report(path, *, report, gate, interception, pytest_evidence) -> Path
write_week4_summary(path, *, report, gate, interception, pytest_evidence) -> Path
```

- `evaluate_obb_samples` / `evaluate_obb_predictions` are pure and deterministic.
- `verify_gate` returns both sub-checks; `passed` requires accuracy **and** real-weights provenance.
- `run_real_evaluation` requires the trained weights and the OBB split; it raises `FileNotFoundError` when they are absent so callers explicitly choose the fallback.
- `build_deterministic_evaluation` computes metrics from a fixed synthetic harness dataset and sets `is_mock = True` with `provenance = "deterministic_harness_fallback"`.
- `run_final_evaluation` picks the real path when weights/dataset/Ultralytics exist, otherwise the deterministic fallback when allowed.
- `write_gate4_report` / `write_week4_summary` are deterministic Markdown writers; identical inputs produce byte-identical files.