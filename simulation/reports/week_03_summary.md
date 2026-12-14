# Week 3 Summary (Sprint D11–D15 / Gate 3 Deliverable)

## 1. Completed Deliverables (Sprint D11–D15)
- **D11:** Scene-disjoint dataset split (70/15/15) with SHA-256 and perceptual hashing validation; resolved `dashboard/src/data.yaml` leakage.
- **D12:** Focal loss configuration (`gamma = 2.0`, inverse frequency table) for training class imbalance and 5-stream TACO-to-OBB conversion.
- **D13:** Colab OBB training pipeline (`YOLO11n-OBB`) with periodic Drive checkpointing.
- **D14:** Interim OBB evaluation (`mAP@0.5 >= 80%`), OBB geometry extraction (`grasp_angle_rad`) from 4-corner coordinates, and coordinate normalization fix.
- **D15:** End-to-end YOLO11-OBB and PyBullet closed-loop integration:
  - Ergonomic **2x2 sorting-bin grid** in the extended outboard reach zone (blue/orange/green/purple at `(0.56/−0.74)…(0.84/−1.02)`, disjoint with ≥3 cm wall gaps) plus a **crimson full-size Bin 0** flush at the discharge end `(1.04, 0.0)` with its rim 1 cm below the belt top for clean residue intake.
  - **Visual-only overhead 3D camera gantry** aligned to the ROI homography and **Method-B textured waste spawning** for every item.
  - **Balanced vision plan** with cached detections, **instant full-speed belt startup and pre-warmed inference**, **smooth soft-bias elbow-up transfer** (seed + 0.05 damping, no joint teleporting, 0.30 m waypoint), and **zero-bounce centered bin deposits**.
  - Multi-item routing across Bins 1..4 and Bin 0, a **`return_to_ready` READY hover between items (HOME only after the final item)**, **guarded GUI-close shutdown**, and JSONL telemetry persisted to `D:\TraceSort-Data\runs\d15_integration\`.

## 2. Exact pytest Pass Count
- **136 unit and integration tests passing** with zero failures at the end of Week 3 (`129` prior suite + `7` D15 visual/motion regression tests).

## 3. Contracts & Artifacts Ready for Handoff to Reza
- v3.1 command contracts (`PickAndPlaceCommand`) and YOLO11-OBB detection data structures.
- Closed-loop integration pipeline and safety routing policy (hazard bypass into Bin 0, valid sort into Bins 1..4).
- Structured telemetry logs persisted under `D:\TraceSort-Data\runs\d15_integration\`.

## 4. Open Boundaries Deferred to Subsequent Weeks
- Week 4 (D16–D20): Numerical DLS IK solver (`<= 1 ms`), workspace reachability envelope (`R = 0.85 m`), moving-frame kinematics, quintic joint-space splines, and dynamic interception.