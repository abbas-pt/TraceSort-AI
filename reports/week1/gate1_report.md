# Gate 1 Report - Week 1 (Reza workstream)

## Gate script result
```
Report written to D:\Machine learning\TraceSort\Main project\reports\week1\D01_leakage_report.json
{
  "timestamp_utc": "2026-12-10T16:08:14.620737Z",
  "tool": "leakage_check",
  "version": "1.0",
  "status": "NO_DATA",
  "files_hashed": 0,
  "duplicates_found": 0,
  "duplicate_groups": [],
  "missing_inputs": [
    "data.yaml not found at dashboard\\src\\data.yaml",
    "images/train not found at dashboard\\images\\train",
    "images/val not found at dashboard\\images\\val",
    "images/test not found at dashboard\\images\\test"
  ],
  "errors": [
    "Dataset absent \u2014 cannot perform leakage check. D01 marked BLOCKED; D11 (perceptual hashing) required for zero-leakage certificate."
  ]
}
................                                                         [100%]
All checks passed!
GATE 1: GREEN
```

## Acceptance traceability
| Task | Criterion | Pytest node id | Status |
|---|---|---|---|
| D01 | Leakage report generated, dataset absent | (no automated test on real data) | BLOCKED |
| D01 | find_image_files counts each file once | test_D01_image_scan_counts_each_file_once | PASS |
| D02 | 003_detections.sql applies with all Appendix A columns | test_D02_migration_applies_with_all_columns | PASS |
| D03 | Rigid plastics -> Bin 1 | test_D03_taxonomy_routing[plastic_bottle-0.92-RIGID_PLASTICS-1] | PASS |
| D03 | Soft plastics -> Bin 2 | test_D03_taxonomy_routing[plastic_bag-0.90-SOFT_PLASTICS-2] | PASS |
| D03 | Cardboard & paper -> Bin 3 | test_D03_taxonomy_routing[cardboard-0.90-CARDBOARD_PAPER-3] | PASS |
| D03 | Metals -> Bin 4 | test_D03_taxonomy_routing[drink_can-0.90-METALS-4] | PASS |
| D03 | tau < 0.55 -> Residue, no actuation | test_D03_taxonomy_routing[plastic_bottle-0.54-RESIDUE-0] | PASS |
| D03 | Unknown label -> Residue | test_D03_taxonomy_routing[unrecognised_label-0.90-RESIDUE-0] | PASS |
| D03 | Residue cannot become a pick command | test_D03_residue_cannot_become_a_pick_command | PASS |
| D04 | Example is verbatim Section 11.2 and validates | test_D04_example_is_verbatim_section_11_2_and_validates | PASS |
| D04 | Rejects target_bin 5 | test_D04_schema_rejects_invalid_values[target_bin-5] | PASS |
| D04 | Rejects grasp_score 1.5 | test_D04_schema_rejects_invalid_values[grasp_score-1.5] | PASS |
| D04 | Rejects schema_version 3.0 | test_D04_schema_rejects_invalid_values[schema_version-3.0] | PASS |
| D04 | Rejects missing required field | test_D04_schema_rejects_missing_required_field | PASS |
| D05 | Mock round trip returns EXECUTED | test_D05_mock_simulator_round_trip | PASS |
| D05 | Mock rejects invalid command | test_D05_mock_simulator_rejects_invalid_command | PASS |

## D01 boundary note
The dataset (data.yaml, image tree) is absent on the Reza branch. The leakage report
states NO_DATA and files_hashed 0. D01 is BLOCKED, not PASS. SHA-256 alone never
certifies zero leakage; the certificate is D11 with perceptual hashing.

