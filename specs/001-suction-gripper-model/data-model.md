# D08 Data Model: Suction Gripper

## Gripper Configuration

`GripperConfig` holds simulation-only, validated parameters:

| Field | Type / range | Default | Meaning |
|---|---|---:|---|
| `min_flatness` | finite float, `0 <= value < 1` | `0.60` | Inclusive hard rejection boundary for normalized flatness score `C_flat` |
| `max_tilt_rad` | finite float, `0 < value <= π` | `0.5236` | Inclusive hard rejection boundary for angular deviation `C_tilt_rad` |
| `slip_hazard_per_s` | finite float, `>= 0` | `0.20` | Nominal per-second scale for degraded-quality slip probability |

All defaults are provisional local simulation values, not empirical seal calibration.

## Surface Quality Input

| Field | Type / range | Meaning |
|---|---|---|
| `C_flat` | finite float in `[0, 1]` | Normalized local flatness score; larger values are flatter |
| `C_tilt_rad` | finite angle in `[0, π]` radians | Angular deviation between local surface normal and suction approach direction; larger values are worse |

The caller supplies the local surface measurement. D08 does not create or persist RGB-D/PCA data. The synthetic workcell box supplies nominal high-quality values (`C_flat=1.0`, `C_tilt_rad=0`).

## Attachment State

One `SuctionGripper` can own at most one active attachment.

| Field | Type | Meaning |
|---|---|---|
| `object_id` | PyBullet body ID or none | Selected object's rigid body |
| `constraint_id` | PyBullet constraint ID or none | Active fixed constraint; none when detached |
| `C_flat`, `C_tilt_rad` | validated quality values | Quality used for this attachment attempt and its slip model |
| `attachment_probability` | float in `[0, 1]` | Quality-derived probability sampled at attach time |
| `state` | `detached` or `attached` | Current gripper state |

The constraint relates the existing UR5 tool link to the object's base link, preserving their world-relative transform at the instant of attachment. Object motion then remains under PyBullet's solver and forces.

## Seal and Slip Rules

Reject invalid values, `C_flat <= min_flatness`, or `C_tilt_rad >= max_tilt_rad`. For valid values:

```text
flatness_quality = (C_flat - min_flatness) / (1 - min_flatness)
alignment_quality = 1 - (C_tilt_rad / max_tilt_rad)
P_attach = clamp(flatness_quality * alignment_quality, 0, 1)
P_slip_step = 1 - exp(-slip_hazard_per_s * (1 - P_attach) * dt)
```

`P_attach` is sampled once per attempt from an injected random source. The slip probability is sampled each simulation step while attached. Release and slip both remove the constraint exactly once, clear the attachment record, and leave object movement to PyBullet.

## State Transitions

```text
detached --valid quality + sampled attach success--> attached
detached --invalid/bounds/sample failure-----------> detached
attached --explicit release------------------------> detached
attached --sampled slip----------------------------> detached
```

Repeated release is idempotent. A second object cannot replace an active attachment without first releasing it. Failed attachment attempts create no constraint.
