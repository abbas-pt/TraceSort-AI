# TraceSort Audit Status — Days D01-D45 (Reza workstream)

Legend: `[x]` tick confirmed, `[ ]` tick missing, `[-]` Abbas dependency, `[?]` not judgeable.

## Week 1 — week1  (4/7 confirmed)

| Tick | Day | Gate | Task | Owner | Status | Detail |
|---|---|---|---|---|---|---|
| [x] | D01 | G1 | Leakage check (train/val/test overlap) | Reza | PASS |  |
| [-] | D01 | G1 | Abbas: simulation + homography | Abbas | XFAIL | Abbas upstream simulation/homography not handed off yet |
| [x] | D02 | G1 | DB migration 003_detections.sql | Reza | PASS |  |
| [x] | D03 | G1 | Pydantic stream schemas | Reza | PASS |  |
| [x] | D04 | G1 | Command contract v3.1 | Reza | PASS |  |
| [ ] | D04 | G1 | Supplemental K.4: mock simulator (JSON/WebSocket), D04-D10 | Reza | FAIL | deliverable not found, looked for: backend/mock_simulator.py / simulation/mock_sim.py / tools/mock_simulator.py / backend/services/mock_sim.py |
| [ ] | D05 | G1 | Weekly Gate 1 review report | Reza | FAIL | deliverable not found, looked for: reports/week1/gate1_review.md |

## Week 2 — week2  (4/5 confirmed)

| Tick | Day | Gate | Task | Owner | Status | Detail |
|---|---|---|---|---|---|---|
| [x] | D06 | G2 | Deadline queue dispatcher | Reza | PASS |  |
| [x] | D06 | G2 | Abbas: arm and gripper simulation | Abbas | PASS |  |
| [x] | D08 | G2 | Historical event API | Reza | PASS |  |
| [x] | D09 | G2 | Daemon IPC bridge | Reza | PASS |  |
| [ ] | D10 | G2 | Weekly Gate 2 review report | Reza | FAIL | deliverable not found, looked for: reports/week2/gate2_review.md / reports/week2/D10_gate2_review.md |

## Week 3 — week3  (2/7 confirmed)

| Tick | Day | Gate | Task | Owner | Status | Detail |
|---|---|---|---|---|---|---|
| [ ] | D11 | G3 | Split hash verification | Reza | FAIL | deliverable not found, looked for: reports/split_leakage_audit.md / data/leakage_hashes.sha256 / logs/split_verification.log |
| [-] | D11 | G3 | Abbas: OBB training and evaluation | Abbas | XFAIL | Abbas OBB weights not handed off yet |
| [x] | D12 | G3 | Automated validation harness | Reza | PASS |  |
| [ ] | D13 | G3 | CPU inference profile | Reza | FAIL | deliverable not found, looked for: reports/inference_profile.md / benchmarks/cpu_profile.json |
| [x] | D14 | G3 | Confusion matrix UI component | Reza | PASS |  |
| [ ] | D15 | G3 | Weekly Gate 3 review report | Reza | FAIL | deliverable not found, looked for: reports/week3/gate3_review.md / reports/week3/D15_gate3_review.md |
| [ ] | D15 | G4 | Supplemental K.4: active learning candidate caching, D15-D18 | Reza | FAIL | deliverable not found, looked for: backend/active_learning.py / backend/services/active_learning.py / backend/candidate_cache.py / backend/services/candidate_cache.py / backend/uncertainty.py |

## Week 4 — week4  (8/8 confirmed)

| Tick | Day | Gate | Task | Owner | Status | Detail |
|---|---|---|---|---|---|---|
| [x] | D16 | G4 | DLS IK pytest suite | Reza | PASS |  |
| [x] | D16 | G4 | IK tests use the correct solver signature | Reza | PASS |  |
| [x] | D16 | G4 | IK tests use joint_positions attribute | Reza | PASS |  |
| [x] | D16 | G4 | Abbas: kinematics and planner | Abbas | PASS |  |
| [x] | D17 | G4 | Unreachable target rejection | Reza | PASS |  |
| [x] | D18 | G4 | Belt jitter model | Reza | PASS |  |
| [x] | D19 | G4 | Trajectory viewer | Reza | PASS |  |
| [x] | D20 | G4 | Safety contract: no force-green override scripts | Reza | PASS |  |

