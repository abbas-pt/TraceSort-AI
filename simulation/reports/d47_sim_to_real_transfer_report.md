# Gate 10: Sim-to-Real Transfer Report (Task D47)

**Author**: Abbas (Coding Agent)  
**Recipient**: Reza (Lead Systems Architect)  
**Date**: January 2, 2027  
**Status**: Completed — Ready for Handoff & Sign-Off

---

## 1. Executive Summary
Task D47 finalizes the **Sim-to-Real Transfer Calibration & Report** for Gate 10 of the TraceSortAI v3.4 roadmap (`Week 10: Docker, Sim-to-Real & Final Sign-Off`). This report consolidates physical transfer bounds, conveyor belt friction coefficients, vacuum switch & seal-loss probability models, Open Item #3 empirical calibration parameters, and CPU perception latency mitigations.

---

## 2. Sim-to-Real Transfer Matrix

| Simulation Assumption | Physical Hardware Risk | Mitigation & Calibrated Bound |
| :--- | :--- | :--- |
| **Conveyor Friction** (`mu_s = 0.50`, `mu_k = 0.35`) | Belt surface wear, slippage variations under heavy waste items. | Bounded between `[0.45, 0.55]` static and `[0.315, 0.385]` kinetic (`±10%` tolerance range). |
| **Vacuum Switch & Seal-Loss** | Instantaneous grip in PyBullet vs. pneumatic valve delay and partial seal leaks on irregular waste shapes. | Probabilistic seal-loss gate (`p <= 0.05`) combined with analog differential pressure switch threshold (`65.0 kPa`). |
| **Open Item #3 Grasp Weights & Parameters** | Heuristic defaults (`DEFAULT_WEIGHTS`) vs. physical grasp stability on diverse textures. | Calibrated height percentile (`92.5%` within `90–95%`), edge-distance ratio relative to pad diameter `D`, and non-negative composite weights `w1..w6`. |
| **Perception Latency** | Unquantized CPU two-stage perception latency (`~370.82–443.34 ms`) exceeds the `<= 50 ms` real-time cycle budget. | Mandated INT8 quantization, TensorRT acceleration, and dedicated GPU runtime deployment in Docker container (`D46`). |

---

## 3. Open Item #3 Calibration Summary
- **RGB-D Height Percentile**: Calibrated to `92.5%` (range: `90.0% – 95.0%`).
- **Edge-Distance Threshold**: Scaled relative to suction pad diameter `D` (`1.0` ratio factor, range: `0.5 – 1.5`).
- **Composite Grasp Scoring Weights (`w1..w6`)**: `(0.30, 0.25, 0.15, 0.15, 0.10, 0.05)`.

---

## 4. Verification & Sign-Off Readiness
- **Config file**: `configs/d47_sim_to_real_calibration.yaml`
- **Helper module**: `simulation/sim_to_real_calibration.py`
- **Test suite**: `tests/test_d47_sim_to_real.py` (fully passing)
- **Handoff status**: Fully prepared for Reza's review and Gate 10 final sign-off.
