# Week 6 Summary (Sprint D26-D30 / Gate 6 Deliverable)

**Date**: 2026-12-20
**Track**: B (direct documentation/validation + `pytest`; no new Spec Kit folder for D30 per roadmap §0.1)
**Gate 6 owner**: Abbas (leads Gate 6) | **Co-sign**: Reza (Security Sign-Off)
**Gate 6 status**: **Abbas-side closed, formal closure pending Reza (Bandit/Ruff, JWT, live queue/IPC sync)**

## 1. Completed Deliverables (Sprint D26-D30)

- **D26:** Secure socket binding — `DaemonConfig` in `simulation/robot_daemon.py` enforces a literal loopback `bind_host == "127.0.0.1"` (rejects `0.0.0.0`, external IPv4/IPv6 and non-literal hostnames with `ValueError`); `simulation/closed_loop.py` and `simulation/world.py` audited socket-free; listener uses the platform exclusive bind (`SO_EXCLUSIVEADDRUSE` on Windows, `SO_REUSEADDR` elsewhere) so a second local socket cannot bind the loopback port; D09 v3.1 IPC surface kept backward compatible (G-3 later adds additive `PAUSE`/`RESUME` packets and the public daemon helpers `extend_active_deadline` / `fail_pending_operation`; existing receipt keys and error codes unchanged); tests `tests/test_d26_security.py` (**17** tests); report `simulation/reports/d26_security_binding.md`; Spec Kit `specs/019-d26-secure-socket-binding/` (spec, plan, tasks, research, data-model, quickstart, `checklists/requirements.md`, `contracts/d26_socket_binding_api.md`).
- **D27:** Safe sim pause hook — `SimulationPauseController` + `PausableWorkcell` (`simulation/sim_pause.py`) clean state suspend/resume; G-3 later extended `simulation/robot_daemon.py` additively with the public helpers (`extend_active_deadline`, `fail_pending_operation`) and the additive `PAUSE`/`RESUME` IPC packets (existing v3.1 receipts and error codes unchanged); pause-aware deadline extension; bounded pause fails with structured `PAUSE_TIMEOUT`; deterministic telemetry schema `1.0`; tests `tests/test_d27_pause.py` (**24** tests); report `simulation/reports/d27_safe_pause_report.md`; Spec Kit `specs/020-d27-safe-sim-pause/` (incl. `contracts/sim_pause_api.md`).
- **D28:** Sim memory profiling — `SimulationMemoryProfiler` (`simulation/memory_profile.py`) using standard-library `tracemalloc` + `gc.collect()`; clean probe net growth **332 bytes over 30 cycles** vs threshold `65536` bytes (`11.067` bytes/cycle, leak **NO**), negative control **83124 bytes** flagged `FAIL` (proves the detector is live); JSON artifact `runs/memory/d28_memory_profile.json`; tests `tests/test_d28_memory_profile.py` (**16** tests); report `simulation/reports/d28_memory_profile_report.md`; Spec Kit `specs/021-d28-sim-memory-profiling/` (incl. `contracts/memory_profile_api.md`).
- **D29:** 100-item ingestion burst — `BurstTestRunner` (`simulation/burst_runner.py`) drives the whole burst through the existing D24 priority queue on the deterministic tick model; **100/100 ingested and completed**, `dropped = 0`, `rejected = 0`, `799` ticks, `39.95` s simulated, `2.503` items/s, **no deadlock**; D28 memory window net growth **379 bytes over 3 cycles** vs threshold `65536` bytes (leak **NO**); 100 deterministic receipts with `receipts_sha256 = f9811f71fd9cc58c2ffeb073c7e831bd3b20aecb94bd44ca27440ee85b12a328`; JSON artifact `runs/burst/d29_burst_report.json`; tests `tests/test_d29_burst.py` (**25** tests); report `simulation/reports/d29_burst_report.md`; Spec Kit `specs/022-d29-100-item-burst/` (incl. `contracts/burst_runner_api.md`).
- **D30:** Weekly Gate 6 review (Track B) — signed Gate 6 checklist `simulation/reports/gate_06_review.md` plus this weekly summary; no new Spec Kit folder created (Track B per roadmap §0.1).

Integrated Gate 6 evidence:

