# D31 Suction Compliance Report (Week 7)

**Feature**: `023-d31-suction-compliance` | **Date**: 2026-12-25 | **JSON schema**: `1.0` | **Method**: probabilistic surface-quality gate (`C_flat`, `C_tilt`) + PyBullet constraint anchoring via the unchanged D08 `SuctionGripper` | **Owner**: Abbas (D31) | **Consumer**: Reza (D31 DB log)

## 1. Executive Summary
D31 adds `SuctionComplianceModel` in `simulation/suction_compliance.py`, an additive compliance layer over the unchanged D08 `SuctionGripper`. The model decides *whether* to anchor: it applies the D08 hard gate (`C_flat <= min_flatness` -> `FLATNESS_BELOW_MIN`, `C_tilt_rad >= max_tilt_rad` -> `TILT_ABOVE_MAX`), reports the D22-style clipped tilt cost `C_tilt` and the D08 `attachment_probability`, draws one seeded uniform `seal_sample` per attempt and then calls the D08 gripper once as `try_attach(object_id, 1.0, 0.0)` so the PyBullet `JOINT_FIXED` constraint is still created and removed by D08. Slip is the timestep-normalised hazard `1 - exp(-slip_hazard_per_s * (1 - p) * dt)` sampled per `step(dt)`; a slip releases the constraint and emits one `SLIP` record. Every assessment request, attempt, slip, release and anchor loss appends one fixed-key telemetry row for Reza's D31 DB log.

The deterministic probe verdict is **PASS** (seed `20261225`): `261` telemetry records, `209` attach attempts, `51` anchored attachments, `158` rejections (`2` flatness, `2` tilt, `154` seal-sample, `0` anchor), `1` slips, `50` releases, `0` anchor-lost events; `telemetry_sha256 = 80b5a62ef68c5f59d9fb62f157c8306b08f43aaa50d29ea7b6fd1eb3b89072eb`. Physics is 100% PyBullet terms (constraint anchoring); no fluid flow, air leakage or vacuum pressure dynamics are modelled (the physical vacuum switch is bounded to D47).

## 2. Model Parameters

| Parameter | Value |
|---|---|
| `min_flatness` (C_flat hard gate) | 0.6 |
| `max_tilt_rad` (C_tilt_rad hard gate, rad) | 0.5236 |
| `slip_hazard_per_s` (1/s) | 0.2 |
| Probe seed | `20261225` |
| Probe slip timestep `dt` (s) | 0.05 |
| Perfect-seal hold steps | 200 |
| Marginal sweep trials | 200 |
| Degraded attach attempts | 40 |
| Max slip-step budget | 4000 |
| Attachment probability | `p = ((C_flat - min_flatness) / (1 - min_flatness)) * (1 - C_tilt_rad / max_tilt_rad)` (D08 formula, clamped to `[0, 1]`, `0` outside the hard gate) |
| Clipped tilt cost | `C_tilt = min(1, C_tilt_rad / max_tilt_rad)` |
| Slip probability per step | `1 - exp(-slip_hazard_per_s * (1 - p) * dt)` |

## 3. Telemetry Schema
- **Payload keys**: `schema_version`, `config`, `summary`, `records`, `telemetry_sha256` (schema `1.0`; compact JSON, no trailing newline).
- **Record key order** (18 keys): `sequence`, `event`, `object_id`, `sim_time_s`, `C_flat`, `C_tilt_rad`, `C_tilt`, `attachment_probability`, `passes_hard_gate`, `gate_reason`, `seal_sample`, `attached`, `constraint_anchored`, `constraint_id`, `slip_hazard_per_s`, `slip_probability`, `slip_sample`, `dt_s`.
- **Events**: `ASSESS`, `ATTACH_ATTEMPT`, `SLIP`, `RELEASE`, `ANCHOR_LOST`.
- **Gate reasons**: `ACCEPTED`, `FLATNESS_BELOW_MIN`, `TILT_ABOVE_MAX`, `SEAL_SAMPLE_FAILED`, `ANCHOR_FAILED`, `ANCHORED`, `SLIP_DETECTED`, `RELEASED`, `ANCHOR_LOST`.
- **Digest**: `telemetry_sha256` = SHA-256 over the compact JSON of `records` only (`80b5a62ef68c5f59d9fb62f157c8306b08f43aaa50d29ea7b6fd1eb3b89072eb`).
- **Summary counters**: `record_count=261`, `assess_records=1`, `attach_attempts=209`, `attachments_anchored=51`, `attach_rejections=158`, `flatness_rejections=2`, `tilt_rejections=2`, `seal_sample_failures=154`, `anchor_failures=0`, `slips=1`, `releases=50`, `anchor_lost_events=0`.

