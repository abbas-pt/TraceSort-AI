# D22 Plan (Week 5 — Gate 5)

## Source of Truth
Appendix F of `tracesort_ai_agent_roadmap_v3_5_full_complete_lines_preserved.md` is the primary source of truth.

## D22 Tasks per Appendix F

| Task | Owner | Status | Deliverable | Acceptance |
|------|-------|--------|-------------|------------|
| Reprojection & PCA grasp test | Abbas | **Already complete** | `simulation/pca_grasp.py` | Reprojection mean < 1.0 mm, max ≤ 2.0 mm; 8-stage scoring verified |
| Config validation script | Reza | **TODO** | Schema validator for `config.yaml` | Zero parsing errors |

## Evidence: D22 (Abbas) Already Complete
Per `simulation/reports/week_05_summary.md`:
- Reprojection grid mean: 0.4491 mm, max: 0.8681 mm (PASS: mean < 1.0 mm, max ≤ 2.0 mm)
- PCA normal error: 0.66 deg (PASS: ≤ 12 deg)
- 178 descriptors produced across 60 frames (PASS: > 0)

## Mode B: Execute Reza's D22 (Config validation script → schema validator)

### FAR — File Addition Request for `simulation/config_validator.py`
1. **Exact relative path:** `simulation/config_validator.py`
2. **Concrete purpose:** Schema validator that reads `config.yaml`, parses it with PyYAML, validates it against `CalibrationArtifact.from_dict()`, and checks homography acceptance criteria (mean < 1.0 mm, max ≤ 2.0 mm). Output: zero parsing errors.
3. **Negative justification:** No existing file validates `config.yaml`. `CalibrationArtifact.from_dict()` provides schema validation but no standalone script exists to run it against `config.yaml`.
4. **Expected lifetime & cleanup:** Permanent project file; no cleanup planned.
5. **Risk analysis:** Low — reads and validates a YAML config file; no code execution; no system changes.

### Execution Steps
1. Create `simulation/config_validator.py` with `validate_config_yaml()` function and `main()` CLI
2. Run the validator against `config.yaml`
3. Verify zero parsing errors and homography acceptance
4. Run full test suite to confirm no regressions
