# D01-D05 readiness and handoff audit

Date: 2026-12-04
Audit scope: files currently present in this repository and roadmap v3.3.

## D01 constants and dataset split

The repository currently contains the PyBullet simulation only. It has no TACO images, `data.yaml`, train/validation/test manifests, or scene identifiers. Therefore the Abbas kinematics-constant audit can be read from `simulation/config.py`, but the Reza SHA-256 leakage report and any 70/15/15 split cannot be generated or certified from this checkout.

## D02 calibration

`simulation/calibration.py` now provides a four-point planar homography fit, pixel-to-belt projection, and plane-relative point height. A synthetic exact-geometry check produced mean and maximum reprojection errors of 0.0 mm. This verifies the solver implementation for that synthetic fixture only. No ArUco detections, camera calibration, noisy measurements, or independent validation points exist in the repository, so the roadmap's real calibration acceptance threshold is not signed off.

## D03 taxonomy and validation

`simulation/taxonomy.py` mirrors the dashboard's exact 18 labels and five output classes (`Glass`, `Metal`, `Paper`, `Plastic`, `Waste`), including the dashboard priority and grip-force tables. Waste remains a dashboard output and bypasses the roadmap's four physical bins. `simulation/contracts.py` provides runtime validation for the v3.1 pick and empty-bin payloads. The taxonomy handoff is aligned. The Reza-owned Pydantic v2 router remains outside this simulation workstream.

## D04-D05 command contract and integration

The local v3.1 command model was passed through a synthetic PET-bottle route and persisted to an in-memory SQLite database. This confirms the local taxonomy-to-command-to-persistence handoff shape. The production JSON Schema, Reza migrations/API, and shared FastAPI/robot-daemon IPC pipeline are not present, so D05's end-to-end team gate remains open.

## Gate status

The repository now has reusable calibration, dashboard-compatible taxonomy, command validation, and synthetic persistence components. Gate 1 remains open pending real dataset inputs for leakage checks, the production database/API implementation, and an integrated run against those team-owned interfaces.
