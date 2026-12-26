# D33 Clutter and Tangle Spawner Evidence Report

**Date**: 2026-12-26
**Schema Version**: `1.0`
**Seed**: `42`
**Item Count**: `10`
**Overlap Pair Count**: `2`
**Spawn SHA256**: `f8208d2e5d9cc86d92e76b8d2f38bc7385bb866c69b44af1f960b8939390282d`
**Verdict**: **PASS**

## Criteria Verification

| Criterion | Status |
|---|---|
| `deterministic_spawn` | `PASS` |
| `valid_conveyor_bounds` | `PASS` |
| `overlap_pairs_generated` | `PASS` |
| `headless_pybullet_load` | `PASS` |

## Spawned Items Summary

| Instance ID | Waste Item ID | Stream ID | Condition | Paired? | Pair Group | Position (x, y, z) |
|---|---|---|---|---|---|---|
| `2` | `W08` | `4` | `rigid` | `True` | `pair_01` | `(0.027, 0.358, 0.150)` |
| `3` | `W04` | `2` | `crushed` | `True` | `pair_01` | `(0.033, 0.414, 0.150)` |
| `4` | `W03` | `2` | `rigid` | `True` | `pair_02` | `(0.065, 0.519, 0.148)` |
| `5` | `W09` | `4` | `crushed` | `True` | `pair_02` | `(0.084, 0.534, 0.163)` |
| `6` | `W06` | `3` | `deformed` | `False` | `None` | `(0.079, 0.390, 0.150)` |
| `7` | `W07` | `3` | `deformed` | `False` | `None` | `(-0.085, 0.410, 0.150)` |
| `8` | `W10` | `0` | `rigid` | `False` | `None` | `(-0.145, 0.466, 0.150)` |
| `9` | `W05` | `3` | `rigid` | `False` | `None` | `(-0.044, 0.416, 0.133)` |
| `10` | `W01` | `1` | `rigid` | `False` | `None` | `(-0.033, 0.335, 0.153)` |
| `11` | `W02` | `1` | `crushed` | `False` | `None` | `(-0.134, 0.429, 0.189)` |

## Scope & Constraints

- Physics 100% in PyBullet terms (`p.DIRECT`).
- Reuses D32 waste-item URDFs (`simulation/waste_items.py`) read-only.
- Emits structured metadata and overlap tags for Reza's D33 annotation parser and D34 IoU rejector.
- Budget = $0.00.
