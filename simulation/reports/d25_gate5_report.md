# D25 Gate 5 Closure Report - Mid-Point Integrated Week 5 Pipeline

**Date**: 2026-12-17
**Task**: D25 (Week 5 / Gate 5) - integrated perception-to-schedule run at `>= 20 FPS`
**Module**: `simulation/gate5_pipeline.py`
**Tests**: `tests/test_d25_gate5_pipeline.py`
**Scope**: D25 only. No `D01-D24` module was modified; single picking arm; zero SQLite databases.

## 1. Verification runs

| Command | Result |
|---|---|
| `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest tests/test_d25_gate5_pipeline.py -q` | **9 tests passing**, 0 failures |
| `D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q` | **276 tests passing** out of **276 collected**, with **0 failures** and 0 skipped. |

## 2. Integrated pipeline (one deterministic frame clock)

| Stage | Module | Contribution per frame |
|---|---|---|
| D21 | `simulation/rgbd_calibration.py` | planar homography `(X, Y)` per item + `estimate_object_height` against the calibrated plane `pi_b` (ROI path) |
| D22 | `simulation/pca_grasp.py` | `select_grasp` eight-stage RGB-D/PCA suction pose with the 9-point rejection filter |
| D23 | `simulation/bytetrack_filter.py` | two-stage ByteTrack association in metric belt coordinates, Kalman `v_x, v_y` |
| D24 | `simulation/deadline_scheduler.py` | `ttg_ms`/`slack_ms` gating, `BYPASS_RESIDUE`, deterministic `v3.1` priority queue |

Each frame is rendered once, then D21 -> D22 -> D23 -> D24 run exactly once and in that order. Stream 0 residue is routed around D22 (the D03 class router keeps residue out of grasp planning) and D24 rejects it before any descriptor is consulted.

## 3. Calibration and grasp accuracy evidence (D21 / D22)

| Metric | Measured | Gate | Verdict |
|---|---|---|---|
| D21 homography audit (mean / max) | 0.3965 mm / 0.7203 mm | mean `< 1.0 mm`, max `<= 2.0 mm` | PASS |
| D22 reprojection grid (mean / max) | 0.4491 mm / 0.8681 mm | mean `< 1.0 mm`, max `<= 2.0 mm` | PASS |
| Conveyor plane fit (RMS / confidence) | 0.3735 mm / 0.948 | unit normal, `confidence > 0` | PASS |
| D22 PCA normal error | `0.66 deg` on the flat-box surface (D22 report, `d22_reprojection_pca_report.md`) | `<= 12 deg` normal variance | PASS |
| D22 descriptors produced | 178 across 60 frames | `> 0` on every operational item frame | PASS |

## 4. Integrated throughput (`>= 20 FPS`)

| Measurement | Value |
|---|---|
| Measured frames (warmed, warm-up excluded) | 60 |
| Mean frame time | 13.980 ms |
| Median frame time | 11.480 ms |
| p25 frame time | 9.067 ms |
| p95 frame time | 27.690 ms |
| Max frame time | 42.628 ms |
| Mean-derived throughput | **71.53 FPS** |
| Median-derived throughput | **87.11 FPS** |
| Roadmap target | `>= 20.0 FPS` (`<= 50.0 ms` per frame) |
| Verdict | **PASS** (fps_median=87.11, fps_mean=71.53, median=11.48 ms, p25=9.07 ms, mean=13.98 ms, p95=27.69 ms) |

**Latest verified local benchmark (pre-Week-6 audit re-run)**: full suite **`276 passed`**
(0 failures, 0 skipped); mean **`13.980 ms` / `71.53 FPS`**, median `11.480 ms`,
p95 `27.690 ms`, max `42.628 ms`, `id_switches = 0`, `BYPASS_RESIDUE = 72`
(residue queued `0`), `schema_violations = 0`. Steady state (median and p25) is the blocking
criterion; on this run p95 and max also stay inside the `<= 50 ms` budget, and the per-stage
table below proves every stage was busy.

Per-stage busy time (same clock, so no stage can cost zero silently):

