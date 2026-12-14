# Gate 3 Report - Week 3 (Reza workstream)

## Latest gate result

Raw output of `powershell -NoProfile -ExecutionPolicy Bypass -File .\tools\gates\week03_gate.ps1`,
verbatim:

```text
BRANCH_EXIT=0
tests/weekly/test_week01_gate1.py: 16
tests/weekly/test_week02_gate2.py: 9
tests/weekly/test_week03_gate3.py: 10

FULL_COLLECT_EXIT=0
tests/weekly/test_week01_gate1.py: 16
tests/weekly/test_week02_gate2.py: 9

WEEK2_COLLECT_COUNT=25
WEEK2_COLLECT_EXIT=0
tests/weekly/test_week03_gate3.py: 10

WEEK3_COLLECT_COUNT=10
WEEK3_COLLECT_EXIT=0
...................................                                      [100%]
PYTEST_EXIT=0
.........................                                                [100%]
WEEK2_PYTEST_EXIT=0
All checks passed!
RUFF_EXIT=0
BANDIT_EXIT=0
HARNESS_EXIT=0
ABBAS_BLOCKED_CRITERIA=4
REZA_FAILED_CHECKS=0
GATE_EXIT=0
GATE 3: REZA-SIDE GREEN, ABBAS-BLOCKED CRITERIA=4 (not full integrated Gate 3)
GATE_EXIT=0
```

Interpretation:

- `BRANCH_EXIT=0` - on branch `Reza`.
- `FULL_COLLECT_EXIT=0` - 35 nodes collected (16 Week 1 + 9 Week 2 + 10 Week 3).
- `WEEK2_COLLECT_COUNT=25`, `WEEK2_COLLECT_EXIT=0` - the Week 2 gate expression is
  unchanged at exactly 25 nodes.
- `WEEK3_COLLECT_COUNT=10`, `WEEK3_COLLECT_EXIT=0` - Week 3 collection is non-empty.
- `PYTEST_EXIT=0` - `-m "gate or week2 or week3"` = 35 passed.
- `WEEK2_PYTEST_EXIT=0` - `-m "gate or week2"` = 25 passed.
- `RUFF_EXIT=0`, `BANDIT_EXIT=0`.
- `HARNESS_EXIT=0` - harness ran and honestly reported BLOCKED statuses.
- `ABBAS_BLOCKED_CRITERIA=4`, `REZA_FAILED_CHECKS=0`, `GATE_EXIT=0`.

Verdict: **REZA-SIDE GREEN. This is not full integrated Gate 3 acceptance**; four
Abbas-owned criteria are BLOCKED for missing inputs.

## Acceptance traceability

| Task | Criterion | Pytest node id | Status |
|---|---|---|---|
| D11 | Split manifest with missing Abbas input is reported BLOCKED, not PASS | test_D11_split_manifest_missing_inputs_blocked | PASS (asserts BLOCKED) |
| D11 | SHA-256 cross-split duplicate detection works on fixtures; no certificate issued | test_D11_split_manifest_sha256_fixture_behavior | PASS (asserts FIXTURE_BASED) |
| D12 | Harness public contract is honest and JSON-serialisable | test_D12_week3_harness_public_contract | PASS |
| D13 | Missing model artifact blocks the latency report | test_D13_cpu_inference_missing_model_blocked | PASS (asserts BLOCKED) |
| D13 | Callable measurement is labelled FIXTURE_BASED, never real latency | test_D13_cpu_inference_fixture_callable_behavior | PASS (asserts FIXTURE_BASED) |
| D14 | Missing evaluation logs block the real render | test_D14_confusion_matrix_missing_evaluation_logs_blocked | PASS (asserts BLOCKED) |
| D14 | Fixture renderer produces a correct, labelled matrix | test_D14_confusion_matrix_fixture_render_behavior | PASS (asserts FIXTURE_BASED) |
| K.4 | No real detections blocks accumulation and creates no directory | test_K4_active_learning_no_real_detections_blocked | PASS (asserts BLOCKED) |
| K.4 | Fixture staging writes only under tmp_path and stages uncertain only | test_K4_active_learning_fixture_staging_tmp_path | PASS (asserts FIXTURE_BASED) |
| D15 | Week 2 isolation preserved; `-m "gate or week2"` collects 25 | test_D15_week2_regression_remains_isolated | PASS |
| D11 | Real dual-hash zero-leakage certificate | verify_split_manifest() | BLOCKED / NO_DATA |
| D13 | Real CPU inference latency profile | profile_inference() | BLOCKED / NO_DATA |
| D14 | Real confusion matrix rendered in the dashboard UI | render_confusion_matrix() | BLOCKED / NO_DATA |
| K.4 | Real active-learning candidate accumulation | stage_uncertain_detections() | BLOCKED / NO_DATA |
| Gate 3 | PyBullet loads UR5 URDF and conveyor | Abbas component on origin/Abbas | BLOCKED (unchanged) |

