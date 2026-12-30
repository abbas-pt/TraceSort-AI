# Quickstart: Task D32 - 10 Waste-Item URDFs

**Feature**: `024-d32-waste-item-urdfs` | **Date**: 2026-12-26

Everything is deterministic and offline. Run all commands from the repository root (`C:\Users\hp\Desktop\TraceSortAI`) with the local virtual environment (`D:\TraceSort-Data\.venv`).

## 1. Regenerate the ten URDF assets from the catalog

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -c "from simulation.waste_items import write_waste_item_urdfs; print([p.name for p in write_waste_item_urdfs()])"
```

Expected: ten file names `w01_rigid_pet_bottle.urdf` .. `w10_residue_debris_shard.urdf`, written under `simulation/assets/waste_items/`. Re-running produces byte-identical files.

## 2. Run the D32 test module

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest tests/test_d32_waste_items.py -q
```

Expected: every test passes (0 failures, 0 skips). The module covers asset presence, XML parse, PyBullet load in `bullet.DIRECT`, mass/inertia/friction/restitution, shape counts and AABB, stream/condition coverage, the JSON catalog handoff and the D08-consistent suction hints.

## 3. Run the headless PyBullet probe by hand

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -c "from simulation.waste_items import run_waste_item_probe; r = run_waste_item_probe(); print(r.verdict); print(len(r.rows), 'rows'); print(r.payload['catalog_sha256']); print([c.name for c in r.criteria if not c.passed])"
```

Expected: `PASS`, `10 rows`, a 64-character SHA-256 digest and `[]` (no failed criterion).

## 4. Regenerate the evidence artifacts

```powershell
D:\TraceSort-Data\.venv\Scripts\python.exe -c "from simulation.waste_items import run_waste_item_probe, write_waste_items_json, write_waste_items_report; r = run_waste_item_probe(); print(write_waste_items_json(result=r)); print(write_waste_items_report(result=r, json_path='runs/waste_items/d32_waste_items.json', pytest_pass_count=N, pytest_total=N))"
```

Replace `N` with the exact pass/total count from step 2. The JSON artifact (`runs/waste_items/d32_waste_items.json`) is git-ignored; the Markdown report (`simulation/reports/d32_waste_items_report.md`) is tracked.

## 5. Load one item in a PyBullet client (the D33-D35 entry point)

```python
import pybullet as bullet
from simulation.waste_items import load_waste_item, run_waste_item_probe

client = bullet.connect(bullet.DIRECT)
body = load_waste_item("W05", client, base_position=(0.0, 0.0, 0.5))
mass, lateral, inertia, *_ = bullet.getDynamicsInfo(body, -1, physicsClientId=client)
print(body, mass, lateral, inertia)
bullet.disconnect(client)
```

Expected: a body id `>= 0`, `mass == 0.18` (W05 rigid cardboard box), `lateral == 0.6` and a positive inertia diagonal `(ixx, iyy, izz)`.

## 6. Read the catalog payload handed to Reza

```python
import json
from simulation.waste_items import catalog_payload

payload = catalog_payload()
text = json.dumps(payload, separators=(",", ":"))
print(payload["schema_version"], payload["item_count"], payload["catalog_sha256"])
print(list(payload["items"][0]))
```

Expected: `1.0 10 <64-hex digest>` and the fixed item key order of `data-model.md` section 2.6.
