# Implementation Plan: Task D20 - Dynamic Interception & Final OBB Evaluation (Gate 4)

**Branch**: `012-dynamic-interception-gate4` | **Date**: 2026-12-15 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `/specs/012-dynamic-interception-gate4/spec.md`

## Summary

Deliver the Gate 4 integration of the Week 4 stack. `simulation/dynamic_interception.py` composes the D18 moving-frame predictor (reachable interception window `t*` on the belt at `v_b = 0.25 m/s` with jitter support), the D17 `R = 0.85 m` envelope gate, the D16 DLS IK terminal solve and the D19 Jacobian-mapped quintic planner, then executes the trajectory in headless PyBullet at 240 Hz against a box carried by the active belt. The controller measures end-effector-to-grasp-point distance and PyBullet contact points against a cylindrical suction pad fixed to `tool0`, attaches the D08 suction constraint to the moving item, lifts, transfers to the requested sorting bin, releases and verifies the deposit, and streams compact JSONL telemetry. Rejections (past `x = 0.90 m`, outside the envelope, Stream 0 residue, late horizon, IK failure, infeasible quintic) are structured records and never issue arm commands. `simulation/eval_obb_final.py` implements a rotated-IoU OBB evaluation harness with class-wise AP, overall `mAP@0.5`, a real-weights path against `D:\TraceSort-Data\` and a deterministic fallback with explicit `is_mock` provenance, plus the Gate 4 gate logic and deterministic Markdown report writers.

## Technical Context

- **Language/runtime**: Python 3.10.1 at `D:\TraceSort-Data\.venv\Scripts\python.exe` (CPU only, no network).
- **Libraries**: NumPy (rotated-IoU polygon algebra, no new dependency); PyBullet (headless `DIRECT`); pytest (`pythonpath = .`); Ultralytics is imported lazily only by the real-weights OBB path.
- **New modules**: `simulation/dynamic_interception.py`, `simulation/eval_obb_final.py`.
- **New tests**: `tests/test_d20_dynamic_interception.py`.
- **New reports**: `simulation/reports/d20_gate4_report.md`, `simulation/reports/week_04_summary.md`.
- **Consumed APIs**: `simulation.moving_frame` (D18 `MovingFramePredictor`, `MovingTargetState`, `find_reachable_interception_window`, belt contract), `simulation.workspace` (D17 `WorkspaceEnvelope`, `is_target_reachable`, `ReachabilityReason`), `simulation.ik_dls` (D16 `solve_dls_ik`, `forward_kinematics`), `simulation.quintic_planner` (D19 `QuinticPlanner`, `QuinticPlanInfeasibleError`), `simulation.world` (`create_workcell`, `apply_belt_traction`, `sorting_bin_center`, `bin_transfer_height`), `simulation.sim_arm` (`load_ur5`, `UR5Arm`), `simulation.sim_gripper` (`SuctionGripper`), `simulation.inference_obb` (`OBBInferenceEngine`).
- **Physics contract**: `time_step = 1/240 s`, gravity `-9.81`, active belt traction every step (`mu_s = 0.5`, `mu_k = 0.35`), belt speed per step from the D18 profile.
- **Latency targets**: planning is dominated by the D16 IK (`<= 1 ms` budget) and stays inside the D19 `< 10 ms` chain budget; execution is budgeted at 240 Hz steps.
- **Storage**: no database. Telemetry is JSONL; reports are Markdown; evaluation reports are JSON.
- **Unknowns**: none. Decisions are recorded in [research.md](./research.md).

## Constitution Check

| Principle | Status | Evidence |
|---|---|---|
| I. Zero-budget execution | PASS | Local CPU PyBullet; no paid services. |
| II. PyBullet owns physics | PASS | Contact, grasp and deposit are verified in PyBullet. |
| III. Two-arm scope only | PASS | Single primary UR5 picking arm; no second picking arm. |
| IV. Heavy data on HDD | PASS | Weights/datasets read from `D:\TraceSort-Data\`; nothing committed. |
| V. Pytest for every code task | PASS | Dedicated D20 suite covers trials, rejections, metrics, gate and reports. |
| Single SQLite / no new DB | PASS | JSONL + JSON + Markdown only. |
| D11-D50 routing + weekly summary | PASS | D20 is the Week 4 Gate; the weekly summary is generated here. The user explicitly requested the full Spec-Kit artifact set for this Gate deliverable even though the roadmap lists D20 under Track B. |
| No Week 5 scope creep | PASS | No ArUco/RGB-D/PCA/ByteTrack work. |

**Post-design re-check**: PASS. Only two modules, one test file, two reports and Spec-Kit artifacts are added; D01-D19 code is untouched.

## Project Structure

```text
specs/012-dynamic-interception-gate4/
+-- spec.md
+-- plan.md
+-- research.md
+-- data-model.md
+-- quickstart.md
+-- contracts/dynamic_interception_api.md
+-- checklists/requirements.md
+-- tasks.md

simulation/
+-- dynamic_interception.py              # NEW: D18/D17/D16/D19 closed-loop trial
+-- eval_obb_final.py                    # NEW: rotated-IoU mAP@0.5 harness + gate + reports
+-- reports/d20_gate4_report.md          # NEW: Gate 4 evidence
+-- reports/week_04_summary.md           # NEW: mandatory weekly summary