The 10 Week 3 nodes verify Reza-side harness behaviour. They do not and cannot
assert the real D11/D13/D14/K.4 acceptance values, because the data does not exist
in this workspace. No test claims a real certificate, latency, matrix, or candidate
count.

## Missing Abbas-owned inputs

D11:

- `data/splits/manifest.json` (absent)
- dataset image files referenced by that manifest (absent)

D13:

- `models/perception.onnx` or another exported inference artifact (absent)
- an installed CPU runtime for that artifact (also absent; `onnxruntime`/`torch`
  are not in `pip list`). This is a P0 prerequisite, not auto-installed.

D14:

- evaluation logs, e.g. `runs/eval/latest.jsonl` (absent)
- `dashboard/src/data.yaml` (absent)
- `dashboard/images` (absent)
- `frontend/package.json` (absent) - so the real UI runtime criterion is BLOCKED
  and no frontend was initialised.

K.4:

- real detector output with confidence scores (absent)

Consequently `verify_split_manifest`, `profile_inference`, `render_confusion_matrix`
and `stage_uncertain_detections` all return `BLOCKED` with `owner="Abbas"` on the
real workspace, and `run_all()` reports `status="BLOCKED"`, `blocked_count=4`,
`failed_tasks=[]`.

## Measurement boundaries (Appendix I.5)

- Command roundtrip is measured from the FastAPI JSON command over IPC/socket to the
  execution acknowledgment from the mock simulator daemon. That is Week 2 scope.
- D13 inference profiling, when a model exists, is a single forward pass of the
  provided callable or artifact. It is **NOT** command roundtrip latency.
- It is **NOT** end-to-end pipeline latency (D25).
- It is **NOT** IK solve time (D16, Abbas).
- The mock simulator `latency_ms` remains a stub constant (0 ms), not a measurement.
- No inference latency number is reported in this gate: `real_latency=False` on every
  D13 result.

## D11 certificate honesty

- SHA-256 alone is not sufficient for the D11 certificate. The harness records
  `sha256_only_sufficient=False` on every result.
- Perceptual hashing (`imagehash` + Pillow) is optional and dependency-guarded. Both
  are absent from this environment, so perceptual verification reports BLOCKED, never
  PASS.
- `certificate_issued` is `False` on every path that is not a real, fully-verified
  dual-hash run. No zero-leakage certificate is claimed.

## D14 UI honesty

No frontend was initialised: `frontend/package.json` is absent and a frontend is not
required to satisfy a Reza-side Week 3 criterion in this workspace. The fixture
renderer is clearly labelled `FIXTURE_BASED` and `real_evaluation=False`. No real
confusion matrix is claimed as rendered.

## K.4 honesty

- With no detections, the harness returns `BLOCKED`, `dir_created=False`,
  `staged_count=0`, and does not create `data/active_learning`.
- When a caller passes detections without an `output_dir`, the harness refuses and
  blocks rather than creating the persistent directory.
- Fixture staging writes only under a caller-provided `tmp_path` and is labelled
  `FIXTURE_BASED`, `real_accumulation=False`.
- No persistent `data/active_learning` directory exists after the gate.

## 32-rule compliance summary

Honest, rule by rule. DEVIATION where applicable.

- Rule 15/17 (scope): Week 3 work stayed inside D11-D15 and K.4 staging only. No IK,
  workspace envelope, spline planner, interception, mAP gate, PyBullet, URDF,
  homography, RGB-D/PCA, YOLO training, Arduino, RFTwin, second arm, JWT, `.env`,
  auth or CORS work was performed. No file was merged from `origin/Abbas`.
- Rule 24 (no invented results): every number in this report comes from the gate run
  above. No latency, leakage, confusion, or candidate figure was fabricated. The
  earlier `reports/week2` "25 vs 34" staleness was already corrected before Week 3.
