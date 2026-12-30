# Feature Specification: Task D28 - Sim Memory Profiling (Zero Memory Leaks)

**Feature Branch**: `021-d28-sim-memory-profiling`

**Created**: 2026-12-19

**Status**: Specification phase — D28 is a Track A day (Full Spec-Kit Lifecycle) per the roadmap section 0.1 (`D28` is listed among the full-lifecycle days). No D28 code exists yet: this Spec-Kit set (`spec.md`, `plan.md`, `research.md`, `data-model.md`, `quickstart.md`, `contracts/`, `checklists/`, `tasks.md`) is produced first and the implementation follows the task list.

**Verification**: Pending — not yet implemented. Planned verification: `pytest tests/test_d28_memory_profile.py -q` (D28 test module, new) plus the full `pytest -q` regression. Measured baseline at specification time: `317` tests collected (`300` D01-D26 + `17` D27); D27 added its 17 passing tests on top of the pre-existing `298 passed, 2 failed` baseline, the two failures pre-existing and unrelated to D28 (`tests/test_d25_gate5_pipeline.py::test_d25_reports_exist_with_gate5_evidence` expects the pre-addendum `week_05_summary.md` heading numbering, and `tests/test_d18_moving_frame.py::test_d18_prediction_and_window_latency_budgets` is a load-sensitive `0.5 ms` window budget that passes when run alone on an idle host). Evidence artifact: `simulation/reports/d28_memory_profile_report.md` (new).

**Input**: User description: "Task D28 - Sim memory profiling: zero memory leaks. Add a lightweight simulation memory profiling module using standard-library `tracemalloc` (and `gc` where appropriate) to measure peak/net memory growth across repeated simulation step/spawn/cleanup cycles and detect unbounded leaks against a configurable threshold. Add tests verifying clean repeated simulation cycles stay within the bounded memory-growth threshold (zero unbounded leak), intentional leak detection triggers a failure/verdict properly, and deterministic JSON/report output generation. Generate `simulation/reports/d28_memory_profile_report.md` summarizing profiling methodology, measured values and PASS/FAIL verdict for sharing with Reza. Round-trip the roadmap line `D28 Sim memory profiling — zero memory leaks [Share -> Reza]` (Week 6: Security Hardening & Burst Testing, Gate 6: '100-item burst without memory leaks'). Do not modify `simulation/train_obb.py`, `d13_yolo11_obb_colab.ipynb`, `simulation/paths.py`, `simulation/robot_daemon.py`, or any completed D26/D27 file (`simulation/sim_pause.py`, `tests/test_d26_security.py`, `tests/test_d27_pause.py`, `simulation/reports/d26_security_binding.md`, `simulation/reports/d27_safe_pause_report.md`). Do not implement D29 (100-item ingestion burst) or D30 (Gate 6 review)."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Prove repeated clean simulation cycles stay bounded (Priority: P1)

The simulator must be profiled across repeated simulation cycles - each cycle spawning waste items, stepping them along the conveyor and cleaning up completed items - so that net traced memory growth over a measurably long window stays at or below a configurable threshold. The built-in clean workload keeps only a bounded number of live items between cycles (no retained per-item history), so the profiled net growth is effectively zero and the verdict is `PASS` with `leak_detected = False`. Peak growth is measured as well so a transient, fully released per-cycle allocation spike is visible without being mistaken for a leak.

**Why this priority**: This is the roadmap's literal D28 deliverable ("Sim memory profiling — zero memory leaks") and the Gate 6 criterion "100-item burst without memory leaks". Without a measured bounded-growth result, "no leaks" is an assertion rather than evidence.

**Independent Test**: Profile a clean in-process spawn/step/cleanup workload for 30 measured cycles after 3 warmup cycles with `gc.collect()` before the baseline and after the window; assert `net_growth_bytes <= max_growth_bytes`, `leak_detected is False` and `verdict == "PASS"`, and that the reported arithmetic is internally consistent (`net_growth_bytes == final_bytes - baseline_bytes`, `peak_growth_bytes >= 0`, `growth_per_cycle_bytes == round(net_growth_bytes / cycles, 3)`).

**Acceptance Scenarios**:

