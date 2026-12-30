# Feature Specification: Secondary 6-DoF Arm Evacuation & Bin Dumping (D35)

## 1. Overview & Objectives
Implements the secondary 6-DoF UR5-scale robotic arm and bin-emptying mechanism for Gate 7 (`tracesort_ai_abbas_coding_agent_roadmap_v3_4.md` §7.2, §7.3). 
Responsibilities:
- Secondary arm engagement with bin lifting lugs.
- Tilting the bin by exactly **110°** over the discharge chute.
- Returning the bin to its seated fixture safely.
- Enforcing the strict counter-reset invariant: bin item counter resets **only after confirmed successful dump-and-return**, never on dispatch or aborted/stalled cycles.
- Enforcing the **Dual-Arm Interference Zone** mutual-exclusion check (world-frame AABB/sphere clearance volume) between primary and secondary arms.
- Managing deterministic recovery states (`STALLED` / `ABORTED` -> safe fixture).

## 2. Requirements & Constraints
- **Physics**: 100% in PyBullet terms. Generic UR5-scale 6-DoF baseline URDF for the secondary arm. Budget = $0.00.
- **Conveyor & Bin Dimensions**: Conveyor dimensions $L = 1.8\,\text{m}$, $W = 0.5\,\text{m}$. Max capacity $N_{\max} = 25$ items per bin (`max_capacity INTEGER DEFAULT 25`). Bin geometry derived from $N_{\max} = 25$ and conveyor width $W = 0.5\,\text{m}$.
- **Tilt Angle**: Exactly **110°** over the discharge chute.
- **Counter Reset Invariant**: Reset ONLY on `CONFIRMED_RESET` state, never on dispatch or failure/stall.
- **Interference Zone**: World-frame mutual-exclusion zone preventing simultaneous occupancy by primary and secondary arms.
- **Provisional Configuration**: Single YAML (`configs/d35_bin_provisional.yaml`) + loader (`simulation/d35_config.py`) containing all un-frozen assumptions (Open Item #2) tagged `PROVISIONAL`.

## 3. State Machine
States:
1. `IDLE`
2. `ENGAGING_LUG`
3. `TILTING_110`
4. `DUMPING`
5. `RETURNING_HOME`
6. `CONFIRMED_RESET`
7. `STALLED` / `ABORTED` (deterministic recovery back to seated fixture)

## 4. Success Criteria
- YAML config loads with `PROVISIONAL` metadata intact.
- 110° tilt sequence over discharge chute executes successfully in PyBullet.
- Lifting-lug engagement and return complete reliably.
- Counter resets strictly upon `CONFIRMED_RESET` and never on dispatch or stall.
- Dual-Arm Interference Zone prevents collision / simultaneous zone occupancy.
- Deterministic recovery handles mid-tilt stalls gracefully.
- All unit tests in `tests/test_d35_secondary_arm.py` pass.
