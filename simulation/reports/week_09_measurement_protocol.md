# Week 9 Measurement Protocol

**Document Version:** 1.0  
**Context:** Pre-Week 9 Audit & Track B Implementation Sign-off  
**Scope:** Standardized measurement protocol for simulation trials `D42` through `D45`.

---

## 1. Pick Success Definition & Taxonomy Separation
To account for sorting constraints and handling capabilities:
- **Pickable Items (`Streams 1..4`):** Suction-compatible categories (`rigid_plastics`, `soft_plastics`, `cardboard_paper`, `metals`).
- **Bypass / Residue (`Stream 0`):** `residue_debris` and any **suction-incompatible** items requiring belt bypass or manual sorting.

### Reported Metrics:
1. **Primary Metric (`routing_success_rate`):** Defined as the proportion of correct physical actuations — correct suction pick on pickable items (`1..4`) combined with correct belt bypass routing on residue/incompatible items (`0`).
2. **Secondary Metric (`raw_pick_rate`):** Defined as successful physical picks divided by total target objects (`picked / 100`).

---

## 2. Trial Structure & Operational Parameters
Trials execute under deterministic environmental configurations with fixed belt speeds:
- **`D42` (Nominal Speed):** Constant belt speed of **`0.25 m/s`**. Evaluates baseline two-stage OBB and classifier routing accuracy under standard operating conditions.
- **`D43` (High-Speed):** Elevated belt speed of **`0.40 m/s`**. Evaluates tracking robustness, dynamic grab-point prediction, and latency margins under high-speed conveyance.
- **`D44` (Clutter & Occlusion):** Multi-item overlapping batches featuring strict intersection-over-union (`IoU > 0.25`) rejection and non-maximum suppression handling.

---

## 3. Latency Reporting (`D45`)
Latency benchmarks distinguish between control pipeline execution and heavy neural network inference:
- **Gate 5 Scripted / Perception-Free Pipeline Latency:** Target `<= 50.0 ms` (evaluating kinematics, trajectory planning, and PLC handoff excluding raw perception inference).
- **Real Unquantized CPU Two-Stage Perception Latency:** Explicitly documented as a hardware/runtime risk:
  * **ONNX Runtime Backend:** `370.82 ms` mean total latency (`imgsz=320`).
  * **PyTorch Backend:** `443.34 ms` mean total latency (`imgsz=320`).
  * *Note:* Stage-2 `EfficientNet-B0` classification accounts for ~65% of execution time. Production deployment mandates future INT8 quantization, TensorRT export, or dedicated GPU acceleration.