tests/
+-- test_d20_dynamic_interception.py     # NEW: D20 pytest suite
```

## Phase 0 - Research (complete)

See [research.md](./research.md). Key decisions: plan against the D18 window midpoint with a fixed horizon (no auto-scaling that would miss the box); raise the grasp point to the box top; add a small cylindrical suction pad for measurable contact; track the D19 spline with a higher-gain position controller; apply the D18 belt profile per physics step; treat distance OR contact points as touch; implement rotated IoU with Sutherland-Hodgman clipping and 101-point AP; require real-weights provenance for the gate; deterministic Markdown writers.

## Phase 1 - Design & Contracts (complete)

- Entities, constants and validation rules: [data-model.md](./data-model.md)
- Public handoff contract: [contracts/dynamic_interception_api.md](./contracts/dynamic_interception_api.md)
- Runnable validation: [quickstart.md](./quickstart.md)

## Interception control flow

1. **Capture** - settle the UR5 at its home posture, place the box at `capture_x_m` on the belt, record `X_0` and `t_0 = 0`.
2. **Predict** - build the D18 `MovingFramePredictor` from the measured `X_0`, the nominal belt speed and the optional jitter profile; call `find_interception_window(t_max_s=...)`.
3. **Gate** - reject `x > 0.90 m`, residue streams, D17 envelope rejections and horizon closures; otherwise take the midpoint instant `t*` of the window.
4. **Plan** - build the grasp target as the D18 state at `t*` with `z` raised to the box top, call `QuinticPlanner.plan(q_start, target, duration_s=t*, auto_scale_duration=False)`; the D19 chain runs the D17 gate, the D16 IK and the Jacobian-mapped terminal velocity.
5. **Execute** - at every `1/240 s` step: command `q(t)` with position control, apply belt traction at `profile.velocity_at(t)`, step physics, read the tool pose and item state, compute the grasp distance, query pad/item contact points, and latch contact.
6. **Grasp & deposit** - on contact, attempt the D08 suction attachment; on success, lift `+0.12 m`, transfer to the bin center at `bin_transfer_height`, release, settle and verify the item inside the bin footprint below the rim.
7. **Log** - one JSONL record per step and a final `result` record; no database.

## OBB evaluation flow

1. **Samples** - each image contributes ground-truth `ObbBox` records read from YOLO OBB labels and predicted `ObbBox` records from `OBBInferenceEngine`.
2. **Matching** - per class and per image, predictions sorted by confidence are greedily matched to unused ground truths with rotated `IoU >= 0.5`.
3. **AP** - precision/recall over the merged, confidence-sorted list with 101-point interpolation; `mAP@0.5` is the mean over classes that have ground truth.
4. **Gate** - `mAP@0.5 >= 0.82` AND real-weights provenance; mock-provenance reports never pass.
5. **Reports** - deterministic Markdown from report + gate + interception evidence + pytest count.

## Risks & Mitigations

- **Tracking lag** under position control: higher position/velocity gains in the D20 loop, contact tolerance and contact-point evidence, and the terminal velocity already matches the belt.
- **Pad interference** with the belt/item: pad radius `0.018 m`, height `0.01 m`, targeted `1 mm` penetration at the box top.
- **Jitter mismatch**: the same D18 profile drives both prediction and belt traction, so prediction error stays at the sampling level.
- **CPU evaluation time**: real evaluation can be limited with `max_images`, defaults to the full `val` split, and reports the evaluated count.
- **Windows latency jitter**: benchmarks assert medians/p95 and only inside the documented budgets.

## Complexity Tracking

No constitution violations. No new services, databases, dependencies or projects. D01-D19 modules are consumed read-only.

## Verification Outcome (2026-12-15)

- **Regression suite**: `235 passed` with zero failures (`D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q`), i.e. the 214 D01-D19 tests plus 21 D20 tests.
- **Interception trials**: nominal (`v_b = 0.25 m/s`) and `+-2%` jitter (`1 Hz`) trials both reached contact (`min distance 0.0034 / 0.0045 m`), produced suction-pad contact points, acquired the D08 grasp and deposited the box in Bin 1; JSONL telemetry under `D:\TraceSort-Data\runs\d20_interception\`.
- **Final OBB evaluation**: real `yolo11n_obb_v34` weights on the 225-image `val` split at `imgsz = 640` give `mAP@0.5 = 20.50%` (per-class `8.70% / 25.66% / 20.64% / 17.61% / 29.88%`). The gate rejects it on accuracy (61.50% shortfall); provenance is verified (`is_mock = false`). Ultralytics `model.val()` independently reports `24.81%` mAP50 for the same checkpoint.
- **Deterministic harness self-check**: `88.32% mAP@0.5` on the synthetic harness set with `is_mock = true`; it is explicitly not trained-model evidence and the gate correctly rejects its provenance.
- **Gate 4 status**: D16-D20 deliverables, moving-box touch verification and the evaluation/gate/report tooling are complete; the `mAP@0.5 >= 82%` accuracy sign-off is deferred until a retrained D13 checkpoint is available.