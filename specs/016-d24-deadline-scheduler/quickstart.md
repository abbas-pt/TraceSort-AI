# Quickstart: Task D24 - Deadline Scheduler Validation

**Feature**: `016-d24-deadline-scheduler` | **Date**: 2026-12-17

## Prerequisites

- Windows laptop, repository at `C:\Users\hp\Desktop\TraceSortAI`.
- Virtual environment `D:\TraceSort-Data\.venv` with NumPy and pytest installed.
- D17, D18, D22 and D23 modules present and unmodified.

## Run the D24 tests

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q tests/test_d24_deadline_scheduler.py
```

## Run the full regression suite

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q
```

## Build a schedule interactively

```python
from simulation.bytetrack_filter import TrackedObjectState
from simulation.deadline_scheduler import DeadlineScheduler

state = TrackedObjectState(
    track_id=7,
    class_id=1,
    operational_stream=1,
    confidence=0.9,
    position_mm={"x": 200.0, "y": 0.0, "z": 40.0},
    velocity_mps={"vx": 0.25, "vy": 0.0},
    obb_theta_rad=0.1,
    track_age_frames=5,
    hits=5,
    time_since_update_frames=0,
    state="TRACKED",
    grasp_descriptor={
        "grasp_score": 0.9,
        "depth_confidence": 0.8,
        "grasp_position_mm": {"x": 200.0, "y": 0.0, "z": 140.0},
        "grasp_normal": {"nx": 0.0, "ny": 0.0, "nz": 1.0},
    },
)

frame = DeadlineScheduler().schedule_frame("frame_0001", 0.033, [state])
payload = frame.to_dict()
assert payload["schema_version"] == "3.1"
assert payload["ordered_queue"][0]["ttg_ms"] == 2800.0
assert payload["ordered_queue"][0]["slack_ms"] == 2450.0
```

## Verify the analytic deadline

`X_exit = 0.90 m`, `X_B = 0.20 m`, `v_eff = 0.25 m/s`:

```text
dX_rem   = 0.90 - 0.20 = 0.70 m
ttg_ms   = 1000 * 0.70 / 0.25 = 2800.0 ms
slack_ms = 2800.0 - 250.0 - 100.0 = 2450.0 ms
```

## Verify the gating reasons

The quickstart script `tests/test_d24_deadline_scheduler.py` builds one frame containing:

- Stream 0 residue -> `BYPASS_RESIDUE`
- `X_B = 0.88 m` at `v_x = 0.25 m/s` -> `ttg_ms = 80`, `slack_ms = 80 - 350 = -270` -> `DEADLINE_MISSED`
- `X_B = 0.95 m` -> `BEYOND_DISCHARGE`
- `Y_B = 0.30 m` -> `OUT_OF_WORKSPACE`
- Missing `grasp_descriptor` -> `NO_VALID_GRASP`

## Verify the determinism

Run the same schedule twice and compare `to_json()` strings; they must be identical and the smaller `track_id` must lead on a score/deadline tie.

## Expected outcome

- D24 test module passes.
- Full suite reports `257 + <D24 tests>` passed and zero failures.
- Warmed median per-frame scheduling latency for 15 tracks is `< 1.0 ms`.
