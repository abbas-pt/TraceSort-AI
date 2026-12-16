# Requirements Checklist: Task D20 - Dynamic Interception & Final OBB Evaluation (Gate 4)

- [X] **CHK-001** The feature targets exactly one roadmap task (D20) and its Gate 4 acceptance criteria.
- [X] **CHK-002** The Week 4 stack is integrated rather than re-implemented: D18 moving frame, D17 envelope, D16 DLS IK, D19 quintic planner.
- [X] **CHK-003** The interception instant `t*` comes from the D18 reachable window; the belt speed at `t*` feeds `v_EE = [v_b, 0, 0, 0, 0, 0]^T`.
- [X] **CHK-004** The plan is rejected (never stretched) when the D19 horizon is infeasible, so the arm cannot arrive late.
- [X] **CHK-005** Targets beyond `x = 0.90 m`, outside `R = 0.85 m`, and Stream 0 residue are rejected before any arm command.
- [X] **CHK-006** Execution is headless PyBullet at 240 Hz with active belt traction and jitter inside `[0.1, 0.5] m/s`; the belt is never commanded to zero.
- [X] **CHK-007** Touch is verified by end-effector distance and PyBullet contact points against a real suction pad collision body.
- [X] **CHK-008** Suction grasp and bin deposit use the D08 gripper and the D15 workcell bin geometry.
- [X] **CHK-009** Telemetry is structured JSONL; no SQLite database is created.
- [X] **CHK-010** The OBB harness computes class-wise AP and overall `mAP@0.5` with rotated IoU at `0.5` and deterministic 101-point interpolation.
- [X] **CHK-011** Real trained weights and the `val` split under `D:\TraceSort-Data\` are used when present; otherwise the fallback report sets `is_mock = True` and never fabricates model metrics.
- [X] **CHK-012** The Gate 4 decision requires `mAP@0.5 >= 0.82` and real-weights provenance.
- [X] **CHK-013** `d20_gate4_report.md` and `week_04_summary.md` are generated deterministically with the mandatory sections and the exact pytest pass count.
- [X] **CHK-014** No D01-D19 module or behavior is modified; no second picking arm; no Week 5 (D21-D25) work.
- [X] **CHK-015** A dedicated pytest suite covers positive trials, rejections, evaluation metrics, gate logic and artifacts.
- [X] **CHK-016** Public API is typed, frozen, JSON-serializable and documented in `contracts/dynamic_interception_api.md`.
