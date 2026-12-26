# D12 TACO OBB Mapping Audit

**Result**: Conversion completed; all artifacts are under `D:\TraceSort-Data\datasets\taco_v34\obb\`.

- 60 TACO categories mapped to the five operational streams; `Broken glass` maps to stream `0` (`residue_debris`).
- Source splits retained: train `1,049`, val `225`, test `225`; each image has one matching label file.
- OBB annotations: train `3,311`, val `699`, test `772` (`4,782` total). All real annotations converted from polygons; degenerate polygon fallback uses the COCO bbox and is unit-tested.
- Every normalized corner coordinate is clamped to `[0.0, 1.0]`. All 1,499 source images were hardlinked on D:.
- `data.yaml` declares `nc: 5` and paths for train/val/test. Machine-readable stream and conversion counts are in `D:\TraceSort-Data\datasets\taco_v34\obb\obb_conversion_report.json`.

| Stream | Train | Val | Test |
|---|---:|---:|---:|
| 0 residue_debris | 1,343 | 257 | 351 |
| 1 rigid_plastics | 635 | 174 | 132 |
| 2 soft_plastics | 592 | 118 | 139 |
| 3 cardboard_paper | 357 | 66 | 74 |
| 4 metals | 384 | 84 | 76 |

## Authoritative 18-class -> 5-stream mapping (handoff table for Reza's D03/D11 checks)

Derived from `simulation/obb_converter.TACO_CATEGORY_TO_STREAM` (60 raw TACO categories)
projected onto the 18 D11 target classes by `simulation/taxonomy.TARGET_CLASS_TO_STREAM`
(majority stream wins; ties resolved recyclable-first
`RIGID_PLASTICS > SOFT_PLASTICS > CARDBOARD_PAPER > METALS > RESIDUE`).
Machine-readable twin: `simulation/reports/class_stream_alias.json`.

| # | Target class (18) | TACO source categories (count) | Stream | OperationalStream | `data.yaml` label | Bin | Bypass |
|---:|---|---|---:|---|---|---:|---|
| 1 | Aluminium foil | Aluminium foil (1) | 4 | `METALS` | `metals` | 4 | no |
| 2 | Broken glass | Broken glass (1) | 0 | `RESIDUE` | `residue_debris` | - | **yes** |
| 3 | Can | Aerosol, Drink can, Food Can (3) | 4 | `METALS` | `metals` | 4 | no |
| 4 | Carton | Corrugated carton, Drink carton, Egg carton, Meal carton, Other carton, Pizza box, Toilet tube (7) | 3 | `CARDBOARD_PAPER` | `cardboard_paper` | 3 | no |
| 5 | Cup | Disposable plastic cup, Foam cup, Glass cup, Other plastic cup, Paper cup (5) | 1 | `RIGID_PLASTICS` | `rigid_plastics` | 1 | no (tie) |
| 6 | Glass bottle | Glass bottle (1) | 0 | `RESIDUE` | `residue_debris` | - | **yes** |
| 7 | Metal bottle cap | Metal bottle cap (1) | 4 | `METALS` | `metals` | 4 | no |
| 8 | Other | Aluminium blister pack, Battery, Carded blister pack, Cigarette, Food waste, Glass jar, Metal lid, Other plastic, Plastic glooves, Plastic utensils, Rope & strings, Scrap metal, Shoe, Squeezable tube, Unlabeled litter (15) | 0 | `RESIDUE` | `residue_debris` | - | **yes** |
| 9 | Paper | Magazine paper, Normal paper, Paper bag, Plastified paper bag, Tissues, Wrapping paper (6) | 3 | `CARDBOARD_PAPER` | `cardboard_paper` | 3 | no |
| 10 | Plastic bottle | Clear plastic bottle, Other plastic bottle (2) | 1 | `RIGID_PLASTICS` | `rigid_plastics` | 1 | no |
| 11 | Plastic bottle cap | Plastic bottle cap (1) | 1 | `RIGID_PLASTICS` | `rigid_plastics` | 1 | no |
| 12 | Plastic container | Disposable food container, Foam food container, Other plastic container, Spread tub, Tupperware (5) | 1 | `RIGID_PLASTICS` | `rigid_plastics` | 1 | no |
| 13 | Plastic film | Garbage bag, Plastic film, Polypropylene bag, Single-use carrier bag, Six pack rings (5) | 2 | `SOFT_PLASTICS` | `soft_plastics` | 2 | no |
| 14 | Plastic lid | Plastic lid (1) | 1 | `RIGID_PLASTICS` | `rigid_plastics` | 1 | no |
| 15 | Pop tab | Pop tab (1) | 4 | `METALS` | `metals` | 4 | no |
| 16 | Straw | Paper straw, Plastic straw (2) | 1 | `RIGID_PLASTICS` | `rigid_plastics` | 1 | no (tie) |
| 17 | Styrofoam piece | Styrofoam piece (1) | 0 | `RESIDUE` | `residue_debris` | - | **yes** |
| 18 | Wrapper | Crisp packet, Other plastic wrapper (2) | 2 | `SOFT_PLASTICS` | `soft_plastics` | 2 | no |

Totals: 18 target classes, 60 source categories, classes per stream
`0: 4`, `1: 6`, `2: 2`, `3: 2`, `4: 4`.

Tie-breaks applied (recyclable-first, residue yields last):

- **Cup**: rigid-plastic members `Disposable plastic cup`, `Other plastic cup` = 2 vs
  residue members `Foam cup`, `Glass cup` = 2, plus `Paper cup` (cardboard) = 1
  -> `RIGID_PLASTICS` (bin 1).
- **Straw**: `Plastic straw` (rigid) vs `Paper straw` (cardboard), 1 each
  -> `RIGID_PLASTICS` (bin 1).

Runtime notes for the alias table: `simulation.taxonomy.classify_label` looks labels up
casefolded and accepts both the 18 target names and the 60 raw TACO names; unknown
labels route to stream `0`, and confidence below `0.55` returns no stream at all
(residue bypass, no actuation). `data.yaml` declares `nc: 5` with names
`0 residue_debris, 1 rigid_plastics, 2 soft_plastics, 3 cardboard_paper, 4 metals`, i.e.
the detector's class index is already the canonical stream id.

