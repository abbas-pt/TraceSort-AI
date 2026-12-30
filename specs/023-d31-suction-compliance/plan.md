# Implementation Plan: Task D31 - Suction Compliance Model (Surface-Quality Telemetry & Slip Logic)

**Branch**: `023-d31-suction-compliance` | **Date**: 2026-12-25 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `/specs/023-d31-suction-compliance/spec.md`

## Summary

Deliver the Week 7 suction compliance model as a new, additive module `simulation/suction_compliance.py` that sits on top of the unchanged D08 `SuctionGripper` and turns the D08 seal gate into a measurable, auditable compliance layer. `SuctionComplianceModel` keeps the physics 100% in PyBullet terms: it decides *whether* to anchor, and the injected D08 `SuctionGripper.try_attach()` still creates the single `JOINT_FIXED` constraint and `release()` still removes it. The model adds (a) a structured **surface-quality assessment** - the D08 hard gate (`C_flat <= min_flatness` -> `FLATNESS_BELOW_MIN`, `C_tilt_rad >= max_tilt_rad` -> `TILT_ABOVE_MAX`) plus the D22-style clipped normalised tilt cost `C_tilt = min(1, C_tilt_rad / max_tilt_rad)`, the `attachment_probability` (identical to the D08 static formula) and an `ACCEPTED`/rejection `gate_reason`; (b) a **probabilistic attach gate** - one seeded uniform `seal_sample` per `attempt_attach`, attached only when `seal_sample < attachment_probability`, otherwise `SEAL_SAMPLE_FAILED`, then exactly one anchor call `try_attach(object_id, 1.0, 0.0)` whose failure is reported as `ANCHOR_FAILED`; (c) **slip logic** - the timestep-normalised hazard `1 - exp(-slip_hazard_per_s * (1 - attachment_probability) * dt)` with one seeded sample per `step(dt)`, the D08 `release()` on a slip, no slip at zero hazard (a perfect seal has zero hazard) and detection of an externally lost anchor as `ANCHOR_LOST`; and (d) **structured surface-quality telemetry** - one fixed-key JSON-serialisable record per assessment request, attach attempt, slip, release and anchor loss with a monotonic `sequence`, a deterministic summary and a `telemetry_sha256` digest in a schema `1.0` payload ready for Reza's D31 DB log. `run_compliance_probe()` runs a deterministic scenario matrix (perfect, flatness boundary, tilt boundary, marginal, degraded-with-slip, monotonicity grid, D08 probability identity, digest stability) and returns a `PASS`/`FAIL` verdict; `write_compliance_json()` / `write_compliance_report()` write the git-ignored `runs/suction/d31_suction_compliance.json` and the tracked `simulation/reports/d31_suction_compliance_report.md`, and `tests/test_d31_suction_compliance.py` proves telemetry, gating, slip triggers, determinism, the live `bullet.DIRECT` constraint path and every documented edge case. No fluid, leakage or vacuum pressure dynamics are modelled, and no D01-D30 module is modified.

## Technical Context

**Language/Version**: Python 3.10.1 (`D:\TraceSort-Data\.venv`)

**Primary Dependencies**: Standard library only - `dataclasses`, `hashlib`, `json`, `math`, `pathlib`, `random`, `typing` - plus the existing repository module consumed read-only: `simulation.sim_gripper` (`SuctionGripper`, `GripperConfig`, `SurfaceQualityInput`, `AttachmentState`), which is the only place `pybullet` enters the process. `pytest` for the suite (`pytest.ini` sets `pythonpath = .`). No new third-party dependency, no database, no physics-engine import in the D31 module itself (PyBullet is reached only through the injected D08 gripper; the live `bullet.DIRECT` client is created in the test module).

**Storage**: No database. One git-ignored compact JSON artifact (`runs/suction/d31_suction_compliance.json`) and one tracked Markdown evidence report (`simulation/reports/d31_suction_compliance_report.md`).

**Testing**: `pytest` run as `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest tests/test_d31_suction_compliance.py -q`. Deterministic: fixed seeds, no sleeps, no threads, no wall-clock time; the PyBullet path uses isolated `bullet.DIRECT` clients exactly as `tests/test_d08_gripper.py` does.

**Target Platform**: Local Windows laptop, CPU only, offline, zero budget.

**Project Type**: Single Python simulation library (`simulation/`) with tests in `tests/`.

**Performance Goals**: The pure gate/slip/telemetry paths are O(1) per call and allocation-light; the default probe (scenario matrix + 10x10 monotonicity grid + 200-step perfect-seal run) must finish in well under a second so the D31 test module stays fast.

**Constraints**: `simulation/train_obb.py`, `d13_yolo11_obb_colab.ipynb`, `simulation/paths.py`, `simulation/robot_daemon.py`, `simulation/sim_gripper.py` and every completed D26-D30 module/test/report stay unmodified; D08 `GripperConfig` defaults and the D08 gate formula are consumed unchanged; no fluid/vacuum pressure dynamics; no SQLite; no second picking arm; `ValueError`/`RuntimeError`/`TypeError` on invalid configuration and usage; no `simulation/reports/week_07_summary.md`; no `git commit`/`git push`.

