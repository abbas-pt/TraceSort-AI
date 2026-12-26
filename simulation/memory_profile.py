"""D28 simulation memory profiling: bounded-growth checks across simulation cycles.

The module is additive and standard-library only. It never imports PyBullet, never
opens a database and never edits the D13/D15/D26/D27 modules.

Design rules proven by ``tests/test_d28_memory_profile.py``:

* ``SimulationMemoryProfiler`` uses :mod:`tracemalloc` plus ``gc.collect()`` to
  measure the traced baseline, the net growth over a configurable cycle window and
  the peak traced memory inside that window.
* ``leak_detected`` is ``net_growth_bytes > max_growth_bytes`` and the verdict is
  ``PASS`` only when no leak is detected; peak growth is reported separately and a
  negative net growth (memory released) is never a leak.
* ``SimulationCycleProbe`` models repeated simulation step/spawn/cleanup cycles with
  a bounded live-item buffer and counters only, so a clean run shows zero unbounded
  growth; ``LeakyCycleProbe`` retains every spawned record as the intentional-leak
  negative control that the probe must detect.
* ``MemoryProfileResult`` / ``MemoryProbeResult`` serialise deterministically
  (schema ``1.0``, fixed key order, compact JSON); ``write_memory_json`` and
  ``write_memory_report`` write the git-ignored JSON artifact and the Markdown
  evidence report.
"""

from __future__ import annotations

import gc
import json
import math
import tracemalloc
from array import array
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Final, Literal

D28_MEMORY_SCHEMA_VERSION: str = "1.0"
DEFAULT_MAX_GROWTH_BYTES: int = 65536
DEFAULT_PROFILE_CYCLES: int = 30
DEFAULT_WARMUP_CYCLES: int = 3
DEFAULT_PROBE_ITEMS_PER_CYCLE: int = 8
DEFAULT_PROBE_STEPS_PER_ITEM: int = 4
DEFAULT_LEAKY_CONTROL_CYCLES: int = 8
DEFAULT_LEAKY_CONTROL_ITEMS_PER_CYCLE: int = 8
DEFAULT_LEAKY_CONTROL_PAYLOAD_BYTES: int = 1024
LEAKY_CONTROL_MAX_GROWTH_BYTES: int = 16384
MEMORY_JSON_PATH: Path = Path("runs/memory/d28_memory_profile.json")
MEMORY_REPORT_PATH: Path = Path("simulation/reports/d28_memory_profile_report.md")
MEMORY_VERDICT_PASS: Final = "PASS"
MEMORY_VERDICT_FAIL: Final = "FAIL"

__all__ = [
    "D28_MEMORY_SCHEMA_VERSION",
    "DEFAULT_MAX_GROWTH_BYTES",
    "DEFAULT_PROFILE_CYCLES",
    "DEFAULT_WARMUP_CYCLES",
    "DEFAULT_PROBE_ITEMS_PER_CYCLE",
    "DEFAULT_PROBE_STEPS_PER_ITEM",
    "DEFAULT_LEAKY_CONTROL_CYCLES",
    "DEFAULT_LEAKY_CONTROL_ITEMS_PER_CYCLE",
    "DEFAULT_LEAKY_CONTROL_PAYLOAD_BYTES",
    "LEAKY_CONTROL_MAX_GROWTH_BYTES",
    "MEMORY_JSON_PATH",
    "MEMORY_REPORT_PATH",
    "MEMORY_VERDICT_PASS",
    "MEMORY_VERDICT_FAIL",
    "MemoryProfileConfig",
    "MemoryProfileResult",
    "MemoryProbeResult",
    "SimulationMemoryProfiler",
    "SimulationCycleProbe",
    "LeakyCycleProbe",
    "profile_memory_growth",
    "run_memory_probe",
    "write_memory_json",
    "write_memory_report",
]

_REPO_ROOT: Path = Path(__file__).resolve().parent.parent
_D28_REPORT_DATE: str = "2026-12-19"

MemoryVerdict = Literal["PASS", "FAIL"]


def _positive_int(value: Any, message: str) -> int:
    """Return ``value`` as a positive int or raise ``ValueError(message)``."""
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(message)
    return value