1. **Given** a clean repeated step/spawn/cleanup workload, **When** the profiler runs its configured warmup and `cycles` measured cycles, **Then** the verdict is `PASS`, `leak_detected` is `False` and the net growth does not exceed the configured `max_growth_bytes`.
2. **Given** repeated clean cycles, **When** the workload is inspected after the run, **Then** live item state stays bounded (spawned, completed and dropped counters are consistent and no per-cycle history list grows without bound).
3. **Given** a per-cycle temporary allocation that is released at the end of each cycle, **When** the profiler reports the window, **Then** peak growth reflects the transient allocation while net growth remains bounded and the verdict stays `PASS`.
4. **Given** a net growth above the configured threshold, **When** the profiler evaluates the window, **Then** `leak_detected` is `True` and the verdict is `FAIL`.

---

### User Story 2 - Detect an intentional unbounded leak reliably (Priority: P2)

The profiler must not be a rubber stamp: an unbounded leak must flip the verdict to `FAIL`. An intentional-leak workload that retains every spawned item record for the whole run must produce a net growth above the configured threshold, set `leak_detected = True` and a `FAIL` verdict, and the built-in probe must run that leaky workload as a negative control that it must detect for the probe verdict to pass. Configuration errors (bad cycle counts, negative thresholds, a non-callable workload) must fail loudly with `ValueError`, and profiling must not break a caller that already has memory tracing enabled or leave tracing running after it started it.

**Why this priority**: A threshold check that silently passes a real leak would make the D28 evidence meaningless for Gate 6; the negative control proves the detector actually detects unbounded growth.

**Independent Test**: Profile a leaky workload that appends to a retained list every cycle against a small threshold; assert `net_growth_bytes > max_growth_bytes`, `leak_detected is True` and `verdict == "FAIL"`; assert the probe's leaky control is detected and that the probe's `verdict_passed` is `True` only when the clean run passes and the control fails.

**Acceptance Scenarios**:

1. **Given** a workload that retains every spawned item across cycles, **When** profiled above the configured threshold, **Then** `leak_detected` is `True`, the verdict is `FAIL`, and the probe's negative control is reported as detected.
2. **Given** a leak whose measured net growth is below a large configured threshold, **When** the profiler evaluates the window, **Then** the verdict is `PASS` (the threshold is configurable and respected).
3. **Given** invalid configuration (`cycles <= 0`, negative `warmup_cycles` or `max_growth_bytes`, non-bool `gc_collect`, non-callable `cycle`), **When** a configuration or profile call is made, **Then** a `ValueError` naming the offending field is raised.
4. **Given** memory tracing was already active before profiling, **When** profiling finishes, **Then** tracing is still active; **Given** tracing was inactive, **When** profiling finishes (even on an exception from the workload), **Then** tracing is stopped again.

---

### User Story 3 - Deterministic JSON and Markdown evidence for Reza (Priority: P3)

Every profile result must serialise deterministically: fixed key order, `schema_version == "1.0"`, compact JSON, JSON-serialisable and byte-identical for identical results. The probe result combines the clean measurement and the intentional-leak control. A Markdown report (`simulation/reports/d28_memory_profile_report.md`) rendered from the probe result must state the methodology, the measured values (cycles, thresholds, baseline/final/net/peak growth, bytes per cycle), the clean and control verdicts and the pytest counts, so Reza can review D28 at the D30 Gate 6 sign-off. The JSON artifact default path is `runs/memory/d28_memory_profile.json` (git-ignored).

**Why this priority**: D28 is `[Share -> Reza]` and the Week 6 chain (`018`-`021`) records each day's evidence as a deterministic artifact; Gate 6 needs a written PASS/FAIL record, not a verbal claim.

**Independent Test**: Serialise the same probe result twice and write JSON and Markdown twice; assert byte-identical output, the documented JSON key order and schema, and that the Markdown report contains the methodology, measured values, PASS/FAIL verdict and pytest counts.

**Acceptance Scenarios**:

1. **Given** a probe result, **When** `to_json()` / the JSON writer is called twice for the same result, **Then** both outputs are byte-identical, parseable JSON with the documented key order and `schema_version == "1.0"`.
2. **Given** a probe result and pytest counts, **When** the Markdown report is written, **Then** the report contains the methodology, the clean and control measurements, the PASS/FAIL verdicts and the pytest pass/total counts.
3. **Given** the repository, **When** `simulation/reports/d28_memory_profile_report.md` is inspected, **Then** it exists with the recorded probe values, a `PASS` verdict and the D28 pytest counts.

---

### User Story 4 - Lightweight, additive profiling with untouched existing contracts (Priority: P4)

