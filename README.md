# TraceSort AI

TraceSort AI is a simulation-first waste-sorting workcell: a YOLO11-OBB
perception stack, the Week 5 Gate 5 pipeline (`D21`–`D24`) and a PyBullet UR5
workcell with five class-matched waste items, a 2x2 sorting-bin grid and a
crimson residue bin (`Bin 0`) at the conveyor discharge end.

The unified entry point is `run_sim.py`, which supports three modes:
`d15-legacy`, `gate5-sim` and `closed-loop`.

> **Model baseline vs. active retraining experiment:** the shipped baseline
> remains `yolo11n-obb` (`models/yolo11n_obb_v34/best.pt`). The active Week 6
> retraining experiment uses `yolo26s-obb` (`simulation/train_obb.py`,
> `simulation/notebooks/d13_yolo11_obb_colab.ipynb`); the baseline default is
> unchanged.

## Environment

Activate the project virtual environment, then run every command from the
repository root:

```powershell
# from the root of your local clone
.\.venv\Scripts\Activate.ps1
python --version
```

Once the environment is active, plain `python` resolves to the right
interpreter, so no absolute interpreter paths are needed. If the environment
lives outside the repository, activate that one first; the commands below stay
identical.

## Teammate setup / custom data directory

Datasets, YOLO checkpoints, videos and JSONL telemetry stay outside Git. On a
fresh clone every default falls back to repo-relative folders (`.\runs`,
`.\datasets`, `.\models`), so the mock smoke tests work with no configuration.

To reuse an external data volume such as the roadmap's HDD layout, set
`TRACESORT_DATA_DIR` before running anything:

```powershell
$env:TRACESORT_DATA_DIR = "D:\TraceSort-Data"
python run_sim.py --mode closed-loop --mock --headless --seconds 0.5 --items 1
```

The variable is optional and may be persisted in a `.env` file next to
`run_sim.py` instead. Copy the template and edit the single line:

```powershell
Copy-Item .env.example .env
# .env
# TRACESORT_DATA_DIR=D:\TraceSort-Data
```

When the variable is unset (or the `.env` line is removed), every telemetry
log, weight lookup and dataset default resolves inside the repository.

## Quick reference

| Mode | What it runs | Telemetry output |
|---|---|---|
| `closed-loop` | Gate 5 (`D21`–`D24`) decisions + `tool_rotation_from_grasp` (`W-5`) + `verify_interceptability` (`W-6`) executed in the unified D15 PyBullet workcell (5 waste geometries, Bins 1–4, crimson `Bin 0`) | `runs\w6_closed_loop\w6_closed_loop.jsonl` (below `TRACESORT_DATA_DIR` when set) |
| `gate5-sim` | The `D25` mid-point integrated benchmark (60 synthetic frames) and report regeneration | `runs\gate5\d25_gate5_telemetry.jsonl` (repo-relative) |
| `d15-legacy` | The original `D15` YOLO11-OBB closed-loop pick/place pipeline | `runs\d15_integration\d15_closed_loop_telemetry.jsonl` (below `TRACESORT_DATA_DIR` when set) |

## 1. `--mode closed-loop`

### Live GUI run (real-time workcell window)

```powershell
python run_sim.py --mode closed-loop
```

This opens the PyBullet GUI with the full workcell, spawns five sequential
items (rigid-plastic bottle, residue debris, soft-plastic film, cardboard
carton, metal can), sorts them into Bins 1–4 and drops residue into the crimson
`Bin 0` trough. Every pick/bypass decision comes from the Gate 5 pipeline and
the `W-6` `verify_interceptability` check.

### Headless mock smoke test (no GUI, no model weights)

```powershell
python run_sim.py --mode closed-loop --mock --headless --seconds 0.5 --items 1
```

Expected: the JSON summary printed at the end contains
`"ttg_verified": true`, `"accepted_candidates": 1`,
`"rejected_candidates": 0`,
`"tool_rotation_source": "tool_rotation_from_grasp"` and a `"telemetry_path"`
ending in `runs\\w6_closed_loop\\w6_closed_loop.jsonl` (repo-relative, or below
`TRACESORT_DATA_DIR` when it is set).

### Headless 5-item demo (all five geometries and Bin 0)

```powershell
python run_sim.py --mode closed-loop --mock --headless --seconds 20 --items 5
```

Expected end state: four picks into Bins 1–4, one residue bypass into `Bin 0`,
`"floor_count": 0`, `"rejected_candidates": 0`, `"ttg_verified": true`.

## 2. `--mode gate5-sim`

```powershell
python run_sim.py --mode gate5-sim
```

Runs the `D25` Gate 5 benchmark (60 frames over the synthetic RGB-D conveyor),
prints `Gate 5: PASS` (or `FAIL`) and regenerates:

- `runs\gate5\d25_gate5_telemetry.jsonl` (repo-relative, one record per frame)
- `simulation\reports\d25_gate5_report.md`
- `simulation\reports\week_05_summary.md`

