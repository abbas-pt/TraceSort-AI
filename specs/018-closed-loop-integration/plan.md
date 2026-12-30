# Implementation Plan: 018-Closed-Loop Integration

## Architecture & Modules
1. **`simulation/pca_grasp.py`**: Add `tool_rotation_from_grasp(obb_theta_rad, normal)` returning a proper orthonormal `SO(3)` rotation matrix with `det = +1`, aligning tool Z anti-parallel to the PCA surface normal and incorporating OBB yaw.
2. **`simulation/deadline_scheduler.py`**: Add cross-verification method `verify_interceptability(deadline, predictor, config)` or validate `ttg_ms` against D18/D19 minimum execution duration (`DEFAULT_EXECUTION_TIME_MIN_MS`).
3. **`simulation/closed_loop.py`**: Implement the `ClosedLoopOrchestrator` tying Gate 5 pipeline to `robot_daemon` and `DynamicInterceptionController`.
4. **`run_sim.py`**: Update argument parser to accept `--mode d15-legacy`, `--mode gate5-sim`, `--mode closed-loop`.
5. **`tests/test_w6_closed_loop.py`**: Unit tests for `tool_rotation_from_grasp`, `ttg_ms` scheduling consistency, and closed-loop execution.
