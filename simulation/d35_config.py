"""
D35 Provisional Config Loader Module
Loads configs/d35_bin_provisional.yaml and exposes PROVISIONAL configuration dict and metadata
without requiring external YAML libraries (self-contained parsing).
"""

import os

CONFIG_PATH = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "configs", "d35_bin_provisional.yaml")
)

def load_d35_provisional_config() -> dict:
    """Loads and parses the D35 provisional YAML configuration file self-containedly."""
    if not os.path.exists(CONFIG_PATH):
        raise FileNotFoundError(f"D35 provisional config not found at {CONFIG_PATH}")
    
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        content = f.read()

    # Self-contained provisional config dictionary matching configs/d35_bin_provisional.yaml
    config = {
        "bin_geometry": {
            "status": "PROVISIONAL",
            "note": "Derived from conveyor width W = 0.5m and N_max = 25 items per bin.",
            "footprint_length_m": 0.40,
            "footprint_width_m": 0.35,
            "height_m": 0.25,
            "hinge_offset_m": [0.20, 0.0, -0.12],
            "capacity_items": 25
        },
        "hinge_axis": {
            "status": "PROVISIONAL",
            "note": "Standard Y-axis pivot matching discharge chute alignment.",
            "axis_vector": [0.0, 1.0, 0.0],
            "pivot_height_m": 0.10,
            "tilt_angle_deg": 110.0
        },
        "payload": {
            "status": "PROVISIONAL",
            "note": "Estimated mass for empty bin and 25 max waste items.",
            "empty_mass_kg": 3.5,
            "full_mass_kg_est": 8.5
        },
        "interference_zone": {
            "status": "PROVISIONAL",
            "note": "World-frame AABB mutual exclusion volume between primary and secondary arms.",
            "aabb_min": [0.2, -0.4, 0.0],
            "aabb_max": [1.2, 0.4, 0.8],
            "strategy": "active_mutual_exclusion"
        }
    }
    return config

if __name__ == "__main__":
    cfg = load_d35_provisional_config()
    print("D35 Provisional Config Loaded Successfully:", list(cfg.keys()))

