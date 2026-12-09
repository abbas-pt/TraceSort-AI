# TraceSort AI — Abbas Coding Agent Roadmap (v3.4)

Personal, step-by-step execution specification for **Abbas Lotfi's** coding agent.

**This Markdown file is the sole authoritative project specification. All roadmap PDFs and earlier roadmap documents are deprecated and must be ignored.**

---

## 0. Agent Execution Protocol (Read First)

1. **How the user prompts you:** The user will attach this file and specify a Day ID (e.g., *"Implement my D01 task according to the roadmap"* or *"Build D16 and write pytest tests"*).
2. **Step-by-step discipline:** Implement **only** the requested day's deliverable and its acceptance criteria. Do not jump ahead to future weeks or refactor Reza's backend/database tasks unless explicitly asked.
3. **Test-Driven (`pytest`):** For every code task, create/update a `pytest` test file under `tests/` and verify it passes before finishing.
4. **Weekly Gate Verification:** At the end of every week (D05, D10, D15, D20, D25, D30, D35, D40, D45, D50), verify all acceptance criteria of that week's Gate before moving to the next week.
5. **Strict Scope Boundaries:**
   - **Budget = $0.00.** Everything is simulated in PyBullet on local laptops (+ free Google Colab T4 for training).
   - **Active scope = 2 arms** (1 primary UR5 picking arm + 1 secondary 6-DoF bin-emptying arm). **Never** build code or assets for a second picking arm.
   - **Physics lives 100% in PyBullet.** The RFTwin 3D scene (Weeks 7–8) is a read-only React Three Fiber visualization fed by WebSocket telemetry.
   - **Single SQLite database** managed by Reza's FastAPI backend. Never introduce a second database.

## 0.1 Agent Execution & Reporting Protocol (Binding for D11–D50)

The following rules govern all remaining roadmap tasks D11–D50 and take effect immediately.

### Automatic Weekly Summary Generation Rule

Upon completing and verifying the final task of a roadmap week (D05, D10, D15, D20, D25, D30, D35, D40, D45, or D50), generate `simulation/reports/week_XX_summary.md` before concluding that task's turn. `XX` is the zero-padded week number (for example, `week_03_summary.md`).

Every weekly summary must contain these four concise sections:

1. **Completed Deliverables** for that week.
2. **Exact pytest Pass Count**, based on the verification run.
3. **Contracts/Artifacts Ready for Handoff to Reza** for that week's Gate, distinguishing readiness from a handoff or integration that has not been verified.
4. **Open Boundaries Deferred to Subsequent Weeks**.

### Daily Task Execution Routing Rule (Spec Kit vs. Direct Implementation)

When instructed to start or execute a daily task Dxx, choose and follow its required track automatically; do not ask the user which workflow to use.

**Track A — Full 4-Step Spec Kit Lifecycle**: run `$speckit-specify` → `$speckit-plan` → `$speckit-tasks` → `$speckit-implement` plus `pytest`. This track is mandatory for new core subsystems and algorithms: **D11, D12, D13, D16, D17, D18, D19, D21, D22, D23, D26, D27, D28, D29, D31, D32, D33, D35, D36, D37, D38, D39, and D47**.

**Track B — Direct Implementation & Validation**: implement the requested code/tests or documentation directly and run `pytest`, skipping Spec Kit artifact generation. This track is mandatory for benchmarks, stress tests, tuning, documentation, and weekly integration Gate days: **D14, D15, D20, D24, D25, D30, D34, D40, D41, D42, D43, D44, D45, D46, D48, D49, and D50**.

---

## 1. Repositories, Local Windows Paths & `.gitignore`

> **Action for Abbas:** Replace `[PASTE_TRACESORT_AI_GITHUB_REPO_URL_HERE]` and `<YourUser>` once your GitHub repository and local folders are ready.

