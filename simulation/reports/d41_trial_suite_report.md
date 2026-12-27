# D41 Trial Suite Report (Week 9 - Gate 9)

## Overview
This report documents the generation and validation of the deterministic 100-item test suite (`D41`) across the five operational waste streams (`0` to `4`), satisfying Gate 9 readiness requirements for Reza's D41 Trial Logger.

## Stream Breakdown Table
| Stream ID | Operational Stream Name | Item Count | Target Bin | Planned Speed Range |
|---|---|---|---|---|
| 0 | Residue / Debris | 20 | Bin 0 (Residue) | 0.25 m/s – 0.40 m/s |
| 1 | Rigid Plastics | 20 | Bin 1 | 0.25 m/s – 0.40 m/s |
| 2 | Soft Plastics | 20 | Bin 2 | 0.25 m/s – 0.40 m/s |
| 3 | Cardboard & Paper | 20 | Bin 3 | 0.25 m/s – 0.40 m/s |
| 4 | Metals | 20 | Bin 4 | 0.25 m/s – 0.40 m/s |
| **Total** | **All Streams** | **100** | **Bins 0–4** | **Nominal & High-Speed** |

## Deterministic Configuration
- **Deterministic Seed:** `42`
- **Total Trial Items:** `100` (`T001` through `T100`)
- **Schema Version:** `3.1`
- **Manifest Output:** `runs/trial_suite/d41_trial_suite_manifest.json`

## Verification & Verdict
- **pytest Suite:** `tests/test_d41_trial_suite.py` passed successfully with zero failures.
- **SHA-256 Manifest Integrity Verified:** Yes.
- **Verdict:** **PASS**