## 4. Probe Matrix

| Scenario | Object | C_flat | C_tilt_rad | C_tilt | p_attach | Assessment gate | Attempt outcome | Seal sample | Attached | Anchored | Slip step | Steps |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `perfect_surface` | 101 | 1.00 | 0.0000 | 0.0000 | 1.000000 | ACCEPTED | ANCHORED | 0.891379 | True | True | n/a | 200 |
| `flatness_boundary` | 102 | 0.60 | 0.0000 | 0.0000 | 0.000000 | FLATNESS_BELOW_MIN | FLATNESS_BELOW_MIN | n/a | False | False | n/a | 0 |
| `flatness_below_min` | 103 | 0.55 | 0.0000 | 0.0000 | 0.000000 | FLATNESS_BELOW_MIN | FLATNESS_BELOW_MIN | n/a | False | False | n/a | 0 |
| `tilt_boundary` | 104 | 1.00 | 0.5236 | 1.0000 | 0.000000 | TILT_ABOVE_MAX | TILT_ABOVE_MAX | n/a | False | False | n/a | 0 |
| `tilt_beyond_max` | 105 | 1.00 | 0.7000 | 1.0000 | 0.000000 | TILT_ABOVE_MAX | TILT_ABOVE_MAX | n/a | False | False | n/a | 0 |
| `marginal_surface` | 200 | 0.80 | 0.2600 | 0.4966 | 0.251719 | ACCEPTED | SEAL_SAMPLE_FAILED | 0.884206 | False | False | n/a | 0 |
| `degraded_seal_slip` | 1003 | 0.75 | 0.1000 | 0.1910 | 0.303380 | ACCEPTED | ANCHORED | 0.175117 | True | True | 112 | 112 |

## 5. Probe Criteria & Verdict

| Criterion | Verdict | Evidence |
|---|---|---|
| `perfect_surface_accepts_and_anchors` | PASS | assessment=ACCEPTED probability=1.000000 C_tilt=0.000000; attempt=ANCHORED anchored=True steps=200 slip_step=None |
| `flatness_gate_named` | PASS | flatness_boundary: p=0.000 reason=FLATNESS_BELOW_MIN attached=False; flatness_below_min: p=0.000 reason=FLATNESS_BELOW_MIN attached=False |
| `tilt_gate_named` | PASS | tilt_boundary: p=0.000 C_tilt=1.000 reason=TILT_ABOVE_MAX attached=False; tilt_beyond_max: p=0.000 C_tilt=1.000 reason=TILT_ABOVE_MAX attached=False |
| `probability_matches_d08` | PASS | 300 grid points over 3 GripperConfig presets matched SuctionGripper.attachment_probability exactly |
| `probability_monotonic` | PASS | non-decreasing in C_flat and non-increasing in C_tilt_rad across the 10x10 grid of every preset |
| `marginal_sampling_matches_probability` | PASS | p=0.251719; anchored 49/200 = 0.245 over 200 seeded trials (tolerance 0.1); sample/probability consistency=True |
| `perfect_seal_never_slips` | PASS | slips=0, explicit releases=1 after 200 steps on object 101 |
| `degraded_seal_slips` | PASS | p=0.303380, slip_step=112, expected p_slip=0.00694199, recorded p_slip=0.006941987873247692 |
| `zero_hazard_never_slips` | PASS | slip_hazard_per_s=0.0, attached=True, slips=0 over 200 steps, still attached=True |
| `telemetry_deterministic` | PASS | seed=20261225, records=261, schema=1.0, digest=80b5a62ef68c5f59..., identical replay=True |
| `seed_changes_digest_not_gates` | PASS | seed 20261225 digest 80b5a62ef68c5f59... vs seed 20261226 digest 6bd6a7a8c7c723f3...; deterministic gate reasons identical=True |

