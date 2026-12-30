# Research: Task D20 - Dynamic Interception & Final OBB Evaluation (Gate 4)

## R1 - Which interception instant to plan for?

**Decision**: Use the midpoint `window.intercept_time_s` of the D18 reachable window (the D18-documented interception instant), with `t_max_s` from the controller config and `auto_scale_duration=False` for the D19 segment.

**Rationale**: The window start is the earliest geometrically reachable pose (right at the envelope boundary) and the end is the discharge boundary; the midpoint gives the largest tracking margin on both sides. Allowing D19 to auto-scale the duration would silently move the arrival time and miss the box, so D20 fixes the horizon and rejects infeasible plans instead.

**Alternatives considered**: earliest pose (too close to the envelope edge, no margin on the approach); latest pose (near `x = 0.90 m`, leaves no margin for tracking lag); dynamic re-planning every step (heavier and unnecessary because the belt is deterministic through the D18 profile).

## R2 - What is the "touch" measurement?

**Decision**: Two independent measurements per step: (a) 3D distance between the UR5 `tool0` pose and the grasp point at the box top surface, compared with `contact_tolerance_m = 0.03 m`; (b) PyBullet contact points between the item and a cylindrical suction pad rigidly attached to `tool0`. Touch is latched when either fires; both are recorded.

**Rationale**: The UR5 URDF `tool0` link has zero mass and no collision geometry, so an arm-item contact can only arise from the wrist mesh. A dedicated pad (radius `0.018 m`, height `0.01 m`) provides a real collision surface at the suction interface, so the contact-point evidence is physical rather than inferred, while the distance check keeps the assertion robust if contact points are briefly missed.

**Alternatives considered**: distance only (weak physical evidence); wrist-mesh contact only (unreliable, depends on the approach orientation); adding a tool to the UR5 URDF (modifies a D06 asset, forbidden by scope).

## R3 - How is the moving box grasped and deposited?

**Decision**: Target the box top surface (`item_top_z + 0.004 m` so the pad penetrates `1 mm`), attach with the D08 `SuctionGripper.try_attach(item, C_flat=1.0, C_tilt_rad=0.0)` (attachment probability exactly `1.0`, so the trial is deterministic), lift `0.12 m` with the item constrained, transfer to the requested bin center at `bin_transfer_height` (`0.30 m`), release, settle `0.35 s`, and verify the item inside the bin footprint below the `0.28 m` rim.

**Rationale**: The D08 gripper is the authoritative suction model, and a `C_flat = 1.0 / C_tilt = 0.0` surface is the ideal seal, matching the flat box top. Constraint-based attachment is exactly how `world.Workcell` picks items in D10/D15, so no new grasping mechanism is introduced.

**Alternatives considered**: probabilistic seal sampling (nondeterministic tests); direct joint teleporting of the item (not physical); leaving the item on the belt after contact (fails the "grasp + bin deposit" requirement).

## R4 - How is the belt driven with jitter?

**Decision**: Per physics step, call `simulation.integration.apply_belt_traction` with a frozen `SimulationConfig` whose `belt_speed` equals `predictor.profile.velocity_at(t)`; the same profile drives the D18 prediction.

**Rationale**: `apply_belt_traction` is the D15-tested traction model (`mu_s = 0.5`, `mu_k = 0.35`, force `m * 12 * (v_b - v_x)` clamped by the friction cone). Reusing it guarantees the D20 belt behaves like the validated conveyor while allowing a time-varying speed. Jitter is inside the `[0.1, 0.5] m/s` contract, and the belt is never commanded to zero, so it cannot stall.

**Alternatives considered**: a second belt implementation (duplicate logic, drift risk); resetting the item position each step (not physical); forcing item velocity directly (bypasses the friction contract).

## R5 - Which OBB metric formulation?

**Decision**: Rotated IoU via Sutherland-Hodgman convex clipping of the two quads, greedy per-class/per-image matching at `IoU >= 0.5`, and 101-point interpolated AP over the merged confidence-sorted predictions. `mAP@0.5` is the mean over classes with at least one ground-truth box; classes without ground truth are reported as `None`.

**Rationale**: This matches the COCO/VOC consensus without adding `shapely`/`pycocotools` dependencies, and the polygon algebra is fully testable. The 101-point interpolation is deterministic and benchmark-comparable while staying simple enough to audit.

**Alternatives considered**: VOC all-point AP (more optimistic, different from the D14 interim number); ultralytics `model.val()` (opaque, needs the full trainer stack and writes runs on disk); `shapely` IoU (external dependency, unnecessary for convex quads).

## R6 - Provenance and the gate decision

**Decision**: A report carries `is_mock` and a `provenance` string. The gate requires `overall_map >= 0.82` **and** `is_mock is False`. When the real weights/dataset are missing, the deterministic harness produces a report with `is_mock = True`, `provenance = "deterministic_harness_fallback"`, and the gate reports the provenance failure explicitly.

**Rationale**: The user explicitly forbids fabricated metrics. A high mock value must never be presented as a trained-model result, and the gate object exposes both sub-checks so Reza can see exactly what passed.

**Alternatives considered**: raising on missing weights (breaks offline CI); silently reporting mock as real (dishonest, invalidates the Gate).

## R7 - Real evaluation cost

**Decision**: Run the real evaluation on the `val` split (`225` images) with `imgsz = 640` (the D13 training resolution), `conf = 0.01`, `iou = 0.45`, `device = "cpu"`; `max_images` is available for quick runs and the evaluated count is recorded.

**Rationale**: YOLO11n-OBB is small enough for CPU inference; `conf = 0.01` keeps the PR curve complete for AP; the recorded count makes a partial run auditable.

**Alternatives considered**: GPU-only (`device="0"` default in D14) fails on this laptop; full `test` split (not required for the gate); ultralytics `val()` (different metric implementation).

## R8 - Determinism of the Markdown reports

**Decision**: The report writers render from the frozen records only - no timestamps, no wall-clock values, no unordered dictionaries. JSON is serialized with `sort_keys=True` where used.

**Rationale**: Tests assert byte-identical regeneration; Gate evidence must be reproducible. Dates are recorded once in the final hand-written report header by the generator's caller, not by the renderer.