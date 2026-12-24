# TraceSort AI — Agent Roadmap (v3.5 · Final Reconciled Edition)

Markdown companion of `TraceSort_AI_Engineering_Roadmap_v3.5_Full.pdf`
(10-week plan; Date of Compilation: December 6, 2026).

> **Precedence (companion meta-rule):** The PDF is the authoritative document.
> If this file and the PDF differ, the PDF wins.

- **Version:** 3.5 (Final Reconciled Edition) — Supersedes v3.4 & Integrates v3.5 Audit Addendum.
- **Document classification:** Technical Roadmap & System Execution Dossier.
- **Methodological standards:** ISO 10218-1/2, ISO/TS 15066, RIA TR R15.306, IEEE Industrial Robotics.
- **Budget baseline:** exactly $0.00 incremental capital expenditure (zero hardware purchases).
- **Workflow architecture:** Google Colab (training/OBB) + local laptops (inference/Arduino/UI).

### Edition v3.5 Release Note — Six Post-Audit Amendments

This comprehensive edition preserves the complete v3.4 specification and merges Abbas Lotfi's
post-audit amendments:
1. Refutation of the false root-cause claim regarding `simulation/inference_obb.py` (line 309).
2. Active model migration from `YOLO11n-OBB` (20.50% D20 / 24.81% `model.val()`) to
   **`YOLO26s-OBB`** (~30% mAP@0.5 on TACO alone).
3. Replacement of unsupported `fl_gamma` with **class weighting / custom loss**.
4. Combined **TACO + ZeroWaste + synthetic conveyor-belt data** strategy.
5. **Provisional / Conditional Gate 4** protocol prohibiting force-override bypass scripts.
6. **Skill / MCP** pipeline automation boundaries.

---

## 0. Immediate Technical Fix & Mandatory Agent Safety Contract

Non-negotiable requirements enforced throughout:

- Every week ends with the full mandatory **PowerShell/pnpm gate**.
- Absolutely nothing goes to GitHub (no push, remote commit, PR, release, gist, uploaded artifact).
- All work, fixes, tests, artifacts, temp files, and validation stay inside the project root.
- No system/Windows file changes; no edits to the user-managed global OpenCode config.
- No unnecessary files; every new file needs a written **File Addition Request (FAR)**.
- Skills and agents are process aids; they never override the safety contract. **The gate is the law.**
- Rules are delivered at the start of every week; compliance is reported at the end of every week.
- Agent interactions follow Dual-Mode Operation (§0.2) and deterministic validation scripts to
  prevent micro-loops and analysis paralysis.

### 0.1 Resolved environment, paths, repository branch & virtual environment

| Parameter | Resolved value | Strict operational requirement |
|---|---|---|
| Project root (`<PROJECT_ROOT>`) | `D:\Machine learning\TraceSort\Main project` | Resolved strictly at session start. All engineering, scripts, tests, source files, and validation must occur strictly inside this root. |
| Prerequisites root (P0) | `D:\prerequisite` | All prerequisite tools, runtimes, model weights, and external SDKs must be installed strictly inside `D:\prerequisite`. Global/OS installers prohibited. |
| Exclusive Git branch & URL | Branch: `Reza` — https://github.com/abbas-pt/TraceSort-AI/tree/Reza | All work, code changes, documentation updates, and user-approved local commits take place exclusively on the `Reza` branch. Do not use or modify `master` or any other branch. |
| Python environment | Isolated `.venv` | All package installations and script executions must run inside an isolated `.venv` so no system or project directories are damaged. |

### 0.2 Dual-Mode Operation, File Addition Request (FAR) & weekly gate protocol

**Dual-Mode Operation**
- **Mode A (Plan/Audit):** read-only exploration, architecture analysis, diff generation, gate
  definition. No source files modified.
- **Mode B (Execute/Validate):** atomic implementation and execution of deterministic
  PowerShell/pnpm scripts. Open-ended micro-loops are prohibited.

**FAR — every proposed file creation requires an explicit request containing:**
1. Exact relative path (target project location).
2. Concrete purpose (direct architectural necessity).
3. Negative justification (why no existing file can serve).
4. Expected lifetime & cleanup (immediate purge date).
5. Risk analysis (potential regression vectors).

### 0.3 Mandatory Agent Safety Contract (give to the agent before any weekly work; repeat weekly)

```text
TraceSort-AI — Final Week-by-Week Execution Roadmap
YOU ARE WORKING ON TraceSort-AI.
PROJECT ROOT: D:\Machine learning\TraceSort\Main project (resolved at session start; see §0.1)
PREREQUISITES DIRECTORY (P0): D:\prerequisite
EXCLUSIVE REPOSITORY BRANCH: Reza (https://github.com/abbas-pt/TraceSort-AI/tree/Reza)
PYTHON ENVIRONMENT: Isolated .venv virtual environment only
ALL WORK MUST HAPPEN INSIDE THIS PROJECT ROOT.
```

**ABSOLUTE RULES:**
1. Do not modify anything outside the project root.
2. Do not modify Windows system files.
3. Do not modify files under `C:\Windows`, `C:\Program Files`, `C:\Program Files (x86)`,
   `System32`, `SysWOW64`, drivers, services, registry, hosts file, firewall rules, Group Policy,
   or any OS-managed location.
4. Do not delete, move, rename, or edit operating-system files.
5. Do not run administrative escalation unless explicitly approved by the user.
6. Do not run destructive commands outside the project root.
7. Do not use `sudo`, `runas`, `takeown`, `icacls`, `diskpart`, `format`, or equivalent
   privileged/system-modifying commands.
8. Do not push to GitHub.
9. Do not create remote branches.
10. Do not open pull requests.
11. Do not create releases.
12. Do not upload artifacts to GitHub, gists, clouds, or external services.
13. Do not place anything in GitHub unless the user explicitly approves a separate publishing step.
14. Local commits are allowed only after the end-of-week gate is fully green and only if the user
    explicitly permits local committing. Otherwise leave changes local and report them.
15. Do not add unnecessary files.
16. Before creating any new file, state: exact path, purpose, why an existing file cannot be used,
    expected lifetime, cleanup plan, risk introduced.
17. If the justification is weak, do not create the file.
18. Do not leave temporary audit dumps, logs, backups, scratch files, or generated artifacts in the
    project root.
19. If a temporary file is unavoidable, place it under an ignored directory such as `.tmp/`, delete
    it immediately after use, and report its removal.
20. Do not install global packages automatically.
21. Do not run global installers automatically.
22. If a required tool is missing, stop and report it. Installation is a separate user-approved
    prerequisite task (P0).
23. Do not modify generated `public/knowledge/specs.json` directly. Edit `docs/specs/*.yaml`,
    then rebuild.
24. Do not fabricate test results.
25. Do not claim a task is complete until the full end-of-week gate passes.
26. If any check fails, the week is not complete.
27. If any check fails, do not proceed to the next week.
28. All fixes must be made inside the project root.
29. All validation must be run from the project root.
30. Report: files changed/added/deleted; nothing outside root touched; no system/Windows files
    touched; nothing pushed to GitHub; no unnecessary files remain.
