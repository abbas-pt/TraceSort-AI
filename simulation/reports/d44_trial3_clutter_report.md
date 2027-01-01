# D44 Trial Run 3: Clutter Scenario Report

- **Schema Version:** `3.1`
- **Scenario:** `clutter`
- **Belt Speed:** `0.25 m/s`
- **Deterministic Seed:** `42`
- **Total Items Processed:** `100`
- **Routing Success Rate:** `0.0%` (Target: ≥ 85%)
- **Raw Pick Rate:** `0.0%`
- **False Picks on Tangled:** `0`
- **Evacuation Triggers:** `0`
- **Bin Counter Resets:** `0`
- **Verdict:** **FAIL**

## Cycle Statistics

| Metric | Value |
|---|---|
| Completed Cycles | `1` |
| Success Rate | `100.0%` |
| Mean Duration | `2.35 s` |
| P95 Duration | `2.35 s` |
| Throughput | `2.25 items/min` |

## IoU Rejector Events (Sample)

| Instance ID | Waste Item ID | Computed IoU | Decision |
|---|---|---|---|
| `3` | `W08` | `0.5479` | `**REJECT**` |
| `4` | `W04` | `0.7729` | `**REJECT**` |
| `5` | `W03` | `0.8256` | `**REJECT**` |
| `6` | `W09` | `0.4451` | `**REJECT**` |
| `7` | `W06` | `0.6561` | `**REJECT**` |
| `8` | `W07` | `0.5624` | `**REJECT**` |
| `9` | `W10` | `0.5138` | `**REJECT**` |
| `10` | `W05` | `0.6855` | `**REJECT**` |
| `11` | `W01` | `0.3556` | `**REJECT**` |
| `12` | `W02` | `0.7365` | `**REJECT**` |
| `13` | `W08` | `0.5035` | `**REJECT**` |
| `14` | `W04` | `0.8077` | `**REJECT**` |
| `15` | `W03` | `0.6265` | `**REJECT**` |
| `16` | `W09` | `0.3355` | `**REJECT**` |
| `17` | `W06` | `0.7797` | `**REJECT**` |