| Resource | URL / Local Windows Path | Notes |
|---|---|---|
| **TraceSort AI GitHub Repo** | `[PASTE_TRACESORT_AI_GITHUB_REPO_URL_HERE]` | Main team repo (paste URL after creating) |
| **RFTwin GitHub Repo** | `https://github.com/WayneChou-bot/RFTwin` | Reference structure & React Three Fiber code for W7–W8 3D scene |
| **Local Repo (128 GB SSD)** | `C:\Users\<YourUser>\Projects\TraceSort-AI` | OS, Git, Python interpreter, and lightweight source code **ONLY** |
| **Heavy Storage (932 GB HDD)** | `D:\TraceSort-Data\.venv` | Python virtual environment (keep off SSD!) |
| **Datasets & Checkpoints (HDD)** | `D:\TraceSort-Data\datasets\` and `D:\TraceSort-Data\checkpoints\` | TACO/TrashNet datasets, videos, `.pt`/`.onnx` weights |
| **Local RFTwin Clone (HDD)** | `D:\TraceSort-Data\external\RFTwin` | Reference clone (do not commit into main repo) |

### Required `.gitignore` Entries
Before committing any work, ensure `.gitignore` ignores heavy artifacts, virtual environments, secrets, and external reference clones:
```gitignore
# Environments & Secrets
.venv/
.env
*.env

# Heavy Data, Models & Media (stored on 932 GB HDD)
datasets/
data/
checkpoints/
*.pt
*.onnx
*.mp4
*.avi
*.bag

# External Reference Clones
external/
RFTwin/

