# Feature Specification: Suction Gripper Model (D08)

**Feature Branch**: `001-suction-gripper-model` (name reserved; no branch hook is configured)

**Created**: 2026-12-08

**Status**: Draft

**Input**: User description: D08 suction gripper model with PyBullet dynamic constraint anchoring, a probabilistic seal-quality gate using local flatness and surface-normal tilt, no fluid/vacuum modeling, integration with the workcell, and preservation of the D01-D07 regression suite.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Hold a Suitable Item (Priority: P1)

As the simulation developer, I need a suitable object to remain attached to the suction tool while it is moved, so the pick-and-place cycle can be simulated without teleporting the object.

**Why this priority**: A stable simulated pickup is the core D08 deliverable and is needed before later integrated robot-daemon work.

**Independent Test**: Start a simulated grasp with a surface inside the configured acceptable quality bounds, move the tool, and confirm the object follows while retaining a physics-managed relationship.

**Acceptance Scenarios**:

1. **Given** a reachable object with acceptable local flatness and surface-normal tilt, **When** the gripper attempts to attach, **Then** the simulation reports an attachment and the object follows the tool without a kinematic pose reset.
2. **Given** an attached object, **When** the tool moves under PyBullet simulation, **Then** the attachment remains active until release or a simulated seal failure.

### User Story 2 - Reject or Lose a Poor-Quality Seal (Priority: P2)

As the simulation developer, I need rough or excessively tilted contact surfaces to reduce seal reliability, so simulated grasp outcomes reflect the roadmap's surface-quality gate.

**Why this priority**: Without a quality-dependent failure mode, the gripper would accept every object regardless of its contact surface.

**Independent Test**: Run controlled trials with good, marginal, and out-of-bounds flatness/tilt values and compare attachment and slip outcomes.

**Acceptance Scenarios**:

1. **Given** a surface outside a hard flatness or tilt bound, **When** attachment is attempted, **Then** the gripper denies attachment or applies the specified probabilistic failure behavior.
2. **Given** a marginal surface-quality result, **When** the gripper attempts or maintains a seal, **Then** the outcome can include probabilistic attachment rejection or slip/detachment.
3. **Given** two surfaces where one is rougher or more tilted, **When** each is evaluated across repeated trials, **Then** the poorer surface has lower attachment reliability or higher slip/detachment probability.

### User Story 3 - Release an Object Cleanly (Priority: P3)

As the simulation developer, I need a commanded release to end the attachment cleanly, so the object resumes free motion and can settle in the target bin.

**Why this priority**: A pick is not complete unless the object can be released under simulation physics.

**Independent Test**: Attach an object, release it, and verify it no longer follows the tool and can move under gravity and contact forces.

**Acceptance Scenarios**:

1. **Given** an active attachment, **When** release is requested, **Then** the attachment is removed and the object resumes free physical motion.
2. **Given** no active attachment, **When** release is requested, **Then** the workcell remains usable and no unrelated object is moved.

### Edge Cases

- Attachment is requested when no object, valid contact point, or usable surface normal is available.
- Attachment is requested more than once for the same object, or a second object is requested while one is already held.
- Release is requested after a probabilistic slip already removed the attachment.
- Flatness or tilt is exactly on a configured bound, non-finite, or outside its supported range.
- The PyBullet client or object becomes unavailable before attachment removal.
- A seeded random sequence is used to reproduce a seal or slip outcome during tests.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The gripper MUST expose an explicit attachment state for the selected object and report whether an attachment attempt succeeded.
- **FR-002**: While attached, the object MUST follow the gripper through a physics-managed relationship; the system MUST NOT move a held object by resetting its world pose.
- **FR-003**: A release MUST remove the active attachment and return the object to unconstrained simulation motion.
- **FR-004**: The seal-quality decision MUST use local flatness (`C_flat`) and the angular deviation (`C_tilt`) between the local surface normal and the gripper approach direction. Larger `C_flat` means a flatter surface; larger `C_tilt` means greater tilt.
- **FR-005**: Flatter and less tilted surfaces MUST have better attachment reliability than rougher or more tilted surfaces. Units, values, and bounds MUST be documented and configurable; simulation defaults MUST be identified as uncalibrated.
- **FR-006**: When a hard quality bound is exceeded, the gripper MUST deny attachment or apply probabilistic slip/detachment. Any probabilistic outcome MUST be reproducible in tests through controlled random input or a seed.
- **FR-007**: Releasing an absent or already-failed attachment MUST not move another object or leave a stale attachment active.
- **FR-008**: The module MUST integrate with the PyBullet workcell without breaking the existing 39 D01-D07 tests; D08 behavior MUST have pytest coverage under `tests/`.

### Scope Boundaries and Implementation Constraints

- D08 is a PyBullet simulation task. Attachment MUST use PyBullet dynamic constraints created and removed through `createConstraint` and `removeConstraint`; kinematic pose-reset APIs MUST NOT be used to hold an object.
- The model MUST NOT implement fluid dynamics, vacuum pressure drop (kPa), or air-leakage behavior. Physical vacuum-switch validation is reserved for D47 Sim-to-Real.
- The work is limited to Abbas's D08 gripper and its workcell integration. It does not add a picking arm, alter Reza-owned backend/database work, or claim real-world seal calibration.
- The completed module and pytest evidence are a D08 handoff to Reza at the roadmap's named synchronization point; no Reza-owned code is part of this feature.
- The gripper consumes local surface-quality inputs; RGB-D/PCA perception and empirical calibration outside D08 are not part of this feature.

### Key Entities

- **Grasp Surface**: The selected contact point, local flatness measurement, surface normal, and derived tilt relative to the gripper approach direction.
- **Seal Quality**: The bounded/configurable interpretation of `C_flat` and `C_tilt` that determines attachment reliability and possible slip.
- **Attachment**: The active or released relationship between the gripper and one selected simulated object, including whether a seal failure ended it.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: An acceptable-quality grasp remains attached while the tool moves, with no kinematic pose reset used to carry the object.
- **SC-002**: After release, the object is no longer constrained to the tool and resumes free simulation motion.
- **SC-003**: Across 100 controlled trials per quality case using a recorded seed set, degraded flatness or increased surface tilt produces lower attachment reliability or higher slip/detachment frequency than an acceptable surface.
- **SC-004**: Repeating a trial with the same controlled random input reproduces the same simulated seal outcome.
- **SC-005**: All 39 existing D01-D07 regression tests continue to pass, and D08 attachment, failure, and release scenarios have pytest coverage.
- **SC-006**: D08 contains no fluid, pressure-drop, or air-leakage model; real vacuum validation remains assigned to D47.

## Assumptions

- `C_flat` can be supplied as a normalized flatness score in `[0, 1]`, with `1` representing the flattest surface. `C_tilt` can be supplied as the angle between the measured surface normal and approach direction, with larger angles representing worse alignment. D08 does not implement the RGB-D/PCA perception pipeline.
- Numerical quality bounds and probability values are not specified in the roadmap. The implementation may use documented, configurable simulation defaults; those defaults are not empirical or physical calibration.
- Better surface flatness and lower angular deviation from the gripper approach direction indicate better seal quality. These metric conventions make the gate testable; they do not claim empirical calibration.
- The existing D01-D07 test suite is the 39-test baseline described in the user's request.
