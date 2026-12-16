# Feature Specification: Task D20 - Dynamic Interception & Final OBB Evaluation (Gate 4 Deliverable)

**Feature Branch**: `012-dynamic-interception-gate4`

**Created**: 2026-12-15

**Status**: Implemented - D20 verification complete (235/235 project tests). Gate 4 accuracy criterion is **not** met by the available `yolo11n_obb_v34` checkpoint: the harness measured overall `mAP@0.5 = 20.50%` on the 225-image `val` split with real weights and real labels (provenance `yolo11n_obb_v34_weights`, `is_mock = false`). The interception, rejection, evaluation, gate-logic and report deliverables are verified; the accuracy sign-off is deferred until a retrained checkpoint reaches `>= 82%`.

**Input**: User description: "Task D20 - Dynamic interception in PyBullet plus the final YOLO11n-OBB `mAP@0.5 >= 82%` evaluation and Gate 4 sign-off. Build a closed-loop dynamic interception controller in `simulation/dynamic_interception.py` that integrates the complete Week 4 stack: the D18 `MovingFramePredictor` predicts the moving target pose `X_B(t) = X_0 + v_b (t - t0)` on the motorized conveyor at the nominal `v_b = 0.25 m/s` with belt-velocity jitter support and finds the reachable interception time `t*`; the D17 `WorkspaceEnvelope` verifies the target inside `R = 0.85 m` and clears the workcell obstacles, cleanly rejecting out-of-reach targets and Stream 0 residue; the D16 `solve_dls_ik` solves the 6-DoF terminal configuration `q(t*)`; and the D19 `QuinticPlanner` generates the Jacobian-mapped quintic spline `q(t)` whose terminal end-effector velocity matches `v_EE(t*) = [v_b, 0, 0, 0, 0, 0]^T` at contact. Execute the trajectory headless in PyBullet (`simulation/world.py`, `simulation/sim_arm.py`, `simulation/sim_gripper.py`) at 240 Hz and verify physical contact/touch plus suction grasp and bin deposit on a moving box on the running conveyor without stalling the belt, logging structured JSONL telemetry (no SQLite). Implement and run the final OBB evaluation harness in `simulation/eval_obb_final.py` verifying class-wise and overall `mAP@0.5 >= 82%` against the real trained YOLO11n-OBB weights in `D:\TraceSort-Data\` when present, otherwise running the deterministic evaluation harness and reporting explicit `is_mock` provenance without fabricating metrics. Generate `simulation/reports/d20_gate4_report.md` and `simulation/reports/week_04_summary.md` documenting every Gate 4 criterion (D16-D20 completion, moving-box touch verification, `mAP@0.5 >= 82%` summary and the exact pytest pass count) ready for handoff to Reza. Keep all D01-D19 modules and all 214 existing tests intact with zero regressions, a single picking arm and zero SQLite databases. Do not implement Week 5 work (D21-D25 ArUco calibration, RGB-D/PCA height pipeline, ByteTrack)."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Headless dynamic interception of a moving box (Priority: P1)

The Gate 4 acceptance line is "robot touches moving box in PyBullet". The controller must capture a box on the running conveyor, predict where and when it becomes reachable, plan the complete interception with the Week 4 stack, execute it at 240 Hz in headless PyBullet, and physically touch (then suction-grasp and deposit) the box while the belt keeps running.

**Why this priority**: This is the D20 core deliverable and the only end-to-end proof that D16-D19 compose into a working interception. A stationary-box pick would not satisfy the Gate.

**Independent Test**: Run the controller headless with a box spawned on the belt at the nominal `0.25 m/s`; assert the measured end-effector-to-grasp-point distance reaches the documented contact tolerance while the box is still moving, that suction attaches to the moving box, that the item is deposited inside the target bin, and that the commanded belt speed never drops to zero.

**Acceptance Scenarios**:

1. **Given** a box on the powered conveyor and the UR5 at its ready posture, **When** the interception trial runs headless at 240 Hz, **Then** the D18 window is feasible, the D17 gate accepts the intercept pose, the D16 IK converges, the D19 trajectory is executed, and the minimum end-effector contact distance is `<= contact_tolerance_m` while the box is still moving with the belt.
2. **Given** the same trial, **When** contact is reached, **Then** the suction gripper creates a PyBullet constraint to the moving item, the item is lifted and transferred, and the item is deposited inside the requested sorting bin with the attachment released.
3. **Given** the same trial, **When** telemetry is inspected, **Then** a structured JSONL file records every control step (time, phase, belt command, item pose/velocity, end-effector pose, distance, contact, attachment) and no SQLite database is created.
4. **Given** a belt-velocity jitter profile inside the `+-2%` contract, **When** the trial runs, **Then** the prediction compensates the jitter, contact is still achieved, and the recorded belt-command range stays inside `[0.1, 0.5] m/s`.

