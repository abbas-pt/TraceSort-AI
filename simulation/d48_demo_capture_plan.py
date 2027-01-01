"""
Simulation D48 Demo Capture Plan & Helper.
Provides structured validation of 1080p split-screen specifications, manifest loading,
and readiness check for Reza's D48 UI Telemetry Overlay handoff.
"""

import os
import json

DEFAULT_MANIFEST_PATH = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "reports", "d48_demo_manifest.json")
)

def load_demo_manifest(path=DEFAULT_MANIFEST_PATH) -> dict:
    """Load the D48 demo manifest JSON file."""
    if not os.path.exists(path):
        raise FileNotFoundError(f"D48 demo manifest not found at {path}")
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)

def validate_demo_manifest(manifest: dict) -> bool:
    """Validate D48 split-screen resolution, framerate, and handoff criteria."""
    if manifest.get("task") != "D48":
        raise ValueError("Manifest task must be 'D48'")
    
    res = manifest.get("resolution", {})
    if res.get("width") != 1920 or res.get("height") != 1080:
        raise ValueError("Resolution must be exactly 1920x1080 (1080p)")
    if res.get("fps") != 30:
        raise ValueError("Framerate must be exactly 30 FPS")
    
    layout = manifest.get("layout", {})
    if layout.get("type") != "split_screen_horizontal":
        raise ValueError("Layout type must be 'split_screen_horizontal'")
    
    gh = manifest.get("git_handling", {})
    if gh.get("track_mp4") is not False:
        raise ValueError("track_mp4 must be False to prevent committing large binary files")
        
    return True

if __name__ == "__main__":
    m = load_demo_manifest()
    validate_demo_manifest(m)
    print("D48 Demo Manifest loaded and validated successfully.")