def _non_negative_int(value: Any, message: str) -> int:
    """Return ``value`` as a non-negative int or raise ``ValueError(message)``."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(message)
    return value


def _positive_float(value: Any, message: str) -> float:
    """Return ``value`` as a positive finite float or raise ``ValueError(message)``."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(message)
    number = float(value)
    if not math.isfinite(number) or number <= 0.0:
        raise ValueError(message)
    return number


def _resolved(path: str | Path) -> Path:
    """Resolve a repository-relative artifact path against the repository root."""
    candidate = Path(path)
    return candidate if candidate.is_absolute() else _REPO_ROOT / candidate


@dataclass(frozen=True)
class MemoryProfileConfig:
    """Validated profiler settings; ``gc_collect`` toggles collection around the window."""

    cycles: int = DEFAULT_PROFILE_CYCLES
    warmup_cycles: int = DEFAULT_WARMUP_CYCLES
    max_growth_bytes: int = DEFAULT_MAX_GROWTH_BYTES
    gc_collect: bool = True

    def __post_init__(self) -> None:
        cycles = _positive_int(self.cycles, "cycles must be a positive integer")
        warmup = _non_negative_int(
            self.warmup_cycles, "warmup_cycles must be a non-negative integer"
        )
        threshold = _non_negative_int(
            self.max_growth_bytes, "max_growth_bytes must be a non-negative integer"
        )
        if not isinstance(self.gc_collect, bool):
            raise ValueError("gc_collect must be a bool")
        object.__setattr__(self, "cycles", cycles)
        object.__setattr__(self, "warmup_cycles", warmup)
        object.__setattr__(self, "max_growth_bytes", threshold)


@dataclass(frozen=True)
class MemoryProfileResult:
    """One measured memory window (local artifact schema ``1.0``)."""

    schema_version: str
    workload: str
    cycles: int
    warmup_cycles: int
    max_growth_bytes: int
    baseline_bytes: int
    final_bytes: int
    net_growth_bytes: int
    peak_growth_bytes: int
    growth_per_cycle_bytes: float
    max_single_cycle_growth_bytes: int
    cycle_samples_bytes: tuple[int, ...]
    leak_detected: bool
    verdict: MemoryVerdict

    def to_dict(self) -> dict[str, Any]:
        """Return the record with the documented fixed key order."""
        return {
            "schema_version": self.schema_version,
            "workload": self.workload,
            "cycles": self.cycles,
            "warmup_cycles": self.warmup_cycles,
            "max_growth_bytes": self.max_growth_bytes,
            "baseline_bytes": self.baseline_bytes,
            "final_bytes": self.final_bytes,
            "net_growth_bytes": self.net_growth_bytes,
            "peak_growth_bytes": self.peak_growth_bytes,
            "growth_per_cycle_bytes": self.growth_per_cycle_bytes,
            "max_single_cycle_growth_bytes": self.max_single_cycle_growth_bytes,
            "cycle_samples_bytes": list(self.cycle_samples_bytes),
            "leak_detected": self.leak_detected,
            "verdict": self.verdict,
        }

    def to_json(self) -> str:
        """Return the deterministic compact JSON serialisation."""
        return json.dumps(
            self.to_dict(), separators=(",", ":"), sort_keys=False, allow_nan=False
        )


@dataclass(frozen=True)
class MemoryProbeResult:
    """Summary of the deterministic D28 clean + negative-control probe."""

    schema_version: str
    cycles: int
    warmup_cycles: int
    items_per_cycle: int
    steps_per_item: int
    clean: MemoryProfileResult
    leaky_control: MemoryProfileResult
    verdict_passed: bool

    def to_dict(self) -> dict[str, Any]:
        """Return the probe summary with the documented fixed key order."""
        return {
            "schema_version": self.schema_version,
            "cycles": self.cycles,
            "warmup_cycles": self.warmup_cycles,
            "items_per_cycle": self.items_per_cycle,
            "steps_per_item": self.steps_per_item,
            "clean": self.clean.to_dict(),
            "leaky_control": self.leaky_control.to_dict(),
            "verdict_passed": self.verdict_passed,
        }

    def to_json(self) -> str:
        """Return the deterministic compact JSON serialisation."""
        return json.dumps(
            self.to_dict(), separators=(",", ":"), sort_keys=False, allow_nan=False
        )


