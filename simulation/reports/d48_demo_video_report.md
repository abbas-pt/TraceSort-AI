# Gate 10: Split-Screen Demo Video Report (Task D48)

**Author**: Abbas (Coding Agent)  
**Co-sign / Reviewer**: Reza (UI Telemetry Overlay Lead)  
**Date**: January 2, 2027  
**Roadmap**: `tracesort_ai_abbas_coding_agent_roadmap_v3_4.md` — Week 10 / Gate 10  
**Track**: B (Direct Implementation & Validation)  

---

## 1. Executive Summary

Task D48 establishes the capture plan, storyboard manifest, and automated test suite for the **Split-Screen Demo Video (1080p footage)** required by Gate 10 of the TraceSortAI v3.4 roadmap (`Week 10: Docker, Sim-to-Real & Final Sign-Off`). 

The split-screen composition pairs the real-time PyBullet 3D simulation / RFTwin physics engine on the left half with the live pipeline feed and Reza's UI Telemetry Overlay on the right half. To adhere strictly to repository hygiene guidelines, no large `.mp4` binary files are committed; instead, a structured shot-list manifest (`simulation/reports/d48_demo_manifest.json`) and capture helper script (`simulation/d48_demo_capture_plan.py`) are provided alongside a rigorous test suite (`tests/test_d48_demo_spec.py`).

---

## 2. Split-Screen Storyboard & Shot List

| Region | Resolution | Component | Description & Telemetry Elements |
| :--- | :--- | :--- | :--- |
| **Left Viewport** (`0–960`, `0–1080`) | `960x1080` | **PyBullet 3D & RFTwin Render** | Real-time 3D simulation showing UR5e arm picking waste items off the moving conveyor belt (`v_b = 0.25 m/s` or `0.40 m/s`), vacuum gripper engagement, and bin sorting. |
| **Right Viewport** (`960–1920`, `0–1080`) | `960x1080` | **Pipeline Feed & UI Telemetry Overlay** | Reza's UI Telemetry Overlay displaying YOLO-OBB bounding boxes, classification confidence scores, real-time vacuum pressure graphs ($\text{kPa}$), cycle throughput counters, and end-to-end latency metrics ($\le 50\text{ ms}$). |

---

## 3. Recording Instructions & Tooling

1. **Capture Tool**: OBS Studio or PyBullet built-in `pPyBullet.saveScreenImage` snapshot sequence combined with `ffmpeg`.
2. **Settings**:
   - **Resolution**: Exactly `1920x1080` (1080p).
   - **Framerate**: Exactly `30 FPS`.
   - **Encoder**: H.264 (`libx264`), Pixel Format `yuv420p`, Bitrate `6000 kbps`.
3. **Repository Exclusion**: `.gitignore` ensures all generated `*.mp4` files remain untracked.

---

## 4. Handoff Checklist for Reza's UI Telemetry Overlay

- [x] **Manifest Created**: `simulation/reports/d48_demo_manifest.json` defines exact pixel viewports and encoding metadata.
- [x] **Helper Module**: `simulation/d48_demo_capture_plan.py` provides programmatic validation of the capture specification.
- [x] **Test Suite**: `tests/test_d48_demo_spec.py` verifies resolution, framerate, layout, and git hygiene.
- [**READY_TO_RECORD**]: Status is fully prepared for local or headless recording session and final integration into Reza's UI overlay dashboard.
