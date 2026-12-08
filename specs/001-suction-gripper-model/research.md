# D08 Research: Suction Gripper Model

## Scope and Sources

This research follows `spec.md`, the sole-authoritative `tracesort_ai_abbas_coding_agent_roadmap_v3_4.md`, and `.specify/memory/constitution.md`. Local implementation evidence was inspected in `simulation/world.py`, `simulation/sim_arm.py`, and `simulation/run.py`; the currently available C: runtime is Python 3.10.1 with PyBullet 3.2.7. The constitution-compliant `D:\TraceSort-Data\.venv` is absent, so it is an implementation/test precondition. No web or new-package dependency is needed for this internal simulation feature.

## Decisions

### 1. Use a PyBullet Fixed Constraint and Preserve the Grasp Transform

**Decision**: `SuctionGripper` owns one optional PyBullet constraint ID. On a successful grasp, create a `JOINT_FIXED` constraint from the UR5 tool link to the selected object's base. Compute the parent-local frame from the current tool-link world pose and object base world pose so the object keeps its grasp-time relative transform. On release or slip, remove that constraint once and clear attachment state.

**Rationale**: `UR5Arm` already exposes `body_id`, `end_effector_link`, and the PyBullet client context needed for this operation. A fixed constraint preserves simulation dynamics and current grasp geometry. The current `Workcell` instead uses `attachment_id == -1` and calls `resetBasePositionAndOrientation` every step; D08 must remove that held-object path.

**Alternatives considered**:
- Continue resetting the object's pose from the tool each step: rejected by the D08 request and physics-only-in-PyBullet constitution.
- Use an approximate fixed offset without deriving the current relative transform: rejected because it can jump or rotate the object at attach time.

### 2. Define a Small, Reproducible Seal-Quality Model

**Decision**: Accept `C_flat` as a normalized score in `[0, 1]` and `C_tilt_rad` as angular deviation derived from the local surface normal and gripper approach direction. Use configurable hard bounds. Reject invalid or hard-out-of-bounds values immediately. Inside the bounds, derive attachment probability monotonically from normalized flatness and alignment quality. Use an injected `random.Random` instance so tests can reproduce outcomes.

**Rationale**: The roadmap requires a probabilistic gate driven by `C_flat` and `C_tilt` but supplies no formula, units, thresholds, or probability constants. This convention is explicit in the spec and makes the interface testable without claiming physical calibration.

**Alternatives considered**:
- A deterministic binary quality threshold only: rejected because it does not provide the requested probabilistic seal behavior.
- Pressure, leakage, or fluid-based adhesion: rejected; the roadmap explicitly excludes those from PyBullet and reserves physical vacuum validation for D47.

### 3. Model Slip as a Time-Based Hazard

**Decision**: For an attached item, convert a configurable per-second slip hazard to a per-step probability using the current simulation `dt` (for example, `1 - exp(-rate * dt)`). Make the hazard rise as seal quality worsens. A slip removes the existing constraint and leaves PyBullet to continue the object's motion.

**Rationale**: A per-second hazard keeps the expected failure rate stable if the physics step changes, while avoiding a high independent probability on every 240 Hz step. The random source remains injectable for deterministic tests.

**Alternatives considered**:
- Re-sample a fixed per-step slip percentage: rejected because its effective per-second rate changes with physics frequency.
- Kinematically detach by teleporting the object: rejected; detachment is constraint removal followed by normal PyBullet dynamics.

### 4. Keep Workcell and Entry-Point Compatibility

**Decision**: `simulation.world.Workcell` owns and calls the gripper at the existing attach, release, step, and close transitions. Preserve `create_workcell(config, gui=True, enable_pick=True)`, `Workcell.step()`, and `Workcell.close()`. Pass the existing `UR5Arm` IDs/link index into the gripper; no change to `simulation/sim_arm.py` or `simulation/run.py` is planned.

**Rationale**: `simulation/run.py` uses the current `create_workcell` signature and lifecycle. `UR5Arm` already supplies the necessary tool-link metadata. Reusing those interfaces keeps both GUI/headless CLI modes and `enable_pick=False` conveyor tests intact.

**Alternatives considered**:
- Add gripper state/methods directly to `UR5Arm`: rejected because suction is separate from arm kinematics and would increase coupling.
- Change run CLI or require a new workcell argument: rejected because it would break existing entry points without adding D08 value.

### 5. Keep Defaults Simulation-Only and Isolate the Internal API

**Decision**: Put quality thresholds and slip rate in a small gripper configuration with documented simulation-only defaults. The flat synthetic test object uses a high-quality surface input so the existing demo continues through its nominal cycle. No external service, database, or new dependency is introduced. Document the internal gripper/workcell interface in this plan and `data-model.md`; omit an external `contracts/` artifact because this is a private in-process component.

**Rationale**: The roadmap gives no calibrated D08 numerical values and explicitly defers physical vacuum validation to D47. The module is only called by the local PyBullet workcell.

**Alternatives considered**:
- Claim universal/physical seal thresholds from arbitrary constants: rejected.
- Add a network or database interface for gripper state: rejected as outside D08 and contrary to scope boundaries.

## Research Inputs

- Codebase-memory graph lookup traced `Workcell._attach_item`, `Workcell._advance_pick_cycle`, `Workcell.step`, `create_workcell`, `UR5Arm.end_effector_position`, and `load_ur5`.
- Read-only local research confirmed PyBullet 3.2.7 constraint creation returns an integer ID and `removeConstraint` removes by that ID.
- A seal-gate review recommended seeded randomness, hard-bound rejection, monotonically worse reliability for rougher/tilted surfaces, and a time-based slip hazard.