**Scale/Scope**: One new module (`simulation/suction_compliance.py`), one new test module (`tests/test_d31_suction_compliance.py`), one new report (`simulation/reports/d31_suction_compliance_report.md`), one git-ignored JSON artifact path and this Spec-Kit folder.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Gate | Status | Evidence |
|---|---|---|
| I. Zero-Budget Execution | PASS | Standard library plus the existing D08 module; no paid service, no new dependency. |
| II. PyBullet Owns All Physics | PASS | The attachment is a PyBullet `JOINT_FIXED` constraint created and removed by the unchanged D08 `SuctionGripper`; D31 adds only a probabilistic surface-quality gate and a slip hazard heuristic on top of it and states explicitly that no fluid/vacuum dynamics are modelled. |
| III. Two-Arm Scope Only | PASS | The compliance model is gripper-level; no arm is added, built or modified. |
| IV. Heavy Data on HDD | PASS | No datasets or checkpoints; the JSON artifact is a small file under the git-ignored `runs/` tree. |
| V. Pytest for Every Code Task | PASS | New `tests/test_d31_suction_compliance.py` plus a full-suite regression run. |
| Single SQLite database | PASS | No storage layer touched; the payload is a handoff contract for Reza's log, not a database. |
| Day-level scope discipline | PASS | Scope limited to D31 (compliance model, tests, evidence); no D32-D35 work and no Week 7 summary. |
| Automatic Weekly Summary Rule | PASS | The Week 7 summary is a D35 deliverable and is not claimed here. |
| Open Item honesty | PASS | Quality/tilt/slip values are recorded as simulation heuristics (D08 defaults), not calibrated hardware values; the physical vacuum switch is named as D47 scope. |
| D08 contract fidelity | PASS | `SuctionGripper`, `GripperConfig`, `SurfaceQualityInput` and `attachment_probability` are consumed unchanged; D31 asserts floating-point identity with the D08 probability across a grid. |

**Result**: No violations; Complexity Tracking records the two deliberate modelling assumptions (pure-Python gate/slip math for the probe and the hazard-based slip heuristic instead of pressure dynamics).

## Project Structure

### Documentation (this feature)

```text
specs/023-d31-suction-compliance/
├── spec.md              # Feature specification (completed by $speckit-specify)
├── plan.md              # This file ($speckit-plan output)
├── research.md          # Phase 0 output: gate, sampling, slip, telemetry and evidence decisions
├── data-model.md        # Phase 1 output: entities, validation, record schema and payload contract
├── quickstart.md        # Phase 1 output: runnable validation guide
├── contracts/           # Phase 1 output: public API contract
│   └── suction_compliance_api.md
├── checklists/
│   └── requirements.md  # Requirement quality checklist
└── tasks.md             # Phase 2 output ($speckit-tasks)
```

### Source Code (repository root)

```text
simulation/
├── suction_compliance.py      # D31 NEW: config, assessment, model, telemetry, probe, writers
├── sim_gripper.py             # D08 UNCHANGED (SuctionGripper consumed read-only for anchoring)
├── paths.py                   # UNCHANGED
├── robot_daemon.py            # D09/D26 UNCHANGED
└── reports/
    └── d31_suction_compliance_report.md   # D31 NEW compliance evidence

tests/
├── test_d08_gripper.py               # UNCHANGED
├── test_d31_suction_compliance.py    # D31 NEW test module
└── ...                               # all other existing tests unchanged

runs/
└── suction/
    └── d31_suction_compliance.json   # D31 NEW artifact, git-ignored
```

**Structure Decision**: The repository is a single Python simulation project. D31 adds exactly one module under `simulation/`, one test module under `tests/`, one Markdown report and one git-ignored JSON artifact, matching the D21-D29 convention. The compliance model is wired by composition: it receives the existing D08 `SuctionGripper` (or any object exposing the same anchor API) so every existing module remains byte-identical - the strongest possible guarantee that the D08 gate and constraint code are intact.

## Phase 0 / Phase 1 Outputs

- `research.md` records the seven D31 decisions (delegate constraint anchoring to the unchanged D08 gripper, reuse the D08 probability formula for identity, one seeded uniform sample per attempt, hazard-based slip sampling with `-expm1`, a single monotonic telemetry stream with a `telemetry_sha256` digest, a deterministic probe plus artifact writers, and the additive stdlib-only import boundary) with rejected alternatives.
- `data-model.md` records every entity, field validation rule, the event/gate-reason vocabulary, the fixed record key order, the summary and payload contracts and the report contract.
- `contracts/suction_compliance_api.md` records the public call signatures, return types, JSON key order and error contract.
- `quickstart.md` records the runnable validation commands and expected outcomes.

## Complexity Tracking

| Violation | Why Needed | Simpler Alternative Rejected Because |
|-----------|------------|-------------------------------------|
| The compliance probe runs against an in-process anchor backend instead of live PyBullet stepping | The probe is the deterministic evidence generator (digest stability, monotonicity grid, slip sweep) and must run without a physics server or wall-clock stepping; the real PyBullet constraint path is proven live in `tests/test_d31_suction_compliance.py` with a `bullet.DIRECT` client and the unchanged D08 `SuctionGripper`. | Driving the probe through a stepped `Workcell` would add GUI/thread nondeterminism, runtime cost and coupling to the protected D09 daemon for evidence that is about the gate math. |
| Slip is modelled as a constant-hazard memoryless process (`1 - exp(-hazard * dt)`) | It is the exact timestep discretisation of the D08 `slip_hazard_per_s` heuristic, keeps `p_slip` independent of how the time is split and matches the D08 `step(dt)` semantics. | Modelling pressure decay or leakage would require fluid/vacuum dynamics that the roadmap bounds to D47 and would break the "100% PyBullet terms" rule. |
| Telemetry payload + report writers beyond the roadmap's one-line D31 deliverable | D31 is `[Share -> Reza for D31 DB log]`; the handoff needs a stable schema with a digest, and the Week 7 chain records each day's evidence as a deterministic Markdown report plus a git-ignored JSON artifact. | Reporting only the pytest count would leave Reza without the telemetry schema at Gate 7. |

**Post-design re-check**: PASS after Phase 1 design. The design adds no dependency, no fluid/vacuum physics, no second arm, no database and no D32+ scope; gating, slip, telemetry, determinism and the live constraint path are all verifiable with `pytest`.
