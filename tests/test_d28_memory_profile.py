"""D28 simulation memory profiling tests.

Covers bounded net memory growth on clean repeated simulation step/spawn/cleanup
cycles, intentional-leak detection (including the probe's leaky negative control),
deterministic JSON and Markdown evidence, configuration/tracing edge cases and the
checked-in D28 report.

No PyBullet GUI, no database and no real sleeps: the profiler uses standard-library
``tracemalloc`` and in-process workloads.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
import re
import tracemalloc
from typing import Any

import pytest

from simulation.memory_profile import (
    D28_MEMORY_SCHEMA_VERSION,
    DEFAULT_LEAKY_CONTROL_CYCLES,
    DEFAULT_MAX_GROWTH_BYTES,
    DEFAULT_PROBE_ITEMS_PER_CYCLE,
    DEFAULT_PROBE_STEPS_PER_ITEM,
    DEFAULT_PROFILE_CYCLES,
    DEFAULT_WARMUP_CYCLES,
    LEAKY_CONTROL_MAX_GROWTH_BYTES,
    MEMORY_JSON_PATH,
    MEMORY_REPORT_PATH,
    MEMORY_VERDICT_FAIL,
    MEMORY_VERDICT_PASS,
    LeakyCycleProbe,
    MemoryProbeResult,
    MemoryProfileConfig,
    MemoryProfileResult,
    SimulationCycleProbe,
    SimulationMemoryProfiler,
    profile_memory_growth,
    run_memory_probe,
    write_memory_json,
    write_memory_report,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
RESULT_KEYS = [
    "schema_version",
    "workload",
    "cycles",
    "warmup_cycles",
    "max_growth_bytes",
    "baseline_bytes",
    "final_bytes",
    "net_growth_bytes",
    "peak_growth_bytes",
    "growth_per_cycle_bytes",
    "max_single_cycle_growth_bytes",
    "cycle_samples_bytes",
    "leak_detected",
    "verdict",
]
PROBE_KEYS = [
    "schema_version",
    "cycles",
    "warmup_cycles",
    "items_per_cycle",
    "steps_per_item",
    "clean",
    "leaky_control",
    "verdict_passed",
]


def make_result(**overrides: Any) -> MemoryProfileResult:
    """Build a fixed, deterministic clean result for serialisation tests."""
    data: dict[str, Any] = {
        "schema_version": D28_MEMORY_SCHEMA_VERSION,
        "workload": "fixed_workload",
        "cycles": 10,
        "warmup_cycles": 2,
        "max_growth_bytes": DEFAULT_MAX_GROWTH_BYTES,
        "baseline_bytes": 1000,
        "final_bytes": 1400,
        "net_growth_bytes": 400,
        "peak_growth_bytes": 900,
        "growth_per_cycle_bytes": 40.0,
        "max_single_cycle_growth_bytes": 200,
        "cycle_samples_bytes": (1100, 1200, 1300),
        "leak_detected": False,
        "verdict": MEMORY_VERDICT_PASS,
    }
    data.update(overrides)
    return MemoryProfileResult(**data)


def make_leaky_result(**overrides: Any) -> MemoryProfileResult:
    """Build a fixed, deterministic intentional-leak result."""
    data: dict[str, Any] = {
        "workload": "leaky_control",
        "max_growth_bytes": LEAKY_CONTROL_MAX_GROWTH_BYTES,
        "baseline_bytes": 1000,
        "final_bytes": 70000,
        "net_growth_bytes": 69000,
        "peak_growth_bytes": 69000,
        "growth_per_cycle_bytes": 8625.0,
        "max_single_cycle_growth_bytes": 9000,
        "cycle_samples_bytes": (9000, 18000, 27000),
        "leak_detected": True,
        "verdict": MEMORY_VERDICT_FAIL,
    }
    data.update(overrides)
    return make_result(**data)


def make_probe(
    clean: MemoryProfileResult | None = None,
    control: MemoryProfileResult | None = None,
    *,
    verdict_passed: bool = True,
) -> MemoryProbeResult:
    """Build a fixed, deterministic probe result (clean PASS + control detected)."""
    clean_result = clean or make_result()
    control_result = control or make_leaky_result()
    return MemoryProbeResult(
        schema_version=D28_MEMORY_SCHEMA_VERSION,
        cycles=clean_result.cycles,
        warmup_cycles=clean_result.warmup_cycles,
        items_per_cycle=DEFAULT_PROBE_ITEMS_PER_CYCLE,
        steps_per_item=DEFAULT_PROBE_STEPS_PER_ITEM,
        clean=clean_result,
        leaky_control=control_result,
        verdict_passed=verdict_passed,
    )


# --------------------------------------------------------------------------
# US1 - Prove repeated clean simulation cycles stay bounded
# --------------------------------------------------------------------------


def test_clean_simulation_cycles_stay_within_bounded_growth_threshold() -> None:
    probe = SimulationCycleProbe()
    config = MemoryProfileConfig(cycles=20, warmup_cycles=3, max_growth_bytes=DEFAULT_MAX_GROWTH_BYTES)
    result = SimulationMemoryProfiler(config).profile(probe.cycle, workload="simulation_cycle_probe")

    assert isinstance(result, MemoryProfileResult)
    assert result.schema_version == D28_MEMORY_SCHEMA_VERSION == "1.0"
    assert result.workload == "simulation_cycle_probe"
    assert result.cycles == 20
    assert result.warmup_cycles == 3
    assert result.max_growth_bytes == DEFAULT_MAX_GROWTH_BYTES == 65536
    assert result.net_growth_bytes <= result.max_growth_bytes
    assert result.net_growth_bytes < 8192, f"clean workload shows unexpected net growth: {result.net_growth_bytes}"
    assert result.leak_detected is False
    assert result.verdict == MEMORY_VERDICT_PASS
    assert probe.cycle_count == 23
    assert len(probe.live_items) <= probe.max_live_items


def test_result_arithmetic_is_consistent_and_samples_match_cycles() -> None:
    config = MemoryProfileConfig(cycles=7, warmup_cycles=1)
    result = profile_memory_growth(SimulationCycleProbe().cycle, config=config)

    assert result.net_growth_bytes == result.final_bytes - result.baseline_bytes
    assert result.peak_growth_bytes >= 0
    assert result.growth_per_cycle_bytes == round(result.net_growth_bytes / result.cycles, 3)
    assert isinstance(result.cycle_samples_bytes, tuple)
    assert len(result.cycle_samples_bytes) == result.cycles == 7
    expected_deltas = [result.cycle_samples_bytes[0] - result.baseline_bytes]
    for index in range(1, result.cycles):
        expected_deltas.append(result.cycle_samples_bytes[index] - result.cycle_samples_bytes[index - 1])
    assert result.max_single_cycle_growth_bytes == max(expected_deltas)
    assert result.verdict == MEMORY_VERDICT_PASS
    assert result.leak_detected is False


def test_released_peak_buffer_is_reported_but_not_a_leak() -> None:
    def cycle() -> None:
        buffer = bytearray(1 << 20)
        buffer[0] = 1

    config = MemoryProfileConfig(cycles=5, warmup_cycles=1, max_growth_bytes=DEFAULT_MAX_GROWTH_BYTES)
    result = SimulationMemoryProfiler(config).profile(cycle, workload="temp_buffer_probe")

    assert result.peak_growth_bytes >= 512 * 1024
    assert result.net_growth_bytes <= result.max_growth_bytes
    assert result.leak_detected is False
    assert result.verdict == MEMORY_VERDICT_PASS


def test_simulation_cycle_probe_spawns_steps_and_cleans_up_items() -> None:
    probe = SimulationCycleProbe(items_per_cycle=5, steps_per_item=3, max_live_items=16)
    assert probe.live_items == []
    for _ in range(6):
        probe.cycle()
        assert len(probe.live_items) <= probe.max_live_items
        assert probe.spawned_total == probe.completed_total + probe.dropped_total + len(probe.live_items)

    assert probe.cycle_count == 6
    assert probe.spawned_total == 30
    assert probe.completed_total == 25
    assert probe.dropped_total == 0
    assert len(probe.live_items) == 5
    assert probe.max_live_observed == 10
    for item in probe.live_items:
        assert item["steps"] == 3
        assert item["x_m"] > 0.0
        assert 0.0 <= item["confidence"] <= 0.9

    tiny = SimulationCycleProbe(items_per_cycle=4, steps_per_item=2, max_live_items=3)
    for _ in range(2):
        tiny.cycle()
        assert len(tiny.live_items) <= tiny.max_live_items
        assert tiny.spawned_total == tiny.completed_total + tiny.dropped_total + len(tiny.live_items)
    assert tiny.spawned_total == 8
    assert tiny.completed_total == 3
    assert tiny.dropped_total == 2
    assert len(tiny.live_items) == 3

    leaky = LeakyCycleProbe(items_per_cycle=3, payload_bytes=16)
    leaky.cycle()
    leaky.cycle()
    assert leaky.spawned_total == 6
    assert len(leaky.retained) == 6
    assert leaky.retained[0]["payload"] == b"x" * 16


# --------------------------------------------------------------------------
# US2 - Detect an intentional unbounded leak reliably
# --------------------------------------------------------------------------


def test_intentional_leak_is_detected_and_fails_verdict() -> None:
    leaky = LeakyCycleProbe(items_per_cycle=8, payload_bytes=1024)
    config = MemoryProfileConfig(
        cycles=6, warmup_cycles=1, max_growth_bytes=LEAKY_CONTROL_MAX_GROWTH_BYTES
    )
    result = SimulationMemoryProfiler(config).profile(leaky.cycle, workload="leaky_control")
    try:
        assert result.workload == "leaky_control"
        assert result.max_growth_bytes == LEAKY_CONTROL_MAX_GROWTH_BYTES == 16384
        assert result.net_growth_bytes > result.max_growth_bytes
        assert result.leak_detected is True
        assert result.verdict == MEMORY_VERDICT_FAIL
        assert result.growth_per_cycle_bytes > 0.0
        assert len(leaky.retained) == 8 * 7
    finally:
        leaky.retained.clear()


def test_leak_below_configured_threshold_passes() -> None:
    leaky = LeakyCycleProbe(items_per_cycle=8, payload_bytes=1024)
    config = MemoryProfileConfig(cycles=6, warmup_cycles=1, max_growth_bytes=10 * 1024 * 1024)
    result = SimulationMemoryProfiler(config).profile(leaky.cycle, workload="leaky_control")
    try:
        assert result.net_growth_bytes > 0
        assert result.net_growth_bytes <= result.max_growth_bytes
        assert result.leak_detected is False
        assert result.verdict == MEMORY_VERDICT_PASS
    finally:
        leaky.retained.clear()


def test_configuration_and_cycle_validation_matrix() -> None:
    default = MemoryProfileConfig()
    assert default.cycles == DEFAULT_PROFILE_CYCLES == 30
    assert default.warmup_cycles == DEFAULT_WARMUP_CYCLES == 3
    assert default.max_growth_bytes == DEFAULT_MAX_GROWTH_BYTES == 65536
    assert default.gc_collect is True
    assert DEFAULT_PROBE_ITEMS_PER_CYCLE == 8
    assert DEFAULT_PROBE_STEPS_PER_ITEM == 4
    assert DEFAULT_LEAKY_CONTROL_CYCLES == 8
    assert LEAKY_CONTROL_MAX_GROWTH_BYTES == 16384
    assert MEMORY_JSON_PATH == Path("runs/memory/d28_memory_profile.json")
    assert MEMORY_REPORT_PATH == Path("simulation/reports/d28_memory_profile_report.md")
    zero = MemoryProfileConfig(cycles=1, warmup_cycles=0, max_growth_bytes=0, gc_collect=False)
    assert zero.max_growth_bytes == 0
    assert zero.gc_collect is False

    for value in (0, -1, 1.5, "3", True):
        with pytest.raises(ValueError, match="cycles must be a positive integer"):
            MemoryProfileConfig(cycles=value)  # type: ignore[arg-type]
    for value in (-1, 1.5, "0", True):
        with pytest.raises(ValueError, match="warmup_cycles must be a non-negative integer"):
            MemoryProfileConfig(warmup_cycles=value)  # type: ignore[arg-type]
    for value in (-1, 1.5, "10", True):
        with pytest.raises(ValueError, match="max_growth_bytes must be a non-negative integer"):
            MemoryProfileConfig(max_growth_bytes=value)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="gc_collect must be a bool"):
        MemoryProfileConfig(gc_collect="yes")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="config must be a MemoryProfileConfig or None"):
        SimulationMemoryProfiler("not-a-config")  # type: ignore[arg-type]

    profiler = SimulationMemoryProfiler(MemoryProfileConfig(cycles=1, warmup_cycles=0))
    with pytest.raises(ValueError, match="cycle must be callable"):
        profiler.profile("not-callable")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="cycle must be callable"):
        profile_memory_growth(None)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="workload must be a non-blank string"):
        profiler.profile(lambda: None, workload="   ")
    with pytest.raises(ValueError, match="workload must be a non-blank string"):
        profiler.profile(lambda: None, workload=42)  # type: ignore[arg-type]


    with pytest.raises(ValueError, match="cycles must be a positive integer"):
        run_memory_probe(cycles=0)
    with pytest.raises(ValueError, match="warmup_cycles must be a non-negative integer"):
        run_memory_probe(warmup_cycles=-1)
    with pytest.raises(ValueError, match="max_growth_bytes must be a non-negative integer"):
        run_memory_probe(max_growth_bytes=-1)
    with pytest.raises(ValueError, match="items_per_cycle must be a positive integer"):
        run_memory_probe(items_per_cycle=0)
    with pytest.raises(ValueError, match="steps_per_item must be a positive integer"):
        run_memory_probe(steps_per_item=0)
    with pytest.raises(ValueError, match="leaky_cycles must be a positive integer"):
        run_memory_probe(leaky_cycles=0)
    with pytest.raises(ValueError, match="leaky_items_per_cycle must be a positive integer"):
        run_memory_probe(leaky_items_per_cycle=0)
    with pytest.raises(ValueError, match="leaky_payload_bytes must be a positive integer"):
        run_memory_probe(leaky_payload_bytes=0)
    with pytest.raises(ValueError, match="leaky_max_growth_bytes must be a non-negative integer"):
        run_memory_probe(leaky_max_growth_bytes=-1)

    with pytest.raises(ValueError, match="items_per_cycle must be a positive integer"):
        SimulationCycleProbe(items_per_cycle=0)
    with pytest.raises(ValueError, match="steps_per_item must be a positive integer"):
        SimulationCycleProbe(steps_per_item=-2)
    with pytest.raises(ValueError, match="max_live_items must be a positive integer"):
        SimulationCycleProbe(max_live_items=0)
    with pytest.raises(ValueError, match="conveyor_speed_m_s must be a positive finite number"):
        SimulationCycleProbe(conveyor_speed_m_s=0.0)
    with pytest.raises(ValueError, match="time_step_s must be a positive finite number"):
        SimulationCycleProbe(time_step_s=float("nan"))
    with pytest.raises(ValueError, match="payload_bytes must be a positive integer"):
        LeakyCycleProbe(payload_bytes=0)


def test_profiler_preserves_tracemalloc_state_and_restores_on_exception() -> None:
    if tracemalloc.is_tracing():
        tracemalloc.stop()
    assert tracemalloc.is_tracing() is False
    config = MemoryProfileConfig(cycles=2, warmup_cycles=0)
    result = profile_memory_growth(lambda: None, config=config)
    assert result.verdict == MEMORY_VERDICT_PASS
    assert tracemalloc.is_tracing() is False

    tracemalloc.start()
    try:
        result = profile_memory_growth(lambda: None, config=config)
        assert result.verdict == MEMORY_VERDICT_PASS
        assert tracemalloc.is_tracing() is True
    finally:
        tracemalloc.stop()

    def boom() -> None:
        raise RuntimeError("cycle exploded")

    assert tracemalloc.is_tracing() is False
    with pytest.raises(RuntimeError, match="cycle exploded"):
        profile_memory_growth(boom, config=config)
    assert tracemalloc.is_tracing() is False

    tracemalloc.start()
    try:
        with pytest.raises(RuntimeError, match="cycle exploded"):
            profile_memory_growth(boom, config=config)
        assert tracemalloc.is_tracing() is True
    finally:
        tracemalloc.stop()


# --------------------------------------------------------------------------
# US3 - Deterministic JSON and Markdown evidence for Reza
# --------------------------------------------------------------------------


def test_result_json_is_deterministic_and_schema_v1() -> None:
    result = make_result()
    payload = result.to_dict()
    assert list(payload) == RESULT_KEYS
    assert payload["schema_version"] == D28_MEMORY_SCHEMA_VERSION == "1.0"
    assert payload["cycle_samples_bytes"] == [1100, 1200, 1300]
    serialized = result.to_json()
    assert json.loads(serialized) == payload
    assert serialized == result.to_json()
    assert serialized == json.dumps(payload, separators=(",", ":"), sort_keys=False)
    assert serialized.startswith('{"schema_version":"1.0","workload":"fixed_workload"')
    assert "\n" not in serialized


def test_write_memory_json_is_deterministic(tmp_path: Path) -> None:
    probe = make_probe()
    first = write_memory_json(probe, tmp_path / "nested" / "first.json")
    second = write_memory_json(probe, tmp_path / "nested" / "second.json")
    assert first.read_bytes() == second.read_bytes()
    text = first.read_text(encoding="utf-8")
    assert text.endswith("\n") and not text.endswith("\n\n")
    assert text.count("\n") == 1
    parsed = json.loads(text)
    assert list(parsed) == PROBE_KEYS
    assert list(parsed["clean"]) == RESULT_KEYS
    assert list(parsed["leaky_control"]) == RESULT_KEYS
    assert parsed["verdict_passed"] is True
    assert json.dumps(parsed, separators=(",", ":"), sort_keys=False) + "\n" == text

    single = write_memory_json(make_result(), tmp_path / "single.json")
    assert list(json.loads(single.read_text(encoding="utf-8"))) == RESULT_KEYS


def test_probe_result_json_is_deterministic() -> None:
    probe = make_probe()
    payload = probe.to_dict()
    assert list(payload) == PROBE_KEYS
    assert payload["schema_version"] == "1.0"
    assert payload["clean"]["verdict"] == MEMORY_VERDICT_PASS
    assert payload["leaky_control"]["verdict"] == MEMORY_VERDICT_FAIL
    assert payload["leaky_control"]["leak_detected"] is True
    assert payload["verdict_passed"] is True
    serialized = probe.to_json()
    assert json.loads(serialized) == payload
    assert serialized == probe.to_json()
    assert serialized == json.dumps(payload, separators=(",", ":"), sort_keys=False)
    assert "\n" not in serialized

    failed = make_probe(verdict_passed=False)
    assert failed.to_dict()["verdict_passed"] is False


def test_write_memory_report_is_deterministic_and_contains_verdicts(tmp_path: Path) -> None:
    probe = make_probe()
    json_target = tmp_path / "artifact.json"
    first = write_memory_report(
        probe, tmp_path / "a.md", json_path=json_target, pytest_pass_count=18, pytest_total=18
    )
    second = write_memory_report(
        probe, tmp_path / "b.md", json_path=json_target, pytest_pass_count=18, pytest_total=18
    )
    text = first.read_text(encoding="utf-8")
    assert text == second.read_text(encoding="utf-8")
    for heading in (
        "# D28 Sim Memory Profiling Report (Zero Memory Leaks)",
        "## 1. Executive Summary",
        "## 2. Methodology",
        "## 3. Probe Summary",
        "## 4. Verdicts",
        "## 5. Pytest Verification",
    ):
        assert heading in text
    assert "| Net growth (bytes) | 400 | 69000 |" in text
    assert "| Leak detected | NO | YES |" in text
    assert "| Verdict | PASS | FAIL |" in text
    assert "| Probe verdict (clean PASS + control detected) | PASS |" in text
    assert f"`{json_target}`" in text
    assert "**18 passed** out of **18 collected**" in text
    assert "tests/test_d28_memory_profile.py" in text
    assert "simulation/memory_profile.py" in text
    assert "tracemalloc" in text

    unspecified = write_memory_report(probe, tmp_path / "c.md").read_text(encoding="utf-8")
    assert "Exact count not supplied for this regeneration" in unspecified
    assert "not written for this regeneration" in unspecified

    failed_probe = make_probe(verdict_passed=False)
    failed_text = write_memory_report(failed_probe, tmp_path / "d.md").read_text(encoding="utf-8")
    assert "| Probe verdict (clean PASS + control detected) | FAIL |" in failed_text


def test_run_memory_probe_reports_clean_pass_and_leaky_control_detection() -> None:
    result = run_memory_probe(cycles=10, warmup_cycles=2, items_per_cycle=6, steps_per_item=3)
    assert isinstance(result, MemoryProbeResult)
    assert result.schema_version == D28_MEMORY_SCHEMA_VERSION == "1.0"
    assert result.cycles == 10
    assert result.warmup_cycles == 2
    assert result.items_per_cycle == 6
    assert result.steps_per_item == 3
    assert result.clean.workload == "simulation_cycle_probe"
    assert result.leaky_control.workload == "leaky_control"
    assert result.clean.verdict == MEMORY_VERDICT_PASS
    assert result.clean.leak_detected is False
    assert result.clean.net_growth_bytes <= DEFAULT_MAX_GROWTH_BYTES
    assert result.leaky_control.verdict == MEMORY_VERDICT_FAIL
    assert result.leaky_control.leak_detected is True
    assert result.leaky_control.net_growth_bytes > result.leaky_control.max_growth_bytes
    assert result.leaky_control.max_growth_bytes == LEAKY_CONTROL_MAX_GROWTH_BYTES == 16384
    assert result.verdict_passed is True

    payload = result.to_dict()
    assert list(payload) == PROBE_KEYS
    assert json.loads(result.to_json()) == payload

    undetected = run_memory_probe(
        cycles=2,
        warmup_cycles=0,
        items_per_cycle=2,
        steps_per_item=1,
        leaky_cycles=2,
        leaky_items_per_cycle=2,
        leaky_max_growth_bytes=10 * 1024 * 1024,
    )
    assert undetected.clean.verdict == MEMORY_VERDICT_PASS
    assert undetected.leaky_control.leak_detected is False
    assert undetected.leaky_control.verdict == MEMORY_VERDICT_PASS
    assert undetected.verdict_passed is False


def test_d28_memory_profile_report_exists_with_evidence() -> None:
    report_path = REPO_ROOT / MEMORY_REPORT_PATH
    assert report_path.exists(), f"missing D28 evidence report: {report_path}"
    text = report_path.read_text(encoding="utf-8")
    for heading in (
        "# D28 Sim Memory Profiling Report (Zero Memory Leaks)",
        "## 1. Executive Summary",
        "## 2. Methodology",
        "## 3. Probe Summary",
        "## 4. Verdicts",
        "## 5. Pytest Verification",
    ):
        assert heading in text

    result = run_memory_probe()
    assert result.verdict_passed is True
    assert f"| Cycles | {result.cycles} | {DEFAULT_LEAKY_CONTROL_CYCLES} |" in text
    assert f"| Warmup cycles | {result.warmup_cycles} | 1 |" in text
    assert (
        f"| Growth threshold (bytes) | {DEFAULT_MAX_GROWTH_BYTES} | "
        f"{LEAKY_CONTROL_MAX_GROWTH_BYTES} |" in text
    )
    assert "| Leak detected | NO | YES |" in text
    assert "| Verdict | PASS | FAIL |" in text
    assert "| Probe verdict (clean PASS + control detected) | PASS |" in text
    assert "tracemalloc" in text
    assert "simulation/memory_profile.py" in text
    assert "tests/test_d28_memory_profile.py" in text
    assert re.search(r"\*\*\d+ passed\*\* out of \*\*\d+ collected\*\*", text)


# --------------------------------------------------------------------------
# US4 - Lightweight, additive profiling with untouched existing contracts
# --------------------------------------------------------------------------


def test_memory_profile_module_uses_stdlib_only() -> None:
    source_path = REPO_ROOT / "simulation" / "memory_profile.py"
    source = source_path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert imported <= {
        "__future__",
        "array",
        "dataclasses",
        "gc",
        "json",
        "math",
        "pathlib",
        "tracemalloc",
        "typing",
    }
    assert "pybullet" not in imported
    assert "sqlite3" not in imported
    assert "numpy" not in imported
    assert "simulation" not in imported
    lowered = source.lower()
    assert "import pybullet" not in lowered
    assert "sqlite3" not in lowered


def test_invalid_writer_inputs_and_paths_raise(tmp_path: Path) -> None:
    probe = make_probe()
    result = make_result()
    with pytest.raises(ValueError, match="result must be a MemoryProfileResult or MemoryProbeResult"):
        write_memory_json("not-a-result", tmp_path / "x.json")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="result must be a MemoryProbeResult"):
        write_memory_report(result, tmp_path / "x.md")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="json_path must be a path or None"):
        write_memory_report(probe, tmp_path / "x.md", json_path=42)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="pytest_pass_count must be a non-negative integer or None"):
        write_memory_report(probe, tmp_path / "x.md", pytest_pass_count=-1)
    with pytest.raises(ValueError, match="pytest_pass_count must be a non-negative integer or None"):
        write_memory_report(probe, tmp_path / "x.md", pytest_pass_count=True)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="pytest_total must be a non-negative integer or None"):
        write_memory_report(probe, tmp_path / "x.md", pytest_total=-2)
    with pytest.raises(ValueError, match="pytest_total must be a non-negative integer or None"):
        write_memory_report(probe, tmp_path / "x.md", pytest_total=1.5)  # type: ignore[arg-type]

    directory = tmp_path / "a_directory"
    directory.mkdir()
    with pytest.raises(OSError):
        write_memory_json(probe, directory)
    with pytest.raises(OSError):
        write_memory_report(probe, directory)

    blocked = tmp_path / "blocked"
    blocked.write_text("not a directory", encoding="utf-8")
    with pytest.raises(OSError):
        write_memory_json(probe, blocked / "nested" / "artifact.json")
    with pytest.raises(OSError):
        write_memory_report(probe, blocked / "nested" / "report.md")