# Python / Pytest / Cache
__pycache__/
*.pyc
.pytest_cache/
```

---

## 2. Abbas Technical Specifications & Constants

### Core Constants
| Item | Value |
|---|---|
| Conveyor | `L = 1.8 m`, `W = 0.5 m`, `v_b in [0.1, 0.5] m/s`, nominal `0.25 m/s`, tolerance `±2%` |
| Belt friction | `mu_s = 0.5`, `mu_k = 0.35` (active belt-velocity transport required in PyBullet) |
| Physics rate | `240 Hz` |
| UR5 parameters | `d1 = 0.089`, `a2 = 0.425`, `a3 = 0.392`, `d4 = 0.109`, `d5 = 0.095`, `d6 = 0.082` (m) |
| Reach filter | `R = 0.85 m` (operational workspace reachability filter, **not** link-length sum; verify in D17) |
| Bins | 4 sorting bins + residue. `N_max = 25` items. Emptying tilt `110 deg` over discharge chute |
| Homography | Mean reprojection error `< 1.0 mm`, max error `<= 2.0 mm` |
| Latency budgets | End-to-end pipeline `<= 50 ms`; single DLS IK solve `<= 1 ms`; IPC command round trip `<= 100 ms` (`IPC < 2 ms`) |
| OBB accuracy | Interim `mAP@0.5 >= 80%` (D14, Gate 3); final `mAP@0.5 >= 82%` (D20, Gate 4) |

### Perception & 8-Stage RGB-D / PCA Grasp Rules
- **Model:** `YOLO11n-OBB` trained on Google Colab (checkpoint every 5 epochs to Drive; CPU fallback: batch 4, imgsz 320, grad accum 8, frozen backbone).
- **5 Operational Streams:** `1: Rigid Plastics (Bin 1)`, `2: Soft Plastics (Bin 2)`, `3: Cardboard & Paper (Bin 3)`, `4: Metals (Bin 4)`, `0: Residue / Debris` (or `tau < 0.55` -> bypass).
- **Loss & Splits:** Focal loss (`gamma = 2.0`, `alpha_t = 1 / sqrt(N_t)`). Strict `70/15/15` scene-disjoint split verified with SHA-256 + Perceptual Image Hashing. Fix `dashboard/src/data.yaml` leakage (`train:` and `val:` both pointing to `images/train`).
- **Tangled Clusters:** Reject items with `IoU > 0.25`.
- **Grasp Orientation Rule:** **Never** send image angle `theta` directly to joint `J6`. Transform `theta` and 3D surface normal `n = [nx, ny, nz]` into `R_EE in SO(3)` in robot base frame `{R1}`, then solve full 6-DoF DLS IK.
- **OBB Center Rule:** OBB Center is **only an initial search seed**, never a forced fallback grasp point.
- **8-Stage RGB-D/PCA Pipeline:** (1) Homography `(X, Y)` only -> (2) Plane-relative `Z` (90th–95th percentile above belt plane) -> (3) Masked 3D point cloud (`h(P) > h_min`, visible points only) -> (4) Candidate generation (window >= pad diameter `D`) -> (5) Local PCA surface normal -> (6) 9-point rejection filter -> (7) Composite score `S = w1*C_contact + w2*C_flat + w3*C_depth + w4*C_edge + w5*C_clearance - w6*C_tilt` -> (8) No valid candidate = re-evaluate next frame / adjust timing / bypass to residue (never fall back to OBB Center).

### Kinematics, Suction & Secondary Arm Rules
- **URDF:** Convert `.xacro` via `xacro ur5.xacro > ur5.urdf` with relative `.stl`/`.dae` mesh paths. Verify link lengths, joint count/order/axes/limits, EE link, scale, inertia, collision geometry, and motion response in D06.
- **IK & Trajectory:** Numerical DLS IK (`<= 1 ms`). Constant-velocity interception `X_B(t) = X0 + v_b * (t - t0)`. Quintic joint-space splines with `qdot(0) = 0`, `qdot(t*) = J_pinv(q(t*)) * v_EE(t*)` (`v_EE = [v_b, 0, 0, 0, 0, 0]`), zero boundary accelerations.
- **Suction (Simulation):** Dynamic constraint anchoring + probabilistic surface-quality gate (`C_flat`, `C_tilt`). No fluid/vacuum physics in PyBullet; real vacuum switch validated only in D47.
- **Secondary 6-DoF Arm (D35):** Tilts bin `110 deg` over discharge chute when `N > 25`. Define Dual-Arm Interference Zone & deterministic fault recovery. Bin counter resets **only after confirmed completion**.
- **Transport Separation (Appendix K.2/K.3):** D09 **IPC bridge** carries JSON commands/receipts between FastAPI and PyBullet (`IPC < 2 ms`). **WebSocket (D36)** streams `30 Hz` joint telemetry to the dashboard and Abbas's RFTwin 3D scene.

### Command Contracts (Schema v3.1 — Interface with Reza)
- **Primary Pick (`PICK_AND_PLACE`):** Required fields: `schema_version ("3.1"), command_id, track_id, target_bin (1-4), grasp_position_mm {x,y,z}, grasp_normal {nx,ny,nz}, grasp_score [0,1], trigger_timestamp_ms, ttg_ms`.
- **Bin Evacuation (`EMPTY_BIN`):** `schema_version ("3.1"), command_id, action ("EMPTY_BIN"), target_bin, capacity_count (25), trigger_timestamp_ms`.

---

## 3. Abbas Open Engineering Items (Do Not Assume Resolved)

1. **Pre-D06:** Exact UR5 URDF repository URL, commit hash, source `.xacro`, and conversion command.
2. **Pre-D35:** Mechanical clearance, hinge axis, and full-bin payload verification for the 6-DoF secondary arm.
3. **D22 & D47:** Empirical calibration of RGB-D height percentile (90th–95th), edge-distance threshold relative to pad diameter `D`, and composite scoring weights `w1..w6`.

---

## 4. Abbas Daily Task Checklist (D01–D50)

Each line shows: `Day | Task | Acceptance | [Sync with Reza]`.

### Week 1 — Baseline, Homography & Conveyor (Gate 1)
- [ ] **D01** Kinematics and split audit — document all constants `[Share -> Reza; get D01 SHA-256 leakage report from Reza]`
- [ ] **D02** ArUco homography solver — mean `< 1.0 mm`, max `<= 2.0 mm` + `pytest` `[Share -> Reza]`
- [ ] **D03** Stream class router (5-stream taxonomy) — Pydantic router verified + `pytest` `[Share -> Reza for classes.py]`
- [ ] **D04** Conveyor URDF and active belt (`sim_conveyor.py`) — stable belt-velocity transport physics + `pytest` `[Share -> Reza; align with v3.1 JSON contract]`
- [ ] **D05** **(Both)** Pipeline integration & Gate 1 review — mock pipeline runs error-free `[Joint with Reza]`
  - **Gate 1 Check:** Relational schema applied; 0-byte files replaced; mock pipeline error-free.

### Week 2 — UR5 Arm, Suction & Robot Daemon (Gate 2)
- [ ] **D06** UR5 primary arm model (`sim_arm.py` + URDF log) — Open Item #1 logged; joints, axes, limits, inertia, collision & motion verified + `pytest` `[Share -> Reza]`
- [ ] **D07** Belt friction physics — realistic transport/slide (`mu_s = 0.5, mu_k = 0.35`) + `pytest` `[Share -> Reza]`
- [ ] **D08** Suction gripper model (`sim_gripper.py`) — constraint anchoring + probabilistic flatness/tilt gate verified + `pytest` `[Share -> Reza]`
- [ ] **D09** Virtual robot daemon — state machine verified, consumes v3.1 JSON + `pytest` `[Sync <-> Reza's D09 IPC bridge: IPC < 2 ms, RT <= 100 ms]`
- [ ] **D10** **(Both)** E2E simulation demo & Gate 2 review — full loop runs in sim `[Joint with Reza]`
  - **Gate 2 Check:** PyBullet loads verified UR5 URDF & conveyor; command round trip `<= 100 ms`.

### Week 3 — Disjoint Splits & Colab OBB Training (Gate 3)
- [ ] **D11** Disjoint split creation — 70/15/15 scene-disjoint, SHA-256 + perceptual hash, zero overlap + `pytest` `[Share manifests -> Reza for D11 verification]`
- [ ] **D12** Focal loss config — inverse frequency table (`gamma = 2.0`) + `pytest` `[Share -> Reza]`
- [ ] **D13** Colab OBB training — `YOLO11n-OBB` script, checkpoints saved to Drive every 5 epochs `[Share -> Reza]`
- [ ] **D14** Interim OBB evaluation — interim `mAP@0.5 >= 80%` `[Share logs/weights -> Reza for Confusion Matrix UI & Active Learning cache]`
- [ ] **D15** Gate 3 data review — zero leakage certified `[Joint with Reza for Gate 3]`
  - **Gate 3 Check:** Zero-leakage split certified; Colab OBB launched; interim `mAP@0.5 >= 80%`.

### Week 4 — DLS IK, Workspace & Dynamic Interception (Gate 4)
- [ ] **D16** UR5 numerical DLS IK solver — `<= 1 ms` per query + `pytest` `[Deliver -> Reza for D16 IK pytest suite]`
- [ ] **D17** Workspace envelope — `R = 0.85 m` reachability filter verified vs URDF, limits, obstacles + `pytest` `[Share -> Reza for D17 unreachable reject]`
- [ ] **D18** Moving-frame kinematics — accurate moving target tracking + `pytest` `[Sync <-> Reza's D18 belt velocity jitter]`
- [ ] **D19** Quintic spline planner (Jacobian-mapped) — jerk-bounded joint motion matching `v_b` + `pytest` `[Share trajectory points -> Reza for D19 viewer]`
- [ ] **D20** Dynamic interception & final OBB eval — robot touches moving box; final `mAP@0.5 >= 82%` `[Joint with Reza for Gate 4]`
  - **Gate 4 Check:** Final `mAP@0.5 >= 82%`; DLS IK `<= 1 ms`; robot touches moving box in PyBullet.

### Week 5 — Calibration, RGB-D/PCA Grasp & Deadlines (Gate 5)
- [ ] **D21** ArUco + RGB-D calibration — 4-corner `(X, Y)` + plane-relative `Z` calibrated + `pytest` `[Share -> Reza for config.yaml]`
- [ ] **D22** Reprojection & PCA grasp test — mean `< 1.0 mm`, max `<= 2.0 mm`; 8-stage scoring verified (Open Item #3 init) + `pytest` `[Share -> Reza]`
- [ ] **D23** ByteTrack state filter — stable ID assignment in metric coords + `pytest` `[Share -> Reza for D23 Event Bus]`
- [ ] **D24** Interception deadline equations — urgency sorting math + `pytest` `[Deliver -> Reza for D24 Priority Queue]`
- [ ] **D25** Mid-point milestone — full integrated run at `>= 20 FPS` `[Joint with Reza for Gate 5]`
  - **Gate 5 Check:** Homography `< 1.0 mm` mean (`<= 2.0 mm` max); RGB-D/PCA grasp verified; urgency queue + `.env` JWT active.

### Week 6 — Security Hardening & Burst Testing (Gate 6)
- [ ] **D26** Secure socket binding — all PyBullet sockets restricted to `localhost` + `pytest` `[Sync <-> Reza's D26 security audit]`
- [ ] **D27** Safe sim pause hook — clean state suspend/resume + `pytest` `[Share -> Reza]`
- [ ] **D28** Sim memory profiling — zero memory leaks `[Share -> Reza]`
- [ ] **D29** 100-item ingestion burst — burst test runner passes cleanly `[Sync <-> Reza's queue]`
- [ ] **D30** Weekly Gate 6 review — sign Gate 6 report `[Abbas leads Gate 6; receive Reza's Security Sign-Off]`
  - **Gate 6 Check:** Security audit & Bandit/Ruff clean; JWT finalized; 100-item burst without memory leaks.

### Week 7 — Clutter Physics, 6-DoF Emptying Arm & RFTwin Start (Gate 7)
- [ ] **D31–D40** **[Appendix K.4 Parallel]** Factory 3D scene & dynamic environment (`RFTwin` / React Three Fiber, `https://github.com/WayneChou-bot/RFTwin`) — front-end visualization only, 100% physics in PyBullet, connects to D36 30 Hz WS `[Sync <-> Reza for React integration]`
- [ ] **D31** Suction compliance model — surface-quality telemetry & slip logic verified + `pytest` `[Share -> Reza for D31 DB log]`
- [ ] **D32** 10 waste-item URDFs — rigid, crushed, deformed packaging items `[Share specs -> Reza for D32 catalog]`
- [ ] **D33** Clutter and tangle spawner — overlapping waste pairs + `pytest` `[Share -> Reza]`
- [ ] **D34** IoU overlap rejector (`> 0.25`) — tangled items rejected cleanly + `pytest` `[Share -> Reza for D34 No-Pick logging]`
- [ ] **D35** 6-DoF secondary arm evacuation — dumps bin (`110 deg`) over discharge chute; counter resets only post-confirmation; interference zone & fault policy verified (Open Item #2) + `pytest` `[Share evac logs -> Reza for Gate 7]`
  - **Gate 7 Check:** Picks isolated items; rejects tangled clusters (`IoU > 0.25`); 6-DoF arm dumps full bin with post-confirmation counter reset.

### Week 8 — 30 Hz Joint Stream, E-Stop & RFTwin Integration (Gate 8)
- [ ] **D36** Robot joint-state stream — WebSocket joint angles at `30 Hz` + `pytest` `[Deliver -> Reza (switches UI from Mock to live PyBullet) & feed RFTwin 3D scene]`
- [ ] **D37** Operational cycle metric — cycle duration stats exposed in API + `pytest` `[Share -> Reza for OEE Calculator]`
- [ ] **D38** Software E-stop interlock — PyBullet velocity zeroing hook, immediate motion halt + `pytest` `[Sync <-> Reza's D38 UI E-stop]`
- [ ] **D39** Headless sim batch API — headless batch runner + `pytest` `[Deliver -> Reza for D39 Batch Evaluator]`
- [ ] **D40** Weekly Gate 8 review — sign Gate 8 report `[Abbas leads Gate 8; joint with Reza's Operator Console Demo]`
  - **Gate 8 Check:** React dashboard + RFTwin 3D scene show live video, 30 Hz joint stream, OEE, working software E-stop.

### Week 9 — 300-Cycle Validation Trials (Gate 9)
- [ ] **D41** 100-item test suite — balanced suite across streams `[Sync <-> Reza's D41 Trial Logger]`
- [ ] **D42** Trial run 1: nominal (`v_b = 0.25 m/s`) — simulated pick success `>= 85%` `[Share -> Reza for OEE report]`
- [ ] **D43** Trial run 2: high speed (`v_b = 0.40 m/s`) — interception accuracy verified `[Share -> Reza for latency/jitter report]`
- [ ] **D44** Trial run 3: clutter (touching items) — clutter handling pass `[Share -> Reza for false-pick suppression]`
- [ ] **D45** 300-cycle synthesis — mean accuracy `>= 85%`, mean latency `<= 50 ms` `[Joint with Reza for Gate 9]`
  - **Gate 9 Check:** 300 trial cycles; pick success `>= 85%`; mean end-to-end latency `<= 50 ms`.

### Week 10 — Docker, Sim-to-Real & Final Sign-Off (Gate 10)
- [ ] **D46** Headless sim container — PyBullet container runs in CI `[Sync <-> Reza's docker-compose.yml]`
- [ ] **D47** Sim-to-Real transfer report — physical vacuum switch, seal-loss, friction bounds & Open Item #3 weights calibrated `[Share -> Reza]`
- [ ] **D48** Split-screen demo video — 1080p footage `[Deliver -> Reza for D48 UI Telemetry Overlay]`
- [ ] **D49** **(Both)** Code cleanup, freeze & pre-submission audit — zero lint/type errors `[Joint with Reza]`
- [ ] **D50** **(Both)** Final Gate 10 sign-off — full deliverables pass on clean PC `[Joint with Reza]`
  - **Gate 10 Check:** Final dossier, Sim-to-Real report, 1080p demo, Docker Compose validated on clean PC.
