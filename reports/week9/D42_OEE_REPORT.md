# Trial 1 OEE Report — D42

Status: UNVERIFIED (data source missing)
Gate: G9
Original file dates: 2026-04-27 (not supported by any data; file was committed 2026-12-25)

## Why this report is unverified

- claimed source table sort_events does not exist in backend/tracesort.db
- trials table contains only D41_test_trial (100 items, 87 picked, 0.87 success, belt_speed 0.25, created 2026-12-24) - not 120 cycles / 105 good / 600 s planned / 30 s downtime
- oee_metrics rows are seeded 10-second demo snapshots, not a trial run
- internal arithmetic is inconsistent: 0.95 x 0.875 x 0.875 = 0.7273, not 0.7289; performance from 120 cycles / 600 s planned / 30 s downtime at 0.25 cycles/s is 120/142.5 = 0.8421, not 0.875

## What is required to close D42

- run a real nominal trial at v_b = 0.25 m/s with >= 600 s planned time
- persist per-cycle rows with timestamps so A/P/Q are computed, not typed
- generate this report from scripts/verify_gate9_evidence.py output plus a computation script, citing the DB file, the trial_id, and the commit hash
- No fabricated numbers anywhere. Do not keep the old results table.