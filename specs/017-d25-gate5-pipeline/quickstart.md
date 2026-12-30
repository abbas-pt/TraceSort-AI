# Quickstart: Task D25 - Mid-Point Integrated Pipeline Run, `>= 20 FPS` Benchmark & Gate 5 Closure

**Feature**: `017-d25-gate5-pipeline` | **Date**: 2026-12-17

## Prerequisites

- Windows laptop, repository at `C:\Users\hp\Desktop\TraceSortAI`, virtual environment at `D:\TraceSort-Data\.venv` (HDD, per roadmap section 1).
- No dataset, no model checkpoint, no PyBullet client and no database are required: the D25 stream is synthesised in-process.
- Python 3.10.1, NumPy 2.2.6, OpenCV 5.1.0 (already installed for D21/D22).

## 1. D25 test module

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest tests/test_d25_gate5_pipeline.py -q
```

Expected: all D25 tests pass. The module covers the 30+ frame end-to-end run, `track_id` retention through the confidence dip, Stream 0 `BYPASS_RESIDUE`, warmed `>= 20 FPS` median/p25, per-frame schema `v3.1` JSON serializability, JSONL determinism and the existence of both reports.

## 2. Regenerate the benchmark evidence and both reports

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -m simulation.gate5_pipeline --frames 60 --pytest-pass <N> --pytest-total <T>
```

Expected console line: `Gate 5: PASS` with the measured mean/median/p95 frame time, FPS, ID switches, bypass count and schema verdict. Artifacts:

- `simulation/reports/d25_gate5_report.md`
- `simulation/reports/week_05_summary.md`
- `runs/gate5/d25_gate5_telemetry.jsonl` (git-ignored, one record per frame)

## 3. Inspect the telemetry

```powershell
Get-Content runs/gate5/d25_gate5_telemetry.jsonl | Select-Object -First 2
```

Expected per record: `frame_index`, `frame_id`, `timestamp_s`, `frame_ms`, `stage_ms` (`render`, `d21`, `d22`, `d23`, `d24`), `tracked_ids`, `queue_length`, `queue_track_ids`, `rejected_count`, `bypassed_track_ids`, `rejected_reasons`, `descriptor_count`, `schema_ok: true`.

## 4. Full-suite regression

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q
```

Expected: all `267` pre-existing `D01-D24` tests plus the D25 tests pass, zero failures.

## 5. What "pass" looks like

| Gate 5 criterion | Where it is proven |
|---|---|
| Homography mean `< 1.0 mm`, max `<= 2.0 mm` | `Gate5Calibration.homography_mean_mm` / `homography_max_mm` and the D22 grid audit |
| RGB-D/PCA grasp verified | Every frame returns `SELECTED` descriptors with plane-relative `Z` per item |
| ByteTrack ID stability | `Gate5BenchmarkReport.id_switches == 0`, `dip_stable is True` |
| Deadline scheduling latency | `stage_stats` entry `d24` (well under `1.0 ms`) |
| Integrated FPS `>= 20` | `fps_mean >= 20.0`, `mean_frame_ms <= 50`, `median_frame_ms <= 50` |
| Schema `v3.1` correctness | `schema_violations == 0` on every frame |
| Full test count | pytest evidence quoted in both reports |