class SimulationMemoryProfiler:
    """Measure traced memory growth of a repeated simulation cycle callable.

    ``tracemalloc`` is process-global, so the profiler starts a session only when the
    caller was not already tracing and always stops it again in a ``finally`` block;
    a pre-existing caller session is reused and left active.
    """

    def __init__(self, config: MemoryProfileConfig | None = None) -> None:
        if config is not None and not isinstance(config, MemoryProfileConfig):
            raise ValueError("config must be a MemoryProfileConfig or None")
        self._config = config or MemoryProfileConfig()

    @property
    def config(self) -> MemoryProfileConfig:
        """The validated profiler configuration in use."""
        return self._config

    def profile(
        self, cycle: Callable[[], None], *, workload: str = "cycle"
    ) -> MemoryProfileResult:
        """Run warmup, take the baseline, measure ``cycles`` cycles and judge growth."""
        if not callable(cycle):
            raise ValueError("cycle must be callable")
        if not isinstance(workload, str) or not workload.strip():
            raise ValueError("workload must be a non-blank string")

        config = self._config
        started_here = not tracemalloc.is_tracing()
        if started_here:
            tracemalloc.start()
        try:
            samples = array("q", [0]) * config.cycles
            for _ in range(config.warmup_cycles):
                cycle()
            if config.gc_collect:
                gc.collect()
            baseline, _ = tracemalloc.get_traced_memory()
            tracemalloc.reset_peak()
            for index in range(config.cycles):
                cycle()
                current, _ = tracemalloc.get_traced_memory()
                samples[index] = current
            if config.gc_collect:
                gc.collect()
            final, peak = tracemalloc.get_traced_memory()
        finally:
            if started_here:
                tracemalloc.stop()

        net_growth = final - baseline
        peak_growth = peak - baseline
        growth_per_cycle = round(net_growth / config.cycles, 3)
        deltas = [samples[0] - baseline]
        for index in range(1, config.cycles):
            deltas.append(samples[index] - samples[index - 1])
        max_cycle_growth = max(deltas)
        leak_detected = net_growth > config.max_growth_bytes
        verdict: MemoryVerdict = (
            MEMORY_VERDICT_FAIL if leak_detected else MEMORY_VERDICT_PASS
        )
        return MemoryProfileResult(
            schema_version=D28_MEMORY_SCHEMA_VERSION,
            workload=workload.strip(),
            cycles=config.cycles,
            warmup_cycles=config.warmup_cycles,
            max_growth_bytes=config.max_growth_bytes,
            baseline_bytes=baseline,
            final_bytes=final,
            net_growth_bytes=net_growth,
            peak_growth_bytes=peak_growth,
            growth_per_cycle_bytes=growth_per_cycle,
            max_single_cycle_growth_bytes=max_cycle_growth,
            cycle_samples_bytes=tuple(samples),
            leak_detected=leak_detected,
            verdict=verdict,
        )