**Probe verdict**: **PASS** (11/11 criteria passed).

## 6. Edge-Case Checks

| Edge case | How D31 pins it | Status |
|---|---|---|
| Exact flatness boundary (`C_flat = 0.60`) | probe `flatness_boundary`: `FLATNESS_BELOW_MIN`, `p = 0.0`, no seal sample, no anchor call | covered |
| Flatness below minimum (`C_flat = 0.55`) | probe `flatness_below_min`: `FLATNESS_BELOW_MIN` | covered |
| Exact tilt boundary (`C_tilt_rad = 0.5236`) | probe `tilt_boundary`: `TILT_ABOVE_MAX`, `C_tilt = 1.0` | covered |
| Tilt beyond max (`C_tilt_rad = 0.70`) | probe `tilt_beyond_max`: clipped `C_tilt = 1.0`, `p = 0.0` | covered |
| Invalid surface numbers (`NaN`, `inf`, out of range) | `ValueError` from the unchanged D08 `SurfaceQualityInput` before any record | covered |
| Perfect seal never slips | criterion `perfect_seal_never_slips` (200 steps, zero `SLIP` records) | covered |
| Degraded seal slips and releases the anchor | criterion `degraded_seal_slips` (`-expm1(-hazard * dt)` matched to 1e-12) | covered |
| Zero slip hazard (`slip_hazard_per_s = 0.0`) | criterion `zero_hazard_never_slips` (200 steps) | covered |
| Detached `step(dt)` / invalid `dt` | no sample drawn while detached; `ValueError`/`TypeError` while attached | covered |
| Second `attempt_attach` while attached | `RuntimeError`, no telemetry record | covered |
| Anchor backend returns `False` or raises | `ANCHOR_FAILED`, `attached=False`, `constraint_anchored=False` | covered |
| Backend without an integer constraint id | `attached=True`, `constraint_id=None` | covered |
| Release while detached | idempotent no-op (`False`), no record | covered |
| Anchor lost outside the model | `ANCHOR_LOST` record on the next `step`/attempt | covered |
| Seed sensitivity | criterion `seed_changes_digest_not_gates` | covered |

## 7. Pytest Verification
- `python -m pytest tests/test_d31_suction_compliance.py -q`: **64 passed** out of **64 collected**, 0 failures, 0 skipped.
- Scope statement: standard library plus the existing `simulation.sim_gripper` module consumed read-only; `pybullet` is reached only through the injected D08 `SuctionGripper` (live `DIRECT` client in the test module); no fluid/vacuum pressure dynamics, no SQLite database, no second picking arm, no new third-party dependency and no D32-D35 scope.
- JSON artifact: `runs/suction/d31_suction_compliance.json` (git-ignored, schema `1.0`).
- Protected files unchanged: `simulation/sim_gripper.py`, `simulation/train_obb.py`, `d13_yolo11_obb_colab.ipynb`, `simulation/paths.py`, `simulation/robot_daemon.py` and the completed D26-D30 modules, tests and reports.

## 8. Scope & Boundaries
- In scope: D31 suction compliance model (probabilistic surface-quality gate, slip logic, structured surface-quality telemetry, probe and evidence).
- Out of scope: fluid/vacuum pressure dynamics and the physical vacuum switch (D47), D32-D35 Week 7 work, `simulation/reports/week_07_summary.md` (after D35), Reza's database schema, `git commit`/`git push`.