The profiler must be a new, additive, standard-library-only module (`simulation/memory_profile.py`) that imports no PyBullet, opens no database, adds no third-party dependency and modifies no D01-D27 file. Profiling a simulation cycle must only observe it: the workload is supplied by the caller (or by the built-in bounded probe), the profiler exposes measured results without mutating the workload object beyond invoking its cycle callable, and the protected D13/D15/D26/D27 files stay byte-identical.

**Why this priority**: Week 6 is a security-hardening week; a profiling tool that adds a dependency, touches the audited daemon/pause modules or perturbs the simulation would create re-review work for Reza at Gate 6.

**Independent Test**: Assert the module imports and runs with only the standard library, that the protected paths are unchanged, and that all D01-D27 tests keep their baseline while the new D28 test module passes.

**Acceptance Scenarios**:

1. **Given** the D28 module, **When** it is imported in a clean interpreter, **Then** no PyBullet, database or third-party module is imported and no file is written unless a JSON/report writer is called.
2. **Given** the D28 change set, **When** the protected files (`simulation/train_obb.py`, `d13_yolo11_obb_colab.ipynb`, `simulation/paths.py`, `simulation/robot_daemon.py`, `simulation/sim_pause.py`, `tests/test_d26_security.py`, `tests/test_d27_pause.py`, `simulation/reports/d26_security_binding.md`, `simulation/reports/d27_safe_pause_report.md`) are checked, **Then** they are byte-identical.
3. **Given** the D28 test module, **When** it runs, **Then** every D28 case passes and the full suite adds no new failure to the measured baseline.

---

### Edge Cases

- `cycles` zero, negative, non-integer or a `bool`: `ValueError("cycles must be a positive integer")`.
- `warmup_cycles` negative, non-integer or a `bool`: `ValueError("warmup_cycles must be a non-negative integer")`.
- `max_growth_bytes` negative or a `bool`: `ValueError("max_growth_bytes must be a non-negative integer")`; `0` is valid (any positive net growth is then a leak).
- `gc_collect` not a `bool`: `ValueError("gc_collect must be a bool")`.
- `cycle` not callable: `ValueError("cycle must be callable")`; blank `workload` label: `ValueError("workload must be a non-blank string")`.
- Negative net growth (memory released during the window): `leak_detected` is `False`, verdict `PASS`, `growth_per_cycle_bytes` is negative and reported as such.
- Peak growth positive while net growth is bounded (temporary per-cycle allocations released before the final reading): verdict stays `PASS`; peak is reported separately and never decides the leak verdict.
- Memory tracing already active before profiling: baseline uses the active session, peak is reset at baseline, and the profiler leaves tracing on; when it started tracing itself it always stops it (including when the workload raises).
- `cycle` raising an exception: the exception propagates unchanged and profiler state/tracing is restored.
- JSON path cannot be created or is a directory: `OSError`, never silently skipped; report/JSON writers resolve relative paths against the repository root.
- Report/JSON writer given an object that is not a D28 result: `ValueError`.
- Probe arguments (`items_per_cycle`, `steps_per_item`, `leaky_cycles`) zero, negative or `bool`: `ValueError` naming the field.
- Windows GC/allocator noise: `gc.collect()` runs before the baseline and after the measured window and warmup cycles prime one-time caches, so the clean residual net growth stays far below the threshold.
- `tracemalloc` is process-global: sequential probe measurements are isolated by starting/stopping a fresh tracing session around each measurement when the caller was not already tracing.