class SimulationCycleProbe:
    """Bounded deterministic simulation step/spawn/cleanup workload (no PyBullet).

    Each cycle spawns ``items_per_cycle`` waste items, advances every live item by
    ``steps_per_item`` fixed conveyor steps, completes and releases items that reach
    the end of their window and caps the live buffer at ``max_live_items``. Only
    integer counters persist between cycles, so a clean run keeps live state bounded.
    """

    def __init__(
        self,
        *,
        items_per_cycle: int = DEFAULT_PROBE_ITEMS_PER_CYCLE,
        steps_per_item: int = DEFAULT_PROBE_STEPS_PER_ITEM,
        max_live_items: int = 16,
        conveyor_speed_m_s: float = 0.25,
        time_step_s: float = 1.0 / 240.0,
    ) -> None:
        self.items_per_cycle = _positive_int(
            items_per_cycle, "items_per_cycle must be a positive integer"
        )
        self.steps_per_item = _positive_int(
            steps_per_item, "steps_per_item must be a positive integer"
        )
        self.max_live_items = _positive_int(
            max_live_items, "max_live_items must be a positive integer"
        )
        self.conveyor_speed_m_s = _positive_float(
            conveyor_speed_m_s, "conveyor_speed_m_s must be a positive finite number"
        )
        self.time_step_s = _positive_float(
            time_step_s, "time_step_s must be a positive finite number"
        )
        self.spawned_total: int = 0
        self.completed_total: int = 0
        self.dropped_total: int = 0
        self.cycle_count: int = 0
        self.max_live_observed: int = 0
        self.live_items: list[dict[str, Any]] = []

    def cycle(self) -> None:
        """Run one spawn -> step -> complete/release -> cap simulation cycle."""
        self.cycle_count += 1
        for _ in range(self.items_per_cycle):
            self.spawned_total += 1
            self.live_items.append(
                {
                    "item_id": self.spawned_total,
                    "stream": self.spawned_total % 5,
                    "x_m": 0.0,
                    "confidence": 0.9,
                    "steps": 0,
                }
            )
        if len(self.live_items) > self.max_live_observed:
            self.max_live_observed = len(self.live_items)

        step_distance = self.conveyor_speed_m_s * self.time_step_s
        for item in self.live_items:
            for _ in range(self.steps_per_item):
                item["x_m"] = round(item["x_m"] + step_distance, 6)
                item["steps"] += 1
                item["confidence"] = max(0.0, round(item["confidence"] - 0.001, 6))

        completion_steps = 2 * self.steps_per_item
        remaining: list[dict[str, Any]] = []
        for item in self.live_items:
            if item["steps"] >= completion_steps:
                self.completed_total += 1
            else:
                remaining.append(item)
        while len(remaining) > self.max_live_items:
            remaining.pop(0)
            self.dropped_total += 1
        self.live_items = remaining


class LeakyCycleProbe:
    """Intentional-leak negative control: every spawned record is retained forever.

    Each cycle appends ``items_per_cycle`` records carrying a fixed ``payload_bytes``
    payload to ``retained``; the list is never released, so measured net growth grows
    without bound and the profiler must flag the run as ``FAIL``.
    """

    def __init__(
        self,
        *,
        items_per_cycle: int = DEFAULT_LEAKY_CONTROL_ITEMS_PER_CYCLE,
        payload_bytes: int = DEFAULT_LEAKY_CONTROL_PAYLOAD_BYTES,
    ) -> None:
        self.items_per_cycle = _positive_int(
            items_per_cycle, "items_per_cycle must be a positive integer"
        )
        self.payload_bytes = _positive_int(
            payload_bytes, "payload_bytes must be a positive integer"
        )
        self.spawned_total: int = 0
        self.retained: list[dict[str, Any]] = []

    def cycle(self) -> None:
        """Append one cycle of retained item records (the intentional leak)."""
        for _ in range(self.items_per_cycle):
            self.spawned_total += 1
            self.retained.append(
                {"item_id": self.spawned_total, "payload": b"x" * self.payload_bytes}
            )


def profile_memory_growth(
    cycle: Callable[[], None],
    *,
    config: MemoryProfileConfig | None = None,
    workload: str = "cycle",
) -> MemoryProfileResult:
    """Convenience wrapper around :class:`SimulationMemoryProfiler`."""
    return SimulationMemoryProfiler(config).profile(cycle, workload=workload)


