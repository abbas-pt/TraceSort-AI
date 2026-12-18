# Specification: 018-Closed-Loop Integration & Audit Resolution (Gate 6 / Option B)

## Background & Scope
This specification covers Week 6 Option B (`C5` / `specs/018-closed-loop-integration`), resolving Claude's critical audit findings **W-3**, **W-5**, and **W-6**:
- **W-3**: Thin `simulation/closed_loop.py` orchestrator and multi-mode `run_sim.py` (`--mode d15-legacy`, `--mode gate5-sim`, `--mode closed-loop`).
- **W-5**: Tool orientation transform (`tool_rotation_from_grasp(obb_theta_rad, normal)`) mapping OBB yaw and PCA surface normal into `SO(3)` pose for `D16`/`D17`/`D20`, preventing raw image angle passing to J6.
- **W-6**: Unification of `ttg_ms` scheduling between `D24` deadline scheduler, `D18` moving frame interception window, and `D19` minimum execution duration.

## End-to-End Closed-Loop Contract Wiring
1. **Gate 5 Perception & Scheduling (`D21–D24`)**: RGB-D calibration (`D21`), 8-stage PCA grasp selection (`D22`), ByteTrack tracking (`D23`), and deadline scheduling (`D24`).
2. **Command Dispatch**: Produces `PickAndPlaceCommand` carrying `grasp_position_mm`, `grasp_normal`, `obb_theta_rad`, `ttg_ms`, and `rotation_so3`.
3. **Robot Daemon (`robot_daemon.py` on localhost)**: Ingests commands via IPC contract (`< 2 ms`).
4. **Dynamic Interception Controller (`D20`)**: Composes `D18` moving-frame predictor (interception window $t^*$), `D17` workspace envelope ($R=0.85\text{ m}$), `D16` damped least-squares IK ($\le 1\text{ ms}$), and `D19` quintic joint-space planner.
5. **Execution & Telemetry**: Executes in PyBullet at $240\text{ Hz}$ against active conveyor (`D07`) with suction gripper (`D08`), emitting receipt and structured JSONL telemetry.