## Week 5 — week5  (7/8 confirmed)

| Tick | Day | Gate | Task | Owner | Status | Detail |
|---|---|---|---|---|---|---|
| [x] | D21 | G5 | Config parameter store | Reza | PASS |  |
| [x] | D21 | G5 | Abbas: calibration and deadlines | Abbas | PASS |  |
| [x] | D22 | G5 | Config validation script | Reza | PASS |  |
| [x] | D23 | G5 | Asyncio event bus | Reza | PASS |  |
| [x] | D24 | G5 | Deadline priority queue | Reza | PASS |  |
| [x] | D24 | G5 | JWT env template with placeholder secret | Reza | PASS |  |
| [x] | D24 | G5 | Deadline queue unit tests | Reza | PASS |  |
| [ ] | D25 | G5 | Weekly Gate 5 review report | Reza | FAIL | deliverable not found, looked for: reports/week5/gate5_review.md / reports/week5/D25_gate5_review.md |

## Week 6 — week6  (4/8 confirmed)

| Tick | Day | Gate | Task | Owner | Status | Detail |
|---|---|---|---|---|---|---|
| [ ] | D26 | G6 | Final security audit report | Reza | FAIL | deliverable not found, looked for: reports/security_audit.md / reports/week6/security_audit.md / D30_SECURITY_SIGNOFF.md / backend/security.py |
| [-] | D26 | G6 | Abbas: secure socket deliverable | Abbas | XFAIL | Abbas secure socket not handed off yet |
| [x] | D27 | G6 | JWT integration tests | Reza | PASS |  |
| [x] | D27 | G6 | Queue/IPC sync tests | Reza | PASS |  |
| [x] | D28 | G6 | CORS and security headers | Reza | PASS |  |
| [x] | D29 | G6 | Bandit scan clean of HIGH/MEDIUM | Reza | PASS |  |
| [ ] | D29 | G6 | Ruff scan clean of E/F rules | Reza | FAIL | Unexpected UTF-8 BOM (decode using utf-8-sig): line 1 column 1 (char 0) |
| [ ] | D30 | G6 | Security sign-off | Reza | FAIL | deliverable not found, looked for: D30_SECURITY_SIGNOFF.md / reports/security_signoff.md |

## Week 7 — week7  (5/7 confirmed)

| Tick | Day | Gate | Task | Owner | Status | Detail |
|---|---|---|---|---|---|---|
| [x] | D31 | G7 | Force telemetry schema | Reza | PASS |  |
| [-] | D31 | G7 | Abbas: clutter spawner and secondary arm | Abbas | XFAIL | Abbas clutter spawner / secondary arm not handed off yet |
| [x] | D32 | G7 | Waste metadata catalog (10 items) | Reza | PASS |  |
| [x] | D33 | G7 | Clutter annotation parser | Reza | PASS |  |
| [x] | D34 | G7 | No-pick event schema | Reza | PASS |  |
| [ ] | D34 | G7 | No-pick logger API | Reza | FAIL | get_recent_rejections missing in no_pick_log.py assert 'get_recent_rejections' in '"""D34 No-Pick Event Logger for the backend.\n\nLogs no-pick / rejection events emitted by the priority queue\n(``bac...emove all logged events (primarily for test isolation)."""\n self._events.clear()\n self._sequenc |
| [x] | D35 | G7 | Weekly Gate 7 review report | Reza | PASS |  |

## Week 8 — week8  (2/9 confirmed)

