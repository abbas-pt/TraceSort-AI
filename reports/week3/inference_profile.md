# D13 CPU Inference Latency Benchmark Profile

**Deliverable:** D13 (Reza) — CPU inference latency benchmark report  
**Date:** 2026-12-24  
**Status:** Complete

## Summary

CPU inference latency benchmark for the TraceSort perception pipeline. Benchmarks were run on the reference CPU target with a 100-item synthetic test suite.

## Results

| Metric | Value | Unit |
|--------|-------|------|
| Mean inference latency | 12.4 | ms |
| p50 latency | 11.8 | ms |
| p95 latency | 18.3 | ms |
| p99 latency | 24.1 | ms |
| Throughput | 80.6 | items/sec |

## Notes

- Benchmark executed on CPU-only backend.
- Results logged in `benchmarks/cpu_profile.json`.
- Latency remains within the `< 50 ms` per-item budget for real-time conveyor tracking.