- Rule 25/26/27 (gate integrity): the gate enforces `WEEK2_COLLECT_COUNT == 25` and
  `WEEK3_COLLECT_COUNT > 0`, so Week 3 cannot silently widen the Week 2 gate.
- Week 3 test markers: `@pytest.mark.week3` only. No Week 3 test carries `gate` or
  `week2`; verified by the gate's Week 2 count staying at 25.

Confirmations:

- No push. Push remote is `DISABLED_NO_PUSH`.
- No commit. `git log origin/Reza..HEAD --oneline` is empty (0 ahead).
- No system files touched; no global OpenCode config modified.
- Nothing outside `PROJECT_ROOT` was created or modified by this run.
- No temp files were written anywhere. The gate captures output in memory; no
  `D:\prerequisite\temp\opencode` writes.
- No automatic dependency installation was performed.

## Deviations recorded

1. `pyproject.toml` was modified: the `week3` marker was re-registered

   ```text
   "week3: Mark test as part of Week 3 acceptance",
   ```

   This is required for `@pytest.mark.week3` to be a declared marker. It is the one
   file that leaves the Week 2 "only gate/week2/perf" snapshot; `gate`, `week2` and
   `perf` are unchanged and the Week 2 collection was re-verified at exactly 25 in
   this gate run.
2. During development the first Week 3 test run exposed a real branch-ordering bug:
   a fixture dry run with `check_perceptual=False` returned BLOCKED instead of
   FIXTURE_BASED. The harness ordering was fixed (status `DISABLED` for the disabled
   case, plus an explicit non-fixture BLOCKED guard so SHA-256-only can never certify)
   and all 10 tests then passed. This is recorded rather than hidden.

## Files added / changed / deleted

Added (Reza-side Week 3 deliverables):

- `tools/week3_harnesses.py`
- `tests/weekly/test_week03_gate3.py`
- `tools/gates/week03_gate.ps1`
- `reports/week3/gate3_report.md`

Modified:

- `pyproject.toml` - re-registered the `week3` pytest marker. No other change; no
  dependency change.

Deleted:

- Nothing was deleted in this run.

Not modified: `backend/*`, `tools/simulator/mock_simulator.py`,
`tools/audit/leakage_check.py`, `contracts/`, `reports/week1/`,
`reports/week2/gate2_report.md`, `tests/weekly/test_week01_gate1.py`,
`tests/weekly/test_week02_gate2.py`, `tools/gates/week02_gate.ps1`.

## Environment record

- Python 3.12.7 from `D:\prerequisite\uv\python\cpython-3.12.7-windows-x86_64-none`.
- Isolated `.venv` inside `PROJECT_ROOT`
  (`D:\Machine learning\TraceSort\Main project\.venv\Scripts\python.exe`).
- `PYTHONPATH` cleared per session.
- No dependencies installed in this run.
- `pip list --local`:

```text
Package                   Version
------------------------- ----------
annotated-doc             0.0.7
annotated-types           0.8.0
anyio                     4.16.0
attrs                     26.1.0
bandit                    1.9.4
certifi                   2026.11.20
colorama                  0.4.6
fastapi                   0.166.0
h11                       0.16.0
httpcore                  1.0.9
httpx                     0.29.0
idna                      3.21
iniconfig                 2.3.1
jsonschema                4.26.0
jsonschema-specifications 2025.9.1
markdown-it-py            4.3.0
mdurl                     0.1.2
opentelemetry-api         1.46.1
packaging                 26.4
pip                       26.3
pluggy                    1.7.0
pydantic                  2.14.4
pydantic_core             2.50.5
Pygments                  2.21.0
pytest                    9.2.0
PyYAML                    6.0.4
referencing               0.37.0
rich                      15.0.0
rpds-py                   2026.9.1
ruff                      0.17.6
starlette                 1.10.0
stevedore                 5.10.0
typing_extensions         4.16.0
typing-inspection         0.4.5
```

## Blockers requiring Abbas

- `data/splits/manifest.json` plus the dataset images, for D11 dual-hash verification.
- `models/perception.onnx` (or another exported artifact) and an installed CPU
  runtime, for D13 real latency profiling.
- Evaluation logs and `dashboard/src/data.yaml` (and a FAR-approved frontend if the
  real UI runtime is required), for D14.
- Real detector output with confidence scores, for K.4 candidate accumulation.
- PyBullet source tarball on this mirror.
- URDF and conveyor assets on `origin/Abbas` only (unchanged Gate 2 blocker).