`--seconds`, `--items`, `--mock` and the other simulation flags are ignored in
this mode because the benchmark owns its frame budget.

## 3. `--mode d15-legacy`

Live GUI with the original YOLO11-OBB inference path:

```powershell
python run_sim.py --mode d15-legacy
```

Headless mock variant (no weights required):

```powershell
python run_sim.py --mode d15-legacy --mock --headless --seconds 10 --items 4
```

Telemetry is written to
`runs\d15_integration\d15_closed_loop_telemetry.jsonl` (repo-relative, or below
`TRACESORT_DATA_DIR` when it is set)
(`pick_complete`, `belt_exit`, `run_end` records).

---

## Shared CLI options

| Flag | Default | Meaning |
|---|---|---|
| `--mode` | `d15-legacy` | `d15-legacy`, `gate5-sim` or `closed-loop` |
| `--headless` | off | Run PyBullet in `DIRECT` mode (no window) |
| `--mock` | off | Use mock/asset-light inference (no `best.pt` required) |
| `--fast` | off | Bypass real-time wall-clock throttling in the GUI |
| `--items` | `5` | Number of sequential waste items to spawn |
| `--seconds` | `30.0` | Simulation window in seconds (must be > 0) |
| `--belt-speed` | `0.25` | Conveyor speed in m/s, allowed band `0.1`–`0.5` |
| `--weights` | `models/yolo11n_obb_v34/best.pt` below `TRACESORT_DATA_DIR` (or the repo) | YOLO11-OBB weights for `d15-legacy` |
| `--device` | `cpu` | Inference device (`cpu`, `0`, ...) |
| `--vision-source` | none | Optional validation image file/directory for Method-B textures |

## The unified workcell

`closed-loop` and `d15-legacy` build the same PyBullet scene through
`simulation/world.py`:

- 1.8 m x 0.5 m conveyor (`simulation/assets/conveyor.urdf`), belt top at
  `z = 0.10 m`, with side guide rails and a collision-free camera gantry.
- UR5 arm mounted at `(0.48, -0.37)`.
- 2x2 sorting bins at exact centres `Bin 1 (0.56, -0.74)`,
  `Bin 2 (0.84, -0.74)`, `Bin 3 (0.56, -1.02)`, `Bin 4 (0.84, -1.02)`
  (0.28 m pitch, blue / orange / green / purple).
- Full-size crimson residue `Bin 0` at `(1.04, 0.0)` with its rim 1 cm below
  the belt top, so discharges slide in cleanly.
- Five class-matched waste bodies spawned by `spawn_waste_item(...)`:
  `rigid_plastics` upright cylinder (blue), `soft_plastics` thin box (orange),
  `cardboard_paper` thin box (brown), `metals` upright cylinder (steel) and
  `residue_debris` compact box (dark red). No generic blue-cube fallback.
- Smooth approach → descend → suction attach → lift → transfer → deposit →
  READY/HOME return motion for every item.

In `closed-loop`, each item's routing is decided by the Gate 5 pipeline:
`accepted` candidates go to `Bin 1`–`Bin 4` via
`tool_rotation_from_grasp(obb_theta_rad, normal)` (`W-5`), while residue
(`Stream 0`) or `rejected` candidates are discharged into `Bin 0`. The summary
records `accepted_candidates`, `rejected_candidates`,
`rejection_reasons` (the exact `verify_interceptability` detail strings) and
`ttg_verified`, which is `true` only when every queued candidate passed the
`W-6` verification.

## Telemetry schema

Every JSONL line has an `event` field:

- `frame` – Gate 5 per-frame queue/reject counts, stage timings and schema flag.
- `verification` – one record per queued candidate verified once, including
  `ttg_ms`, `interceptable`, the exact `detail` and the `W-5` tool rotation.
- `plan` – D20 plan feasibility for accepted candidates.
- `spawn` / `inspection` / `pick_complete` / `belt_exit` / `run_end` –
  physical workcell events with stream, target bin and final coordinates.
- `summary` – final counters, rejection reasons, workcell geometry and the
  telemetry path.

## Tests

Week 6 / closed-loop suite:

```powershell
python -m pytest tests/test_w6_closed_loop.py -q
```

Expected: `14 passed`.

Full regression suite:

```powershell
python -m pytest -q
```

## Related modules and docs

- `simulation/world.py` – shared workcell scene builder and waste geometries.
- `simulation/integration.py` – `d15-legacy` multi-item loop.
- `simulation/closed_loop.py` – unified `closed-loop` orchestrator.
- `simulation/gate5_pipeline.py` – `D21`–`D25` pipeline and benchmark.
- `simulation/deadline_scheduler.py` – `D24` deadlines and `W-6`
  `verify_interceptability`.
- `simulation/pca_grasp.py` – `D22` grasp selection and `W-5`
  `tool_rotation_from_grasp`.
- `specs/018-closed-loop-integration/` and `simulation/reports/` – Week 6
  specification, audit findings and Gate reports.