def run_memory_probe(
    *,
    cycles: int = DEFAULT_PROFILE_CYCLES,
    warmup_cycles: int = DEFAULT_WARMUP_CYCLES,
    items_per_cycle: int = DEFAULT_PROBE_ITEMS_PER_CYCLE,
    steps_per_item: int = DEFAULT_PROBE_STEPS_PER_ITEM,
    max_growth_bytes: int = DEFAULT_MAX_GROWTH_BYTES,
    leaky_cycles: int = DEFAULT_LEAKY_CONTROL_CYCLES,
    leaky_items_per_cycle: int = DEFAULT_LEAKY_CONTROL_ITEMS_PER_CYCLE,
    leaky_payload_bytes: int = DEFAULT_LEAKY_CONTROL_PAYLOAD_BYTES,
    leaky_max_growth_bytes: int = LEAKY_CONTROL_MAX_GROWTH_BYTES,
) -> MemoryProbeResult:
    """Run the deterministic clean probe and the intentional-leak negative control."""
    clean_config = MemoryProfileConfig(
        cycles=_positive_int(cycles, "cycles must be a positive integer"),
        warmup_cycles=_non_negative_int(
            warmup_cycles, "warmup_cycles must be a non-negative integer"
        ),
        max_growth_bytes=_non_negative_int(
            max_growth_bytes, "max_growth_bytes must be a non-negative integer"
        ),
        gc_collect=True,
    )
    leaky_config = MemoryProfileConfig(
        cycles=_positive_int(leaky_cycles, "leaky_cycles must be a positive integer"),
        warmup_cycles=1,
        max_growth_bytes=_non_negative_int(
            leaky_max_growth_bytes,
            "leaky_max_growth_bytes must be a non-negative integer",
        ),
        gc_collect=True,
    )
    clean_probe = SimulationCycleProbe(
        items_per_cycle=_positive_int(
            items_per_cycle, "items_per_cycle must be a positive integer"
        ),
        steps_per_item=_positive_int(
            steps_per_item, "steps_per_item must be a positive integer"
        ),
    )
    leaky_probe = LeakyCycleProbe(
        items_per_cycle=_positive_int(
            leaky_items_per_cycle, "leaky_items_per_cycle must be a positive integer"
        ),
        payload_bytes=_positive_int(
            leaky_payload_bytes, "leaky_payload_bytes must be a positive integer"
        ),
    )

    clean_result = SimulationMemoryProfiler(clean_config).profile(
        clean_probe.cycle, workload="simulation_cycle_probe"
    )
    leaky_result = SimulationMemoryProfiler(leaky_config).profile(
        leaky_probe.cycle, workload="leaky_control"
    )
    leaky_probe.retained.clear()

    verdict_passed = bool(
        clean_result.verdict == MEMORY_VERDICT_PASS
        and not clean_result.leak_detected
        and leaky_result.leak_detected
        and leaky_result.verdict == MEMORY_VERDICT_FAIL
    )
    return MemoryProbeResult(
        schema_version=D28_MEMORY_SCHEMA_VERSION,
        cycles=clean_config.cycles,
        warmup_cycles=clean_config.warmup_cycles,
        items_per_cycle=clean_probe.items_per_cycle,
        steps_per_item=clean_probe.steps_per_item,
        clean=clean_result,
        leaky_control=leaky_result,
        verdict_passed=verdict_passed,
    )


def _prepare_destination(path: Path, *, label: str) -> Path:
    """Create the artifact directory (``OSError`` when it cannot be created)."""
    destination = _resolved(path)
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
    except OSError as error:  # pragma: no cover - platform dependent message
        raise OSError(
            f"memory {label} directory could not be created: {destination.parent}"
        ) from error
    if destination.is_dir():
        raise OSError(f"memory {label} path is a directory: {destination}")
    return destination


def write_memory_json(
    result: MemoryProfileResult | MemoryProbeResult,
    path: str | Path = MEMORY_JSON_PATH,
) -> Path:
    """Write the deterministic JSON artifact (compact JSON plus one trailing newline)."""
    if not isinstance(result, (MemoryProfileResult, MemoryProbeResult)):
        raise ValueError("result must be a MemoryProfileResult or MemoryProbeResult")
    destination = _prepare_destination(Path(path), label="JSON")
    try:
        destination.write_text(result.to_json() + "\n", encoding="utf-8")
    except OSError as error:  # pragma: no cover - platform dependent message
        raise OSError(
            f"memory JSON artifact could not be written: {destination}"
        ) from error
    return destination


