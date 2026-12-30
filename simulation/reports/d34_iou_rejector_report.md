# D34 IoU Overlap Rejector Evidence Report

**Date**: 2026-12-26
**Schema Version**: `1.0`
**IoU Threshold**: `0.25`
**Total Items**: `6`
**Rejected Count**: `3`
**Accepted Count**: `3`
**Verdict**: **PASS**

## Criteria Verification

| Criterion | Status |
|---|---|
| `valid_threshold_applied` | `PASS` |
| `zero_false_picks_on_tangled` | `PASS` |
| `json_serializable_events` | `PASS` |
| `boundary_condition_handled` | `PASS` |

## Events

| Instance ID | Item ID | IoU | Decision |
|---|---|---|---|
| `0` | `W08` | `0.2213` | `**ACCEPT**` |
| `1` | `W04` | `0.2260` | `**ACCEPT**` |
| `2` | `W03` | `0.2889` | `**REJECT**` |
| `3` | `W09` | `0.2889` | `**REJECT**` |
| `4` | `W06` | `0.2715` | `**REJECT**` |
| `5` | `W07` | `0.0311` | `**ACCEPT**` |