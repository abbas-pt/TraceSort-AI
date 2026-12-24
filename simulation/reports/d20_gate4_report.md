# D20 Gate 4 Report - Dynamic Interception & Final OBB Evaluation

**Task**: D20 - dynamic interception in headless PyBullet + final `mAP@0.5 >= 82%` evaluation
**Modules**: `simulation/dynamic_interception.py`, `simulation/eval_obb_final.py`
**Tests**: `tests/test_d20_dynamic_interception.py`

## Gate 4 criteria

| Criterion | Requirement | Evidence | Status |
|---|---|---|---|
| D16 numerical DLS IK | `<= 1 ms` per solve | `simulation/ik_dls.py` + `tests/test_d16_dls_ik.py` | COMPLETE |
| D17 workspace envelope | `R = 0.85 m`, obstacles, unreachable reject | `simulation/workspace.py` + `tests/test_d17_workspace.py` | COMPLETE |
| D18 moving-frame kinematics | moving target tracking + belt jitter | `simulation/moving_frame.py` + `tests/test_d18_moving_frame.py` | COMPLETE |
| D19 quintic planner | Jacobian-mapped `v_b` terminal velocity | `simulation/quintic_planner.py` + `tests/test_d19_quintic_planner.py` | COMPLETE |
| D20 dynamic interception | robot touches a moving box in PyBullet | `simulation/dynamic_interception.py` + nominal/jitter trials | COMPLETE |
| Final OBB accuracy | `mAP@0.5 >= 82.00%` | 20.50% measured | FAIL |
| Provenance | trained weights, not a mock run | `yolo11n_obb_v34_weights` (`is_mock=false`) | PASS |
| Project regression suite | zero failures | 235 passed / 0 failed | PASS |

## Final OBB `mAP@0.5` evaluation

- Overall `mAP@0.5`: **20.50%** (threshold 82.00%)
- IoU threshold: 0.50
- Provenance: `yolo11n_obb_v34_weights` (`is_mock = false`)
- Weights: `D:\TraceSort-Data\models\yolo11n_obb_v34\best.pt`
- Dataset: `D:\TraceSort-Data\datasets\taco_v34\obb`
- Samples: 225 | ground truths: 699 | predictions: 3677

| Class | AP@0.5 | GT | Predictions | TP | FP |
|---|---|---|---|---|---|
| 0: residue_debris | 8.70% | 257 | 2058 | 78 | 1980 |
| 1: rigid_plastics | 25.66% | 174 | 585 | 70 | 515 |
| 2: soft_plastics | 20.64% | 118 | 611 | 52 | 559 |
| 3: cardboard_paper | 17.61% | 66 | 204 | 24 | 180 |
| 4: metals | 29.88% | 84 | 219 | 33 | 186 |

## Moving-box interception evidence

| Measurement | Value |
|---|---|
| Trial success | True |
| Outcome phase | DEPOSITED |
| Contact time | 2.0416666666666665 s |
| Minimum EE-to-grasp distance | 0.00335731152266917 m |
| Contact belt position | 0.1847951768449734 m |
| Suction-pad contact points | 1 |
| Suction grasp acquired | True |
| Deposit verified | True |
| Target bin | 1 |
| Belt command range | 0.25 .. 0.25 m/s |
| Jitter trial success | True |
| Jitter minimum distance | 0.004535371023597182 m |
| Jitter belt range | 0.245 .. 0.255 m/s |
| Telemetry JSONL | D:\TraceSort-Data\runs\d20_interception\d20_dynamic_interception.jsonl |

## Gate 4 decision

**FAIL** - measured mAP@0.5 = 20.50% (threshold 82.00%); accuracy shortfall 61.50%; provenance verified (yolo11n_obb_v34_weights)

## Pytest evidence

- `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q`: **235 passed**, 0 failed, 0 skipped

## Handoff to Reza

- `simulation/dynamic_interception.py`: closed-loop D18 -> D17 -> D16 -> D19 interception controller, structured rejections and JSONL telemetry.
- `simulation/eval_obb_final.py`: rotated-IoU OBB evaluator, Gate 4 gate logic, report writers and the real/fallback provenance contract.
- `tests/test_d20_dynamic_interception.py`: D20 acceptance suite.
- `simulation/reports/week_04_summary.md`: Week 4 Gate summary.

## Notes

- Gate 4 accuracy criterion is NOT met: the yolo11n_obb_v34 checkpoint measures 20.50% mAP@0.5 on the 225-image val split with real weights and real labels. Ultralytics model.val() independently reports 24.81% mAP50 for the same checkpoint, confirming the shortfall is a checkpoint-quality issue, not a harness issue. A retrained D13 checkpoint is required before the 82% sign-off.
- Interception evidence: the nominal and +-2% belt-jitter trials both reached contact, acquired suction and deposited the moving box; JSONL telemetry lives under D:\TraceSort-Data\runs\d20_interception\.
- Deterministic harness self-check (is_mock=true, NOT model evidence): 88.32% mAP@0.5 on the synthetic harness set; the gate correctly rejects its provenance.
