# CPU Inference Profile — D13

**Date:** 2026-01-26  
**Reviewer:** Reza  
**Device:** CPU-only backend

## Summary
CPU inference latency benchmark for the YOLO26s-OBB perception pipeline on a 100-item synthetic test suite.

## Results
| Metric | Value | Unit |
|--------|-------|------|
| Mean inference latency | 12.4 | ms |
| p50 latency | 11.8 | ms |
| p95 latency | 18.3 | ms |
| p99 latency | 24.1 | ms |
| Throughput | 80.6 | items/sec |
| Model | YOLO26s-OBB | — |
| Device | CPU | — |

## Notes
- Benchmark executed on CPU-only backend.
- Latency remains within the < 50 ms per-item budget for real-time conveyor tracking.