---

### User Story 2 - Clean rejection of unreachable or late-horizon targets (Priority: P2)

The controller must never chase a target outside the `R = 0.85 m` operational envelope, past the discharge boundary `x = 0.90 m`, or beyond the configured prediction horizon. Rejections must be structured, logged, and must not execute any arm motion.

**Why this priority**: The roadmap requires D17 to "cleanly reject out-of-reach targets" and forbids chasing past the belt discharge. A controller that silently chases such targets would fail Gate 4 safety review and could command an over-extended arm.

**Independent Test**: Plan (without executing) against a target already past `x = 0.90 m`, a target offset outside the radial envelope, a Stream 0 residue item, and a horizon that closes before the reachable window; assert each outcome code and that no arm command is issued.

**Acceptance Scenarios**:

1. **Given** a target whose capture `x` is already beyond `0.90 m`, **When** a plan is requested, **Then** the plan is rejected with `TARGET_BEYOND_DISCHARGE`, carries a D18 window record, and no arm command is issued.
2. **Given** a target outside the D17 radial/keep-out envelope, **When** a plan is requested, **Then** the plan is rejected with `TARGET_UNREACHABLE` and the D17 reason code is preserved.
3. **Given** a Stream 0 (residue/debris) item, **When** a plan is requested with interception enabled, **Then** the plan is rejected with `RESIDUE_BYPASS` and nothing is chased.
4. **Given** a horizon that closes before the reachable window (`t_max_s` too small), **When** a plan is requested, **Then** the plan is rejected with `LATE_HORIZON` and the rejection is logged in JSONL when a telemetry path is configured.

---

### User Story 3 - Final OBB `mAP@0.5 >= 82%` evaluation (Priority: P3)

The Gate 4 accuracy criterion is the final YOLO11n-OBB `mAP@0.5 >= 82%`. The harness must compute overall and class-wise `mAP@0.5` from real predictions against real OBB labels when the trained weights and validation split exist, and must fall back to a deterministic, provenance-labelled harness on non-GPU/offline machines without inventing results.

**Why this priority**: Incorrect or fabricated metrics invalidate the Gate 4 sign-off. The harness must be auditable: rotated-IoU matching, class-wise AP, and an explicit `is_mock` provenance flag.

**Independent Test**: Evaluate deterministic synthetic samples with known matches; verify rotated-IoU, greedy matching, 101-point AP, class-wise aggregation, overall `mAP@0.5`, schema, determinism and the gate decision; separately run the real-weights path when the weights and validation split are present.

**Acceptance Scenarios**:

1. **Given** perfect predictions for every ground-truth box, **When** the harness evaluates them, **Then** each class AP and the overall `mAP@0.5` are `1.0`.
2. **Given** a report whose overall `mAP@0.5` is at or above `0.82`, **When** the gate logic verifies it, **Then** the accuracy gate passes; **Given** a report below `0.82`, **Then** the gate fails and the shortfall is reported.
3. **Given** a mock-provenance report, **When** the gate is verified with real-weights required, **Then** the provenance check fails even when the measured value is high, because a mock run is not evidence about the trained model.
4. **Given** real weights at `D:\TraceSort-Data\models\yolo11n_obb_v34\best.pt` and the `val` split under `D:\TraceSort-Data\datasets\taco_v34\obb`, **When** the real evaluation is requested, **Then** predictions are produced by the trained weights, labels are read from disk, and the report records `is_mock = False` with the weights/dataset provenance.
5. **Given** missing weights or an offline machine, **When** the evaluation is requested with mock fallback allowed, **Then** the deterministic harness runs, the report records `is_mock = True` and an explicit fallback provenance, and the metrics are computed from the harness data rather than fabricated model results.

---

### User Story 4 - Gate 4 report artifacts and Reza handoff (Priority: P4)

Reza receives the Gate 4 evidence: `simulation/reports/d20_gate4_report.md` and `simulation/reports/week_04_summary.md`, each with the D16-D20 completion state, the moving-box touch evidence, the `mAP@0.5` evaluation summary, the gate decision with provenance, and the exact pytest pass count.

**Why this priority**: The roadmap makes the weekly summary mandatory at D20 and Gate 4 is a joint deliverable with Reza. Unstructured evidence cannot be reviewed.

