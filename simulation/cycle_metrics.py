"""
Operational Cycle Metric Tracker & OEE Calculator API (D37)
Tracks pick/place cycle durations and calculates summary statistics for Reza's OEE Calculator.
"""

import math
import statistics
import time
from typing import Any, Dict, List, Optional


class OperationalCycleTracker:
    """
    Tracks operational pick/place cycles and computes statistical aggregations
    (count, mean, median/p50, p95, min, max, std, throughput items/min, success rates).
    """

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._active_starts: Dict[str, float] = {}
        self._completed_durations: List[float] = []
        self._aborted_count = 0
        self._rejected_count = 0
        self._total_started = 0
        self._start_wall_time = time.time()
        self._last_event_time = time.time()

    def start_cycle(self, cycle_id: str, timestamp: Optional[float] = None) -> None:
        t = timestamp if timestamp is not None else time.monotonic()
        self._active_starts[cycle_id] = t
        self._total_started += 1
        self._last_event_time = time.time()

    def complete_cycle(self, cycle_id: str, timestamp: Optional[float] = None) -> Optional[float]:
        if cycle_id not in self._active_starts:
            return None
        start_t = self._active_starts.pop(cycle_id)
        end_t = timestamp if timestamp is not None else time.monotonic()
        duration = end_t - start_t
        if duration < 0:
            duration = 0.0  # guard negative durations

        self._completed_durations.append(duration)
        self._last_event_time = time.time()
        return duration

    def abort_cycle(self, cycle_id: str) -> None:
        if cycle_id in self._active_starts:
            self._active_starts.pop(cycle_id)
        self._aborted_count += 1
        self._last_event_time = time.time()

    def record_rejected(self) -> None:
        self._rejected_count += 1
        self._last_event_time = time.time()

    def record_completed_duration(self, duration: float) -> None:
        if duration >= 0:
            self._completed_durations.append(duration)
            self._last_event_time = time.time()

    def get_stats(self) -> Dict[str, Any]:
        durations = sorted(self._completed_durations)
        count = len(durations)

        mean_d = 0.0
        median_d = 0.0
        p95_d = 0.0
        min_d = 0.0
        max_d = 0.0
        std_d = 0.0

        if count > 0:
            mean_d = statistics.mean(durations)
            median_d = statistics.median(durations)
            min_d = durations[0]
            max_d = durations[-1]
            if count > 1:
                std_d = statistics.stdev(durations)
            else:
                std_d = 0.0

            # p95 calculation using linear interpolation
            p95_idx = int(math.ceil(0.95 * count)) - 1
            p95_idx = max(0, min(p95_idx, count - 1))
            p95_d = durations[p95_idx]

        wall_elapsed = max(1e-3, time.time() - self._start_wall_time)
        throughput = (count / wall_elapsed) * 60.0  # items per minute

        total_attempts = count + self._aborted_count
        success_rate = (count / total_attempts * 100.0) if total_attempts > 0 else 0.0

        return {
            "schema_version": "3.1",
            "total_cycles_started": self._total_started,
            "completed_cycles_count": count,
            "aborted_cycles_count": self._aborted_count,
            "rejected_items_count": self._rejected_count,
            "success_rate_percent": round(success_rate, 2),
            "mean_duration_seconds": round(mean_d, 4),
            "median_duration_seconds": round(median_d, 4),
            "p95_duration_seconds": round(p95_d, 4),
            "min_duration_seconds": round(min_d, 4),
            "max_duration_seconds": round(max_d, 4),
            "std_duration_seconds": round(std_d, 4),
            "throughput_items_per_min": round(throughput, 2),
            "active_uncompleted_count": len(self._active_starts),
        }

    def to_dict(self) -> Dict[str, Any]:
        return self.get_stats()