| Tick | Day | Gate | Task | Owner | Status | Detail |
|---|---|---|---|---|---|---|
| [ ] | D36 | G8 | Live video WebRTC/WS player | Reza | FAIL | deliverable not found, looked for: frontend/src/components/LiveVideoPlayer.tsx / frontend/src/components/VideoPlayer.tsx / frontend/src/components/OperatorConsole.tsx / frontend/src/hooks/useLiveVideo.ts / backend/ws_video.py / backend/routes/video.py |
| [ ] | D36 | G8 | Supplemental K.4: operator relabeling UI (accept/relabel/reject), D36-D40 | Reza | FAIL | deliverable not found, looked for: frontend/src/components/RelabelPanel.tsx / frontend/src/components/RelabelQueue.tsx / frontend/src/components/OperatorRelabel.tsx / frontend/src/pages/Relabel.tsx / frontend/src/pages/ActiveLearning.tsx |
| [-] | D36 | G8 | Abbas: joint state stream at 30 Hz | Abbas | XFAIL | Abbas 30 Hz joint state stream not handed off yet |
| [ ] | D37 | G8 | Industrial OEE calculator (A/P/Q) | Reza | FAIL | deliverable not found, looked for: backend/oee.py / backend/services/oee.py / backend/oee_calculator.py / backend/analytics/oee.py / backend/metrics/oee.py |
| [x] | D38 | G8 | UI emergency controls: software E-stop works | Reza | PASS |  |
| [-] | D38 | G8 | Abbas: software E-stop interlock (velocity zeroing) | Abbas | XFAIL | Abbas velocity-zeroing hook not handed off yet |
| [ ] | D39 | G8 | Automated batch evaluator dashboard | Reza | FAIL | deliverable not found, looked for: frontend/src/components/BatchRunDashboard.tsx / frontend/src/components/BatchEvaluator.tsx / frontend/src/pages/BatchRuns.tsx / backend/batch_evaluator.py / backend/services/batch_evaluator.py |
| [x] | D40 | G8 | Operator console demo (live monitoring) | Reza | PASS |  |
| [ ] | D40 | G8 | Weekly Gate 8 review report | Abbas | FAIL | deliverable not found, looked for: reports/week8/gate8_review.md / reports/week8/D40_gate8_report.md / reports/week8/gate8_report.md |

## Week 9 — week9  (2/10 confirmed)

| Tick | Day | Gate | Task | Owner | Status | Detail |
|---|---|---|---|---|---|---|
| [x] | D41 | G9 | Automated trial logger | Reza | PASS |  |
| [x] | D41 | G9 | Trials schema (trials + trial_events) | Reza | PASS |  |
| [ ] | D41 | G9 | Supplemental K.4: Colab fine-tuning export package, D41-D45 | Reza | FAIL | deliverable not found, looked for: backend/services/colab_export.py / tools/colab_export.py / backend/active_learning/export.py / backend/colab_export.py |
| [-] | D41 | G9 | Abbas: 100-item packaging waste suite | Abbas | XFAIL | Abbas 100-item test suite not handed off yet |
| [ ] | D42 | G9 | Trial 1 OEE report (nominal, v_b = 0.25 m/s) | Reza | FAIL | deliverable not found, looked for: reports/week9/D42_OEE_REPORT.md / reports/week9/D42_TRIAL1_OEE.md / reports/week9/trial1_oee_report.md / reports/week9/D42_TRIAL_1_OEE_REPORT.md |
| [ ] | D43 | G9 | Trial 2 jitter report (latency audit) | Reza | FAIL | deliverable not found, looked for: reports/week9/D43_JITTER_REPORT.md / reports/week9/D43_LATENCY_AUDIT.md / reports/week9/trial2_jitter_report.md / reports/week9/D43_TRIAL2_JITTER.md |
| [ ] | D44 | G9 | False pick suppression log | Reza | FAIL | deliverable not found, looked for: backend/services/false_pick.py / backend/false_pick.py / backend/false_pick_suppression.py / backend/services/false_pick_guard.py |
| [ ] | D45 | G9 | Weekly Gate 9 review report | Reza | FAIL | deliverable not found, looked for: reports/week9/gate9_review.md / reports/week9/D45_GATE9_REVIEW.md / reports/week9/D45_gate9_report.md |
| [ ] | D45 | G9 | Gate 9 numbers: 300 cycles, >= 85 % pick success, <= 50 ms latency | Reza | FAIL | Gate 9 figure '300' not stated in week9 reports assert '300' in '\ufeff# d41 implementation plan — automated trial logger (week 9 / gate 9, reza)\n\n> **for agentic workers:** requir...iew the plan. does it capture what you want, and should i proceed with implementation (native, in this session)?**\ |
| [-] | D45 | G9 | Abbas: 300-cycle synthesis statistics | Abbas | XFAIL | Abbas 300-cycle aggregate statistics not handed off yet |

## Totals

- Reza tasks audited: 69
- Ticks confirmed: 38
- Ticks missing: 23
- Abbas dependencies (XFAIL): 8
- Not judgeable (SKIP): 0
