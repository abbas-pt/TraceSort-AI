"""D37 Industrial OEE Calculator (Reza).

Computes Availability, Performance, Quality and overall OEE metrics.
"""

from __future__ import annotations


def compute_oee(
    total_cycles: int,
    good_cycles: int,
    planned_time_s: float,
    downtime_s: float,
    design_rate: float = 1.0,
) -> dict:
    """Compute OEE and its three components.

    Args:
        total_cycles: Total number of cycles attempted.
        good_cycles: Number of cycles that produced good output.
        planned_time_s: Planned production time in seconds.
        downtime_s: Downtime in seconds.
        design_rate: Design cycles per second (cycles / s).

    Returns:
        Dict with ``availability``, ``performance``, ``quality`` and ``oee`` keys,
        each clamped to ``[0, 1]``.
    """
    if planned_time_s <= 0:
        availability = 0.0
    else:
        availability = max(0.0, min(1.0, (planned_time_s - downtime_s) / planned_time_s))

    if planned_time_s <= 0 or design_rate <= 0:
        performance = 0.0
    else:
        performance = max(0.0, min(1.0, total_cycles / (planned_time_s * design_rate)))

    if total_cycles <= 0:
        quality = 0.0
    else:
        quality = max(0.0, min(1.0, good_cycles / total_cycles))

    oee = availability * performance * quality

    return {
        "availability": round(availability, 4),
        "performance": round(performance, 4),
        "quality": round(quality, 4),
        "oee": round(oee, 4),
    }
