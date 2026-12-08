# D01-D05 readiness and handoff audit

Date: 2026-12-08
Authoritative specification: `tracesort_ai_abbas_coding_agent_roadmap_v3_4.md` only. Roadmap PDFs and earlier roadmaps are deprecated and ignored.
Scope: Abbas's locally verifiable D01-D05 deliverables; Reza-owned artifacts are not certified here.

## D01 — Constants and dataset split audit

The simulation configuration records the conveyor geometry and operating point, belt friction, 240 Hz time step, and four physical sorting bins. The remaining v3.4 core constants are recorded here for handoff:

| Parameter | v3.4 value |
|---|---:|
| Conveyor length / width | 1.8 m / 0.5 m |
| Belt speed range / nominal / tolerance | 0.1–0.5 m/s / 0.25 m/s / ±2% |
| Static / kinetic belt friction | 0.5 / 0.35 |
| Physics rate | 240 Hz |
| UR5 dimensions | `d1 = 0.089`, `a2 = 0.425`, `a3 = 0.392`, `d4 = 0.109`, `d5 = 0.095`, `d6 = 0.082` m |
| Operational reachability filter | `R = 0.85 m` (not the sum of link lengths) |
| Sorting capacity / emptying tilt | 4 bins, `N_max = 25`, 110 deg |
| Homography error | mean `< 1.0 mm`, maximum `<= 2.0 mm` |
| Pipeline / DLS IK / command round trip | `<= 50 ms` / `<= 1 ms` / `<= 100 ms` |
| Interim / final OBB mAP@0.5 | `>= 80%` / `>= 82%` |

No dataset, split manifests, or SHA-256 leakage report from Reza is present in this checkout. **Reza's D01 SHA-256 leakage report is not present; the dataset split is not certified.** A local configuration test does not substitute for that external evidence.

## D02 — Homography calibration

`simulation/calibration.py` fits a four-point planar homography, projects image coordinates to belt coordinates, and computes plane-relative height. The pytest suite checks the solver against exact synthetic four-corner geometry and the roadmap's `< 1.0 mm` mean / `<= 2.0 mm` maximum thresholds. No ArUco detections, camera capture, or independent measured validation points are present, so physical calibration remains unverified.

## D03 — Five-stream routing

The local router uses v3.4 stream IDs with the requested output labels: **1 Rigid Plastic → Bin 1; 2 Soft Plastic → Bin 2; 3 Cardboard/Paper → Bin 3; 4 Metal → Bin 4; 0 Residue → no bin**. Broken glass is residue. Confidence below `0.55` bypasses actuation (`None`). Unknown labels default to residue. The simulation tests cover the local mapping and bypass behavior. Reza's separately owned Pydantic router is outside this audit.

## D04-D05 — Command contract and local pipeline

The simulation retains the v3.1 pick and empty-bin command contract. Tests check required command fields, four-bin bounds, score validation, and empty-bin payload validation. `run_synthetic_pipeline` sends a synthetic bottle through Stream 1 to Bin 1 and exercises the local mock persistence path; residue and low-confidence detections are not sent to a picking bin. This verifies the local mock pipeline only. The shared FastAPI/robot-daemon integration and Reza-owned production database/API are not present, so the joint Gate 1 handoff is still open.

## Gate 1 status

Local taxonomy, command validation, and mock-pipeline checks are covered by pytest. Gate 1 is **not fully signed off**: the external split/leakage report and integrated run against team-owned interfaces are outstanding.

## D06-D07 cross-check

The D06 UR5 source URL, commit, source xacro, and conversion record are logged in `simulation/assets/ur5_source.txt`. The pytest suite loads the model in PyBullet DIRECT, checks six revolute joints, axes, limits, link dimensions, moving-link inertia and collision geometry, and verifies commanded motion. Massless fixed-frame links are represented with explicit zero-mass inertials so PyBullet does not substitute default mass/inertia values.

The conveyor URDF now declares a zero-mass static inertial block. D07 tests step the PyBullet workcell at 0.10, 0.25, and 0.50 m/s and check item transport within the roadmap's ±2% tolerance. The prior measured one-box results are recorded in `gate2_d06_d07.md`; the new automated checks are not a substitute for broader materials, jitter, payload, or clutter validation.
