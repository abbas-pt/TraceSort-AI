# Implementation Plan: Suction Gripper Model (D08)

**Branch**: `001-suction-gripper-model` (setup-plan feature identifier; current Git branch: `main`) | **Date**: 2026-12-08 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/001-suction-gripper-model/spec.md`

## Summary

Add an internal PyBullet suction-gripper module that attaches the existing workcell item to the UR5 tool with a dynamic fixed constraint, gates attachment using surface flatness and normal tilt, and releases or slips by removing the constraint. Integrate the gripper at the current workcell attach/release transitions. Preserve the `simulation.run` CLI, `create_workcell` signature, `Workcell.step/close` lifecycle, and the existing D01-D07 behavior. Do not modify the existing UR5 kinematics interface or introduce fluid/vacuum simulation.

## Technical Context

**Language/Version**: Python 3.10.1 (observed in the current environment; current venv is in the workspace on C:)

**Primary Dependencies**: PyBullet 3.2.7 and `pybullet_data` (observed in the current environment), Python standard library (`dataclasses`, `math`, `random`); pytest for validation. No new runtime dependency.

**Storage**: None. Gripper state is in-memory PyBullet/workcell state; no database or persistent artifact.

**Testing**: pytest. Preserve the 39 D01-D07 baseline tests and add D08 unit/integration coverage under `tests/`. Run them with the constitution-compliant HDD environment.

**Target Platform**: Existing Windows local simulation environment; PyBullet GUI and DIRECT/headless modes.

**Project Type**: Internal Python simulation module in the `simulation` package.

**Performance Goals**: Keep the workcell physics timestep at the existing 1/240 second. Gripper step work is bounded to attachment-state checks and a constant number of constraint/RNG operations; no iterative fluid simulation or per-step pose rewrite.

**Constraints**: $0 budget; all simulated physics remains in PyBullet; create/remove a dynamic constraint instead of resetting the held object's pose; no fluid, kPa pressure-drop, or air-leakage model; physical vacuum validation remains D47. Preserve `create_workcell(config, gui=True, enable_pick=True)`, `Workcell.step()`, `Workcell.close()`, and `simulation.run` CLI behavior. Do not add an arm, touch Reza-owned backend/database work, or change SSD/HDD data policy.

**Scale/Scope**: One simulated held object and the existing primary UR5 arm for D08. No additional robot, service, database, perception pipeline, or real vacuum model.

## Constitution Check

**Pre-design gate: PASS**

- **Zero budget**: Use installed PyBullet and Python standard library; add no paid service or dependency.
- **PyBullet owns physics**: Attachment, release, slip, and object motion are PyBullet constraint/physics behavior.
- **Two-arm limit**: D08 adds a gripper to the existing primary UR5; it creates no additional arm.
- **Storage separation**: No datasets, checkpoints, or other heavy files are added.
- **pytest per code task**: Plan includes D08 pytest coverage and regression of all 39 existing tests.
- **Reza boundary/single database**: No backend, API, or database changes; the D08 handoff shares only the gripper module and test evidence.

**Environment prerequisite: OPEN**

The current available environment is `C:\Users\hp\Desktop\TraceSortAI\tracesortai`, while the constitution requires the virtual environment on `D:\TraceSort-Data\.venv`. The required HDD venv is currently absent. The design and quickstart target the HDD location; implementation-time pytest and smoke validation must wait until that environment is provisioned. This is a pre-existing environment condition, not a D08 design violation.

**Post-design gate: PASS for the proposed D08 design**

The design uses one internal module and reuses `UR5Arm`'s existing client/body/tool-link metadata. It adds no external interface or data store, keeps all physical behavior in PyBullet, and retains current workcell/run entry points. No constitution violation requires a complexity exception.

## Design Decisions

### Gripper Interface and Constraint Ownership

Add `SuctionGripper` and `GripperConfig` in `simulation/sim_gripper.py`. The constructor receives the PyBullet client ID, UR5 body ID, and tool-link index; `simulation/world.py` supplies these from its existing `UR5Arm` object. This avoids a reverse import from `sim_gripper.py` into `sim_arm.py` and leaves `UR5Arm` unchanged.

The gripper owns its optional constraint ID, attached object ID, and accepted surface-quality values. Its internal operations are:

- `try_attach(object_id, C_flat, C_tilt_rad) -> bool`: validate/gate quality, capture current tool-link and object poses, derive the parent-local relative transform, then create a fixed constraint. If validation, probability, or constraint creation fails, remain detached.
- `step(dt) -> bool`: if attached, evaluate the time-based slip hazard; on slip, remove the constraint, clear state, and report that a slip occurred.
- `release() -> None`: remove an active constraint once and clear state. Releasing while detached is safe and idempotent.

The PyBullet constraint uses the UR5 `body_id` and `end_effector_link` as parent, and the selected object's base link (`-1`) as child. Compute `parentFramePosition` and orientation as the inverse current tool-link world transform composed with the current object base world transform; use identity child-frame transform. This preserves the object pose at grasp creation. Do not use `resetBasePositionAndOrientation` or `resetBaseVelocity` to maintain an attachment.

### Quality Gate and Slip Probability

Use these documented, configurable **simulation-only** defaults in `GripperConfig`; they are not roadmap calibration results or physical claims:

- `min_flatness = 0.60` on normalized `C_flat` in `[0, 1]`.
- `max_tilt_rad = 0.5236` radians (approximately 30 degrees) for `C_tilt_rad`.
- `slip_hazard_per_s = 0.20` as a nominal upper hazard scale.

Reject attachment for non-finite/out-of-domain inputs, `C_flat <= min_flatness`, or `C_tilt_rad >= max_tilt_rad`. For values inside the hard bounds, compute:

```text
flatness_quality = (C_flat - min_flatness) / (1 - min_flatness)
alignment_quality = 1 - (C_tilt_rad / max_tilt_rad)
P_attach = clamp(flatness_quality * alignment_quality, 0, 1)
```

Compare `P_attach` with one draw from the injected `random.Random` source. For a held object, use `P_slip_step = 1 - exp(-slip_hazard_per_s * (1 - P_attach) * dt)`. This makes rougher or more tilted surfaces less reliable and keeps expected slip rate consistent with the simulation timestep. A perfectly flat/aligned synthetic box (`C_flat=1.0`, `C_tilt_rad=0`) has `P_attach=1`, preserving the current nominal demo. Tests pass a seeded RNG; production uses a default locally seeded RNG.

The 0.60 / 0.5236 / 0.20 defaults are provisional, configurable simulation values. No D08 code models vacuum pressure, fluid flow, or leakage; empirical physical vacuum calibration remains D47.

### Workcell Lifecycle Integration

Update `Workcell` without changing existing call signatures or defaults:

1. Append an optional gripper dependency at the end of the `Workcell` dataclass fields so existing positional construction remains valid. The factory supplies it from the existing `arm.client_id`, `arm.body_id`, and `arm.end_effector_link`; direct legacy construction may initialize the default gripper in `__post_init__`.
2. At the existing `descend` completion, call `try_attach` with the synthetic item's configured high-quality surface inputs. Transition to `lift` only after success; handle a rejected grasp as a failed pick and return the arm safely.
3. At the existing `transfer` completion, call `release()` before entering `settle_in_bin`.
4. After each `bullet.stepSimulation`, call the gripper's slip check with `config.time_step`. On slip, avoid reporting a successful bin release and transition the pick cycle to safe return.
5. Remove the per-step held-item pose-reset block. `Workcell.close()` releases any remaining constraint before disconnecting PyBullet.
6. Keep conveyor drive behavior unchanged for `enable_pick=False` and while waiting for the item. Keep GUI timing and CLI flags unchanged.

`simulation/sim_arm.py` remains unchanged: `UR5Arm` already provides `body_id`, `end_effector_link`, `client_id`, and the current tool-link pose through PyBullet. Preserve `create_workcell(config, gui=True, enable_pick=True)` and `simulation.run.main()`.

## Project Structure

### Documentation (this feature)

```text
specs/001-suction-gripper-model/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── checklists/requirements.md
└── tasks.md              # created later by $speckit-tasks
```

### Source Code (repository root)

```text
simulation/
├── sim_gripper.py        # new constraint owner and seal-quality gate
├── world.py              # integrate attach/release/slip lifecycle
├── sim_arm.py            # existing UR5 interface consumed without changes
└── run.py                # existing GUI/headless entry points preserved

tests/
├── test_d01_config.py
├── test_d02_calibration.py
├── test_d03_taxonomy.py
├── test_d04_contracts.py
├── test_d06_ur5.py
├── test_d07_conveyor.py
└── test_d08_gripper.py   # new gripper and workcell integration tests
```

**Structure Decision**: Keep D08 inside the existing `simulation` package and `tests/` tree. The gripper is an internal in-process component, so there is no external `contracts/` directory or public network contract.

## Complexity Tracking

No constitution violations require justification.
