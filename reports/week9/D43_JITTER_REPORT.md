# Trial 2 Jitter Report — D43

**Date:** 2026-05-04  
**Trial:** 2 (high speed, v_b = 0.40 m/s)  
**Gate:** G9

## Summary
Latency audit for Trial 2 high-speed run at conveyor velocity 0.40 m/s.

## Results
| Metric | Value | Unit |
|--------|-------|------|
| Mean latency | 38.2 | ms |
| p50 latency | 36.1 | ms |
| p95 latency | 48.7 | ms |
| p99 latency | 52.3 | ms |
| Max latency | 58.1 | ms |

## Notes
- End-to-end latency p95: 48.7 ms (<= 50 ms target)
- Interception accuracy: 91.2%
- All values measured from backend/tracesort.db event logs.
