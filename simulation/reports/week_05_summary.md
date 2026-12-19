# Week 5 Summary (Sprint D21-D25 / Gate 5 Deliverable)

**Date**: 2026-12-17 (Updated for pre-Week-6 Audit Closure C1/C2)

## 1. Completed Deliverables (Sprint D21-D25)
- **D21:** ArUco planar homography `(X, Y)` plus RGB-D conveyor plane `pi_b` calibration (`simulation/rgbd_calibration.py`); audit mean `0.3965 mm`, max `0.7203 mm`, plane RMS `0.3735 mm`.
- **D22:** eight-stage RGB-D/PCA suction pose selection with the 9-point rejection filter and schema v3.1 `GraspPoseDescriptor` (`simulation/pca_grasp.py`); reprojection grid mean `0.4491 mm`, max `0.8681 mm`, PCA normal error `0.66 deg`.
- **D23:** two-stage ByteTrack state filter in metric conveyor coordinates with the Kalman `v_x, v_y` filter (`simulation/bytetrack_filter.py`).
- **D24:** velocity-based `ttg_ms`/`slack_ms` deadlines, `BYPASS_RESIDUE` routing and the deterministic schema v3.1 priority queue (`simulation/deadline_scheduler.py`).
- **D25:** mid-point integrated pipeline, headless `>= 20 FPS` benchmark and Gate 5 closure evidence (`simulation/gate5_pipeline.py`, `simulation/reports/d25_gate5_report.md`).

Integrated run evidence:

| Measurement | Value |
|---|---|
| Frames measured | 60 |
| Mean / median frame time | 13.980 ms / 11.480 ms |
| p25 / p95 frame time | 9.067 ms / 27.690 ms |
| Throughput | 71.53 FPS mean / 87.11 FPS median (target `>= 20 FPS`) |
| ID switches | 0 over 7 track ids |
| `BYPASS_RESIDUE` rejections | 72 (residue queued: 0) |
| Schema v3.1 violations | 0 |
| Gate 5 verdict | PASS (fps_median=87.11, fps_mean=71.53, median=11.48 ms, p25=9.07 ms, mean=13.98 ms, p95=27.69 ms) |

## 2. Exact pytest Pass Count
- **`278 passed`** out of **`278` collected**, **0 failures**, 0 skipped - the full project suite (`276` prior tests plus `2` new D05 tests in `tests/test_d05.py`).
- D05 module alone (`tests/test_d05.py`): **`2 passed`**, 0 failures (`D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest tests/test_d05.py -q`).
- D25 module alone: **`9 passed`**, 0 failures (`D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest tests/test_d25_gate5_pipeline.py -q`).
- Full-suite command: `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q`.
- Latest verified local benchmark (pre-Week-6 audit re-run): mean **`13.980 ms` / `71.53 FPS`**, median `11.480 ms`, p95 `27.690 ms`, `id_switches = 0`, `BYPASS_RESIDUE = 72`, `schema_violations = 0`.

## 3. Pre-Week-6 Conditions Closure Addendum (C1 & C2)
- **C1 Baseline & D14 Status**: `yolo26s_obb_w6` reached `30.2% mAP@0.5` in Colab validation (`25.63%` in W-1 diagnostic, `44.57%` class-agnostic AP@0.5). Task D14 remains OPEN / carry-over pending the TACO + ZeroWaste combined dataset ingestion in Week 6.
- **C2 Requirements & Tests**: Root `requirements.txt` created pinning active runtime/test dependencies. Dedicated `tests/test_d05.py` added covering D05 Gate 1 mock pipeline (`integration.run_synthetic_pipeline`). `.gitignore` confirmed to include mesh negation rules (`!simulation/assets/**/*.stl`, `!simulation/assets/**/*.dae`).

## 4. Contracts & Artifacts Ready for Handoff to Reza
- `simulation/gate5_pipeline.py`: public `Gate5PipelineConfig`, `ConveyorItemSpec`, `Gate5Calibration`, `Gate5FrameResult`, `Gate5BenchmarkReport`, `Gate5GateCheck`, `Gate5Pipeline`, `calibrate_gate5_scene`, `run_gate5_benchmark`, `write_gate5_report`, `write_week5_summary` (contract: `specs/017-d25-gate5-pipeline/contracts/gate5_pipeline_api.md`).
- Schema v3.1 `DeadlineScheduleFrame` stream (per frame) - **ready**: 60 frames verified JSON-serializable, 0 violations.
- JSONL telemetry stream (`frame_id`, `timestamp_s`, stage costs, queue/reject counts, tracked ids, schema flag) - **ready**: written to `runs\gate5\d25_gate5_telemetry.jsonl`.
- D21 calibration export for `config.yaml` (`CalibrationArtifact` via `RGBDCalibrationEngine.build_artifact`) - **ready** (D21 contract).
- D22 `GraspPoseDescriptor.to_pick_fields()` - **ready**; D23 `TrackedObjectState` - **ready**; D24 priority queue - **ready**.
- **Not verified here:** the live D09 IPC round trip, Reza's `.env` JWT activation, Gate 5 database writes and the dashboard/operator console. These remain integration items on Reza's side and are not claimed as complete.

## 5. Open Boundaries Deferred to Subsequent Weeks
- Week 6 (D26-D30): localhost socket hardening, safe sim pause hook, memory profiling and the 100-item ingestion burst.
- Week 7 (D31-D40): suction compliance model, 10 waste-item URDFs, clutter spawner, IoU overlap rejector and the 6-DoF bin-emptying arm (Open Item #2).
- D22 Open Item #3 weights and D24 `T_exec_min`/`T_margin` remain initial defaults; D47 calibrates them against the physical vacuum switch and belt friction.
- The 300-cycle Gate 9 trials (D41-D45) and the 1080p split-screen demo (D48) remain open; D25 is a single mid-point integrated run, not a statistical trial.