---

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The implementation MUST provide `simulation/memory_profile.py` with the public API documented in `contracts/memory_profile_api.md`: constants (`D28_MEMORY_SCHEMA_VERSION`, `DEFAULT_MAX_GROWTH_BYTES`, `DEFAULT_PROFILE_CYCLES`, `DEFAULT_WARMUP_CYCLES`, `DEFAULT_PROBE_ITEMS_PER_CYCLE`, `DEFAULT_PROBE_STEPS_PER_ITEM`, `LEAKY_CONTROL_MAX_GROWTH_BYTES`, `MEMORY_JSON_PATH`, `MEMORY_REPORT_PATH`, `MEMORY_VERDICT_PASS`, `MEMORY_VERDICT_FAIL`), `MemoryProfileConfig`, `MemoryProfileResult` (`to_dict()`, `to_json()`), `MemoryProbeResult` (`to_dict()`, `to_json()`), `SimulationMemoryProfiler` (`config`, `profile(cycle, *, workload=...)`), `SimulationCycleProbe`, `LeakyCycleProbe`, `profile_memory_growth(...)`, `run_memory_probe(...)`, `write_memory_json(...)` and `write_memory_report(...)`.
- **FR-002**: The profiler MUST use only the standard library - `tracemalloc` for allocation tracing and `gc.collect()` where configured - and MUST import no PyBullet, no database driver and no third-party package.
- **FR-003**: `SimulationMemoryProfiler.profile(cycle)` MUST run `warmup_cycles` unmeasured cycles, collect garbage, take the baseline traced memory, reset the tracemalloc peak, run `cycles` measured cycles while sampling current traced memory after every cycle, collect garbage again and report the final traced memory and the window peak.
- **FR-004**: Every `MemoryProfileResult` MUST report `baseline_bytes`, `final_bytes`, `net_growth_bytes = final_bytes - baseline_bytes`, `peak_growth_bytes = peak - baseline`, `growth_per_cycle_bytes = round(net_growth_bytes / cycles, 3)`, `max_single_cycle_growth_bytes` and the per-cycle sampled bytes (`cycle_samples_bytes`), all derived from the measurement window.
- **FR-005**: `leak_detected` MUST be `True` exactly when `net_growth_bytes > max_growth_bytes`; the verdict MUST be `"PASS"` when no leak is detected and `"FAIL"` otherwise; a negative net growth is never a leak.
- **FR-006**: `SimulationCycleProbe` MUST model repeated simulation step/spawn/cleanup cycles deterministically: each cycle spawns `items_per_cycle` conveyor items, advances every live item by `steps_per_item` fixed time steps, completes items that reach the end of their window and releases them, caps live items at `max_live_items` (counting dropped items), and keeps only counting state between cycles (no unbounded retained history).
- **FR-007**: `LeakyCycleProbe` MUST be the intentional-leak negative control: each cycle spawns item records carrying a fixed payload and retains every record for the duration of the run, so measured net growth grows without bound.
- **FR-008**: `run_memory_probe(...)` MUST profile the clean `SimulationCycleProbe` and the leaky control with separate tracing sessions, return a `MemoryProbeResult` carrying both `MemoryProfileResult`s, and set `verdict_passed` only when the clean run passes (`leak_detected is False`, verdict `PASS`) AND the leaky control is detected (`leak_detected is True`, verdict `FAIL`).
- **FR-009**: `MemoryProfileConfig` MUST validate `cycles` (positive int, bool rejected), `warmup_cycles` (non-negative int), `max_growth_bytes` (non-negative int) and `gc_collect` (bool), raising `ValueError` with the field name in the message.
- **FR-010**: The profiler MUST validate `cycle` (callable, `ValueError("cycle must be callable")`) and `workload` (non-blank string), and MUST preserve the caller's `tracemalloc` state: start and stop tracing only when it was not already active, and restore it when the workload raises.
- **FR-011**: `MemoryProfileResult.to_json()` and `MemoryProbeResult.to_json()` MUST produce compact UTF-8 JSON with a fixed documented key order, `schema_version == "1.0"`, `allow_nan=False`, and identical bytes for identical results; `to_dict()` MUST return the dict with that same key order.
- **FR-012**: `write_memory_json(result, path=MEMORY_JSON_PATH)` MUST accept a `MemoryProfileResult` or a `MemoryProbeResult`, create parent directories, write `to_json()` plus a trailing newline, raise `OSError` when the destination cannot be created or is a directory, and produce byte-identical files for repeated writes of the same result.
- **FR-013**: `write_memory_report(result, path=MEMORY_REPORT_PATH, *, json_path=None, pytest_pass_count=None, pytest_total=None)` MUST render the D28 Markdown evidence report deterministically from a `MemoryProbeResult` (methodology, probe summary table for clean and control, verdicts table, JSON artifact row, pytest verification line), create parent directories, return the written path, and raise `ValueError` for a non-`MemoryProbeResult` or invalid counts/path.
- **FR-014**: The implementation MUST provide `simulation/reports/d28_memory_profile_report.md` generated from a real `run_memory_probe(...)` result with the measured values and a `PASS` verdict.
- **FR-015**: `tests/test_d28_memory_profile.py` MUST verify: clean repeated simulation cycles stay within the bounded growth threshold with zero unbounded leak; an intentional leak triggers `leak_detected`/`FAIL` properly (and is detected as the probe negative control); deterministic JSON and Markdown report generation; configuration/tracing edge cases; and the checked-in D28 report contents.
- **FR-016**: D28 MUST NOT modify `simulation/train_obb.py`, `d13_yolo11_obb_colab.ipynb`, `simulation/paths.py`, `simulation/robot_daemon.py`, `simulation/sim_pause.py`, `tests/test_d26_security.py`, `tests/test_d27_pause.py`, `simulation/reports/d26_security_binding.md` or `simulation/reports/d27_safe_pause_report.md`, MUST NOT add a new dependency, a second picking arm, a SQLite database, or any D29/D30 scope, and MUST NOT run `git commit`/`git push`.

