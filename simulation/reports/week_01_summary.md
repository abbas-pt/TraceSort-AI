# Week 1 Summary — Baseline, Calibration, Taxonomy, and Conveyor

**Owner:** Abbas  
**Roadmap scope:** D01–D05, Week 1 / Gate 1  
**Evidence date:** 2026-12-08  
**Authority:** `tracesort_ai_abbas_coding_agent_roadmap_v3_4.md` and `.specify/memory/constitution.md`

## Completed local deliverables

| Day | Deliverable | Verified evidence and boundary |
|---|---|---|
| D01 | Kinematics and project constants audit | Conveyor geometry, nominal/range speed, friction, 240 Hz step, UR5 dimensions, 0.85 m reach-filter target, four bins/capacity, calibration and latency thresholds are recorded in [d01_d05_readiness.md](d01_d05_readiness.md). The external dataset split and SHA-256 leakage report belong to Reza and are not present in this checkout. |
| D02 | Planar homography and plane-relative height | `simulation/calibration.py` fits the four-point pixel-to-belt homography, projects points, and calculates height relative to a plane. Tests validate synthetic geometry and the roadmap's mean `<1.0 mm` / maximum `<=2.0 mm` error limits. Physical ArUco captures and independent measured points have not been recorded. |
| D03 | Five-stream operational taxonomy | Local routing is Stream 1 Rigid Plastic → Bin 1; Stream 2 Soft Plastic → Bin 2; Stream 3 Cardboard/Paper → Bin 3; Stream 4 Metal → Bin 4; Stream 0 Residue → no bin. Broken glass is residue and confidence below `0.55` bypasses actuation. Reza's separate Pydantic router remains his deliverable. |
| D04 | Conveyor URDF and v3.1 command contract | The PyBullet conveyor URDF and active belt are present. `simulation/contracts.py` defines and validates the local pick and empty-bin v3.1 payloads. |
| D05 | Synthetic SQLite integration | `run_synthetic_pipeline` routes a synthetic bottle through Stream 1 to Bin 1 and verifies the local mock persistence path. This is a local integration check; it does not certify or modify Reza's production API or database. |

## Pytest evidence

The Week 1 test selection completed successfully:

```text
D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q \
  tests\test_d01_config.py tests\test_d02_calibration.py \
  tests\test_d03_taxonomy.py tests\test_d04_contracts.py
31 passed in 0.32s
```

## Gate 1 handoff status

Abbas's local D01–D05 code and mock-pipeline checks are verified. **Gate 1 is not recorded as jointly signed off.** The checkout has no Reza D01 SHA-256 split/leakage report, and there is no evidence here of a joint run against Reza's owned schema/API. The local v3.1 contract and taxonomy are available for the named handoff; Reza-owned validation remains outstanding.

## Scope notes

This work uses the existing local Python/PyBullet stack, adds no project spending, and creates no second database. Physical camera calibration and Reza's production integration require their respective evidence and ownership.
