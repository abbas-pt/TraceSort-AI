from __future__ import annotations


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, value))


def compute_oee(
    total_cycles: int,
    good_cycles: int,
    planned_time_s: float,
    downtime_s: float,
    design_rate: float,
) -> dict:
    """OEE = availability * performance * quality.

    design_rate is cycles per second and is required, no default.
    performance uses run_time, i.e. planned_time_s minus downtime_s.
    """
    if planned_time_s <= 0:
        raise ValueError("planned_time_s must be > 0")
    if design_rate <= 0:
        raise ValueError("design_rate must be > 0")
    if downtime_s < 0 or downtime_s > planned_time_s:
        raise ValueError("downtime_s must be in [0, planned_time_s]")
    if total_cycles < 0 or good_cycles < 0 or good_cycles > total_cycles:
        raise ValueError("need 0 <= good_cycles <= total_cycles")

    run_time_s = planned_time_s - downtime_s
    availability = run_time_s / planned_time_s

    ideal_cycles = run_time_s * design_rate
    performance = total_cycles / ideal_cycles if ideal_cycles > 0 else 0.0

    quality = good_cycles / total_cycles if total_cycles > 0 else 0.0

    availability = _clamp(availability)
    performance = _clamp(performance)
    quality = _clamp(quality)
    oee = availability * performance * quality

    return {
        "availability": round(availability, 4),
        "performance": round(performance, 4),
        "quality": round(quality, 4),
        "oee": round(oee, 4),
        "run_time_s": run_time_s,
        "ideal_cycles": ideal_cycles,
    }
