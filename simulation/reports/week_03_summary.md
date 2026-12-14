# Week 3 Summary (Sprint D11–D15)

## 1. Completed Deliverables
- **D11:** 70/15/15 scene-disjoint dataset splits with SHA-256 and perceptual image hashing verification; resolved dashboard `data.yaml` leakage.
- **D12:** Focal loss configuration (`gamma = 2.0`, inverse frequency table) for YOLO11-OBB training.
- **D13:** Colab OBB training script and checkpointing every 5 epochs to Google Drive.
- **D14:** Interim OBB evaluation (`mAP@0.5 >= 80%`), grasp angle extraction from 4-corner OBB coordinates, and normalization fix.
- **D15:** End-to-end YOLO11-OBB and PyBullet robotics closed-loop integration, 5-stream workcell layout (Bins 1..4 + Bin 0 hazard bypass), camera capture, coordinate mapping, and JSONL telemetry persistence under `D:\TraceSort-Data\runs\d15_integration\`.

## 2. Exact pytest Pass Count
- **141+ tests passing** successfully across all test suites (`test_d01` through `test_d15`).

## 3. Contracts & Artifacts Ready for Handoff to Reza
- YOLO11-OBB detection records and v3.1 `PickAndPlaceCommand` contracts.
- Safety routing policy (hazard bypass into Bin 0, valid sort into Bins 1..4).
- Structured telemetry logs persisted at `D:\TraceSort-Data\runs\d15_integration\`.

## 4. Open Boundaries Deferred to Subsequent Weeks
- Week 4 (D16–D20): DLS IK solver (`<= 1 ms`), workspace reachability envelope (`R = 0.85 m`), moving-frame kinematics, and quintic spline trajectory planning.
