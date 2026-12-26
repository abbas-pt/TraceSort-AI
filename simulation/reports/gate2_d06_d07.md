# Gate 2 robotics and conveyor verification

Date: 2026-12-04
Simulation: PyBullet DIRECT, 240 Hz, gravity 9.81 m/s^2
UR5 source commit: `0eb1a861f7772fceb38510d90fa2f98ec668070c`

## D06 UR5 primary arm

| Check | Result |
|---|---|
| Movable joints | 6, in URDF order: shoulder_pan, shoulder_lift, elbow, wrist_1, wrist_2, wrist_3 |
| Joint type and axes | All six are revolute. Their URDF local axes are `(0, 0, 1)` |
| Position limits | Shoulder pan/lift and wrist joints: -2pi to +2pi rad. Elbow: -pi to +pi rad |
| End-effector link | `tool0` |
| Collision geometry | Collision meshes are provided for the base, shoulder, upper arm, forearm and three wrist links |
| Inertial data | Moving links retain source mass/tensors; massless fixed frames and the static conveyor have explicit zero-mass inertials |
| Motion response | URDF loads in PyBullet. The six joints execute the pickup, lift, transfer and home commands |
| Home return | Verified after release. Maximum final joint error was 0.047 rad against the 0.05 rad threshold |

The initial D06 run reported missing inertial data for fixed frame links (`base_link`, `ft_frame`, `base`, `flange`, and `tool0`) and for the conveyor. These massless links now have explicit zero-mass/zero-inertia tags; the moving UR5 links retain the vendor-provided mass and tensor values. The updated PyBullet DIRECT test run completes without importer inertial warnings.

## D07 conveyor transport

The conveyor applies a horizontal drive force to an item only while contact is detected. Requested drive force is bounded by the configured friction coefficient multiplied by the measured normal force. Static friction is used near the target speed and kinetic friction while speed error remains larger. Conveyor and item lateral contact friction are set to zero so PyBullet does not apply opposing friction from the stationary collision surface a second time.

| Commanded belt speed (m/s) | Mean item speed in contact window (m/s) | Relative error |
|---:|---:|---:|
| 0.10 | 0.0996 | 0.4% |
| 0.25 | 0.2490 | 0.4% |
| 0.50 | 0.4975 | 0.5% |

The measured values meet the roadmap's ±2% transport target at the three tested speeds. The current result covers one rigid test box. Material-specific sliding, varied payloads, speed jitter and clutter remain future validation work.

Automated D07 pytest checks also step the local PyBullet conveyor at all three commanded speeds and verify item velocity remains within ±2%.

## Integrated pick cycle check

The headless cycle completed in 1,678 simulation steps (about 7.0 simulated seconds). The item settled inside sorting bin 1 at `(1.157, -0.358, 0.165)` m. The arm then returned to home with a maximum joint error of 0.047 rad. A 0.5-second settle interval prevents the returning arm from striking the falling item.

The suction operation remains a kinematic anchor demonstration. It does not yet implement the D08 probabilistic surface-quality seal model.