| Measurement | Value |
|---|---|
| D26 loopback binding | PASS — literal `127.0.0.1` enforced; `0.0.0.0`/external rejected; exclusive bind (`SO_EXCLUSIVEADDRUSE` on Windows) |
| D27 pause/resume | PASS — 3 cycles, state preserved, deadline extended `4.5 s`, `PAUSE_TIMEOUT` bounded |
| D28 clean net growth | `332` bytes / 30 cycles (threshold `65536` B), leak NO |
| D28 negative control | `83124` bytes, verdict FAIL (detector proven live) |
| D29 burst completion | 100/100 ingested + completed, `0` dropped, `0` rejected, no deadlock |
| D29 burst memory | `379` bytes net / 3 cycles (threshold `65536` B), leak NO |
| Gate 6 status | **Abbas-side closed, formal closure pending Reza (Bandit/Ruff, JWT, live queue/IPC sync)** |

**D29 non-saturating tick-model caveat:** the `100/100` result holds in the non-saturating regime (default `0.25 s` pick vs. `0.40 s` release headway = `0.10 m` at `0.25 m/s`, `8` ticks). Under a `2.0 s` pick (near D20's `~2.04 s` interception), the single arm saturates and the runner degrades gracefully to **`24/100` completed (`76` rejected by the D24 deadline gate, `0` deadlock)**.

## 2. Exact pytest Pass Count

- **Week 6 module verification** — `python -m pytest tests/test_d26_security.py tests/test_d27_pause.py tests/test_d28_memory_profile.py tests/test_d29_burst.py -q`:
  - **`82 passed in 18.19s`**, 0 failures, 0 skipped.
  - Breakdown: D26 = **17**, D27 = **24**, D28 = **16**, D29 = **25** (`17 + 24 + 16 + 25 = 82`).
- **Full project suite** — `python -m pytest -q`:
  - **`379 passed, 1 skipped in 91.35s`** out of **`380 collected`**, 0 failures.
  - Collection breakdown: **`278`** (through Week 5) + **`6`** D14 fail-closed tests (= **`284`** through Week 5) + **`82`** (Week 6 modules: D26 = 17, D27 = 24, D28 = 16, D29 = 25) + **`14`** (`tests/test_w6_closed_loop.py`) = **`380` collected** (`379 passed, 1 skipped`).
  - The single skip is the pre-existing optional-dataset guard in `tests/test_d13_obb_training.py` (`"optional D13 dataset is not present at ..."`); it is unrelated to Week 6 and is unaffected by the D29 `pybullet` docstring fix.
- Week 6 modules contribute **82** of the **379** passing tests (the closed-loop suite contributes another **14**); no Week 6 test is skipped or xfailed.

## 3. Contracts & Artifacts Ready for Handoff to Reza

**Ready (Abbas side, verified here):**
- `specs/019-d26-secure-socket-binding/contracts/d26_socket_binding_api.md` — `DaemonConfig.bind_host` literal `127.0.0.1` enforcement.
- `specs/020-d27-safe-sim-pause/contracts/sim_pause_api.md` — `SimulationPauseController`, `PausableWorkcell`, additive `PAUSE_TIMEOUT` error value, telemetry schema `1.0`.
- `specs/021-d28-sim-memory-profiling/contracts/memory_profile_api.md` — `SimulationMemoryProfiler`, deterministic JSON schema `1.0`.
- `specs/022-d29-100-item-burst/contracts/burst_runner_api.md` — `BurstTestRunner`, deterministic metrics + receipts schema `1.0`.
- Reports: `simulation/reports/d26_security_binding.md`, `d27_safe_pause_report.md`, `d28_memory_profile_report.md`, `d29_burst_report.md`.
- Machine-readable artifacts: `runs/memory/d28_memory_profile.json`, `runs/burst/d29_burst_report.json`.
- D09/D26 v3.1 IPC surface kept backward compatible for the operator console / D38 E-stop UI: existing receipt keys and error codes unchanged; D26 adds the exclusive loopback listener bind (`SO_EXCLUSIVEADDRUSE` on Windows, `SO_REUSEADDR` elsewhere), G-3 adds the additive `PAUSE`/`RESUME` packets plus the public daemon helpers (`extend_active_deadline`, `fail_pending_operation`), and `PAUSE_TIMEOUT` only adds a new value to the free-form `error_code` field.

**Not verified here / pending on Reza's side (explicitly NOT claimed as complete):**
- Reza's **Security Sign-Off** (Gate 6 co-sign).
- **Bandit / Ruff clean** static-analysis run on the full repository (Reza's audit responsibility).
- **JWT finalization** / `.env` JWT activation.
- Live D09 IPC round trip, SQLite writes, dashboard/operator-console integration.
- D29 **queue sync** against Reza's backend queue.

## 4. Open Boundaries Deferred to Subsequent Weeks

- **Gate 6 status:** **Abbas-side closed, formal closure pending Reza (Bandit/Ruff, JWT, live queue/IPC sync)**; Abbas-side evidence in `simulation/reports/gate_06_review.md` is complete.
- **Live PyBullet stepping vs. tick model:** D29 timing is modelled by the deterministic tick loop (`belt_speed * tick_s`), not live PyBullet stepping; live stepping validation is deferred.
- **Memory scope:** D28/D29 measure Python-side traced allocations via `tracemalloc`; PyBullet's C++ arena memory is outside that lightweight scope.
- **Week 7 (D31-D40) not started:** suction compliance model (D31), 10 waste-item URDFs (D32), clutter/tangle spawner (D33), IoU overlap rejector (D34), 6-DoF bin-emptying arm (D35), and the RFTwin React Three Fiber scene (D31-D40).
- **Week 6 pushed:** Week 6 (D26-D30) was pushed at commit `8fab5c7` (`origin/Abbas`); no Week 7 (D31+) work has been started.

## 5. OBB Accuracy & Focal-Loss Status (D12 / D13 / D14)

- **Focal loss is NOT applied — D12 remains unmet:** `fl_gamma=2.0` is **not present in the saved `yolo26s-obb` checkpoint's `train_args`** (`simulation/reports/w6_d1_obb_diagnostic.json` records `cls: 2.0` but no focal-loss argument). The checkpoint that was actually saved does not carry it, so focal loss was not applied for D12; under R-1 the unsupported `fl_gamma=2.0` argument has been removed from `simulation/train_obb.py` and `simulation/notebooks/d13_yolo11_obb_colab.ipynb`.
- **`fl_gamma` intentionally omitted for `yolo26s-obb`:** the YOLO26 training API does not support `fl_gamma`, so D12 focal loss remains **unmet / pending a custom loss or roadmap amendment**.
- **Disambiguated `mAP@0.5` figures (three sources, three models/runs — not interchangeable):**
  - **`30.19%`** — Colab `yolo26s-obb` training metrics (`metrics/mAP50(B) = 0.30188` in the saved checkpoint's `train_metrics`).
  - **`25.63%`** — the W-1 diagnostic JSON for that same `yolo26s-obb` checkpoint (`summary.classwise_map50 = 0.256274`).
  - **`20.50%`** — the `yolo11n-obb` nano baseline diagnostic Markdown (`simulation/reports/w6_d1_obb_diagnostic.md`, matching the Gate 4 record).
- **Unmet accuracy gates:** interim `mAP@0.5 >= 80%` (D14 / Gate 3) and final `mAP@0.5 >= 82%` (D20 / Gate 4) are **not met** by any checkpoint to date.
- **Approved exception / baseline-vs-retrain diff:** the Week 6 edits to `simulation/train_obb.py` and `d13_yolo11_obb_colab.ipynb` were made for the `yolo26s-obb` retraining run and are to be tracked explicitly as an approved exception (baseline remains `yolo11n-obb`).

## 6. Carried Risks for Week 7

- **D29 saturation / bounded-queue testing:** the 100/100 burst is a non-saturating regime (`0.25 s` pick vs. `0.40 s` release headway); a `2.0 s` pick (near D20's `~2.04 s` interception) degrades gracefully to `24/100` completed (`76` rejected, `0` deadlock). Dedicated saturation and bounded-queue coverage is still owed.
- **Single PyBullet stepping/pause owner + IPC verb (Reza):** D27 pause is a local controller hook only; a single agreed owner for PyBullet stepping/pause and the matching IPC verb must be settled with Reza before daemon, pause hook and live sim can be integrated.
- **`tracemalloc` blind spot (PyBullet C++ memory):** D28/D29 profile Python-side traced allocations only; PyBullet's C++ arena memory is outside that scope.
- **`T-4` (scene-level split):** scene-level split integrity remains a carried verification item.
- **`T-5` (inference fail-closed):** inference paths must fail closed when weights/model are missing, unreadable or corrupt (no silent mock fallback).
- **Unmet `mAP@0.5` gates:** interim `>= 80%` (D14 / Gate 3) and final `>= 82%` (D20 / Gate 4) remain unmet, and `fl_gamma=2.0` is absent from the saved `yolo26s-obb` checkpoint's `train_args` (focal loss not applied).

## 7. Dated Deviation Notes — TACO + ZeroWaste Retraining Phase (P1 / P2 / P3 / P5)

**Dated note — 2026-12-22 (branch `Abbas`).** Recorded before Week 7 (D31+) starts; no Week 7 file was created or modified, and no training was run locally (ZeroWaste is downloaded/merged inside Google Colab / Google Drive only).

- **P3 — D12 deviation (approved) — Focal Loss deferred:** YOLO26's training API does not support `fl_gamma`, so Focal Loss (`gamma=2.0`, `alpha_t`) is formally deferred in favour of data balancing (`TACO + ZeroWaste` merge), targeted conveyor augmentations (horizontal motion blur, dark conveyor-background CutMix, colour jitter) and `cls` loss weighting (`cls=2.0`). `fl_gamma` stays absent from `simulation/train_obb.py` and `simulation/notebooks/d13_yolo11_obb_colab.ipynb`; D12 remains unmet as previously recorded in §5.
- **P5 — D13 deviation (approved) — model architecture:** the retraining architecture is `yolo26s-obb` instead of the roadmap's baseline `YOLO11n-OBB`. The baseline remains `YOLO11n-OBB` for traceability (approved exception / baseline-vs-retrain diff, §5).
- **Protected-file exception note:** the only edits to protected files are additive — the G-3/G-6 additive edits in `simulation/robot_daemon.py` (public helpers `extend_active_deadline` / `fail_pending_operation` and additive `PAUSE`/`RESUME` IPC packets; existing v3.1 receipts and error codes unchanged) and the C2/R-1 edits in `simulation/train_obb.py` / `simulation/notebooks/d13_yolo11_obb_colab.ipynb` (removal of the unsupported `fl_gamma`, plus `cls` / `freeze` / `save_period` / `resume` pass-throughs). No existing test was weakened, deleted or skipped; `pytest.ini`, `simulation/sim_pause.py`, `simulation/memory_profile.py` and `simulation/burst_runner.py` were not modified in this phase.
- **P1 / T-4 — scene-disjoint split with Hamming clustering:** `simulation/dataset_split.py` gained optional scene/sequence grouping (`scene_group_key`, `scene_group_key_from_path`) plus dHash Hamming-distance clustering (`hamming_threshold`, default `0` for backward compatibility, `6`–`8` recommended for ZeroWaste video frames) and a compact `split_manifest.json` export (split counts, SHA-256 + dHash summaries, class histogram) ready to hand to Reza for the zero-leakage certificate.
- **P2 — ZeroWaste 5-stream mapping:** `simulation/obb_converter.py` gained `ZEROWASTE_CLASS_TO_STREAM` and `map_zerowaste_class(name_or_id)` (fails loudly on unknown classes, no silent defaulting) targeting the existing streams `0 residue_debris`, `1 rigid_plastics`, `2 soft_plastics`, `3 cardboard_paper`, `4 metals`; mirrored in the handoff file `simulation/reports/class_stream_alias.json`.
- **Colab workflow prep (Reza's suggestions + safe resume):** `simulation/train_obb.py` and `simulation/notebooks/d13_yolo11_obb_colab.ipynb` pass `cls` and optional `freeze` through, keep `save_period=5` and auto-resume from Drive (`resume=True` when `weights/last.pt` exists), and expose an optional guarded `albumentations` conveyor hook (`build_conveyor_augmentations()` — horizontal motion blur, dark conveyor-background CutMix, colour jitter; returns `None` when `albumentations` is absent so local tests never require it). The notebook downloads/extracts ZeroWaste in `/content/` + Drive, merges it with TACO into a single `nc: 5` YOLO-OBB dataset, splits it with the upgraded helper and produces `results.csv` + checkpoint SHA-256 + manifest JSON for download back to `D:\TraceSort-Data`.