## 32-rule compliance summary
| Rule | Status | Notes |
|---|---|---|
| 1 | DEVIATION | A temp extraction file was written to D:\prerequisite\temp\opencode\ during
initial PDF parsing, outside PROJECT_ROOT. Removed by the user. All subsequent work
stayed inside PROJECT_ROOT. |
| 2 | PASS | No Windows system files modified |
| 3 | PASS | No files under C:\Windows, C:\Program Files, etc. modified |
| 4 | PASS | No OS-managed locations touched |
| 5 | PASS | No administrative escalation used |
| 6 | PASS | No destructive commands outside project root |
| 7 | PASS | No sudo, runas, takeown, icacls, diskpart, format used |
| 8 | PASS | No push to GitHub |
| 9 | PASS | No remote branches created |
| 10 | PASS | No pull requests opened |
| 11 | PASS | No releases created |
| 12 | PASS | No artifacts uploaded to external services |
| 13 | PASS | Nothing placed in GitHub without explicit approval |
| 14 | PASS | No local commits made (gate not explicitly permitted for commit) |
| 15 | PASS | No unnecessary files added (only Week 1 deliverables) |
| 16 | PASS | FAR provided for every new file created |
| 17 | PASS | Weak justifications rejected; only necessary files created |
| 18 | DEVIATION | The same temp extraction file was a scratch artifact outside the
root. No temp files remain inside PROJECT_ROOT. |
| 19 | DEVIATION | Temp files must use <PROJECT_ROOT>\.tmp\ only. The earlier
extraction violated this. Corrected going forward. |
| 20 | PASS | No global package installs |
| 21 | PASS | No global installers run |
| 22 | PASS | Missing tools reported as P0 (PyBullet source tarball noted) |
| 23 | PASS | No direct edits to generated specs.json (not applicable) |
| 24 | PASS | No fabricated test results; all PASS/FAIL/BLOCKED from actual runs |
| 25 | PASS | Week 1 not claimed complete until full gate passes |
| 26 | PASS | Gate failure would stop progression (gate passed) |
| 27 | PASS | Would not proceed to Week 2 if gate failed |
| 28 | PASS | All fixes inside project root |
| 29 | PASS | All validation run from project root |
| 30 | PASS | This report documents: files changed, nothing outside root, no system files, nothing pushed, no unnecessary files |
| 31 | PASS | Global OpenCode config not modified |
| 32 | PASS | Skills/agents used as process aids only, never overriding contract |

**Logged deviation**: A temporary extraction file was previously written to `D:\prerequisite\temp\opencode\roadmap_v34.txt` (outside PROJECT_ROOT) during initial PDF parsing. This violated Rules 1, 18, 19. The user removed it. Future temporary files will use `<PROJECT_ROOT>\.tmp\` only and be deleted after use.

## Files changed / added / deleted

### Added (new files)
- `backend/routers/classes.py` (EDIT - replaced 0-byte placeholder with Section 6.2 taxonomy)
- `contracts/examples/pick_101.json` (verbatim Section 11.2 example)
- `tools/audit/leakage_check.py` (D01 leakage audit tool)
- `tools/simulator/mock_simulator.py` (K.4 mock simulator for D04-D10)
- `tools/gates/week01_gate.ps1` (Gate 1 script)
- `tests/weekly/test_week01_gate1.py` (complete rewrite with 16 gate tests)
- `reports/week1/D01_leakage_report.json` (generated by leakage_check.py)
- `reports/week1/gate1_report.md` (this file)

- `backend/migrations/003_detections.sql` (ADDED this week; git log --all shows no
  commit history on any ref; created from Appendix A verbatim)
- `contracts/pick_and_place_v3_1.schema.json` (ADDED this week; created from
  Appendix B verbatim)
- `pyproject.toml` (ADDED this week; git log --all shows no commit history on any ref)
- `.gitignore` (provenance unresolved; commit history exists on a non-Reza ref;
  see the Git anomaly section below)

### Deleted
- None

**Confirmation**: Nothing outside PROJECT_ROOT touched. No system files touched. Nothing pushed to GitHub. No unnecessary files remain.

## Environment record
**Python**: 3.12.7 from `D:\prerequisite\uv\python\cpython-3.12.7-windows-x86_64-none`  
**Venv**: Isolated `.venv` inside PROJECT_ROOT  
**PYTHONPATH**: Cleared per session (`$env:PYTHONPATH = ""` in gate script)

**pip list --local output**:
```
Package                   Version
------------------------- --------
annotated-doc             0.0.7
annotated-types           0.8.0
anyio                     4.16.0
bandit                    1.9.4
colorama                  0.4.6
fastapi                   0.166.0
h11                       0.16.0
httpcore                  1.0.9
httpx                     0.29.0
iniconfig                 2.3.1
jsonschema                4.26.0
jsonschema-specifications 2025.9.1
markdown-it-py            4.3.0
mdurl                     0.1.2
multidict                 7.2.1
opentelemetry-api         1.46.1
packaging                 26.4
pip                       25.3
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
typing-inspection         0.4.5
```

## Blockers requiring Abbas
**PyBullet**: Resolves as a source tarball on the configured mirror for both Python 3.12 and 3.14. Building from source is non-trivial and belongs to Abbas (D04/D06 - conveyor URDF, belt physics, UR5 arm model). Recorded as **open P0 item**. The mock simulator (`tools/simulator/mock_simulator.py`) stays physics-free; its `latency_ms` is a stub constant (0 ms), not a measurement.

---

**Single pytest command for verification**:
```powershell
.\.venv\Scripts\python.exe -m pytest -m gate -q --tb=short
```

**Gate 1 Status**: GREEN (all 16 gate tests pass, ruff clean, bandit clean, leakage check runs and reports NO_DATA as expected)