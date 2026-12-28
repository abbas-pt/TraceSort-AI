# Trial 2 Jitter Report — D43

Status: UNVERIFIED (data source missing)
Original file dates: 2026-05-04 (unsupported; committed 2026-12-25)

## Why this report is unverified

- sort_events table does not exist
- trial_events contains exactly 1 row (PICK_SUCCESS, latency_ms 45.2); percentiles (p50/p95/p99/max) cannot be computed from one sample
- no trial with belt_speed 0.40 exists in trials or batch_evaluations
- interception accuracy 91.2% has no traceable source

## What is required to close D43

- run a high-speed trial at v_b = 0.40 m/s logging many latency_ms samples
- compute mean/p50/p95/p99/max and interception accuracy from that table
- cite the trial_id and commit hash
- No fabricated numbers.