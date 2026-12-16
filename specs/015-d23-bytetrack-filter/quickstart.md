# Quickstart: Task D23 - ByteTrack Multi-Object State Filter & Metric Conveyor Tracking

**Feature**: `015-d23-bytetrack-filter` | **Phase 1 output**

## Prerequisites

- Python: `D:\TraceSort-Data\.venv\Scripts\python.exe` (3.10.1)
- Packages already installed: NumPy 2.2.6, OpenCV 5.1.0 (used by D21 transitively)
- No database, no PyBullet client, no network access needed.

## Run the D23 tests

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest tests/test_d23_bytetrack_filter.py -v
```

Expected: `7 passed`, covering id continuity, stage-2 low-confidence recovery, metric accuracy and retirement, `max_time_lost` retirement, the `< 2.0 ms` latency budget, the JSON contract and configuration validation.

## Run the full regression suite

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q
```

Expected: `257 passed` (`250` existing D01-D22 tests plus `7` D23 tests), zero failures.

## Minimal usage example

```python
from simulation.bytetrack_filter import ByteTrackConveyorTracker
from simulation.rgbd_calibration import calibrate_homography, standard_marker_layout

# D21 calibration (accepted: mean < 1.0 mm, max <= 2.0 mm) supplies pixel -> belt.
# calibration = calibrate_homography(correspondences)
tracker = ByteTrackConveyorTracker(calibration)

for frame in stream:
    detections = [
        {
            "corners": obb_corners_px,        # four pixel corners (or "box" / "u","v")
            "confidence": 0.91,
            "class_id": 2,
            "stream_id": 1,                   # 1..4, or 0 for residue
            "obb_theta_rad": 0.31,
            "z_m": 0.043,                     # plane-relative height from D21/D22
            "grasp_descriptor": d22_descriptor,  # optional
        },
        ...
    ]
    states = tracker.update(detections, timestamp_ms=frame.timestamp_ms)
    for state in states:
        payload = state.to_dict()  # JSON-safe, ready for the v3.1 event bus
```

## What to look at in the output

- `state.state`: `NEW` on the first frame of an item, `TRACKED` while measured, `LOST` while coasting.
- `position_mm["x"]`: `X_B` in millimetres; a track disappears once it exceeds `900 mm` (discharge boundary).
- `velocity_mps["vx"]`: conveyor-axis velocity anchored near `0.25 m/s`.
- `track_id`: stable for the life of the item, including across low-confidence dips.

## Troubleshooting

- `ValueError: confidence thresholds must satisfy ...`: pass `0 <= tau_low < tau_high <= 1`.
- `ValueError: homography_calibration must be a PlanarHomographyCalibration`: build the D21 calibration first; D23 never invents a homography.
- A track that never appears: confirm the detection confidence is at least `tau_low = 0.15` and its projected `X_B` is below `0.90 m`.
