# D21 Plan (Week 5 — Gate 5)

## Source of Truth
Appendix F of `tracesort_ai_agent_roadmap_v3_5_full_complete_lines_preserved.md` is the primary source of truth.

## D21 Tasks per Appendix F

| Task | Owner | Status | Deliverable | Acceptance |
|------|-------|--------|-------------|------------|
| ArUco + RGB-D calibration | Abbas | **DONE** | `simulation/rgbd_calibration.py` | Homography mean < 1.0 mm, max <= 2.0 mm; plane πb calibrated |
| Config parameter store | Reza | **TODO** | `config.yaml` | Clean config parsing |

## Evidence: D21 (Abbas) Already Complete
Per `simulation/reports/week_05_summary.md`:
- Homography audit mean: 0.3965 mm, max: 0.7203 mm (PASS: mean < 1.0 mm, max <= 2.0 mm)
- Plane RMS: 0.3735 mm, confidence: 0.948 (PASS)
- `CalibrationArtifact` via `RGBDCalibrationEngine.build_artifact()` — ready for config.yaml export

## Mode B: Execute Reza's D21 (Config parameter store → config.yaml)

### FAR — File Addition Request for `config.yaml`
1. **Exact relative path:** `config.yaml` (project root)
2. **Concrete purpose:** Store D21 calibration matrix (homography H) and plane (πb) values for clean config parsing; serves as Reza's D21 deliverable consumed by Abbas in D22
3. **Negative justification:** No existing file serves this purpose. `simulation/config.py` has `SimulationConfig` (belt/robot physics params) but no calibration parameters. `CalibrationArtifact.to_yaml()` can generate the content but no `.yaml` file exists in the repo
4. **Expected lifetime & cleanup:** Permanent project configuration file; no cleanup planned
5. **Risk analysis:** Low — YAML config file with calibration data only; no code execution; parsing validated with PyYAML

### Execution Steps
1. Generate calibration data using `calibrate_gate5_scene()` from `simulation/gate5_pipeline.py`
2. Build `CalibrationArtifact` via `RGBDCalibrationEngine.build_artifact()`
3. Export to `config.yaml` using `CalibrationArtifact.to_yaml()`
4. Verify clean config parsing by reading `config.yaml` back with PyYAML
5. Verify the parsed structure matches `CalibrationArtifact` schema (camera, homography, belt_corners, plane, reprojection)

### Discrepancy Note
The user's stated Week 5 objectives list D21 as "Interception Deadline equations," but Appendix F (primary source of truth) places "Interception deadline" at D24 (Abbas), which is already implemented in `simulation/deadline_scheduler.py` and verified (197 queued / 81 rejected, deadline gating PASS). Per the instruction to strictly adhere to Appendix F, D21 work focuses on the calibration (done) + config.yaml store (this task).