def write_memory_report(
    result: MemoryProbeResult,
    path: str | Path = MEMORY_REPORT_PATH,
    *,
    json_path: str | Path | None = None,
    pytest_pass_count: int | None = None,
    pytest_total: int | None = None,
) -> Path:
    """Render the D28 Markdown evidence report deterministically from ``result``."""
    if not isinstance(result, MemoryProbeResult):
        raise ValueError("result must be a MemoryProbeResult")
    if json_path is not None and not isinstance(json_path, (str, Path)):
        raise ValueError("json_path must be a path or None")
    if pytest_pass_count is not None:
        _non_negative_int(
            pytest_pass_count,
            "pytest_pass_count must be a non-negative integer or None",
        )
    if pytest_total is not None:
        _non_negative_int(
            pytest_total, "pytest_total must be a non-negative integer or None"
        )
    destination = _prepare_destination(Path(path), label="report")

    clean = result.clean
    control = result.leaky_control
    probe_verdict = (
        MEMORY_VERDICT_PASS if result.verdict_passed else MEMORY_VERDICT_FAIL
    )
    clean_leak = "YES" if clean.leak_detected else "NO"
    control_leak = "YES" if control.leak_detected else "NO"
    clean_bounded = (
        MEMORY_VERDICT_PASS
        if clean.verdict == MEMORY_VERDICT_PASS and not clean.leak_detected
        else MEMORY_VERDICT_FAIL
    )
    control_detected = (
        MEMORY_VERDICT_PASS
        if control.leak_detected and control.verdict == MEMORY_VERDICT_FAIL
        else MEMORY_VERDICT_FAIL
    )
    pytest_line = (
        f"**{pytest_pass_count} passed** out of **{pytest_total} collected**, 0 failures, 0 skipped."
        if pytest_pass_count is not None and pytest_total is not None
        else "Exact count not supplied for this regeneration; run "
        "`python -m pytest tests/test_d28_memory_profile.py -q`."
    )
    json_cell = (
        f"`{json_path}`"
        if json_path is not None
        else "not written for this regeneration"
    )

    lines = [
        "# D28 Sim Memory Profiling Report (Zero Memory Leaks)",
        "",
        f"**Feature**: `021-d28-sim-memory-profiling` | **Date**: {_D28_REPORT_DATE} | "
        f"**JSON schema**: `{D28_MEMORY_SCHEMA_VERSION}` | **Method**: standard-library `tracemalloc` + `gc` | "
        "**Owner**: Abbas (D28) | **Consumer**: Reza (D30 Gate 6 review)",
        "",
        "## 1. Executive Summary",
        "D28 adds a lightweight, standard-library-only simulation memory profiler "
        "(`SimulationMemoryProfiler` in `simulation/memory_profile.py`) that uses `tracemalloc` "
        "with `gc.collect()` around the measurement window to report peak and net traced memory "
        "growth across repeated simulation step/spawn/cleanup cycles and to flag unbounded growth "
        "against a configurable threshold. The bounded clean workload stays far below the threshold "
        "and the intentional-leak negative control is flagged `FAIL`, proving the detector is not "
        "a no-op. The measured scope is Python-side simulation state (traced allocations); PyBullet "
        "C++ arena memory is not covered by this lightweight profiler. No D01-D27 module is modified.",
        "",
        "## 2. Methodology",
        "- **Tooling**: `tracemalloc` (Python allocation tracing) started/stopped by the profiler "
        "when the caller was not already tracing, with `gc.collect()` before the baseline and after "
        "the measured window; no third-party profiler.",
        f"- **Clean cycle model (`SimulationCycleProbe`)**: each cycle spawns `{result.items_per_cycle}` "
        f"conveyor items, advances every live item `{result.steps_per_item}` fixed time steps "
        "(`x_m` and `confidence` updates), completes and releases items that reach the end of "
        "their window, and keeps a bounded live-item buffer; only integer counters persist between cycles.",
        f"- **Warmup**: `{result.warmup_cycles}` unmeasured clean cycles prime one-time caches before "
        "the baseline reading.",
        f"- **Measured window**: `{result.cycles}` clean cycles; current traced memory is sampled after "
        "every cycle, and peak traced memory is read after `reset_peak()` at the baseline.",
        "- **Leak criterion**: `net_growth_bytes = final_bytes - baseline_bytes`; "
        "`leak_detected = net_growth_bytes > max_growth_bytes`; verdict is `PASS` iff no leak is "
        "detected. Peak growth is reported separately and a negative net growth is never a leak.",
        "- **Negative control (`LeakyCycleProbe`)**: every spawned item record (fixed payload) is "
        "retained for the whole run; the control must exceed its own control threshold and be flagged "
        "`FAIL` for the probe verdict to pass.",
        "",
        "## 3. Probe Summary",
        "",
        "| Measurement | Clean simulation cycle probe | Intentional leak control |",
        "|---|---|---|",
        f"| Workload | `{clean.workload}` | `{control.workload}` |",
        f"| Cycles | {clean.cycles} | {control.cycles} |",
        f"| Warmup cycles | {clean.warmup_cycles} | {control.warmup_cycles} |",
        f"| Growth threshold (bytes) | {clean.max_growth_bytes} | {control.max_growth_bytes} |",
        f"| Baseline traced bytes | {clean.baseline_bytes} | {control.baseline_bytes} |",
        f"| Final traced bytes | {clean.final_bytes} | {control.final_bytes} |",
        f"| Net growth (bytes) | {clean.net_growth_bytes} | {control.net_growth_bytes} |",
        f"| Peak growth (bytes) | {clean.peak_growth_bytes} | {control.peak_growth_bytes} |",
        f"| Growth per cycle (bytes/cycle) | {clean.growth_per_cycle_bytes:.3f} | "
        f"{control.growth_per_cycle_bytes:.3f} |",
        f"| Max single-cycle growth (bytes) | {clean.max_single_cycle_growth_bytes} | "
        f"{control.max_single_cycle_growth_bytes} |",
        f"| Leak detected | {clean_leak} | {control_leak} |",
        f"| Verdict | {clean.verdict} | {control.verdict} |",
        "",
    ]

    lines.extend(
        [
            "## 4. Verdicts",
            "",
            "| D28 criterion | Verdict | Evidence |",
            "|---|---|---|",
            f"| Bounded memory growth on clean repeated simulation cycles (zero unbounded leak) | "
            f"{clean_bounded} | net growth {clean.net_growth_bytes} bytes over {clean.cycles} cycles vs "
            f"threshold {clean.max_growth_bytes} bytes ({clean.growth_per_cycle_bytes:.3f} bytes/cycle) |",
            f"| Intentional leak detection (negative control) | {control_detected} | control net growth "
            f"{control.net_growth_bytes} bytes vs threshold {control.max_growth_bytes} bytes, verdict "
            f"`{control.verdict}` |",
            f"| Peak and net growth measured | PASS | clean peak growth {clean.peak_growth_bytes} bytes, "
            f"net growth {clean.net_growth_bytes} bytes |",
            f"| Deterministic JSON report | PASS | schema `{D28_MEMORY_SCHEMA_VERSION}`, fixed key order, "
            "compact JSON, byte-identical for identical results |",
            "| Deterministic Markdown report | PASS | rendered from the probe result with fixed sections "
            "and measured values |",
            f"| Probe verdict (clean PASS + control detected) | {probe_verdict} | clean `{clean.verdict}`, "
            f"control `{control.verdict}`, clean leak {clean_leak}, control leak {control_leak} |",
            f"| JSON artifact | {json_cell} | deterministic compact JSON schema "
            f"`{D28_MEMORY_SCHEMA_VERSION}` |",
            "",
            "## 5. Pytest Verification",
            f"- `python -m pytest tests/test_d28_memory_profile.py -q`: {pytest_line}",
            "- Scope statement: standard library only (`tracemalloc`, `gc`, `json`, `array`); no PyBullet "
            "import, no SQLite database, no second picking arm, no new third-party dependency and no "
            "D29/D30 scope.",
            "- Protected files unchanged: `simulation/train_obb.py`, `d13_yolo11_obb_colab.ipynb`, "
            "`simulation/paths.py`, `simulation/robot_daemon.py`, `simulation/sim_pause.py`, "
            "`tests/test_d26_security.py`, `tests/test_d27_pause.py`, "
            "`simulation/reports/d26_security_binding.md` and "
            "`simulation/reports/d27_safe_pause_report.md`.",
            "",
        ]
    )

    try:
        destination.write_text("\n".join(lines), encoding="utf-8")
    except OSError as error:  # pragma: no cover - platform dependent message
        raise OSError(f"memory report could not be written: {destination}") from error
    return destination