### Key Entities *(include if feature involves data)*

- **MemoryProfileConfig**: validated profiler settings - `cycles`, `warmup_cycles`, `max_growth_bytes`, `gc_collect`.
- **MemoryProfileResult**: one measurement window - schema version, workload label, cycle/warmup counts, threshold, baseline/final/net/peak growth bytes, growth per cycle, max single-cycle growth, per-cycle samples, `leak_detected` and verdict.
- **MemoryProbeResult**: the deterministic D28 probe summary - schema version, clean result, leaky-control result, cycle/warmup/item/step parameters and `verdict_passed`.
- **SimulationMemoryProfiler**: the tracemalloc lifecycle wrapper that executes a cycle callable and produces a `MemoryProfileResult`.
- **SimulationCycleProbe**: the bounded deterministic spawn/step/cleanup workload used for the clean measurement.
- **LeakyCycleProbe**: the intentional-leak workload used as the probe negative control.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A 30-cycle clean simulation workload (3 warmup cycles) reports `leak_detected is False`, verdict `PASS`, and `net_growth_bytes <= max_growth_bytes` (default threshold `65536` bytes); the reported net growth is far below the threshold.
- **SC-002**: The result arithmetic is exact: `net_growth_bytes == final_bytes - baseline_bytes`, `peak_growth_bytes >= 0`, `growth_per_cycle_bytes == round(net_growth_bytes / cycles, 3)`, and `len(cycle_samples_bytes) == cycles`.
- **SC-003**: An intentional-leak workload measured against a small threshold reports `leak_detected is True`, verdict `FAIL`, and `net_growth_bytes > max_growth_bytes`; the probe's leaky control is detected and `MemoryProbeResult.verdict_passed` is `True` only when the clean run passes and the control is flagged.
- **SC-004**: A temporary per-cycle allocation that is released before the final reading produces a positive `peak_growth_bytes` while the net-growth verdict remains `PASS`.
- **SC-005**: All configuration and input validation failures raise `ValueError` with the documented message; a workload exception propagates and leaves `tracemalloc` state as it found it.
- **SC-006**: `to_json()` and the JSON writer produce byte-identical, compact, fixed-key-order JSON (schema `1.0`) for identical results, and the Markdown writer produces byte-identical reports for identical inputs.
- **SC-007**: `simulation/reports/d28_memory_profile_report.md` exists with the methodology, measured clean/control values, `PASS` verdict and the D28 pytest counts.
- **SC-008**: `pytest tests/test_d28_memory_profile.py -q` passes, the full `pytest -q` suite adds no new failure (baseline `317` collected tests before D28), and the protected files stay byte-identical.

## Assumptions

- Memory profiling uses Python's standard-library `tracemalloc`, which measures traced Python allocations (not PyBullet C++ arena memory); D28's "zero memory leaks" claim is scoped to Python-side simulation state (items, buffers, per-cycle objects) and is documented as such in the report. PyBullet-level memory is out of scope for this lightweight profiler.
- The clean probe models the simulation's step/spawn/cleanup pattern in-process (no PyBullet world, no GUI, no sleeps) so the measurement is fast and deterministic on the local Windows laptop; the profiler accepts any caller-supplied cycle callable for use with the real workcell later.
- `max_growth_bytes = 65536` (64 KiB) is a documented initial bounded-growth default, chosen as a small residual allowance above the ~0-byte steady-state clean growth; it is configurable and is not presented as an empirically tuned value.
- The leaky control uses a separate, smaller control threshold (`16384` bytes) so the intentional leak is detected quickly without a heavy workload; the report labels it as the negative control, not as a simulation measurement.
- `gc.collect()` before the baseline and after the measured window (plus warmup cycles) is sufficient to remove cyclic garbage and prime one-time caches on CPython 3.10 on Windows; per-cycle GC during the window is not required for net-growth leak detection.
- All work runs on the local Windows laptop, CPU only, offline, zero budget, with the existing standard library and `pytest`; no new dependency is added.
- D29 (100-item ingestion burst) and D30 (Weekly Gate 6 review / Week 6 summary) remain out of scope.