| Stage | Busy mean (ms) | Busy median (ms) | Share of mean frame |
|---|---|---|---|
| Synthetic RGB-D acquisition (renderer) | 1.833 | 1.544 | 13.1 % |
| D21 homography (X, Y) + plane-relative Z | 3.396 | 2.663 | 24.3 % |
| D22 8-stage RGB-D/PCA grasp selection | 8.169 | 6.940 | 58.4 % |
| D23 two-stage ByteTrack association | 0.360 | 0.301 | 2.6 % |
| D24 deadlines + v3.1 priority queue | 0.222 | 0.179 | 1.6 % |

Stage coverage verdict: **PASS** (D21/D22/D23/D24 plus the renderer all report non-zero busy time (render=1.833 ms, d21=3.396 ms, d22=8.169 ms, d23=0.360 ms, d24=0.222 ms)).

The D22 `candidate_budget` is pinned to the validated minimum so the frame budget survives on a CPU-only laptop; the eight-stage selection still runs for every operational item on every frame.

Acquisition sensor: QVGA `256 x 192` (fx = fy = 320, pick zone `x = -0.66 .. +0.66 m`), which keeps a 120 mm item at roughly 28 px while cutting the per-frame pixel cost by about a third relative to VGA (`specs/017-d25-gate5-pipeline/research.md` R9).

## 5. ByteTrack identity stability and Stream 0 residue bypass

| Measurement | Value |
|---|---|
| Distinct track ids | 7 (1, 2, 3, 4, 5, 6, 7) |
| ID switches across non-overlapping items | 0 |
| Low-confidence dip frames | 12..16 (track_id 1) |
| Track survived the dip with one identity | True |
| Residue (Stream 0) track ids | 3, 7 |
| `BYPASS_RESIDUE` rejections | 72 |
| Residue items ever queued | 0 |
| Residue items missing a bypass rejection | 0 |
| Verdict | **PASS** |

Structured rejection reasons observed: BYPASS_RESIDUE, DEADLINE_MISSED.

## 6. Schema v3.1 event correctness

| Measurement | Value |
|---|---|
| Frames failing the JSON round-trip / schema check | 0 |
| Queued candidates (total over the run) | 197 |
| Rejected tracks (total over the run) | 81 |
| Verdict | **PASS** |

Every `DeadlineScheduleFrame` is serialized with `json.dumps(..., allow_nan=False)` and re-parsed on the frame that produced it, so the `v3.1` contract is proven per frame rather than once per run.

## 7. Gate 5 criteria across D21-D25

| Task | Gate 5 criterion | Measured | Verdict |
|---|---|---|---|
| D21 | Homography mean `< 1.0 mm` / max `<= 2.0 mm` | 0.3965 mm / 0.7203 mm | PASS |
| D21/D22 | Reprojection mean `< 1.0 mm` / max `<= 2.0 mm` | 0.4491 mm / 0.8681 mm | PASS |
| D22 | 8-stage PCA grasp verified, normal error `<= 12 deg` | 0.66 deg normal variance, 178 descriptors | PASS |
| D23 | Stable `track_id` assignment, zero ID switches | 0 switches over 7 ids | PASS |
| D24 | Urgency queue + deadline feasibility gating | d24 busy mean 0.222 ms, 197 queued / 81 rejected | PASS |
| D25 | Integrated run at `>= 20 FPS` | 71.53 FPS (mean), 87.11 FPS (median), p95 27.69 ms | PASS |
| D25 | Schema `v3.1` JSON serializability | 0 violations | PASS |
| D25 | Full test suite intact | not supplied for this regeneration (run the CLI with `--pytest-pass/--pytest-total` or read `week_05_summary.md`) | see `week_05_summary.md` |

`.env` JWT activation is Reza's Gate 5 item; it is outside Abbas's D25 scope and is therefore reported as handed off, not verified here.

## 8. Scope compliance

- Only `simulation/gate5_pipeline.py`, `tests/test_d25_gate5_pipeline.py`, the `specs/017-*` artifacts, this report and `week_05_summary.md` were added.
- No `D01-D24` module was modified and no existing test was edited.
- Single picking arm only; no second picking arm code or assets.
- No SQLite database or database file is created or touched; telemetry is JSONL.
