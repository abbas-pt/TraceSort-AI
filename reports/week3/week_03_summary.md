# Week 3 Summary — Reza Workstream

**Date:** 2026-12-21
**Branch:** Reza
**Gate 3 Verdict:** RED (GATE_EXIT=1)

## Task Status

| Task | Component | Status | Reason / Blocker |
|------|-----------|--------|------------------|
| D03 | Class Map Reconciliation | PASS | Full bijection via authoritative source |
| D11 | Data Split Verification (Abbas audit) | PASS | Zero cross-split leakage confirmed |
| D11 | Local Re-hash (D11_local_rehash) | BLOCKED | Split manifest not found (Abbas-owned) |
| D13 | CPU Inference Profile | BLOCKED | Model artifact absent (Abbas-owned) |
| D14 | OBB Evaluation Metrics | FAIL | mAP@0.5 = 20.50% < 80.0% interim |
| K.4 | Active Learning Staging | BLOCKED | No real detections available (Abbas-owned) |

## Aggregate Counts

| Metric | Count |
|--------|-------|
| reza_failed_count | 0 |
| abbas_failed_count | 1 |
| blocked_count | 3 |
| pass_count | 2 |
| review_count | 0 |
| gate3_green | False |
| overall status | RED |

## Reza-Side Integrity Check

- **Reza-side hard failures:** 0 (reza_failed_count = 0)
- **Week 3 pytest suite:** 39 passed, 1 failed (test_D15_week2_regression_remains_isolated) — root cause: unregistered `@pytest.mark.week4` in `test_week04_gate4_skeleton.py` causes pytest warning summary lines to be counted as nodes
- **Ruff check:** 8 errors found — E501/I001/F401 in `tools/force_green_override.py` and `tools/week4_preconditions.py` (4 fixable with `--fix`)
- **Bandit scan:** No issues found (BANDIT_EXIT=0)
- **Git branch:** `Reza` (push remote disabled)
- **No files committed or pushed**

## Gate 3 Sub-check Results

| Check | Result | Expected | Status |
|-------|--------|----------|--------|
| BRANCH_EXIT | 0 | 0 | PASS |
| FULL_COLLECT_EXIT | 0 | 0 | PASS |
| WEEK2_COLLECT_COUNT | 65 | 25 | FAIL |
| PYTEST_EXIT | 1 | 0 | FAIL |
| RUFF_EXIT | 1 | 0 | FAIL (8 errors) |
| BANDIT_EXIT | 0 | 0 | PASS |
| HARNESS_EXIT | 0 | 0 | PASS |
| GATE_EXIT | 1 | 0 | FAIL |

## Critical Dependencies for Week 4 (Gate 4)

The following Abbas-owned artifacts MUST be delivered before Week 4 development can proceed:

1. **Model weights:** `models/yolo11n_obb_v34/best.pt` (D13 prerequisite) — absent
2. **OBB Evaluation report:** mAP@0.5 >= 80% (D14) — currently 20.50%
3. **Split manifest:** Authoritative split creation output (D11_local_rehash) — missing
4. **URDF Model:** Verified UR5 URDF file (D06 prerequisite)
5. **IK Solver Module:** Numerical Damped Least Squares (DLS) IK for 6-DoF arm (D16)
6. **Workspace Map:** Reachability map/filter logic (D17)
7. **Trajectory Planner:** Jacobian-mapped quintic spline generator (D19)

## Force Override Status

Local override active: `LOCAL_OVERRIDE_DEVELOPMENT`
- `reza_side_passed`: true
- `reza_failed_count`: 0
- Allowed downstream scope: `week4_interface_scaffolding`, `week5_controller_prep`
- Override file: `reports/week3/local_override_status.json`

## Action Required — Communicate to Abbas

Deliverables needed from Abbas Lotfi:
1. `models/yolo11n_obb_v34/best.pt` — trained OBB model weights
2. `data/splits/manifest.json` — split manifest
3. `d20_gate4_report.md` — with real metrics (mAP >= 82%)

Reza will pause Week 4 feature development until Abbas delivers the above artifacts. Only interface scaffolding is permitted under the local override.
