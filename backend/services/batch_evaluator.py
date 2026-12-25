"""D39 Automated Batch Evaluator (Reza).

Evaluates batch runs and computes success rate and p95 latency.
"""

from __future__ import annotations

import json


class BatchEvaluator:
    """Evaluates batch run data."""

    def evaluate(self, run: dict) -> dict:
        """Evaluate a single run dict.

        Args:
            run: Dict with ``cycles`` and ``picks_ok`` keys, optionally
                ``latencies`` (list of floats) and ``latency_ms_p95``.

        Returns:
            Dict with ``cycles``, ``picks_ok``, ``success_rate``,
            ``latency_ms_p95``.
        """
        cycles = int(run.get("cycles", 0))
        picks_ok = int(run.get("picks_ok", 0))
        success_rate = picks_ok / cycles if cycles > 0 else 0.0
        latencies = run.get("latencies", [])
        if latencies:
            sorted_lat = sorted(latencies)
            idx = (
                max(0, min(len(sorted_lat) - 1, int(0.95 * len(sorted_lat)) - 1))
                if len(sorted_lat) > 1
                else 0
            )
            latency_p95 = sorted_lat[idx]
        else:
            latency_p95 = float(run.get("latency_ms_p95", 0.0))
        return {
            "cycles": cycles,
            "picks_ok": picks_ok,
            "success_rate": round(success_rate, 4),
            "latency_ms_p95": round(latency_p95, 4),
        }

    def evaluate_file(self, path: str) -> dict:
        """Evaluate a run from a JSON file.

        Args:
            path: Path to a JSON file containing a run dict.

        Returns:
            Evaluation result dict.
        """
        with open(path, "r", encoding="utf-8") as f:
            run = json.load(f)
        return self.evaluate(run)
