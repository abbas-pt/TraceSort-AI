# Feature Specification: Software E-Stop Interlock & PyBullet Motion Halt (D38)

## 1. Overview & Objectives
Implements the software E-stop interlock controller and PyBullet velocity-zeroing hook for Gate 8 (`tracesort_ai_abbas_coding_agent_roadmap_v3_4.md` §8, D38).
Responsibilities:
- Maintain an explicit latched state machine (`ARMED` → `TRIPPED` → `RESET_PENDING` / `ARMED`) so motion commands are blocked while E-stop is latched.
- Require an explicit reset/clear call (never auto-clearing).
- Execute an immediate PyBullet velocity-zeroing hook (`resetBaseVelocity` and zeroing motor velocities/forces on active joints).
- Expose a clean JSON-serializable state/event payload for Reza's D38 UI E-stop sync.
- Guard edge cases (idempotent repeated trips, reset while already armed, missing PyBullet client, empty body/joint lists).

## 2. Requirements & Constraints
- **State Machine**: `ARMED`, `TRIPPED`, `RESET_PENDING`.
- **Motion Interlock**: Blocks subsequent motion/command dispatches while `TRIPPED`.
- **PyBullet Hook**: Instantly halts motion by zeroing linear/angular base velocities and joint motor velocities for all registered physics bodies.
- **Payload**: JSON-serializable state, latched flag, reason, trigger source (UI/API/fault), timestamps, halted body/joint counts.
- **Budget**: $0.00.

## 3. Success Criteria
- E-stop trip successfully zeroing PyBullet velocities and latching state.
- Motion commands blocked while tripped.
- Explicit reset restores normal operation.
- All unit tests in `tests/test_d38_estop_interlock.py` pass.
