# D35 Secondary Arm Evacuation & Bin Dumping Report

## 1. Executive Summary
Task D35 implements the secondary 6-DoF UR5-scale robotic arm and bin-emptying mechanism for Gate 7 (`tracesort_ai_abbas_coding_agent_roadmap_v3_4.md` §7.2, §7.3). 
Ownership correction (v3.5): Abbas builds D35, Reza signs off Gate G7.

## 2. Provisional Parameter Derivations & Configuration
Stored in `configs/d35_bin_provisional.yaml` and loaded via `simulation/d35_config.py`. Every un-frozen assumption (Open Item #2) is tagged `PROVISIONAL`:
- **Bin Geometry**: Footprint $0.40\,\text{m} \times 0.35\,\text{m}$, height $0.25\,\text{m}$, capacity $N_{\max} = 25$ items matching conveyor width $W = 0.5\,\text{m}$.
- **Hinge Axis**: Y-axis pivot at height $0.10\,\text{m}$, tilt angle exactly **110°** over discharge chute.
- **Payload Estimates**: Empty mass $3.5\,\text{kg}$, full mass estimate $8.5\,\text{kg}$.
- **Interference Zone**: World-frame AABB mutual exclusion volume preventing simultaneous primary and secondary arm occupancy.

## 3. State Machine & Invariants
- **States**: `IDLE` → `ENGAGING_LUG` → `TILTING_110` → `DUMPING` → `RETURNING_HOME` → `CONFIRMED_RESET`, plus deterministic `STALLED` / `ABORTED` recovery states.
- **Counter-Reset Invariant**: Bin item counter resets **strictly on `CONFIRMED_RESET`**, never on dispatch or stalled/aborted cycles.
- **Dual-Arm Interference Zone**: Active mutual-exclusion check prevents collisions.

## 4. Test Results & Verdict
- **pytest Verdict**: PASS
- All unit tests in `tests/test_d35_secondary_arm.py` passed successfully.