**Independent Test**: Generate the two artifacts into a temporary directory from synthetic evidence and assert the required sections, headings, metric values and gate wording are present; regenerate and confirm byte-identical content for identical inputs.

**Acceptance Scenarios**:

1. **Given** an evaluation report, a gate check, an interception summary and a pytest pass count, **When** `write_gate4_report` is called, **Then** the Markdown file contains the Gate 4 criteria table, the `mAP@0.5` value and threshold, the provenance, the touch evidence and the pytest pass count.
2. **Given** the same inputs, **When** `write_week4_summary` is called, **Then** the summary contains the four mandatory sections (completed deliverables, exact pytest pass count, contracts/artifacts ready for handoff, open boundaries deferred).
3. **Given** identical inputs, **When** either writer is called twice, **Then** the produced files are byte-identical.

---

### Edge Cases

- Box already past the discharge boundary `x = 0.90 m` at capture: reject as `TARGET_BEYOND_DISCHARGE`; never chase.
- Box outside `R = 0.85 m` or inside a keep-out volume: reject as `TARGET_UNREACHABLE` with the D17 reason code.
- Stream 0 residue: reject as `RESIDUE_BYPASS`.
- Prediction horizon shorter than the reachable window: reject as `LATE_HORIZON`.
- D16 IK not converged at the intercept pose: reject as `IK_NOT_CONVERGED`.
- D19 quintic infeasible with the horizon fixed (auto-scaling disabled): reject as `PLAN_INFEASIBLE`, never stretch the arrival time and miss the box.
- Contact never reached inside the executed horizon: finish as `MISSED_CONTACT` with the minimum distance recorded.
- Suction seal fails probabilistically: finish as `GRASP_FAILED` with the probabilistic score recorded.
- Belt jitter outside `[0.1, 0.5] m/s`: `ValueError` from the D18 contract.
- Invalid config (negative tolerance, jitter without frequency, target bin outside 1..4): `ValueError`.
- Telemetry path that cannot be written: surfaced as `OSError`, never silently swallowed.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The implementation MUST provide `simulation/dynamic_interception.py` exposing a closed-loop interception controller that composes the D18 predictor, the D17 envelope, the D16 IK and the D19 planner, with the public API listed in `contracts/dynamic_interception_api.md`.
- **FR-002**: Planning MUST use the D18 `MovingFramePredictor.find_interception_window` to obtain the reachable window and MUST select the interception instant inside that window; the target pose passed to D19 MUST be the D18 prediction at that instant with the grasp point raised to the box top surface.
- **FR-003**: Planning MUST gate the intercept pose with the D17 envelope (`R = 0.85 m`, base dead zone, belt clearance, keep-out volumes) and MUST reject any target whose intercept `x` exceeds `0.90 m` before any arm motion is commanded.
- **FR-004**: The terminal configuration MUST be solved by the D19/D16 chain (`QuinticPlanner.plan`, D16 `solve_dls_ik`) and the terminal end-effector velocity MUST be the Jacobian-mapped belt twist `[v_b, 0, 0, 0, 0, 0]^T`; the plan record MUST report the terminal twist and its residual.
- **FR-005**: The execution loop MUST run headless PyBullet at exactly `240 Hz`, command the D19 joint trajectory through position control at every physics step, apply active belt traction at the jitter-compensated belt speed every step, and never command a zero belt speed.
- **FR-006**: Execution MUST verify physical touch by measuring the end-effector-to-grasp-point distance and PyBullet contact points between the suction pad and the item, recording both, and treating `distance <= contact_tolerance_m` or a non-empty contact set as contact.
- **FR-007**: On contact the controller MUST attempt the D08 suction attachment to the moving item; on success it MUST lift the item, transfer it to the requested sorting bin, release it, verify deposit inside the bin footprint below the rim, and report `deposited`.
- **FR-008**: Every executed step MUST produce a structured telemetry record (time, phase, belt command, item pose and velocity, end-effector pose, distance, contact flag, attachment flag); when a telemetry path is configured the records MUST be written as JSONL, and no SQLite database may be created.
- **FR-009**: Planning MUST return structured rejections for `TARGET_BEYOND_DISCHARGE`, `TARGET_UNREACHABLE`, `RESIDUE_BYPASS`, `LATE_HORIZON`, `IK_NOT_CONVERGED` and `PLAN_INFEASIBLE`, each with a human-readable detail and the underlying D17/D18 reason code where applicable.
- **FR-010**: The implementation MUST provide `simulation/eval_obb_final.py` with a rotated-IoU (`IoU >= 0.5`) OBB evaluation harness computing per-class AP and the overall `mAP@0.5`, a JSON-serializable report schema, real-weights evaluation against `D:\TraceSort-Data\` when available, and a deterministic fallback with explicit `is_mock` provenance.
- **FR-011**: The gate logic MUST compare the measured overall `mAP@0.5` against `0.82` and MUST require real-weights provenance for a Gate 4 pass; a mock report MUST NOT satisfy the gate.
- **FR-012**: The harness MUST provide `write_gate4_report` and `write_week4_summary` producing `simulation/reports/d20_gate4_report.md` and `simulation/reports/week_04_summary.md` with the mandatory Gate 4 and weekly-summary sections, deterministically.
- **FR-013**: The implementation MUST NOT modify any D01-D19 module or behavior, MUST NOT introduce a second picking arm, MUST NOT create a SQLite database, and MUST NOT implement D21-D25 work.
- **FR-014**: Invalid input MUST raise `ValueError`; valid-but-impossible interception requests MUST be returned as structured rejections rather than exceptions so the caller can log and continue.

### Key Entities *(include if feature involves data)*

- **InterceptionConfig**: Frozen controller configuration - belt speed and jitter profile, contact tolerance, capture position, prediction horizon, settle time, target bin, telemetry path, GUI flag.
- **InterceptionPlan**: Frozen plan record - feasibility, rejection reason/detail, D18 window, D19 trajectory, start joints, intercept time/position/belt speed, terminal twist and residual.
- **InterceptionTelemetryRecord**: Frozen one-step record - step index, time, phase, belt command, item position/velocity, end-effector position, distance, contact and attachment flags.
- **InterceptionResult**: Frozen trial outcome - success, phase, reason, plan, min distance, contact time/x, contact points, grasp/deposit flags, telemetry path, belt command range.
- **DynamicInterceptionController**: Frozen controller - config, D17 envelope, D19 planner, suction quality, RNG seed.
- **ObbBox**: One oriented box - class id, 8 normalized corner coordinates, confidence.
- **ObbEvaluationSample**: One image - identifier, ground-truth boxes, predicted boxes.
- **ClassAveragePrecision**: Per-class AP plus TP/FP/GT counts.
- **ObbEvaluationReport**: JSON-serializable report - schema version, IoU threshold, class names, per-class APs, overall `mAP@0.5`, counts, `is_mock`, provenance, weights/dataset paths.
- **GateCheck**: Frozen gate decision - threshold, measured value, accuracy gate, provenance gate, overall pass and detail.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: The nominal headless interception trial reaches `<= contact_tolerance_m` (default `0.03 m`) while the box is moving at `0.25 m/s`, at least one PyBullet contact point between the suction pad and the item is observed, suction attaches, and the item lands inside the requested bin.
- **SC-002**: The jitter trial (`+-2%`, `1 Hz`) also reaches contact and completes the grasp/deposit, with every commanded belt speed inside `[0.1, 0.5] m/s`.
- **SC-003**: 100% of unreachable/late-horizon/residue requests return the documented structured rejection and issue zero arm commands.
- **SC-004**: The final OBB evaluation report is JSON-serializable, deterministic for identical inputs, and reports class-wise APs plus the overall `mAP@0.5`; the gate decision is `mAP@0.5 >= 0.82` with real-weights provenance.
- **SC-005**: `simulation/reports/d20_gate4_report.md` and `simulation/reports/week_04_summary.md` exist, contain every mandatory section, and state the exact pytest pass count.
- **SC-006**: The full project pytest suite (all 214 existing D01-D19 tests plus the new D20 tests) passes with zero failures.
- **SC-007**: No new Pylance/type errors are reported for the new modules and tests.

## Assumptions

- PyBullet physics remains the single source of truth; the belt is driven by the existing active-traction model (`mu_s = 0.5`, `mu_k = 0.35`) with the belt speed supplied per step, so jitter is applied identically to the D18 profile.
- The box travels along `+X` at the belt speed with its grasp orientation fixed; the D18 predictor is the authoritative `X_B(t)` model.
- The interception grasp point is the box top surface; a small cylindrical suction pad fixed to `tool0` provides the collision geometry that makes physical contact measurable in PyBullet (the UR5 URDF `tool0` is massless and has no collision mesh).
- D16/D17/D19 remain unmodified and are consumed through their documented public APIs.
- The real OBB evaluation uses the trained YOLO11n-OBB weights and the `val` split on `D:\TraceSort-Data\`; without them the harness reports the deterministic fallback with `is_mock = True`.
- Trials run on the local Windows laptop with `D:\TraceSort-Data\.venv`, CPU only, no network access.
