# Gate 9 Evidence Report (Reza / D41-D42-D45)
Generated: 2026-12-30T15:50:28.317378+00:00
Database: backend\tracesort.db
Verifier verdict: UNVERIFIED  overall_pass: False
Trials: total=2 completed=2 passing=2 failing=0

## OEE / jitter / latency / false-pick log (Reza ownership per roadmap M.2)

| Trial | scenario | source | cycles | success_rate | mean_ms | p95_ms | OEE(frac) | OEE% | jitter_ms | events | git_commit | seed | urdf |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| gate9_D43_0.4mps | high_speed | simulation | 300 | 0.7133 | 1.20 | 1.52 | 1.0000 | 100.00 | 1.007 | 300 | 22c861d | 42 | ur5-e57cbfc4 |
| gate9_D42_0.25mps | nominal | simulation | 300 | 0.7033 | 1.30 | 1.73 | 0.9814 | 98.14 | 1.505 | 300 | 22c861d | 42 | ur5-e57cbfc4 |

FALSE_PICK event count: 0
Latency domain: frame (per-frame pipeline). Per-item records expose no latency key; ttg_ms is time-to-go and is never used as latency. Declared in config_json.latency_domain; event-latency recomputation is NOT_APPLICABLE and cross-checked against frame evidence (two-tier: raw telemetry then embedded stats).

## Verifier per-trial result (authoritative gate)

- `gate9_D42_0.25mps` pass=True issues=[] declared_skips=['check9 event-latency recomputation NOT_APPLICABLE (latency_domain=frame)', 'check9 substitute: trial_metrics vs frame_pipeline_stats']
- `gate9_D43_0.4mps` pass=True issues=[] declared_skips=['check9 event-latency recomputation NOT_APPLICABLE (latency_domain=frame)', 'check9 substitute: trial_metrics vs frame_pipeline_stats']

## Honest verdict (no threshold raised, no frame excluded)

| Criterion | Roadmap | Result |
|---|---|---|
| cycles >= 300 | Gate 9 | PASS |
| success_rate > 0.85 (pick-only, strict) | D42 | FAIL |
| mean latency <= 50 ms | Gate 9 | PASS |
| p95 latency <= 50 ms | review-strict | PASS |
| OEE >= 85% (normalized) | Gate 9 | PASS |
| D44 false-pick suppression | D44 | UNVERIFIED_NO_EVIDENCE |

## Governance items requiring Gate-owner sign-off (NOT resolved in code)

1. success_rate definition: pick-only vs pick+diversion. Both recorded in config_json.success_rate_definitions. Verdict stays pick-only until ruled.
2. OEE threshold 85% (docstring/roadmap) vs 80% (legacy constant). Default 85% used.
3. p95 tail is a real pipeline issue (OBB transform scheduling / processing queue) owned by Abbas, not a logging fix. Current full-run p95 is ~1.5-1.7 ms (frame domain), well under 50 ms; the historical ~76 ms figure predates this measurement domain.
4. D44 has no false-pick emitter; UNVERIFIED_NO_EVIDENCE is the truthful state.

## Provisional path (roadmap precedent: Gate 4 held Provisional by team agreement)

If the team agrees, this report can be signed Provisional so Abbas's downstream workstream proceeds while the success_rate definition is ratified. A documented Provisional with clean committed evidence unblocks Abbas; a crash or absent evidence does not.
