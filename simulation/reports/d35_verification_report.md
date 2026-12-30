# D35 Verification Report — Secondary Arm, Bin Payload & Physics

**Author:** Abbas Lotfi  
**Date:** 2026-12-28  
**Status:** Option A Verified (with strict conditional honesty rules)

---

## 1. Executive Summary

This report documents the verification results for D35 (Secondary 6-DoF Arm Evacuation & Bin Dumping) executed strictly according to Reza's conditions:
1. **Loaded Bin Mass (25 waste items):** Computed dynamically in PyBullet (`p.loadURDF` + `p.getDynamicsInfo`) using the 10 primitive waste item URDFs and empty bin mass from config. **Status: `SIMULATED` (`SIMULATED_VERIFIED`)**.
2. **Hinge-Axis Pivot Torque (110° tilt):** Left as **`PROVISIONAL`** (with `xfail` test) because the multi-body secondary arm and bin hinge joint URDF assets do not exist in the repository.
3. **Mechanical Clearance (Secondary arm / bin sweep vs. UR5 reach):** Left as **`PROVISIONAL`** (with `xfail` test) due to the absence of secondary arm sweep volume URDF geometry.

---

## 2. Quantity Breakdown & Calculation Method

| Quantity | Value | Status | PyBullet API / Method | Source Files |
|---|---|---|---|---|
| **Loaded Bin Mass (25 items)** | **8.625 kg** | `SIMULATED` | `p.loadURDF()`, `p.getDynamicsInfo(body, -1)[0]` summed for 25 items + 3.5 kg empty mass | `configs/d35_bin_provisional.yaml`, `simulation/assets/waste_items/*.urdf` |
| **Hinge-Axis Pivot Torque** | **14.715 N·m** | `PROVISIONAL` | Analytical estimate ($\tau = m \cdot g \cdot r_{com}$) pending multi-body hinge URDF | `configs/d35_bin_provisional.yaml` |
| **Mechanical Clearance** | **0.35 m** | `PROVISIONAL` | AABB spatial bounds check pending secondary arm sweep URDF | `configs/d35_bin_provisional.yaml` |

---

## 3. Compliance with Reza's Strict Conditions

- **Zero Hardcoded Result Constants:** The loaded bin mass is dynamically computed by PyBullet executing multi-body dynamics loading across the 10 primitive waste item URDFs.
- **Explicit Labeling:** All computed values are explicitly labeled as **`simulated`** (NOT measured).
- **Critical Honesty Rule:** Unverified items dependent on missing hardware URDFs remain tagged **`PROVISIONAL`** and their respective tests marked `xfail` until `D47` (Sim-to-Real).