31. Do not edit the global OpenCode config (`<USER_HOME>\.config\opencode\`). It is user-managed
    prerequisite territory (P0).
32. Skills and agents are process aids. They never override this contract.

**End-of-Week Compliance Protocol:** every week concludes with an explicit verification summary
confirming that all 32 contract rules were honored, zero remote Git interactions took place, and
the automated test suite/gate passed completely.

---

## 1. Executive summary and explicit arm-on-conveyor scope

TraceSort AI is an applied systems-engineering initiative for real-time municipal/commercial solid
packaging waste sorting. Industrial Material Recovery Facilities (MRFs) require automated
interception of heterogeneous recyclables under continuous transport motion.

Build a fully synchronized **software-in-the-loop** sorting simulation:

```text
video / RGB-D frame -> YOLO26s-OBB detection -> ByteTrack tracking
  -> planar homography (X, Y) + RGB-D/PCA 3D suction pose
  -> Jacobian-mapped quintic-spline interception
  -> primary UR5 arm pick-and-place into 4 bins
  -> secondary 6-DoF arm bin evacuation trigger
  -> persistent SQLite logging + React dashboard monitoring
```

**Hard constraints**
- Budget is exactly **$0.00**. No hardware purchases. All robotics, conveyors, grippers and spatial
  physics run in **PyBullet** on local laptops.
- **Active scope = 2 arms:** one primary 6-DoF UR5-topology picking arm and one secondary 6-DoF
  bin-emptying arm. The long-term concept has 3 arms (two picking + one bin-emptying); the
  **second picking arm is out of scope** — zero code or simulation assets for it in Weeks 1–10.
- Training on Google Colab (free T4); local laptops run inference, calibration, Arduino serial, UI.
- Drives: 128 GB SSD for OS, core build tools (Git, Python interpreter) and repo code only;
  932 GB HDD for `.venv/`, raw TACO/ZeroWaste/TrashNet datasets, benchmark videos, active-learning
  caches, model checkpoint archives.
- Explicitly excluded: Jetson Orin Nano / Raspberry Pi + Hailo / TensorRT, multi-site cloud fleet
  management, enterprise BI, NIR sensors, buying arms or conveyors.

**10-week stage-gate target:** 100 standardized waste items / 300 trial cycles, ≥ 85% nominal
simulated pick-success/diversion accuracy, ≤ 50 ms mean end-to-end pipeline latency, zero
database/dataset leakage, > 80% OEE.

### Team

| Person | Role | Owns |
|---|---|---|
| Abbas Lotfi | Robotics, YOLO26s-OBB vision, kinematics, RGB-D grasp selection, PyBullet physics simulation | Perception & grasp tier, simulation & actuation tier, embedded serial bring-up, Factory 3D scene (RFTwin / React Three Fiber) |
| Reza Esmaeili Mood | Platform architecture, Integration Lead | Orchestration & storage tier (FastAPI + single SQLite DB), active-learning pipeline, UI, security, mock simulator |

---

## 2. Accessible-input and source audit

Audit of the **128 sources** in the project environment:
- **Project specifications/codebase:** `roadmap.docx`, `github project.docx`,
  `TraceSort_AI_waste_sorting_challenges.pdf`, and *Comprehensive Report on Waste Sorting
  Challenges* (Persian).
- **Academic literature (122 peer-reviewed):** industrial computer vision (28), multi-object
  tracking (18), robotic grasping & visual servoing (24), domain adaptation & synthetic data (22),
  safety & real-time middleware (12), foundational robotics treatises (6), duplicate/general (12).

**Unavailable Source Register:** `SENIOR MACHINE LEARNING MENTOR v3-(2).docx` and
`Architecting Impact...pdf` are confirmed absent from the workspace; they are cataloged as
unavailable and no claims are derived from them.

---

## 3. Repository current-state and claim-verification matrix (v3.5 Amended)

The repository contains two decoupled subsystems:
1. **Web Platform (`backend/`, `frontend/`):** single-shot classification API, YOLOv8n-cls trained on
   TrashNet (6 categories: glass, paper, cardboard, plastic, metal, trash). Static web demos only;
   no bounding boxes, spatial coordinates, or temporal tracking.
2. **Industrial Dashboard (`dashboard/`):** real-time video pipeline, legacy detection on TACO +
   ByteTrack + serial Arduino dispatch loop.

| Claim | Status | Finding & required remediation |
|---|---|---|
| Perception: OBB model on TACO | **Migrated to YOLO26s-OBB** | Legacy `YOLO11n-OBB` achieved 20.50% mAP@0.5 (D20) / 24.81% (`model.val()`). Upgraded to **`YOLO26s-OBB`** (~30% mAP@0.5 on TACO alone). Combine **TACO + ZeroWaste + synthetic conveyor-belt data** to reach Gate 4. |
| `simulation/inference_obb.py` Line 309 Claim | **Refuted (False Root Cause)** | External agent claimed `stream_id = int(cls_id)` caused namespace mismatch. Refuted: `obb_converter.py` maps 60 categories to 5 streams (`0..4`), and independent `model.val()` scored 24.81% without touching line 309. **Do not modify line 309.** Perform 10-second sanity check on `data.yaml` (`nc: 5`) and `labels/val/*.txt` (IDs `0..4`). |
| Data split independence | Contradicted (leakage) | `dashboard/src/data.yaml` points both `train:` and `val:` to `images/train`. Re-partition into 70/15/15 strict scene-disjoint splits verified via SHA-256 + Perceptual Hashing. |
| Database migrations | Broken (0-byte) | `backend/migrations/003_detections.sql` is 0 bytes. Replace with production relational schema (Appendix A). |
| Classes router | Broken (0-byte) | `backend/routers/classes.py` is 0 bytes. Replace with Pydantic v2 5-stream taxonomy router. |
| Kinematics & spatial scaling | Uncalibrated | Hardcoded scale factors (`mm = 1.5`, `zm = −150 mm`). Replace with 4-corner ArUco planar homography H for (X, Y) + RGB-D plane-relative height for Z. |
| Actuator code (`hardware/`) | Missing firmware | Contains an ESP32-CAM video streamer only. Develop non-blocking C++ sketch `tracesort_actuator.ino` with hardware watchdog and E-stop. |

---

## 4. Why the previous chute/flipper roadmap is rejected

1. **Passive vs. active dynamics:** a gravity chute replaces controlled transport with passive
   sliding, `a = g(sinθ − μk·cosθ)`, hypersensitive to material friction (μk ∈ [0.18, 0.35] for
   aluminum vs. wet cardboard) → velocity variation exceeding ±40%. A motorized flat-belt conveyor
   holds controlled velocity `vb ± 2%`.
2. **Missing elevation axis (Z):** a 1-DoF flipper or planar 2-link mechanism moves purely in
   (X, Y); it cannot lift items over bin dividers or conveyor guardrails.
3. **Gripping inadequacy:** binary flipper deflection cannot evaluate 3D grasp affordance, surface
   normals, or suction seals on crumpled, deformable, or rolling containers.

See Appendix E for the full correction matrix.

---

## 5. Requirements, assumptions, and scope exclusions

- **SR-01 (Conveyor transport):** motorized horizontal belt (L = 1.8 m, W = 0.5 m),
  vb ∈ [0.1, 0.5] m/s, contact friction (μs = 0.5, μk = 0.35), verified object transport physics.
- **SR-02 (Dual-arm manipulation):** primary 6-DoF UR5-topology arm picks conveyor → 4 bins;
  secondary 6-DoF arm periodically evacuates bins into **discharge chutes** without interrupting
  primary picking.
- **SR-03 (Bounded latencies):** three strictly separated budgets (measurement boundaries in
  Appendix I.5): mean end-to-end pipeline ≤ 50 ms; single IK query ≤ 1 ms (D16); command roundtrip
  ≤ 100 ms (Gate 2).
- **SR-04 (OBB orientation & 3D suction pose):** vision outputs (x, y, w, h, θ) to seed 3D RGB-D
  surface-normal analysis; final grasp poses are [x, y, z, nx, ny, nz] in the robot base frame;
  image-plane θ is **never** mapped directly to joint J6.

**Technology disqualifications:** edge accelerators (Jetson/Hailo/TensorRT) — standard PyTorch and
**ONNX Runtime** on local laptops are sufficient; multi-site cloud fleet management and heavy
enterprise BI; second conveyor picking arm (deferred, Appendix J).

### Key constants (quick reference)

| Item | Value |
|---|---|
| Conveyor | L = 1.8 m, W = 0.5 m, vb ∈ [0.1, 0.5] m/s, nominal 0.25 m/s, control tolerance ±2% |
| Belt friction | μs = 0.5, μk = 0.35 |
| Physics rate | 240 Hz |
| UR5 parameters | d1 = 0.089, a2 = 0.425, a3 = 0.392, d4 = 0.109, d5 = 0.095, d6 = 0.082 (m) |
| Reach filter | R = 0.85 m — a workspace reachability filter, **not** the sum of link lengths; validate against the chosen URDF in D17 |
| Bins | 4 sorting bins + residue; N_max = 25 items; emptying tilt 110° |
| Homography accuracy | mean reprojection error < 1.0 mm; max error ≤ 2.0 mm |
| Latency budgets | mean end-to-end ≤ 50 ms; single IK solve ≤ 1 ms; command roundtrip ≤ 100 ms |
| Model accuracy | interim mAP@0.5 ≥ 80% (D14, Gate 3); final mAP@0.5 ≥ 82% (D20, Gate 4 — Provisional allowed if retraining) |
| Stage-gate target | 100 items / 300 cycles, ≥ 85% simulated pick success, mean latency ≤ 50 ms, zero leakage, > 80% OEE |

**Latency definitions (Appendix I.5):**
- **IK solve:** entry into the DLS IK call → return of converged joint vector q*.
- **Command roundtrip:** FastAPI JSON command over IPC/socket → execution acknowledgment from the
  PyBullet daemon.
- **End-to-end pipeline:** frame-ingestion timestamp → **YOLO26s-OBB** inference → ByteTrack →
  homography/PCA grasp selection → insertion of the scheduled interception command into the
  priority queue.

---

## 6. Dataset, perception, YOLO26s-OBB upgrade & RGB-D grasp selection

### 6.1 Quantitative audit of existing data
`dashboard/src/data.yaml` leakage (train = val = `images/train`) means baseline metrics reflect
memorization, not generalization. Raw confusion matrix shows severe small-item failure:
**Broken glass recall 0.09, Pop tab 0.09, Cigarette 0.15; up to 91% of small debris misclassified
as background.**

### 6.2 Operational stream mapping and amended loss strategy (v3.5)
The **60 TACO categories** (consolidated via `obb_converter.py`) map to 5 operational streams (IDs `0..4`):
- **Stream 1 — Rigid plastics → Bin 1:** PET beverage bottles, HDPE jugs, PP tubs.
- **Stream 2 — Soft plastics → Bin 2:** LDPE film, grocery bags, stretch wrap.
- **Stream 3 — Cardboard & paper → Bin 3:** corrugated cartons, boxboard, paper packaging.
- **Stream 4 — Metals → Bin 4:** aluminum beverage cans, food tins, aerosol containers.
- **Stream 0 — Residue/debris:** unclassified fragments, broken glass, cigarettes, or detections
  with confidence τ < 0.55 → bypassed along conveyor, no actuation.

**Amended Loss Strategy (`fl_gamma` Removal):** Because YOLO26 does not natively support
`fl_gamma`, the legacy Focal Loss (γ = 2.0, αt = 1/√Nt) configuration is removed. Class imbalance
is addressed via **Class Weighting / Custom Loss** functions combined with confidence threshold
tuning to suppress false positives on `residue_debris`. To break past the ~30% TACO-only plateau,
training combines **TACO + ZeroWaste + synthetic conveyor-belt data** under a strict scene-disjoint
70/15/15 split with targeted augmentations (conveyor backgrounds, lighting shifts, horizontal
motion blur).

### 6.3 OBB upgrade — YOLO26s-OBB (Colab)
Horizontal boxes fail in dense conveyor clutter and force brittle heuristics such as
`cv2.minAreaRect`. **`YOLO26s-OBB`** directly predicts (x, y, w, h, θ), θ ∈ [−π/2, π/2] = the
object's major inertial axis in the image plane.
- **Revised alignment rule:** raw θ is never sent to wrist-3 roll joint J6. θ and the 3D surface
  normal n = [nx, ny, nz]ᵀ are transformed into the desired tool orientation R_EE ∈ SO(3) in the
  robot base frame {R1}; the full 6-DoF pose goes to the numerical DLS IK solver.
- **OBB Center role:** strictly the initial search seed for suction candidates, never an
  unconditional final grasp point.

### 6.4 Active learning loop (Reza) & Skill / MCP automation boundaries (v3.5)
1. Uncertainty sampling on laptop: τ ∈ [0.25, 0.55] or high class entropy → staged to
   `data/active_learning/candidates/` (implemented after D14).
2. Operator verification: single-click accept / re-label / reject in the dashboard (D36–D40).
3. Colab batch sync: verified batches sync to Google Drive for few-epoch fine-tuning (W9, D41–D45),
   closing domain gaps on crushed/novel packaging.
4. **Skill / MCP Automation Boundaries (v3.5):** A repeatable Skill / workflow script automates
   local dataset checks (`data.yaml`, IDs `0..4`, zero leakage), Colab training launch
   (`save_period=5` on Google Drive), `eval_obb_final.py` execution, and `d20_gate4_report.md`
   generation. A local MCP server may coordinate checks, `results.csv` parsing, and reporting, but
   **cannot replace Colab GPU compute or guarantee mAP@0.5 ≥ 82% on its own**.

### 6.5 Eight-stage RGB-D / PCA suction pose pipeline
Assumes a calibrated RGB-D sensor (e.g., Intel RealSense D415) in hardware, or a simulated depth
buffer in PyBullet.

1. **Planar localization (X, Y):** calibrate against the conveyor with a checkerboard/4-corner
   ArUco target. Homography H ∈ R³ˣ³ gives horizontal coordinates only:
   `[X', Y', W']ᵀ = H·[u, v, 1]ᵀ`, `X = X'/W'`, `Y = Y'/W'`. **H is never used for height Z.**
2. **Plane-relative height (Z):** depth inside the object mask/OBB → drop invalid readings →
   median denoise → perpendicular height above the calibrated belt plane πb: ax+by+cz+d = 0:
   `h(P) = |ax + by + cz + d| / √(a² + b² + c²)`, P = (x, y, z).
   Top-surface height = 90th–95th percentile of valid points, **empirically calibrated against
   known-height reference objects** (not fixed arbitrarily). Emit `object_id, X, Y,
   estimated_height, depth_confidence, valid_depth_ratio`. Flag low-confidence samples; no blind
   suction.
3. **Masked point-cloud extraction:** back-project valid depth inside the mask; keep points with
   h(P) > h_min (h_min above sensor depth noise) to strip belt/background. For occluded items use
   **visible surface points only** — never hallucinate occluded geometry.
4. **Candidate generation:** OBB Center as one seed plus interior mask candidates. Local 3D window
   sized to at least the suction pad contact diameter D; compute valid point count, contact
   coverage, normal variance, flatness, edge distance, clearance to neighbors, height, depth
   confidence.
5. **Local normal by PCA:** for points {p_i} with centroid p̄, form
   `C = (1/N)·Σ (p_i − p̄)(p_i − p̄)ᵀ`; the eigenvector of the **smallest eigenvalue** of C is the
   local surface normal, oriented toward the camera/exterior. High dispersion ⇒ curved/creased/
   unstable surface.
6. **Nine-point rejection filter:** (i) valid point count, (ii) pad contact coverage, (iii) normal
   variance below limit, (iv) mask distance-transform edge margin > pad-diameter-scaled threshold
   (empirically calibrated), (v) not on gap/hole/handle/sharp fold, (vi) reliable depth/height,
   (vii) collision-free approach corridor vs. belt & neighbors, (viii) normal compatible with
   gripper approach limits, (ix) minimum usable contact area.
7. **Composite scoring & pose output:**
   `S = w1·C_contact + w2·C_flat + w3·C_depth + w4·C_edge + w5·C_clearance − w6·C_tilt`
   (weights initialized empirically, calibrated in Sim-to-Real trials D47). Output the full grasp
   descriptor: `grasp_position[x,y,z]`, `grasp_normal[nx,ny,nz]`, `grasp_score`,
   `contact_coverage`, `surface_flatness`, `edge_distance`, `depth_confidence`. Align the suction
   axis with `grasp_normal` within mechanical tilt bounds.
8. **No-valid-candidate fallback:** **never** force OBB Center. Permitted: (a) re-evaluate next
   frame, (b) adjust timing/belt speed if architecturally enabled, (c) route to bypass/manual-
   inspection residue stream.

---

## 7. Robot topology, gripper, conveyor, secondary arm

### 7.1 Primary manipulator (UR5 topology)
- Kinematic parameters: d1 = 0.089 m, a2 = 0.425 m, a3 = 0.392 m, d4 = 0.109 m, d5 = 0.095 m,
  d6 = 0.082 m.
- **Reach filter R = 0.85 m:** operational-coordinate reachability filter only (not link-length
  sum). Actual workspace depends on URDF geometry, joint limits, required suction normal
  orientation, and obstacles; empirically map and validate against the selected URDF in **D17**.
- **End-effector:** compliant hybrid suction cup with **passive bellows damping**. In PyBullet,
  attachment = dynamic constraint anchoring + probabilistic surface-quality gate driven by local
  flatness (C_flat) and normal tilt (C_tilt); out-of-bound surfaces ⇒ denied lift or synthetic slip.
  Fluid dynamics, air leakage and pressure drops are **not** modeled; physical vacuum validation
  is bounded to **D47** (Appendices I.3, J.4).

### 7.2 Secondary arm (bin evacuation, D35)
- **6-DoF recommended baseline** (4-DoF suffices only for fixed, unobstructed hinge paths);
  guarantees obstacle-free maneuvering in the congested multi-bin zone and avoids singularities.
  Engineering recommendation, not a literature benchmark. Verify bin geometry, hinge axis,
  full-bin payload and workspace clearance **before freezing D35**.
- **Trigger:** SQLite counts items in Bins 1–4; when any bin exceeds N_max = 25, dispatch
  `EMPTY_BIN`.
- **Cycle:** engage the bin's lifting lug → tilt 110° over the discharge chute → return to seated
  fixture while the primary arm keeps sorting upstream. **The SQLite counter resets only after
  confirmed successful dump-and-return — never on command dispatch.**
- **D35 must define** the Dual-Arm Interference Zone (mutual-exclusion/clearance volume) and a
  deterministic recovery policy for failed/stalled evacuation.

### 7.3 Conveyor & simulation engine
PyBullet flat-belt platform (L = 1.8 m, W = 0.5 m), nominal vb = 0.25 m/s (range [0.1, 0.5]),
μs = 0.5, μk = 0.35, 240 Hz physics ($0.00 licensing). Friction on a static box does **not** propel
objects in PyBullet: implement and independently verify an **active belt-velocity transport
mechanism in D04/D07** before integrating the arms.

---

## 8. Coordinate frames, interception, motion planning

### 8.1 Five rigid coordinate frames
`{C} --H--> {B} --T_R1_B--> {R1} --T_EE_R1--> {EE}`, and `{B} --T_R2_B--> {R2}`.
Homography H (4-corner ArUco on the belt) maps pixels (u, v) → conveyor surface (X_B, Y_B, 0) with
unified criteria: **mean < 1.0 mm, max ≤ 2.0 mm** (Appendix I.1). Elevation Z_B and normal n come
from the RGB-D pipeline (§6.5).

### 8.2 Dynamic interception
`X_B(t) = X0 + vb·(t − t0)`. Solve interception point (X*, Y*) and time t* iteratively by matching
robot motion duration Δt_motion(X*, Y*) (plus vision/planning overhead) to object travel time:
`t* = t0 + (X* − X0)/vb`, subject to `X_min ≤ X* ≤ X_max`.
Targets with insufficient remaining transit time are **logged as missed, never chased at stale
coordinates**.

### 8.3 Jerk-bounded quintic splines with Jacobian velocity mapping
`q(t) = a0 + a1·t + a2·t² + a3·t³ + a4·t⁴ + a5·t⁵` (joint space).
Belt velocity `v_EE(t*) = [vb, 0, 0, 0, 0, 0]ᵀ` lives in Cartesian task space and cannot be equated
to q̇ directly. Boundary conditions in joint space via the manipulator Jacobian:
`q̇(0) = 0`, `q̇(t*) = J†(q(t*))·v_EE(t*)`, `q̈(0) = q̈(t*) = 0`,
where J† is the damped pseudoinverse of the geometric Jacobian at q(t*) (matches the DLS
formulation). Accept a spline only if it meets duration deadlines, joint position/velocity limits,
and collision clearance against belt and bins.

---

## 9. Hybrid workflow and local storage

- **Google Colab (compute-heavy tier):** dataset ingestion, augmentation, OBB conversion,
  GPU **`YOLO26s-OBB`** training/fine-tuning (`save_period=5`), class-wise mAP@0.5:0.95 +
  confusion-matrix evaluation, export to **PyTorch (.pt) and ONNX (.onnx)** weights.
- **Local laptops (execution/calibration/actuation tier):** download weights to
  **`dashboard/model-weights/`**; live video/RGB-D ingestion, ByteTrack, homography/PCA projection,
  PyBullet dual-arm simulation, rig timing calibration (`trigger_line_ratio`, `ttg_ms`), USB serial
  to Arduino Uno.
- **128 GB Windows SSD:** Windows OS, core build tools (Git, Python interpreter), active
  lightweight repository source code only.
- **932 GB HDD:** `.venv/`, raw TACO/ZeroWaste/TrashNet datasets, benchmark videos, active-learning
  caches, model checkpoint archives.

---

## 10. Physical Arduino interface and exact timing calibration

### 10.1 Non-blocking firmware (`tracesort_actuator.ino`)
- USB serial at **115200 baud**.
- **Zero `delay()` policy:** all timing via `millis()` timestamps.
- **Hardware watchdog:** 2.0 s timeout (`WDTO_2S`) for transient recovery.
- **Hardware E-stop interlock:** external interrupt on **Pin 2 (INT0)** cuts actuator drive power
  in **< 5 µs**.
- **Vacuum feedback interface:** digital input from the inline-filtered Digital Vacuum Switch
  (Appendix J.4) logs pick confirmation/failure without halting the line.

### 10.2 Rig tuning on the laptop
1. **Belt velocity vb:** empirically tuned via **optical tachometer or video displacement**
   (nominal 0.25 m/s).
2. **Trigger line ratio:** normalized image threshold (e.g., `y_trigger = 0.65`) initiating
   trajectory scheduling.
3. **Time-to-gripper:** `ttg_ms = (ΔX_physical / vb) × 1000`.

---

## 11. Decoupled architecture and versioned command contracts (v3.1)

### 11.1 Three-tier architecture
1. **Perception & grasp (Abbas):** RGB-D/video → **`YOLO26s-OBB`** → ByteTrack → homography (X, Y)
   + RGB-D/PCA suction pose [x, y, z, nx, ny, nz].
2. **Orchestration & storage (Reza):** FastAPI → deadline-sorted urgency priority queue → single
   SQLite event store → React dashboard telemetry & active-learning cache.
3. **Simulation & actuation (Abbas):** PyBullet dual-arm physics (headless or GUI); consumes JSON
   command packets, emits execution receipts and 30 Hz joint telemetry.

### 11.2 JSON command contracts

Primary pick (`PICK_AND_PLACE`):
```json
{
  "schema_version": "3.1",
  "command_id": "cmd_pick_101",
  "track_id": 42,
  "action": "PICK_AND_PLACE",
  "target_bin": 1,
  "operational_stream": "Rigid Plastic",
  "grasp_position_mm": {"x": 420.5, "y": 180.2, "z": 45.0},
  "grasp_normal": {"nx": 0.02, "ny": -0.04, "nz": 0.999},
  "obb_theta_rad": 0.42,
  "grasp_score": 0.91,
  "contact_coverage": 0.88,
  "surface_flatness": 0.94,
  "edge_distance_mm": 18.5,
  "depth_confidence": 0.96,
  "trigger_timestamp_ms": 1733050000250,
  "ttg_ms": 380,
  "confidence": 0.89
}
```

Bin evacuation (`EMPTY_BIN`):
```json
{
  "schema_version": "3.1",
  "command_id": "cmd_evac_bin1",
  "action": "EMPTY_BIN",
  "target_bin": 1,
  "capacity_count": 25,
  "trigger_timestamp_ms": 1733050012000
}
```

Required fields: `schema_version, command_id, track_id, target_bin, grasp_position_mm,
grasp_normal, grasp_score, trigger_timestamp_ms, ttg_ms`. `target_bin` ∈ {1, 2, 3, 4}.
`grasp_score`, `contact_coverage`, `surface_flatness`, `depth_confidence` ∈ [0, 1].
Formal JSON Schema: **Appendix B**. Database tables: `detections`, `tracks`, `sort_events`,
`bin_status` — full DDL in **Appendix A** (single SQLite database).

---

## 12. Abbas workstream
- **Vision, OBB & RGB-D grasp selection:** dataset audit; 70/15/15 strict scene-disjoint splits
  (SHA-256 + Perceptual Image Hashing) on **TACO + ZeroWaste + synthetic conveyor-belt data**;
  **`YOLO26s-OBB`** training in Colab with class weighting (no `fl_gamma`); 8-stage RGB-D/PCA
  pipeline.
- **Kinematics & trajectories:** forward kinematics + numerical DLS IK (≤ 1 ms); workspace
  reachability mapping (R = 0.85 m filter); Jacobian-mapped quintic splines.
- **Dual-arm physics & 3D scene:** PyBullet workcell — motorized belt, UR5 primary arm (full
  URDF/inertia/collision verification), probabilistic suction, 4 bins, 6-DoF secondary arm with
  interference-zone protection, RFTwin-based React Three Fiber factory scene (W7–8 alongside D36).
- **Embedded Serial Bring-Up:** flash and verify `tracesort_actuator.ino` with `WDTO_2S`, E-stop
  interrupt, and digital vacuum-switch input interface.

## 13. Reza workstream
- **Database persistence:** `003_detections.sql` logging detections, tracks, pick/grasp outcomes,
  bin fill levels (post-confirmation counter reset) in the single SQLite database.
- **Active learning:** candidate caching, operator relabeling UI, Colab fine-tuning export packages
  (Appendix K.4).
- **Orchestration:** async FastAPI, deadline-sorted priority queue, IPC bridge, mock simulator
  (D04–D10), `EMPTY_BIN` trigger logic.
- **Dashboard & security:** React + Vite operator console (live video, OEE, E-stop); `.env`-managed
  secrets and JWT from Week 5 onward (zero hardcoded secrets); restricted CORS; Bandit/Ruff audits.

---

## 14. Integrated demonstration and failure handling

### 14.1 End-to-end pipeline
1. **Ingestion:** pre-recorded RGB-D/conveyor video or webcam into OpenCV at **25 FPS**.
2. **Perception & grasp:** **`YOLO26s-OBB`** → ByteTrack IDs → homography (X, Y) → RGB-D/PCA
   optimal 3D grasp pose or rejection of ungraspable surfaces.
3. **Scheduling:** FastAPI computes `ttg_ms`, enqueues prioritized commands.
4. **Primary picking:** UR5 intercepts via Jacobian-mapped quintic spline, evaluates probabilistic
   suction contact, lifts over dividers, deposits into the target bin.
5. **Secondary evacuation:** at bin count N > 25, 110° dump cycle with interference-zone guarding;
   SQLite count resets only on confirmed completion.
6. **Telemetry:** events persist to SQLite and stream live to the React dashboard.

### 14.2 Graceful degradation
- **Uncertain debris (τ < 0.55) or no valid grasp candidate:** bypass to terminal residue bin; no
  forced pick on OBB Center.
- **Kinematic infeasibility (R > 0.85 m or IK failure):** log as missed, purge from queue.
- **Suction failure:** detected via PyBullet contact/probabilistic gate (Digital Vacuum Switch in
  hardware); log failure cause; re-attempt if the deadline permits, else pass downstream.

---

## 15. Colab free-tier workflow and local CPU fallback
- **Colab:** standard T4 sessions; automated Google Drive checkpointing **every 5 epochs**
  (`save_period=5`) to **`drive/MyDrive/tracesort_checkpoints/`**; auto-resume scripts handle
  **12-hour disconnects**.
- **CPU fallback (quota exhausted):** batch B = 4, `imgsz = 320`, 8-step gradient accumulation,
  frozen backbone (train only OBB regression + classification heads), **class weighting (no
  `fl_gamma`)**.

---

## 16. Risk management (FMEA, aligned with RIA TR R15.306)

| Hazard / failure mode | Sev | Occ | RPN | Engineering control / mitigation |
|---|---|---|---|---|
| Dataset evaluation leakage | 4 | 4 | 16 | SHA-256 exact dedup + Perceptual Image Hashing; strict 70/15/15 scene-disjoint split (D01, D11) |
| Spatial coordinate warping | 4 | 4 | 16 | 4-corner ArUco homography (< 1.0 mm mean) + RGB-D plane-relative height |
| **Low OBB detection recall** | **4** | **4** | **16** | **`YOLO26s-OBB` + TACO + ZeroWaste + synthetic conveyor data; class weighting (no `fl_gamma`)** |
| Conveyor speed fluctuations | 3 | 4 | 12 | Real-time belt tachometer feedback + dynamic trajectory scaling |
| Dense clutter / overlap miss | 3 | 4 | 12 | **`YOLO26s-OBB`** + IoU > 0.25 tangle rejection + 8-stage RGB-D/PCA filtering |
| SSD disk-full throttling | 4 | 3 | 12 | Strict isolation: `.venv` and datasets exclusively on the 932 GB HDD |
| Sim-to-Real vacuum gap | 4 | 3 | 12 | Probabilistic surface-quality suction gate; physical Digital Vacuum Switch validation bounded to D47 |
| Serial microcontroller lockup | 4 | 2 | 8 | Non-blocking `millis()` firmware + 2.0 s hardware watchdog (`WDTO_2S`) |
| Robot jamming / singularity | 3 | 2 | 6 | Validated workspace filter (R ≤ 0.85 m), DLS damping, dual-arm interference zone |

---

## 17. Traceability to the three core industrial challenges
1. **Latency & interception deadlines:** async deadline-sorted queue, constant-velocity forecasting,
   DLS IK ≤ 1 ms, Jacobian-mapped quintic splines → mean end-to-end ≤ 50 ms.
2. **Clutter, overlap & occlusion:** **`YOLO26s-OBB`**, IoU > 0.25 tangle rejection, visible-only
   RGB-D point-cloud filtering.
3. **Shape, deformability & moisture:** PCA flatness/normal scoring, probabilistic compliant suction,
   active-learning retraining on crushed items, secondary 6-DoF bin evacuation.
Full matrix with owners and verification protocols: **Appendix G**.

---

## 18. Phase summary (10 weeks / 50 working days)
- **Phase 1 (W1–2, D1–10):** baseline audit (10-sec sanity check on `data.yaml` / `labels/val/*.txt`,
  **do not modify line 309**), data contracts, simulation setup — `003_detections.sql`, Pydantic v3.1
  schemas, PyBullet conveyor, verified UR5 URDF (D06), probabilistic suction (D08).
- **Phase 2 (W3–4, D11–20):** dataset sanitization, OBB Colab training, kinematics — dual-hash
  70/15/15 split on **TACO + ZeroWaste + synthetic conveyor data** (D11), **`YOLO26s-OBB`** with
  class weighting (no `fl_gamma`), Skill/MCP report generator, interim 80% (D14) / final 82% (D20),
  DLS IK (D16), workspace map (D17), Jacobian quintic interception (D19–D20). **Gate 4 held
  Provisional if retraining continues.**
- **Phase 3 (W5–6, D21–30):** calibration, RGB-D grasp, deadlines, security — ArUco + RGB-D/PCA,
  ByteTrack, urgency queue, `.env` JWT from W5, final audit & hardening (D26–D27), Bandit/Ruff.
- **Phase 4 (W7–8, D31–40):** clutter physics, 6-DoF secondary arm, operator UI — suction compliance
  telemetry, 10 waste URDFs, tangle rejection, secondary arm + interference zone (D35), React UI
  (live video, OEE, E-stop).
- **Phase 5 (W9–10, D41–50):** 100-item trials, hardening, Gate 10 — 300 cycles, Docker Compose,
  Sim-to-Real report (D47), split-screen demo, sign-off.

---

## 19. Ten-week decision gates (v3.5 Amended — Provisional Gate 4 Protocol)

> **Governance Rule (v3.5) — Strict Prohibition of Force-Override Scripts:**
> Force-override bypass scripts (`tools/force_green_override.py`, `tools/force_override_gate3.py`)
> are **strictly prohibited**. Because `tools/week4_preconditions.py` genuinely fails on baseline
> accuracy (20.50%–30% < 82%), **Gate 4 may be held open as Provisional / Conditional** by team
> agreement so Reza's UI/platform workstreams proceed unblocked while Abbas completes TACO +
> ZeroWaste + synthetic conveyor retraining.

| Gate | When | Objective acceptance criteria | Remediation / fallback |
|---|---|---|---|
| 1 | End W1 | Relational schema applied; 0-byte files replaced (`003_detections.sql`, `classes.py`); mock pipeline runs error-free | Halt new work; fix DB schemas and contracts |
| 2 | End W2 | PyBullet loads verified UR5 URDF (inertia/joints tested) & conveyor; command roundtrip ≤ 100 ms | Fall back to simplified URDF with verified kinematics |
| 3 | End W3 | Dataset re-partitioned, certified zero leakage (SHA-256 + Perceptual Hash); **`YOLO26s-OBB`** launched in Colab; interim mAP@0.5 ≥ 80% (D14) | Re-split dataset; fallback training on local CPU |
| **4** | **End W4** | **Final `YOLO26s-OBB` mAP@0.5 ≥ 82% (D20); DLS IK ≤ 1 ms; robot touches moving box in PyBullet** | **Provisional / Conditional for UI/platform while TACO + ZeroWaste retraining runs. No override scripts.** |
| 5 | End W5 | Homography mean < 1.0 mm (max ≤ 2.0 mm); RGB-D/PCA grasp pose verified; queue sorts by interception deadline; JWT active via `.env` (zero hardcoded secrets) | Re-calibrate with 9-point planar grid; tighten depth filter |
| 6 | End W6 | Final security audit (D26) & Bandit/Ruff clean; JWT finalized (D27); queue handles 100-item burst without memory leaks | Patch vulnerable packages; expand bounded queue buffer |
| 7 | End W7 | Picks isolated items with probabilistic suction; rejects tangled clusters (IoU > 0.25); 6-DoF arm dumps full bin with post-confirmation counter reset | Adjust PCA flatness/tilt thresholds and interference clearance |
| 8 | End W8 | React dashboard: live video, 30 Hz joint stream, OEE metrics, working software E-stop | Fall back to Gradio operator console |
| 9 | End W9 | 300 trial cycles; nominal simulated pick success ≥ 85%; mean end-to-end latency ≤ 50 ms | Re-tune conveyor velocity feed-forward and spline timing |
| 10 | End W10 | Final dossier, Sim-to-Real report (D47), split-screen 1080p demo, Docker Compose validated on clean PC | Complete documentation and audit fixes before sign-off |

---

## 20. References
1. F. C. Park and K. M. Lynch, *Modern Robotics: Mechanics, Planning, and Control*. Cambridge
   University Press, 2017.
2. S. M. LaValle, *Planning Algorithms*. Cambridge University Press, 2006.
3. S. Bensalem et al., "Model-Based Generation of Hardware-Software Architectures With Hybrid
   Schedulers for Robotics Systems," *IEEE Trans. Ind. Inform.*, 2024.
4. J. Redmon and A. Angelova, "Real-Time Grasp Detection Using Convolutional Neural Networks,"
   *Proc. IEEE ICRA*, 2015.
5. M. Baccouche et al., "SortWaste: A Densely Annotated Dataset for Object Detection in Industrial
   Waste Sorting," *Waste Management*, 2023.
6. ISO 10218-1/2:2011, *Robots and robotic devices — Safety requirements for industrial robots*.
7. ISO/TS 15066:2016, *Robots and robotic devices — Collaborative robots*.
8. Robotic Industries Association, *RIA TR R15.306: Task-Based Risk Assessment Methodology*, 2016.
9. E. Coumans and Y. Bai, "PyBullet, a Python module for physics simulation for games, robotics and
   machine learning," 2016–2021.

---

## Appendix A — Production relational database schema (`003_detections.sql`)

```sql
CREATE TABLE detections (
    detection_id       VARCHAR(36) PRIMARY KEY,
    frame_id           INTEGER NOT NULL,
    timestamp_ms       BIGINT NOT NULL,
    raw_class_name     VARCHAR(64) NOT NULL,
    operational_class  VARCHAR(32) NOT NULL,
    confidence         REAL NOT NULL,
    bbox_x             REAL NOT NULL,
    bbox_y             REAL NOT NULL,
    bbox_w             REAL NOT NULL,
    bbox_h             REAL NOT NULL,
    bbox_theta_rad     REAL DEFAULT 0.0,
    estimated_height_mm REAL,
    grasp_score        REAL,
    created_at         TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE tracks (
    track_id           INTEGER NOT NULL,
    operational_class  VARCHAR(32) NOT NULL,
    first_seen_ms      BIGINT NOT NULL,
    last_seen_ms       BIGINT NOT NULL,
    conveyor_x_mm      REAL NOT NULL,
    conveyor_y_mm      REAL NOT NULL,
    velocity_mm_s      REAL DEFAULT 0.0,
    orientation_rad    REAL DEFAULT 0.0,
    status             VARCHAR(20) DEFAULT 'ACTIVE',
    PRIMARY KEY (track_id, last_seen_ms)
);

CREATE TABLE sort_events (
    event_id             VARCHAR(36) PRIMARY KEY,
    command_id           VARCHAR(36) UNIQUE NOT NULL,
    track_id             INTEGER NOT NULL,
    target_bin           INTEGER NOT NULL,
    trigger_timestamp_ms BIGINT NOT NULL,
    ttg_ms               INTEGER NOT NULL,
    execution_latency_ms REAL,
    status               VARCHAR(20) DEFAULT 'SCHEDULED',
    failure_reason       VARCHAR(64),
    simulation_mode      BOOLEAN DEFAULT TRUE,
    created_at           TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE bin_status (
    bin_id             INTEGER PRIMARY KEY,
    operational_stream VARCHAR(32) NOT NULL,
    item_count         INTEGER DEFAULT 0,
    max_capacity       INTEGER DEFAULT 25,
    last_evacuated_ms  BIGINT,
    evacuation_status  VARCHAR(20) DEFAULT 'IDLE'
);
```

## Appendix B — Versioned JSON Schema (v3.1, draft 2020-12)

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "title": "PickAndPlaceCommand",
  "type": "object",
  "required": [
    "schema_version", "command_id", "track_id", "target_bin",
    "grasp_position_mm", "grasp_normal", "grasp_score",
    "trigger_timestamp_ms", "ttg_ms"
  ],
  "properties": {
    "schema_version": {"type": "string", "const": "3.1"},
    "command_id": {"type": "string"},
    "track_id": {"type": "integer"},
    "target_bin": {"type": "integer", "enum": [1, 2, 3, 4]},
    "grasp_position_mm": {
      "type": "object",
      "required": ["x", "y", "z"],
      "properties": {"x": {"type": "number"}, "y": {"type": "number"}, "z": {"type": "number"}}
    },
    "grasp_normal": {
      "type": "object",
      "required": ["nx", "ny", "nz"],
      "properties": {"nx": {"type": "number"}, "ny": {"type": "number"}, "nz": {"type": "number"}}
    },
    "obb_theta_rad": {"type": "number"},
    "grasp_score": {"type": "number", "minimum": 0.0, "maximum": 1.0},
    "contact_coverage": {"type": "number", "minimum": 0.0, "maximum": 1.0},
    "surface_flatness": {"type": "number", "minimum": 0.0, "maximum": 1.0},
    "edge_distance_mm": {"type": "number", "minimum": 0.0},
    "depth_confidence": {"type": "number", "minimum": 0.0, "maximum": 1.0},
    "trigger_timestamp_ms": {"type": "integer"},
    "ttg_ms": {"type": "integer"}
  }
}
```

## Appendix C — Threat model & security remediation backlog (STRIDE)

| STRIDE category | Threat | Mitigation | Schedule / status |
|---|---|---|---|
| Spoofing | Unauthorized actuator command injection | Shift-scoped JWT on WebSocket & REST; secrets exclusively via `.env` from Day 1 of Week 5 (zero hardcoded) | Initialized W5 (`.env`); finalized & audited W6 (D26/D27) |
| Tampering | Alteration of calibration parameters | SHA-256 integrity hashing of `config.yaml` | Implemented W6 |
| Repudiation | Denial of sorting actions or missed items | Immutable append-only SQLite sort audit log | Implemented W2 |
| Information disclosure | Telemetry / video stream snooping | Endpoints restricted to localhost; no wildcard CORS | Implemented W6 |
| Denial of service | Buffer exhaustion via high-rate frames | Bounded priority queue, drop-oldest policy | Implemented W5 |
| Elevation of privilege | Dashboard → host OS escape | Containerized non-root execution in Docker Compose | Implemented W9 |

## Appendix D — Technology selection & scope exclusions

| Area | Decision | Justification / status |
|---|---|---|
| Physics simulation | PyBullet | Open-source, active Python bindings, $0.00, 240 Hz headless |
| Perception & grasp | **`YOLO26s-OBB` + RGB-D/PCA** | Direct θ prediction + 3D normal scoring eliminates `minAreaRect` and blind OBB-Center failures |
| Training environment | Google Colab | Free T4 GPU + Google Drive checkpointing (`save_period=5`) |
| Local execution HW | Developer laptops | Local inference (PyTorch / ONNX Runtime), Arduino serial, PyBullet sim, operator UI |
| Disk management | 128 GB SSD + 932 GB HDD | SSD: OS + core code; HDD: `.venv` + datasets |
| Edge AI accelerators | EXCLUDED | Jetson Orin Nano / Hailo-8 / TensorRT disqualified until HW procurement |
| Enterprise cloud fleets | EXCLUDED | Multi-site orchestration = non-functional overhead |
| Second picking arm | DEFERRED | 3-arm vision reduced to 2-arm active simulation scope |

## Appendix E — Correction matrix vs. the previous chute/flipper proposal

| Element | Earlier proposal (chute/flipper) | Authoritative v3.5 (dual-arm on conveyor) |
|---|---|---|
| Sorting mechanism | Passive inclined chute + 1-DoF flipper | Active 6-DoF UR5-topology arm + probabilistic compliant suction |
| Conveyor dynamics | Passive gravity sliding, a = g(sinθ − μk·cosθ) | Motorized flat belt, vb ∈ [0.1, 0.5] m/s, verified transport |
| Bin evacuation | Manual bin removal (line stoppage) | Dedicated 6-DoF secondary arm + interference zone + safe counter reset |
| Grasp affordance | None (binary contact push) | **`YOLO26s-OBB`** + 8-stage RGB-D height, PCA normals & scoring |
| Simulation engine | None (uncalibrated physical hack) | Full dynamic 3D dual-arm simulation in PyBullet ($0.00) |

## Appendix F — 50-working-day engineering schedule (agent checklist, v3.5)

Format: `Day (Owner) Task — in: required input | out: deliverable → receiver | accept: criteria`.
Gate mapping is per week header. Supplemental Appendix K.4 tasks are inline, tagged `[K.4]`.

### Week 1 — Gate 1
- [ ] **D01 (Abbas) Kinematics & split audit** — in: repo, `data.yaml` | out: constant & 10-sec sanity report → Reza | accept: documented constants; **do not edit line 309; `data.yaml nc: 5`**
- [ ] D01 (Reza) Dataset leakage check — in: `data.yaml`, images | out: SHA-256 duplicate report → Abbas | accept: exact-duplicate leakage report
- [ ] D02 (Abbas) ArUco homography — in: OpenCV docs | out: homography solver → Reza | accept: mean < 1.0 mm; max ≤ 2.0 mm
- [ ] D02 (Reza) Database migrations — in: SQLite | out: `003_detections.sql` → Abbas | accept: schema applied cleanly
- [ ] D03 (Abbas) Stream class router — in: TACO classes | out: 5-stream taxonomy → Reza | accept: Pydantic router verified
- [ ] D03 (Reza) Pydantic schemas — in: stream taxonomy | out: `classes.py` router → Abbas | accept: schema validation pass
- [ ] D04 (Abbas) Conveyor URDF & belt — in: conveyor specs | out: `sim_conveyor.py` → Reza | accept: stable belt transport physics
- [ ] D04 (Reza) JSON command contract — in: API specs | out: v3.1 JSON schema → Abbas | accept: 3D grasp schema validated
- [ ] D04–D10 (Reza) [K.4 / parallel] Mock simulator imitating headless PyBullet JSON/WebSocket format
- [ ] D05 (Both) Pipeline integration — in: DB, schemas | out: end-to-end synthetic → Both | accept: mock pipeline error-free
- [ ] D05 (Reza) Weekly Gate 1 review — in: pipeline results | out: signed Gate 1 report → Both | accept: all G1 criteria met

### Week 2 — Gate 2
- [ ] D06 (Abbas) UR5 primary arm model — in: selected UR5 URDF | out: `sim_arm.py` + URDF log → Reza | accept: source/commit logged; joints, axes, limits, inertia, collision & motion commands verified
- [ ] D06 (Reza) Priority queue worker — in: FastAPI, asyncio | out: queue dispatcher → Abbas | accept: non-blocking dispatch
- [ ] D07 (Abbas) Belt friction physics — in: material params | out: PyBullet belt friction → Reza | accept: realistic object transport/slide
- [ ] D07 (Reza) DB telemetry seed — in: SQLite | out: sample sort events → Abbas | accept: fast indexed queries
- [ ] D08 (Abbas) Suction gripper model — in: PyBullet constraints | out: `sim_gripper.py` → Reza | accept: constraint anchoring + probabilistic flatness/tilt gate verified (not real vacuum)
- [ ] D08 (Reza) Historical event API — in: FastAPI endpoints | out: REST query API → Abbas | accept: response time < 10 ms
- [ ] D09 (Abbas) Virtual robot daemon — in: command contracts | out: robot daemon service → Reza | accept: state machine verified
- [ ] D09 (Reza) Daemon IPC bridge — in: socket/IPC | out: comm bridge → Abbas | accept: roundtrip ≤ 100 ms (IPC < 2 ms; commands/receipts only)
- [ ] D10 (Both) E2E simulation demo — in: arm, conveyor, DB | out: joint simulation test → Both | accept: full loop runs in sim
- [ ] D10 (Reza) Weekly Gate 2 review — in: demo telemetry | out: signed Gate 2 report → Both | accept: all G2 criteria met

### Week 3 — Gate 3
- [ ] **D11 (Abbas) Combined disjoint split** — in: **TACO + ZeroWaste + synthetic conveyor** | out: **70/15/15 scene-disjoint split** → Reza | accept: certified zero leakage via SHA-256 + Perceptual Image Hashing (zero overlap)
- [ ] D11 (Reza) Split hash verification — in: split manifests | out: verified leakage logs → Abbas | accept: dual-hash zero-leakage certificate
- [ ] **D12 (Abbas) Class weighting / custom loss config** — in: class histogram | out: **class weights (No `fl_gamma`)** → Reza | accept: **confidence tuning + custom loss active**
- [ ] D12 (Reza) Automated validation — in: validation scripts | out: automated test suite → Abbas | accept: CI tests passing
- [ ] **D13 (Abbas) Colab `YOLO26s-OBB` training** — in: Colab, Drive | out: **`YOLO26s-OBB` script (`save_period=5`)** → Reza | accept: checkpoints saved to Drive
- [ ] D13 (Reza) CPU inference profile — in: PyTorch CPU | out: latency benchmark → Abbas | accept: profile report logged
- [ ] **D14 (Abbas) Interim `YOLO26s-OBB` evaluation** — in: trained weights | out: interim class-wise mAP → Reza | accept: interim mAP@0.5 ≥ 80% (**Gate 3 interim check, Skill/MCP report**)
- [ ] D14 (Reza) Confusion matrix UI — in: evaluation logs | out: React visualizer → Abbas | accept: matrix rendered in UI
- [ ] D15 (Abbas) Gate 3 data review — in: retrained weights | out: benchmark report → Both | accept: zero leakage certified
- [ ] D15 (Reza) Weekly Gate 3 review — in: test telemetry | out: signed Gate 3 report → Both | accept: all G3 criteria met
- [ ] D15–D18 (Reza) [K.4 / active learning] Candidate caching pipeline (`data/active_learning/candidates/`, following D14 interim OBB weights)

### Week 4 — Gate 4
- [ ] D16 (Abbas) UR5 numerical DLS IK solver — in: arm dimensions | out: DLS IK solver → Reza (Int. Lead) | accept: solves in ≤ 1 ms (single IK query)
- [ ] D16 (Reza) IK pytest suite — in: IK solver module | out: automated unit tests → Abbas | accept: 100% test pass
- [ ] D17 (Abbas) Workspace envelope — in: DLS IK solver | out: reachable map (R = 0.85 m) → Reza | accept: reachability filter verified vs. URDF/limits/obstacles
- [ ] D17 (Reza) Unreachable reject — in: workspace limits | out: queue rejection logic → Abbas | accept: safely skips out-of-reach targets
- [ ] D18 (Abbas) Moving-frame kinematics — in: belt velocity vb | out: dynamic frame solver → Reza | accept: correct target tracking
- [ ] D18 (Reza) Belt velocity jitter — in: sim parameters | out: velocity noise generator → Abbas | accept: simulated belt noise
- [ ] D19 (Abbas) Quintic spline planner — in: boundary conditions | out: Jacobian-mapped spline → Reza | accept: jerk-bounded joint motion matching vb
- [ ] D19 (Reza) Trajectory viewer — in: trajectory points | out: React canvas viewer → Abbas | accept: path visualized in UI
- [ ] **D20 (Abbas) Dynamic interception & final OBB eval** — in: planner, sim, OBB weights | out: interception test + **`d20_gate4_report.md`** → Both | accept: robot touches moving box; **final mAP@0.5 ≥ 82% or Provisional G4**
- [ ] **D20 (Reza) Weekly Gate 4 review** — in: test video & mAP logs | out: signed Gate 4 report → Both | accept: **Provisional if retraining; no override scripts**

### Week 5 — Gate 5
- [ ] D21 (Abbas) ArUco + RGB-D calibration — in: conveyor target, RGB-D | out: homography H + plane πb → Reza | accept: 4-corner (X, Y) + plane-relative Z calibrated
- [ ] D21 (Reza) Config parameter store — in: matrix & plane values | out: `config.yaml` store → Abbas | accept: clean config parsing
- [ ] D22 (Abbas) Reprojection & PCA grasp test — in: measured points, depth | out: error & PCA grasp report → Reza | accept: mean < 1.0 mm, max ≤ 2.0 mm; 8-stage scoring verified
- [ ] D22 (Reza) Config validation script — in: `config.yaml` | out: schema validator → Abbas | accept: zero parsing errors
- [ ] D23 (Abbas) ByteTrack state filter — in: metric coordinates | out: filtered track states → Reza | accept: stable ID assignment
- [ ] D23 (Reza) Asyncio event bus — in: FastAPI loop | out: optimized event bus → Abbas | accept: sub-ms event dispatch
- [ ] D24 (Abbas) Interception deadline — in: velocity equations | out: deadline equations → Reza | accept: urgency sorting math
- [ ] D24 (Reza) Deadline priority queue + W5 `.env` JWT init — in: urgency equations | out: priority queue + JWT → Abbas | accept: urgency-sorted queue; JWT secrets in `.env` (zero hardcoded)
- [ ] D25 (Abbas) Mid-point milestone — in: vision, queue, sim | out: integrated video run → Both | accept: full run at ≥ 20 FPS
- [ ] D25 (Reza) Weekly Gate 5 review — in: midpoint data | out: signed Gate 5 report → Both | accept: all G5 criteria met

### Week 6 — Gate 6
- [ ] D26 (Reza) Final security audit & `.env` hardening — in: `security.py`, `.env` | out: audit & hardening report → Abbas | accept: zero hardcoded secrets verified since W5; Bandit config locked
- [ ] D26 (Abbas) Secure socket binding — in: PyBullet sockets | out: localhost binding → Reza | accept: sockets restricted to localhost
- [ ] D27 (Reza) Shift JWT finalization — in: W5 auth module | out: finalized JWT integration → Abbas | accept: end-to-end token auth verified
- [ ] D27 (Abbas) Safe sim pause hook — in: PyBullet engine | out: pause/resume hooks → Reza | accept: clean state suspend
- [ ] D28 (Reza) CORS & security headers — in: FastAPI config | out: restricted CORS → Abbas | accept: wildcards eliminated
- [ ] D28 (Abbas) Sim memory profiling — in: Valgrind/profiler | out: memory report → Reza | accept: zero memory leak
- [ ] D29 (Reza) Bandit & Ruff scans — in: codebase | out: SAST scan reports → Abbas | accept: zero High/Medium findings
- [ ] D29 (Abbas) 100-item ingestion burst — in: test scripts | out: burst test runner → Reza | accept: queue handles 100 items
- [ ] D30 (Reza) Security sign-off — in: scan results | out: security audit doc → Both | accept: clean audit certificate
- [ ] D30 (Abbas) Weekly Gate 6 review — in: test logs | out: signed Gate 6 report → Both | accept: all G6 criteria met

### Week 7 — Gate 7
- [ ] D31 (Abbas) Suction compliance model — in: PyBullet, PCA scores | out: probabilistic seal model → Reza | accept: surface-quality telemetry & slip logic verified
- [ ] D31 (Reza) Force telemetry log — in: SQLite | out: force/grasp log schema → Abbas | accept: telemetry stored in DB
- [ ] D31–D40 (Abbas) [K.4 / parallel] Factory 3D scene & dynamic environment (RFTwin / React Three Fiber front end, connected to the D36 30 Hz WebSocket joint-state stream)
- [ ] D32 (Abbas) 10 waste-item URDFs — in: mesh CADs | out: 10 packaging URDFs → Reza | accept: rigid/crushed/deformed items
- [ ] D32 (Reza) Waste metadata catalog — in: item specs | out: item metadata JSON → Abbas | accept: catalog loaded in UI
- [ ] D33 (Abbas) Clutter & tangle spawner — in: PyBullet | out: clutter spawn script → Reza | accept: overlapping waste pairs
- [ ] D33 (Reza) Clutter annotation parser — in: dataset | out: overlap tag parser → Abbas | accept: tags parsed cleanly
- [ ] D34 (Abbas) IoU overlap rejector — in: bounding boxes | out: IoU filter (> 0.25) → Reza | accept: tangled items rejected
- [ ] D34 (Reza) No-pick event logging — in: priority queue | out: no-pick event table → Abbas | accept: rejections & reasons logged
- [ ] D35 (Abbas) 6-DoF secondary arm evacuation — in: PyBullet | out: 6-DoF emptying arm + interference zone → Reza | accept: dumps bin (110°); counter resets only post-confirmation; fault policy verified
- [ ] D35 (Reza) Weekly Gate 7 review — in: clutter & evac logs | out: signed Gate 7 report → Both | accept: all G7 criteria met

### Week 8 — Gate 8
- [ ] D36 (Reza) Live video WebRTC/WS — in: React UI | out: live video player → Abbas | accept: smooth video stream
- [ ] D36 (Abbas) Robot joint-state stream — in: PyBullet joints | out: WebSocket state stream → Reza | accept: joint angles at 30 Hz (feeds dashboard and RFTwin 3D scene)
- [ ] D36–D40 (Reza) [K.4 / active learning] Operator relabeling UI (built alongside the React dashboard)
- [ ] D37 (Reza) Industrial OEE calculator — in: DB sort events | out: OEE metrics engine → Abbas | accept: A, P, Q metrics logged
- [ ] D37 (Abbas) Operational cycle metric — in: sim timing | out: cycle duration stats → Reza | accept: stats exposed in API
- [ ] D38 (Reza) UI emergency controls — in: React UI | out: E-stop button → Abbas | accept: software E-stop works
- [ ] D38 (Abbas) Software E-stop interlock — in: PyBullet | out: velocity zeroing hook → Reza | accept: immediate motion halt
- [ ] D39 (Reza) Automated batch evaluator — in: React UI | out: batch run dashboard → Abbas | accept: one-click test runs
- [ ] D39 (Abbas) Headless sim batch API — in: PyBullet | out: headless batch runner → Reza | accept: headless execution
- [ ] D40 (Reza) Operator console demo — in: full React stack | out: operator UI demo → Both | accept: live monitoring works
- [ ] D40 (Abbas) Weekly Gate 8 review — in: UI test logs | out: signed Gate 8 report → Both | accept: all G8 criteria met

### Week 9 — Gate 9
- [ ] D41 (Abbas) 100-item test suite — in: physical/sim waste | out: 100-item packaging suite → Reza | accept: balanced test suite
- [ ] D41 (Reza) Automated trial logger — in: SQLite | out: trial logging script → Abbas | accept: automated run logs
- [ ] D41–D45 (Reza) [K.4 / active learning] Colab fine-tuning export package (verified batches synced to Google Drive)
- [ ] D42 (Abbas) Trial run 1: nominal — in: vb = 0.25 m/s | out: trial 1 results → Reza | accept: simulated pick success ≥ 85%
- [ ] D42 (Reza) Trial 1 OEE report — in: DB logs | out: trial 1 OEE summary → Abbas | accept: detailed OEE report
- [ ] D43 (Abbas) Trial run 2: high speed — in: vb = 0.40 m/s | out: trial 2 results → Reza | accept: interception accuracy
- [ ] D43 (Reza) Trial 2 jitter report — in: DB logs | out: latency audit → Abbas | accept: end-to-end latency ≤ 50 ms
- [ ] D44 (Abbas) Trial run 3: clutter — in: touching items | out: trial 3 results → Reza | accept: clutter handling pass
- [ ] D44 (Reza) False-pick suppression — in: DB logs | out: misclassification log → Abbas | accept: zero false-pick errors
- [ ] D45 (Abbas) 300-cycle synthesis — in: trials 1–3 | out: aggregate statistics → Both | accept: mean accuracy ≥ 85%
- [ ] D45 (Reza) Weekly Gate 9 review — in: 300-cycle data | out: signed Gate 9 report → Both | accept: all G9 criteria met

### Week 10 — Gate 10
- [ ] D46 (Reza) Docker Compose setup — in: FastAPI, React, sim | out: `docker-compose.yml` → Abbas | accept: one-command launch
- [ ] D46 (Abbas) Headless sim container — in: PyBullet | out: sim container build → Reza | accept: container runs in CI
- [ ] D47 (Abbas) Sim-to-Real transfer — in: friction & vacuum analysis | out: Sim-to-Real report → Reza | accept: physical vacuum switch, seal-loss & friction transfer bounds defined
- [ ] D47 (Reza) OpenAPI documentation — in: FastAPI endpoints | out: OpenAPI/Swagger spec → Abbas | accept: complete API reference
- [ ] D48 (Abbas) Split-screen demo video — in: video, sim, UI | out: demo recording → Reza | accept: 1080p footage
- [ ] D48 (Reza) UI telemetry overlay — in: demo video | out: overlaid metrics → Abbas | accept: finished demo video
- [ ] D49 (Both) Code cleanup & freeze — in: whole repository | out: freeze → Both | accept: zero lint/type errors
- [ ] D49 (Both) Pre-submission audit — in: roadmap dossier | out: audit → Both | accept: quality checks pass
- [ ] D50 (Both) Final Gate 10 sign-off — in: all project assets | out: signed 10-week dossier → Leadership | accept: full deliverables pass

**All work remains on the clean `Reza` branch** (PDF Appendix F footer).

### Supplemental task register (matches PDF Appendix K.4)

| Task | Owner | Schedule / days |
|---|---|---|
| Mock simulator (JSON/WebSocket format) | Reza | D04–D10 (parallel to W1–W2) |
| Active learning: candidate caching (`data/active_learning/candidates/`) | Reza | After D14 (D15–D18, W3–W4) |
| Factory 3D scene & dynamic environment (RFTwin / React Three Fiber) | Abbas | W7–W8 (D31–D40, alongside D36) |
| Active learning: operator relabeling UI | Reza | D36–D40 (W8, alongside dashboard) |
| Active learning: Colab fine-tuning export package | Reza | W9 (D41–D45) |

## Appendix G — Three-challenge industrial traceability matrix

| Challenge | Engineering response | Responsible | Verification protocol |
|---|---|---|---|
| 1. Latency & interception deadlines | Async priority queue; DLS IK ≤ 1 ms; Jacobian-mapped quintic splines; `ttg_ms` forecasting | Abbas (planner), Reza (queue) | Synthetic stream at 25 FPS; mean end-to-end pipeline latency ≤ 50 ms |
| 2. Clutter, overlap & occlusion | **`YOLO26s-OBB`** orientation; IoU > 0.25 tangle rejection; visible-only RGB-D scoring | Abbas (perception), Reza (logging) | Zero false-pick attempts on tangled clusters; isolated items picked with > 85% purity |
| 3. Shape, deformability & moisture | PCA flatness/normal scoring; probabilistic compliant suction; active-learning loop; 6-DoF bin clearing | Abbas (physics), Reza (active learning) | Pick success across rigid, flexible, deformed slices; hardware vacuum bounded to D47 |

## Appendix H — Verification & quality control certificate (v3.5)

Quality Control & Compliance Sign-Off (**Version 3.5 — Final Reconciled Edition**):
- Dual-arm active scope fidelity (third arm deferred).
- **`YOLO26s-OBB`**, RGB-D/PCA & active learning with class weighting (no `fl_gamma`) and combined
  **TACO + ZeroWaste + synthetic conveyor-belt data**; direct θ → J6 mapping removed.
- Post-audit governance (v3.5): records refutation of the false line 309 claim in
  `simulation/inference_obb.py`, prohibits force-override bypass scripts, and authorizes
  **Provisional / Conditional Gate 4** during retraining.
- Kinematic & simulation rigor: DLS IK ≤ 1 ms, Jacobian quintic splines, R = 0.85 m filter,
  probabilistic suction, simulated vs. physical vacuum strictly separated.
- Security & data hygiene: zero hardcoded secrets from W5, dual SHA-256 + Perceptual Hashing,
  128 GB SSD / 932 GB HDD partitioning, $0.00 incremental expenditure.
- Language consistency: entire document in English.

Certified by: Independent Systems Engineering & Software Architecture Review Panel.
Date of sign-off: **December 6, 2026**. Document version: **v3.5**.

## Appendix I — Revision addendum: clarifications, assumptions & measurement boundaries

**I.1 Unified homography criteria** (supersede all earlier conflicting figures; simulated PyBullet
conveyor):

| Criterion | Value | Applies to |
|---|---|---|
| Mean reprojection error (calibration target) | mean < 1.0 mm | §8.1; Gate 5; D22 |
| Worst-case acceptance threshold (gate pass/fail) | max ≤ 2.0 mm | Gate 5; D02 and D22 |

**I.2 UR5 URDF source, xacro→URDF conversion & D06 verification**
- Source/version is an **open pre-D06 action**: no repository or commit pre-assumed. Candidate
  packages: **`Universal_Robots_ROS_Driver` and `ur_description`**. Record exact repository URL,
  commit hash/version, source `.xacro` file, and conversion command **before D06**.
- PyBullet `loadURDF` reads raw `.urdf` only (no `.xacro` macros). Convert:
  `xacro ur5.xacro > ur5.urdf`; place `ur5.urdf` beside its `.stl`/`.dae` mesh folder inside the
  simulation directory; rewrite mesh paths as relative paths.
- **Mandatory D06 checks** (more than visual rendering): link lengths vs. §7.1, joint count &
  ordering, joint axes & limits, end-effector link name, tool orientation, model scale, inertial
  parameters, collision geometry, active joint-command motion response.

**I.3 Suction simulation vs. physical vacuum:** PyBullet uses dynamic constraint anchoring + a
probabilistic surface-quality gate. It does not simulate compressible fluid dynamics, vacuum
pressure drop (kPa), mass flow, or gasket air leakage. Gates 7/9 pick-success metrics evaluate
trajectory accuracy, geometric clearance, and surface-score gating — **not** physical seal
integrity. Real vacuum + Digital Vacuum Switch behavior validated strictly in hardware (D47).

**I.4 Schedule & method clarifications (v3.5 Amended)**
- **IK solver (D16): all SCARA references are removed.** Deliverable = UR5 numerical DLS IK solver
  (receiver: Reza, Integration Lead), ≤ 1 ms criterion preserved.
- mAP@0.5 ≥ 80% (D14) is strictly the **interim** Gate 3 check; mAP@0.5 ≥ 82% is the **final**
  evaluation verified and logged by Abbas in D20 before Gate 4 sign-off. Focal Loss (`fl_gamma`) is
  replaced by **Class Weighting / Custom Loss**. Gate 4 may be held open as **Provisional /
  Conditional** without override scripts.
- JWT: Week 5 uses `.env` from Day 1 (zero hardcoded secrets); D26 (W6) = final security audit &
  environment hardening; D27 = final JWT integration testing.
- Complementary leakage checks: SHA-256 (D01) catches byte-identical duplicates; Perceptual Image
  Hashing + strict scene-disjoint partitioning (D11) catches near-adjacent frames of one scene.

**I.5 Latency measurement boundaries:** see the three explicit start/end definitions under §5
(Key constants). Do not conflate IK solve time, command roundtrip, and end-to-end pipeline latency.

## Appendix J — Executive engineering decisions & open-item register

**J.1 Open engineering items (not yet frozen — exactly 3):**
1. Exact UR5 URDF repository, version/commit hash, and `.xacro` conversion artifact — fix **before
   D06**.
2. Final mechanical clearance & payload verification of the 6-DoF bin-emptying arm vs. bin geometry
   and hinge axes — **before D35**.
3. Empirical calibration of the RGB-D height percentile (90th–95th), edge-distance threshold
   relative to pad diameter D, and composite scoring weights w1…w6 — **D22 and D47**.

**J.2 Secondary arm 6-DoF recommendation:** 4-DoF could service fixed-hinge bins in an unobstructed
layout; 6-DoF is the recommended baseline for collision-free orientation control in cluttered
multi-bin spaces. Engineering recommendation grounded in workspace-dexterity constraints — not a
direct comparative literature benchmark.

**J.3 Dual-arm active scope vs. three-arm concept:** full concept = two picking arms + one
bin-emptying arm; active 10-week scope = one UR5 picker + one 6-DoF evacuator. **Zero code or
simulation assets for the second picking arm during Weeks 1–10.**

**J.4 Suction hardware architecture:** inline particulate filter on the vacuum line + Digital
Vacuum Switch giving binary vacuum-confirmation feedback to the Arduino Uno. On seal loss or
occlusion: failure logging and recovery **without halting the conveyor**. Distinct from PyBullet's
constraint approximation; validated exclusively in D47.

**J.5 Grasp point policy:** OBB Center = initial search seed only; final 3D pose [x, y, z, nx, ny,
nz] selected by the 8-stage RGB-D/PCA/scoring pipeline (§6.5). Items without a valid graspable
surface are rejected cleanly and logged as model limitations — never forced blind picks.

## Appendix K — Factory simulation integration decisions

Added after the v3.3 sign-off (Appendix H). Changes no earlier section except the term "discharge
chute" in SR-02 and §7.2.

**K.1 Industrial context:** the bin output is termed a **discharge chute**; D35 remains the 6-DoF
arm tilting the bin. The report `bunker_emptying_2026` is industrial context only (real MRFs route
sorted items through chutes into buffer bunkers so the line never stops for bin handling). Buffer
bunkers, the chain-floor conveyor, and the central baler are **out of the 10-week scope**.

**K.2 Headless PyBullet server + mock simulator (Reza; parallel to D04–D10):** PyBullet runs as a
headless server receiving JSON commands (pick with [x, y, z], `EMPTY_BIN`) and returning execution
receipts + joint telemetry. Dashboard/DB/front end are developed in parallel against a **mock
simulator** imitating the same JSON/WebSocket format. **Transport separation:** the D09 IPC bridge
carries execution commands/receipts between FastAPI and PyBullet (IPC < 2 ms, roundtrip ≤ 100 ms);
WebSocket is used strictly to stream 30 Hz joint telemetry to the front end. When the real PyBullet
joint-state stream (D36) is live in Week 8, the front-end WebSocket endpoint switches from mock to
real. **The Week 1–2 schedule and Gates 2 and 4 do not change.**

**K.3 Factory 3D scene (Abbas; within scope, W7–8 / D31–D40 alongside D36):** front-end
visualization layer only. Structure and React Three Fiber code taken from **RFTwin**
(github.com/WayneChou-bot/RFTwin), **owned by Abbas**. Physics and arm motion remain **100% in
PyBullet**. Joint telemetry reaches the 3D scene over WebSocket at 30 Hz from D36. Line-level KPIs,
if needed, are computed by the single FastAPI backend from PyBullet logs in the project's **single
SQLite database** (no second database is added).

**K.4 Supplemental task register:** see the table under Appendix F above (preserves Appendix F
pagination; no changes to existing Gate criteria).

---

## Companion-only note A — Tools in the development environment (NOT part of the PDF)

> This section is an MD-only environment note. It does not exist in the authoritative PDF and
> imposes no gate criteria. Descriptions follow each repository's own README.

- **recursive-llm** — https://github.com/grishahq/recursive-llm (`grishahq/recursive-llm`).
  Recursive Language Models library for long-context processing; keeps context in a Python REPL to
  reduce token use.
- **codebase-memory-mcp** — https://github.com/DeusData/codebase-memory-mcp
  (`DeusData/codebase-memory-mcp`). MCP server that indexes a code base into a knowledge graph for
  coding agents.

## Companion-only note B — Working rules quick reference (NOT a substitute for Section 0)

> Summary for convenience only. Section 0 and the PDF always win over this list.

1. Treat the v3.5 PDF as the source of truth; obey the full Section 0 safety contract (all 32 rules).
2. Keep the phases and gate order as written; do not move Week 1–2 simulation work behind the
   dashboard work (companion guidance consistent with the PDF gate order); do not use force-override
   scripts.
3. All physics lives in PyBullet only; the front end only reads telemetry (nothing is imported
   into another 3D engine).
4. Use the single SQLite database on the FastAPI backend; do not add a second database.
5. Zero hardcoded secrets from Week 5 onward; keep secrets in `.env` (D26 audit, D27 finalization).
6. Keep datasets and `.venv/` off the 128 GB SSD (HDD only); `.venv` is mandatory and isolated.
7. Do not build anything for the second picking arm.
8. Work exclusively on the `Reza` branch inside `D:\Machine learning\TraceSort\Main project`;
   nothing goes to GitHub; every week ends with the full PowerShell/pnpm gate and a 32-rule
   compliance report.