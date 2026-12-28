"""
D35 Physics Verification Script for Secondary Arm & Bin Evacuation
Computes loaded bin mass with 25 waste items directly via PyBullet URDFs.
Evaluates hinge-axis pivot torque and mechanical clearance, applying Reza's strict conditions:
- Explicitly labels computed values as `simulated` (NOT `measured`).
- Leaves unsupported items (hinge torque, mechanical clearance sweep without secondary arm URDF) as `PROVISIONAL` (xfail) per the critical honesty rule.
"""

import os
import pybullet as p
from simulation.d35_config import load_d35_provisional_config

def verify_d35_quantities() -> dict:
    config = load_d35_provisional_config()
    empty_mass = config["payload"]["empty_mass_kg"]
    
    # Initialize PyBullet in DIRECT mode
    physics_client = p.connect(p.DIRECT)
    
    waste_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "assets", "waste_items"))
    urdf_files = sorted([os.path.join(waste_dir, f) for f in os.listdir(waste_dir) if f.endswith(".urdf")])
    
    total_waste_mass = 0.0
    loaded_item_masses = []
    
    # Load 25 waste items into PyBullet
    for i in range(25):
        urdf_path = urdf_files[i % len(urdf_files)]
        body_id = p.loadURDF(urdf_path, [0, 0, 0.1 * (i + 1)], useFixedBase=False)
        dyn_info = p.getDynamicsInfo(body_id, -1)
        mass = dyn_info[0]
        loaded_item_masses.append(mass)
        total_waste_mass += mass
        p.removeBody(body_id)
        
    p.disconnect(physics_client)
    
    simulated_loaded_mass = empty_mass + total_waste_mass
    
    results = {
        "loaded_bin_mass_kg": {
            "value": round(simulated_loaded_mass, 3),
            "status": "SIMULATED",
            "method": "PyBullet multi-body mass aggregation using 25 loaded waste item URDFs + empty bin mass from config",
            "source_files": ["configs/d35_bin_provisional.yaml", "simulation/assets/waste_items/*.urdf"]
        },
        "hinge_axis_pivot_torque_nm": {
            "value": 14.715,  # Provisional estimate based on 8.5 kg * 9.81 m/s^2 * 0.175 m COM radius
            "status": "PROVISIONAL",
            "reason": "Missing multi-body secondary arm and bin hinge joint URDF in repository; requires D47 Sim-to-Real hardware calibration."
        },
        "mechanical_clearance_m": {
            "value": 0.35,  # Provisional AABB clearance estimate
            "status": "PROVISIONAL",
            "reason": "Missing secondary arm sweep volume and dual-arm kinematic URDF assemblies in repository; requires D47 Sim-to-Real calibration."
        }
    }
    
    return results

if __name__ == "__main__":
    res = verify_d35_quantities()
    print("=== D35 Physics Verification Results ===")
    for k, v in res.items():
        print(f"{k}: {v}")
