# Quickstart: Task D20 - Dynamic Interception & Gate 4

**Interpreter**: `D:\TraceSort-Data\.venv\Scripts\python.exe`
**Workdir**: repository root (`C:\Users\hp\Desktop\TraceSortAI`)

## 1. Run the D20 pytest suite

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q tests\test_d20_dynamic_interception.py
```

## 2. Run a nominal headless interception trial (real PyBullet, no GUI)

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -m simulation.dynamic_interception --belt-speed 0.25 --target-bin 1
```

Expected fields in the printed JSON summary: `success: true`, `contact_reached: true`,
`pad_contact_points >= 1`, `grasp_acquired: true`, `deposited: true`,
`min_distance_m <= 0.03`, `belt_command_min_mps > 0`.

## 3. Run a belt-jitter trial

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -m simulation.dynamic_interception --belt-speed 0.25 --jitter-amplitude 0.005 --jitter-frequency 1.0
```

## 4. Plan-only rejection checks (no arm motion)

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -m simulation.dynamic_interception --plan-only --capture-x -0.30 --capture-y 0.20
```

Expected: `feasible: false`, `reason_code: "TARGET_UNREACHABLE"` (D17
`OUTSIDE_WORKSPACE_ENVELOPE`). A predictor capture already past
`x = 0.90 m` is rejected as `TARGET_BEYOND_DISCHARGE` by the same call.

## 5. Final OBB evaluation against the real trained weights

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -m simulation.eval_obb_final --split val --device cpu --max-images 225
```

Expected report fields: `is_mock: false`, `provenance: "yolo11n_obb_v34_weights"`,
`overall_map`, `per_class[*].average_precision`, `gate.passed` and `gate.detail`.

The checked-in `yolo11n_obb_v34` checkpoint measures `20.50%` `mAP@0.5` on the
225-image `val` split (ultralytics `model.val()` independently reports
`24.81%`), so `gate.passed` is `false` with an accuracy shortfall. The harness,
per-class APs, provenance check and report writers are verified; the 82% Gate
requires a retrained D13 checkpoint.

## 6. Deterministic fallback evaluation (no weights / offline)

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -m simulation.eval_obb_final --mock --max-images 20
```

Expected: `is_mock: true`, `provenance: "deterministic_harness_fallback"`; the gate
reports `provenance_passed: false` because a mock run is not trained-model evidence.

## 7. Generate the Gate 4 reports

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -m simulation.eval_obb_final --split val --device cpu --write-reports --pytest-passed 235 --pytest-failed 0 --interception-json d20_trial_result.json --jitter-json d20_jitter_result.json
```

Writes `simulation/reports/d20_gate4_report.md` and
`simulation/reports/week_04_summary.md`.

## 8. Full regression suite

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q
```

Must finish with zero failures; the D20 suite adds to the 214 existing D01-D19 tests.

## Troubleshooting

- **`TARGET_UNREACHABLE`** - the capture pose is outside `R = 0.85 m`; move the item
  upstream (`--capture-x -0.30`).
- **`MISSED_CONTACT`** - inspect the JSONL telemetry `distance_m` column; a very short
  `t*` or an obstructed approach is the usual cause.
- **Ultralytics import error** - the evaluation falls back to the deterministic harness
  with explicit `is_mock` provenance; install `ultralytics` for the real path.
- **Slow CPU evaluation** - pass `--max-images 50`; the evaluated count is recorded in
  the report.
